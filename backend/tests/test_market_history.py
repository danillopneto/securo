"""A symbol over a period and the Treasury bonds on sale (ADR F0028)."""

import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch

import pandas as pd
import pytest
from httpx import AsyncClient

from app.core.app_clock import app_today
from app.core.config import get_settings
from app.models.asset import Asset
from app.providers import b3_index, market_history, treasury_offers
from app.providers.market_history import History, at_noon
from app.providers.market_price import MarketPriceRateLimitedError
from app.providers.tesouro_direto import tesouro_symbol_for
from app.services import market_history_service

TODAY = date(2026, 12, 22)


@pytest.fixture
def cache(monkeypatch):
    """The instance's shared cache, in memory, with a call slot always free."""
    store: dict[str, object] = {}

    async def read(kind, key):
        return store.get(f"{kind}:{key}")

    async def write(kind, key, value, ttl):
        store[f"{kind}:{key}"] = value

    async def slot():
        return True

    monkeypatch.setattr(market_history.market_data_guard, "read", read)
    monkeypatch.setattr(market_history.market_data_guard, "write", write)
    monkeypatch.setattr(market_history.market_data_guard, "take_call_slot", slot)
    monkeypatch.setattr(treasury_offers, "_refresh", None)
    monkeypatch.setattr(treasury_offers, "_refresh_tried_at", None)
    return store


def _closes(rows: dict[str, float], zone: str) -> pd.Series:
    index = pd.DatetimeIndex([pd.Timestamp(day, tz=zone) for day in rows])
    return pd.Series(list(rows.values()), index=index)


# --- Yahoo ------------------------------------------------------------------


def test_the_year_is_measured_against_the_last_close_of_the_one_before():
    closes = _closes(
        {"2025-12-29": 30.0, "2025-12-30": 31.1, "2026-01-02": 30.71, "2026-12-22": 40.77}, "America/Sao_Paulo"
    )

    found = market_history._build(closes, "ytd", TODAY)

    assert found is not None
    assert (found.baseline, found.baseline_on) == (Decimal("31.1"), date(2025, 12, 30))
    assert [price for _, price in found.points] == [Decimal("30.71"), Decimal("40.77")]


def test_a_daily_bar_keeps_its_date_in_every_time_zone():
    # Midnight in London is still the day before in São Paulo.
    found = market_history._build(_closes({"2026-12-21": 5.7, "2026-12-22": 5.8}, "Europe/London"), "1m", TODAY)

    assert found is not None
    assert [at for at, _ in found.points] == [at_noon(date(2026, 12, 21)), at_noon(TODAY)]
    # With no year to look back to, the period is measured from its first bar.
    assert (found.step, found.baseline, found.baseline_on) == ("1d", Decimal("5.7"), date(2026, 12, 21))


def test_five_days_keep_the_time_and_skip_what_is_not_a_price():
    closes = _closes({"2026-12-21 10:00": 40.0, "2026-12-21 10:30": 0.0, "2026-12-21 11:00": 41.0}, "America/Sao_Paulo")

    found = market_history._build(closes, "5d", TODAY)

    assert found is not None
    assert found.step == "30m"
    assert [at for at, _ in found.points] == [
        datetime(2026, 12, 21, 13, 0, tzinfo=timezone.utc), datetime(2026, 12, 21, 14, 0, tzinfo=timezone.utc),
    ]
    assert market_history._build(_closes({"2026-12-21": 0.0}, "UTC"), "1y", TODAY) is None


async def test_each_range_is_downloaded_once_and_pence_never(cache, monkeypatch):
    asked: list[tuple[str, str]] = []

    def download(symbol, range_, today):
        asked.append((symbol, range_))
        return History("1d", [(at_noon(TODAY), Decimal("40.77"))], Decimal("39.10"), date(2026, 11, 23))

    monkeypatch.setattr(market_history, "_download", download)

    first = await market_history.get_history("petr4.sa", "1m")
    again = await market_history.get_history("PETR4.SA", "1m")
    await market_history.get_history("PETR4.SA", "1y")
    pence = await market_history.get_history("VOD.L", "1m")

    assert first == again
    assert asked == [("PETR4.SA", "1m"), ("PETR4.SA", "1y")]
    assert pence is None


async def test_a_refused_history_starts_the_cooldown_and_is_no_answer(cache, monkeypatch):
    cooled: list[bool] = []

    async def cooldown():
        cooled.append(True)

    def refused(*args):
        raise MarketPriceRateLimitedError("429")

    monkeypatch.setattr(market_history.market_data_guard, "start_cooldown", cooldown)
    monkeypatch.setattr(market_history, "_download", refused)

    assert await market_history.get_history("PETR4.SA", "1m") is None
    assert cooled == [True]


# --- Ranges out of daily values ---------------------------------------------


def _daily(start: date, end: date) -> list[tuple[date, Decimal]]:
    days = (end - start).days + 1
    return [(start + timedelta(days=n), Decimal(n + 1)) for n in range(days)]


def test_ranges_out_of_daily_values():
    values = _daily(date(2020, 1, 15), TODAY)

    month = market_history_service.from_daily(values, "1m", TODAY)
    week = market_history_service.from_daily(values, "5d", TODAY)
    five = market_history_service.from_daily(values, "5y", TODAY)
    everything = market_history_service.from_daily(values, "max", TODAY)
    year = market_history_service.from_daily(values, "ytd", TODAY)

    assert month and week and five and everything and year
    assert (month.baseline_on, len(month.points)) == (date(2026, 11, 22), 31)
    # Daily values have no half hours: five days are five points.
    assert (week.step, len(week.points)) == ("1d", 5)
    assert (five.step, five.baseline_on) == ("1w", date(2021, 12, 22))
    # Thinned to the last of each month, and still starting on the first day.
    assert (everything.step, everything.baseline_on) == ("1mo", date(2020, 1, 15))
    assert [at.date() for at, _ in everything.points[:3]] == [
        date(2020, 1, 15), date(2020, 1, 31), date(2020, 2, 29),
    ]
    assert everything.points[-1][0].date() == TODAY
    assert (year.baseline_on, year.points[0][0].date()) == (date(2025, 12, 31), date(2026, 1, 1))
    assert market_history_service.from_daily([], "max", TODAY) is None


def test_a_month_back_from_its_last_day():
    assert market_history_service._months_before(date(2026, 3, 31), 1) == date(2026, 2, 28)
    assert market_history_service._months_before(date(2026, 1, 15), 1) == date(2025, 12, 15)


# --- The IFIX, from B3 ------------------------------------------------------


def _year(*rows: tuple[int, int, str]) -> dict:
    return {"results": [{"day": day, f"rateValue{month}": close} for day, month, close in rows]}


async def test_b3_closes_are_read_a_year_at_a_time_and_kept(cache, monkeypatch):
    years = {
        2025: [_year(), _year((30, 12, "3.775,31"), (31, 2, "1,00"))],  # empty once, then there; 31 February ignored
        2026: [_year((21, 12, "3.548,22"), (2, 1, "3.778,89"))],
    }
    asked: list[int] = []

    async def get_json(url):
        year = next(y for y in years if url == b3_index._year_url("IFIX", y))
        asked.append(year)
        return years[year].pop(0)

    monkeypatch.setattr(b3_index, "_get_json", get_json)

    closes = await b3_index.get_closes("IFIX", date(2025, 12, 11), TODAY)
    again = await b3_index.get_closes("IFIX", date(2026, 1, 1), TODAY)

    assert closes == [
        (date(2025, 12, 30), Decimal("3775.31")),
        (date(2026, 1, 2), Decimal("3778.89")),
        (date(2026, 12, 21), Decimal("3548.22")),
    ]
    assert again == closes[1:]
    assert asked == [2025, 2025, 2026]


async def test_a_past_year_missing_leaves_no_answer(cache, monkeypatch):
    async def get_json(url):
        return _year() if url == b3_index._year_url("IFIX", 2025) else _year((21, 12, "3.548,22"))

    monkeypatch.setattr(b3_index, "_get_json", get_json)

    assert await b3_index.get_closes("IFIX", date(2025, 12, 11), TODAY) is None
    # The current year alone does not need it.
    assert await b3_index.get_closes("IFIX", date(2026, 12, 1), TODAY) is not None


async def test_the_ifix_ends_at_todays_level(monkeypatch):
    today = app_today()

    async def closes(index, start, on):
        return [(today - timedelta(days=1), Decimal("3548.22"))]

    async def quote(index):
        return b3_index.B3Quote(Decimal("3540.85"), Decimal("3548.22"), today, datetime.now(timezone.utc))

    monkeypatch.setattr(b3_index, "get_closes", closes)
    monkeypatch.setattr(b3_index, "get_quote", quote)
    with patch.object(market_history, "get_history") as yahoo:
        read = await market_history_service.get_history("IFIX.SA", "1m")

    assert [point.price for point in read.points] == [Decimal("3548.22"), Decimal("3540.85")]
    yahoo.assert_not_called()


# --- The Treasury -----------------------------------------------------------


def _bond(name: str, rate: str, maturity: str, price: float = 775.18, **over) -> dict:
    return {
        "treasuryBondName": name, "investmentProfitabilityIndexerName": rate,
        "unitaryInvestmentValue": price,
        "maturityDate": f"{maturity}T00:00", "lastMarketPricingDate": "2026-12-22T09:19:43.680",
    } | over


OFFERS = {
    "TesouroLegado": [
        _bond("Tesouro IPCA+ com Juros Semestrais 2037", "IPCA + 7,32%", "2037-05-15", 4402.46),
        _bond("Tesouro Prefixado 2029", "13,55%", "2029-01-01"),
        _bond("Tesouro Selic 2031", "SELIC + 0,107%", "2031-03-01", 20482.63),
        _bond("Tesouro Educa+ 2030", "IPCA + 7,36%", "2034-12-15"),
        _bond("Tesouro Renda+ Aposentadoria Extra 2030", "IPCA + 7,25%", "2049-12-15"),
        _bond("Tesouro Prefixado 2032", "suspenso", "2032-01-01"),
        _bond("Tesouro IPCA+ 2040", "IPCA + 7,22%", "2040-08-15", 0),
    ],
    "Tesouro24x7": [_bond("Tesouro Reserva 2036", "SELIC", "2036-01-01")],
}
RATES = [
    "Tipo Titulo;Data Vencimento;Data Base;Taxa Compra Manha;Taxa Venda Manha;PU Compra Manha;PU Venda Manha;PU Base Manha",
    "Tesouro Prefixado;01/01/2029;21/12/2026;13,59;13,71;774,24;772,21;772,21",
    "Tesouro Prefixado;01/01/2029;18/12/2026;13,71;13,83;772,00;770,00;770,00",
    "Tesouro Prefixado;01/01/2029;17/12/2026;0,00;13,83;0,00;770,00;770,00",
    "Tesouro Prefixado;01/01/2032;21/12/2026;13,98;14,10;520,09;517,09;517,09",
    "Tesouro Selic;01/03/2031;21/12/2026;0,11;0,12;20472,31;20453,28;20453,28",
]
PREFIXADO = tesouro_symbol_for("Tesouro Prefixado", date(2029, 1, 1))


@pytest.fixture
def treasury(cache, monkeypatch):
    calls = {"offers": 0, "file": 0}

    async def offers():
        calls["offers"] += 1
        return OFFERS

    def rates(offered):
        calls["file"] += 1
        return treasury_offers._parse_history(iter(RATES), offered)

    monkeypatch.setattr(treasury_offers, "_get_offers_json", offers)
    monkeypatch.setattr(treasury_offers, "_download_history", rates)
    monkeypatch.setattr(get_settings(), "tesouro_direto_enabled", True)
    return calls


async def test_lists_what_is_on_sale_with_the_days_move(treasury):
    read = await market_history_service.get_treasury()
    await market_history_service.get_treasury()

    # Selic, fixed and IPCA+ only, a bond with no rate or no price left out.
    assert [(b.name, b.indexer, b.rate) for b in read.bonds] == [
        ("Tesouro Selic 2031", "SELIC", Decimal("0.107")),
        ("Tesouro Prefixado 2029", None, Decimal("13.55")),
        ("Tesouro IPCA+ com Juros Semestrais 2037", "IPCA", Decimal("7.32")),
    ]
    selic, fixed, ipca = read.bonds
    # The third place the daily file does not have is not a move.
    assert selic.day_change == 0
    assert fixed.day_change == Decimal("-0.04")
    assert ipca.day_change is None
    assert (fixed.price, fixed.maturity) == (Decimal("775.18"), date(2029, 1, 1))
    assert fixed.priced_at == datetime(2026, 12, 22, 12, 19, 43, 680000, tzinfo=timezone.utc)
    # Both sources are kept, the 15 MB file above all.
    assert treasury == {"offers": 1, "file": 1}


async def test_a_bonds_year_starts_at_the_last_rate_of_the_one_before(treasury, monkeypatch):
    rows = RATES + [
        "Tesouro Prefixado;01/01/2029;30/12/2025;12,80;12,92;700,00;690,00;690,00",
        "Tesouro Prefixado;01/01/2029;29/12/2025;12,70;12,82;700,00;690,00;690,00",
        # Off sale long before the year ended: not what the year started from.
        "Tesouro Selic;01/03/2031;03/11/2025;0,05;0,06;19000,00;18990,00;18990,00",
    ]
    monkeypatch.setattr(
        treasury_offers, "_download_history", lambda offered: treasury_offers._parse_history(iter(rows), offered)
    )

    selic, fixed, ipca = (await market_history_service.get_treasury()).bonds

    assert fixed.ytd_change == Decimal("0.75")
    assert (selic.ytd_change, ipca.ytd_change) == (None, None)
    # The year's chart is measured from the same rate.
    monkeypatch.setattr(market_history_service, "app_today", lambda: TODAY)
    assert (await market_history_service.get_history(PREFIXADO, "ytd")).baseline == Decimal("12.80")
    assert treasury["offers"] == 1


async def test_a_bonds_rate_over_a_period_ends_at_todays(treasury):
    read = await market_history_service.get_history(PREFIXADO, "max")

    # The day it was not on sale is no point at all, never a rate of zero.
    assert read.baseline == Decimal("13.71")
    assert read.points[-1].price == Decimal("13.55")
    assert read.points[-1].at == at_noon(TODAY)


async def test_the_last_list_is_kept_when_the_site_is_down(treasury, cache, monkeypatch):
    before = await treasury_offers.get_offers()
    del cache["treasury:offers"]
    calls: list[bool] = []

    async def down():
        calls.append(True)
        raise OSError("down")

    monkeypatch.setattr(treasury_offers, "_get_offers_json", down)

    assert await treasury_offers.get_offers() == before
    assert await treasury_offers.get_offers() == before
    # Held for a few minutes: a site that is down is asked once.
    assert calls == [True]


EMPTY = {"TesouroLegado": [], "Tesouro24x7": []}


@pytest.fixture
def empty_then(cache, monkeypatch):
    """The site's answers in order, the last one repeated, and how long each
    empty hand is held."""
    held: list[int] = []
    asked: list[bool] = []

    async def write(kind, key, value, ttl):
        cache[f"{kind}:{key}"] = value
        if key == "offers":
            held.append(ttl)

    monkeypatch.setattr(treasury_offers.market_data_guard, "write", write)
    monkeypatch.setattr(treasury_offers, "_EMPTY_RETRY_SECONDS", 0)

    def answers(*bodies):
        async def offers():
            asked.append(True)
            return bodies[min(len(asked), len(bodies)) - 1]

        monkeypatch.setattr(treasury_offers, "_get_offers_json", offers)
        return asked, held

    return answers


async def test_an_empty_list_is_asked_again_at_once(empty_then):
    asked, held = empty_then(EMPTY, OFFERS)

    assert len(await treasury_offers.get_offers()) == 3
    assert len(asked) == 2
    assert held == [treasury_offers._OFFERS_TTL]


async def test_a_list_that_stays_empty_is_held_for_less(empty_then, cache):
    asked, held = empty_then(EMPTY)

    assert await treasury_offers.get_offers() == []
    assert await treasury_offers.get_offers() == []
    assert len(asked) == 2
    assert held == [treasury_offers._EMPTY_TTL]
    assert treasury_offers._EMPTY_TTL < treasury_offers._MISS_TTL


async def test_an_empty_list_leaves_the_last_one_on_screen(empty_then, cache):
    empty_then(OFFERS, EMPTY)
    before = await treasury_offers.get_offers()
    del cache["treasury:offers"]

    assert await treasury_offers.get_offers() == before


async def test_another_format_is_not_asked_again(empty_then):
    asked, held = empty_then({"bonds": []})

    assert await treasury_offers.get_offers() == []
    assert len(asked) == 1
    assert held == [treasury_offers._MISS_TTL]


@pytest.mark.parametrize("body", [None, [], {}, {"TesouroLegado": None}, {"TesouroLegado": ["?", {"treasuryBondName": 1}]}])
async def test_an_unexpected_answer_is_no_bond(cache, monkeypatch, body):
    async def odd():
        return body

    monkeypatch.setattr(treasury_offers, "_get_offers_json", odd)

    assert (await market_history_service.get_treasury()).bonds == []


async def test_without_the_file_the_list_has_no_move(treasury, monkeypatch):
    tried: list[bool] = []

    def broken(offered):
        tried.append(True)
        raise OSError("down")

    monkeypatch.setattr(treasury_offers, "_download_history", broken)

    first = await market_history_service.get_treasury()
    await market_history_service.get_treasury()

    assert [bond.day_change for bond in first.bonds] == [None, None, None]
    assert tried == [True]


async def test_a_slow_file_does_not_hold_the_list(treasury, monkeypatch):
    import asyncio

    release = asyncio.Event()

    async def slow(offers):
        await release.wait()

    monkeypatch.setattr(treasury_offers, "_refresh_history", slow)
    monkeypatch.setattr(treasury_offers, "_HISTORY_WAIT_SECONDS", 0.01)

    read = await market_history_service.get_treasury()

    assert len(read.bonds) == 3
    # Still being read, for the next one who asks.
    assert treasury_offers._refresh is not None and not treasury_offers._refresh.done()
    release.set()
    await treasury_offers._refresh


def test_a_file_with_other_columns_is_refused():
    with pytest.raises(ValueError):
        treasury_offers._parse_history(iter(["a;b;c"]), [])


# --- Routes -----------------------------------------------------------------


async def test_history_answers_for_what_the_page_shows_only(
    client: AsyncClient, session, test_user, test_workspace, viewer_auth_headers, treasury, monkeypatch
):
    session.add(Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Suzano", type="stock",
        currency="BRL", valuation_method="market_price", ticker="SUZB3.SA", units=Decimal("10"),
    ))
    await session.commit()
    looked_up: list[tuple[str, str]] = []

    async def history(symbol, range_):
        looked_up.append((symbol, range_))
        return History("1d", [(at_noon(TODAY), Decimal("48.30"))], Decimal("49.75"), date(2026, 11, 23))

    monkeypatch.setattr(market_history, "get_history", history)

    async def ask(symbol: str, range_: str = "1m"):
        return await client.get(
            "/api/stock-market/history", params={"symbol": symbol, "range": range_}, headers=viewer_auth_headers
        )

    held = await ask("suzb3.sa")
    bond = await ask(PREFIXADO)
    other = await ask("PETR4.SA")
    off_sale = await ask(tesouro_symbol_for("Tesouro Prefixado", date(2027, 1, 1)))
    odd_range = await ask("SUZB3.SA", "2d")
    monkeypatch.setattr(get_settings(), "tesouro_direto_enabled", False)
    bond_off = await ask(PREFIXADO)

    assert held.status_code == 200, held.text
    assert held.json() == {
        "symbol": "SUZB3.SA", "range": "1m", "step": "1d", "baseline": "49.75", "baseline_on": "2026-11-23",
        "points": [{"at": "2026-12-22T12:00:00Z", "price": "48.30"}],
    }
    assert bond.status_code == 200
    assert (other.status_code, off_sale.status_code, bond_off.status_code) == (404, 404, 404)
    assert odd_range.status_code == 422
    assert looked_up == [("SUZB3.SA", "1m")]


async def test_the_treasury_route_follows_its_switch(client: AsyncClient, auth_headers, treasury, monkeypatch):
    on = await client.get("/api/stock-market/treasury", headers=auth_headers)
    # The page asks only when the server says so: the flag is the same setting.
    info_on = await client.get("/api/info")
    monkeypatch.setattr(get_settings(), "tesouro_direto_enabled", False)
    off = await client.get("/api/stock-market/treasury", headers=auth_headers)
    info_off = await client.get("/api/info")

    assert on.status_code == 200, on.text
    assert on.json()["bonds"][1]["day_change"] == "-0.04"
    assert off.status_code == 404
    assert treasury["offers"] == 1
    assert [read.json()["features"]["tesouro_direto"] for read in (info_on, info_off)] == [True, False]

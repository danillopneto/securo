"""Indices, currencies and a symbol's day on the stock market page (ADR F0021)."""

import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional
from unittest.mock import patch

import pytest
from httpx import AsyncClient

from app.core.app_clock import app_today
from app.core.config import get_settings
from app.models.asset import Asset
from app.providers import b3_index, market_intraday
from app.providers.market_intraday import Intraday
from app.providers.market_price import (
    DailyCloses,
    LatestClose,
    MarketPriceProvider,
    MarketPriceRateLimitedError,
)
from app.services import market_watch_service

FETCHED = datetime(2026, 12, 21, 14, 35, tzinfo=timezone.utc)


class FakeMarket(MarketPriceProvider):
    def __init__(self, closes: dict[str, tuple], year_end: Optional[dict[str, str]] = None, fail_history=False):
        self.asked: list[list[str]] = []
        self.histories: list[str] = []
        self._fail_history = fail_history
        self._year_end = year_end or {}
        self._closes = {
            symbol: LatestClose(Decimal(price), on, Decimal(prev) if prev else None, FETCHED)
            for symbol, (price, prev, on) in closes.items()
        }

    async def search(self, query, limit=20):
        return []

    async def get_quote(self, symbol):
        raise AssertionError("not used")

    async def get_latest_closes(self, symbols):
        self.asked.append(symbols)
        return {s: self._closes.get(s) for s in symbols}

    async def get_daily_closes(self, symbol, start, end):
        self.histories.append(symbol)
        if self._fail_history:
            raise MarketPriceRateLimitedError("throttled")
        close = self._year_end.get(symbol)
        return DailyCloses("BRL", [(end - timedelta(days=1), Decimal(close))]) if close else None


_B3_REAL = {name: getattr(b3_index, name) for name in ("get_quote", "get_day", "get_year_close")}


@pytest.fixture(autouse=True)
def no_b3(monkeypatch):
    """B3 answers nothing unless a test says otherwise."""

    async def nothing(*args):
        return None

    for name in _B3_REAL:
        monkeypatch.setattr(b3_index, name, nothing)


@pytest.fixture
def benchmarks(monkeypatch):
    def switch(on: bool):
        monkeypatch.setattr(get_settings(), "performance_benchmarks_enabled", on)
    switch(True)
    return switch


async def test_lists_the_indices_and_currencies_with_the_day_and_the_year(benchmarks):
    today = app_today()
    provider = FakeMarket(
        {
            "^BVSP": ("165914.16", "165187.00", today),
            "USDBRL=X": ("5.6795", "5.6637", today),
            "BTC-USD": ("46111.33", "47048.00", today),
        },
        year_end={"^BVSP": "161971.00", "USDBRL=X": "5.4999"},
    )

    read = await market_watch_service.get_market("BRL", market_provider=provider)

    assert [item.key for item in read.items] == [
        "ibovespa", "ifix", "sp500", "nasdaq", "usd", "eur", "gbp", "btc",
    ]
    # One batch for every quote.
    assert len(provider.asked) == 1
    by_key = {item.key: item for item in read.items}
    ibov = by_key["ibovespa"]
    assert (ibov.kind, ibov.currency, ibov.price, ibov.day_change_pct, ibov.ytd_pct) == (
        "index", None, Decimal("165914.16"), Decimal("0.44"), Decimal("2.43"),
    )
    usd = by_key["usd"]
    assert (usd.symbol, usd.currency, usd.ytd_pct) == ("USDBRL=X", "BRL", Decimal("3.27"))
    btc = by_key["btc"]
    assert (btc.currency, btc.day_change_pct, btc.ytd_pct) == ("USD", Decimal("-1.99"), None)
    # No quote: shown empty, and no history asked for it.
    assert by_key["ifix"].price is None
    assert "IFIX.SA" not in provider.histories


async def test_a_workspace_in_dollars_has_no_dollar_rate(benchmarks):
    read = await market_watch_service.get_market("USD", market_provider=FakeMarket({}))

    keys = [item.key for item in read.items]
    assert "usd" not in keys
    assert {item.symbol for item in read.items if item.key in ("eur", "gbp")} == {"EURUSD=X", "GBPUSD=X"}


async def test_a_refused_history_leaves_only_the_year_out(benchmarks):
    provider = FakeMarket({"^BVSP": ("100", "99", app_today())}, fail_history=True)

    read = await market_watch_service.get_market("BRL", market_provider=provider)

    ibov = read.items[0]
    assert ibov.price == Decimal("100")
    assert ibov.ytd_pct is None


async def test_the_market_route_follows_the_benchmarks_switch(client: AsyncClient, auth_headers, benchmarks):
    provider = FakeMarket({"^BVSP": ("100", "99", app_today())})
    with patch("app.services.market_watch_service.get_market_price_provider", return_value=provider):
        on = await client.get("/api/stock-market/market", headers=auth_headers)
        benchmarks(False)
        off = await client.get("/api/stock-market/market", headers=auth_headers)

    assert on.status_code == 200, on.text
    assert on.json()["items"][0]["day_change_pct"] == "1.01"
    assert off.status_code == 404
    assert len(provider.asked) == 1


async def _holding(session, user, workspace, ticker: str, **over) -> Asset:
    fields = {
        "name": ticker, "type": "stock", "currency": "BRL", "valuation_method": "market_price",
        "ticker": ticker, "units": Decimal("10"),
    } | over
    asset = Asset(id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, **fields)
    session.add(asset)
    await session.commit()
    return asset


def _day(day: date) -> Intraday:
    return Intraday(day, [
        (datetime(2026, 12, 21, 13, 0, tzinfo=timezone.utc), Decimal("48.10")),
        (datetime(2026, 12, 21, 13, 5, tzinfo=timezone.utc), Decimal("48.30")),
    ])


async def test_intraday_answers_for_a_holding_and_a_market_item_only(
    client: AsyncClient, session, test_user, test_workspace, viewer_auth_headers, benchmarks
):
    await _holding(session, test_user, test_workspace, "SUZB3.SA")
    await _holding(session, test_user, test_workspace, "OLD3.SA", units=Decimal("0"))
    today = app_today()
    provider = FakeMarket({"SUZB3.SA": ("48.30", "49.75", today), "^BVSP": ("100", "99", today)})

    async def day(symbol):
        return _day(today)

    with (
        patch("app.services.market_watch_service.get_market_price_provider", return_value=provider),
        patch.object(market_intraday, "get_intraday", side_effect=day) as lookup,
    ):
        held = await client.get("/api/stock-market/intraday?symbol=suzb3.sa", headers=viewer_auth_headers)
        index = await client.get("/api/stock-market/intraday?symbol=^BVSP", headers=viewer_auth_headers)
        sold = await client.get("/api/stock-market/intraday?symbol=OLD3.SA", headers=viewer_auth_headers)
        other = await client.get("/api/stock-market/intraday?symbol=PETR4.SA", headers=viewer_auth_headers)
        benchmarks(False)
        index_off = await client.get("/api/stock-market/intraday?symbol=^BVSP", headers=viewer_auth_headers)
        held_off = await client.get("/api/stock-market/intraday?symbol=SUZB3.SA", headers=viewer_auth_headers)

    assert held.status_code == 200, held.text
    body = held.json()
    assert body["symbol"] == "SUZB3.SA"
    assert body["previous_close"] == "49.75"
    assert [p["price"] for p in body["points"]] == ["48.10", "48.30"]
    assert index.status_code == 200
    # Nothing is looked up for a symbol the workspace does not hold.
    assert (sold.status_code, other.status_code, index_off.status_code) == (404, 404, 404)
    # A holding's day is part of the page itself, not of the market indices.
    assert held_off.status_code == 200
    assert [call.args[0] for call in lookup.call_args_list] == ["SUZB3.SA", "^BVSP", "SUZB3.SA"]


async def test_before_the_open_the_day_is_drawn_against_the_close_before_it():
    today = app_today()
    yesterday = today - timedelta(days=1)
    # The latest close is the bars' own day: the line is the close before it.
    same_day = FakeMarket({"X": ("48.30", "49.75", yesterday)})
    # The bars are newer than the cached close: that close is the line.
    newer = FakeMarket({"X": ("48.00", "47.00", yesterday)})

    with patch.object(market_intraday, "get_intraday", return_value=_day(yesterday)):
        before_open = await market_watch_service.get_intraday("X", market_provider=same_day)
    with patch.object(market_intraday, "get_intraday", return_value=_day(today)):
        stale_close = await market_watch_service.get_intraday("X", market_provider=newer)
    with patch.object(market_intraday, "get_intraday", return_value=None):
        nothing = await market_watch_service.get_intraday("X", market_provider=newer)

    assert before_open.previous_close == Decimal("49.75")
    assert stale_close.previous_close == Decimal("48.00")
    assert (nothing.points, nothing.previous_close, nothing.day) == ([], None, None)


async def test_the_day_ends_at_the_official_close_once_the_session_is_over():
    day = date(2026, 12, 30)
    last_bar = datetime(2026, 12, 30, 19, 55, tzinfo=timezone.utc)
    bars = Intraday(day, [(last_bar - timedelta(minutes=5), Decimal("44.56")), (last_bar, Decimal("44.18"))])
    official = LatestClose(
        Decimal("44.97"), day, Decimal("47.18"), fetched_at=last_bar + timedelta(hours=1)
    )

    async def prices(close: LatestClose):
        market = FakeMarket({})
        market._closes["X"] = close
        with patch.object(market_intraday, "get_intraday", return_value=bars):
            read = await market_watch_service.get_intraday("X", market_provider=market)
        return [(point.at, point.price) for point in read.points]

    assert await prices(official) == [*bars.points, (last_bar + timedelta(minutes=5), Decimal("44.97"))]
    # While it trades, the bars may be newer than the quote.
    assert await prices(official._replace(fetched_at=last_bar + timedelta(minutes=30))) == bars.points
    # Another day's close, one on another scale or one of unknown age is not this day's end.
    assert await prices(official._replace(on=day - timedelta(days=1))) == bars.points
    assert await prices(official._replace(split_on=day + timedelta(days=1))) == bars.points
    assert await prices(official._replace(fetched_at=None)) == bars.points
    assert await prices(official._replace(price=Decimal("44.18"))) == bars.points


async def test_intraday_provider_caches_and_skips_minor_units(monkeypatch):
    store: dict[str, object] = {}
    downloads: list[str] = []

    async def read(kind, key):
        return store.get(f"{kind}:{key}")

    async def write(kind, key, value, ttl):
        store[f"{kind}:{key}"] = value

    async def slot():
        return True

    def download(symbol):
        downloads.append(symbol)
        return _day(date(2026, 12, 21))

    monkeypatch.setattr(market_intraday.market_data_guard, "read", read)
    monkeypatch.setattr(market_intraday.market_data_guard, "write", write)
    monkeypatch.setattr(market_intraday.market_data_guard, "take_call_slot", slot)
    monkeypatch.setattr(market_intraday, "_download", download)

    first = await market_intraday.get_intraday("suzb3.sa")
    second = await market_intraday.get_intraday("SUZB3.SA")
    pence = await market_intraday.get_intraday("VOD.L")

    assert first == second == _day(date(2026, 12, 21))
    assert downloads == ["SUZB3.SA"]
    assert pence is None


async def test_intraday_provider_gives_up_quietly_when_throttled_or_refused(monkeypatch):
    cooled: list[bool] = []

    async def miss(kind, key):
        return None

    async def no_slot():
        return False

    async def slot():
        return True

    async def cooldown():
        cooled.append(True)

    def refused(symbol):
        raise MarketPriceRateLimitedError("429")

    monkeypatch.setattr(market_intraday.market_data_guard, "read", miss)
    monkeypatch.setattr(market_intraday.market_data_guard, "take_call_slot", no_slot)
    assert await market_intraday.get_intraday("SUZB3.SA") is None

    monkeypatch.setattr(market_intraday.market_data_guard, "take_call_slot", slot)
    monkeypatch.setattr(market_intraday.market_data_guard, "start_cooldown", cooldown)
    monkeypatch.setattr(market_intraday, "_download", refused)
    assert await market_intraday.get_intraday("SUZB3.SA") is None
    assert cooled == [True]


def _b3(monkeypatch, *, asked: date, traded: Optional[date]):
    async def quote(index):
        return b3_index.B3Quote(Decimal("3625.52"), Decimal("3639.01"), asked, FETCHED)

    async def day(index):
        return b3_index.B3Day(traded, [(FETCHED, Decimal("3625.52"))], Decimal("3639.01")) if traded else None

    async def year_close(index, year):
        return Decimal("3775.31")

    monkeypatch.setattr(b3_index, "get_quote", quote)
    monkeypatch.setattr(b3_index, "get_day", day)
    monkeypatch.setattr(b3_index, "get_year_close", year_close)


@pytest.mark.parametrize("day_answers", [True, False])
async def test_an_index_with_no_session_has_not_moved_today(benchmarks, monkeypatch, day_answers):
    """2026-12-31: B3 closed after the 30th, New York open."""
    closed, today = date(2026, 12, 30), date(2026, 12, 31)
    # B3 dates its quote today all the same.
    _b3(monkeypatch, asked=today, traded=closed if day_answers else None)
    provider = FakeMarket({
        "^BVSP": ("168104", "168225", closed), "^GSPC": ("7290", "7331", today), "^IXIC": ("24558", "24729", today),
        "USDBRL=X": ("5.71", "5.70", closed), "BTC-USD": ("50371", "49937", date(2027, 1, 2)),
    })
    items = {i.key: i for i in (await market_watch_service.get_market("BRL", market_provider=provider)).items}

    for key in ("ibovespa", "ifix"):
        assert (items[key].outside_session, items[key].day_change_pct, items[key].price_date) == (True, 0, closed)
    assert items["ifix"].ytd_pct == Decimal("-3.97")
    assert items["sp500"].outside_session is False and items["sp500"].day_change_pct == Decimal("-0.56")
    # The rates neither follow the rule nor decide the session.
    assert items["usd"].outside_session is False and items["usd"].day_change_pct == Decimal("0.18")


async def test_the_last_session_of_every_index_stays_when_none_has_traded_since(benchmarks, monkeypatch):
    friday, sunday = date(2026, 12, 18), date(2026, 12, 20)
    _b3(monkeypatch, asked=sunday, traded=friday)
    provider = FakeMarket({
        "^BVSP": ("101", "100", friday), "^GSPC": ("99", "100", friday), "BTC-USD": ("2", "1", sunday),
    })
    items = {i.key: i for i in (await market_watch_service.get_market("BRL", market_provider=provider)).items}
    assert [items[k].day_change_pct for k in ("ibovespa", "ifix", "sp500")] == [
        Decimal("1.00"), Decimal("-0.37"), Decimal("-1.00"),
    ]
    assert not any(item.outside_session for item in items.values())


async def test_the_ifix_is_read_from_b3(benchmarks, monkeypatch):
    today = app_today()
    provider = FakeMarket({"IFIX.SA": ("3526.15", None, today)})
    years: list[tuple[str, int]] = []

    async def quote(index):
        return b3_index.B3Quote(Decimal("3532.12"), Decimal("3468.64"), today, FETCHED)

    async def year_close(index, year):
        years.append((index, year))
        return Decimal("3775.31")

    async def no_day(index):
        return None

    monkeypatch.setattr(b3_index, "get_quote", quote)
    monkeypatch.setattr(b3_index, "get_day", no_day)
    monkeypatch.setattr(b3_index, "get_year_close", year_close)

    read = await market_watch_service.get_market("BRL", market_provider=provider)

    ifix = next(item for item in read.items if item.key == "ifix")
    assert (ifix.price, ifix.day_change_pct, ifix.ytd_pct) == (
        Decimal("3532.12"), Decimal("1.83"), Decimal("-6.44"),
    )
    assert years == [("IFIX", today.year - 1)]
    # Yahoo is never asked for the IFIX's history.
    assert "IFIX.SA" not in provider.histories


async def test_without_b3_the_ifix_keeps_yahoos_level_and_no_change(benchmarks):
    today = app_today()
    provider = FakeMarket({"IFIX.SA": ("3526.15", "3487.00", today)}, year_end={"IFIX.SA": "9999"})

    read = await market_watch_service.get_market("BRL", market_provider=provider)

    ifix = next(item for item in read.items if item.key == "ifix")
    assert (ifix.price, ifix.day_change_pct, ifix.ytd_pct) == (Decimal("3526.15"), None, None)


async def test_the_ifix_day_is_b3s(monkeypatch):
    today = app_today()
    points = [(datetime(2026, 12, 21, 13, 0, tzinfo=timezone.utc), Decimal("3469.14"))]

    async def day(index):
        assert index == "IFIX"
        return b3_index.B3Day(today, points, Decimal("3468.77"))

    monkeypatch.setattr(b3_index, "get_day", day)
    with patch.object(market_intraday, "get_intraday") as yahoo:
        read = await market_watch_service.get_intraday("IFIX.SA", market_provider=FakeMarket({}))

    assert (read.day, read.previous_close) == (today, Decimal("3468.77"))
    assert [p.price for p in read.points] == [Decimal("3469.14")]
    yahoo.assert_not_called()


# B3's own answers, trimmed.
B3_QUOTE = {
    "BizSts": {"cd": "OK"},
    "Msg": {"dtTm": "2026-12-21 14:01:02"},
    "Trad": [{"scty": {"SctyQtn": {"curPrc": 3531.76, "prcFlcn": 1.82}, "symb": "IFIX"}}],
}
B3_DAY = {
    "TradgFlr": {
        "date": "2026-12-21",
        "scty": {
            "lstQtn": [
                {"closPric": 3469.14, "dtTm": "10:00:01", "prcFlcn": 0.0106666051655197663725182100},
                {"closPric": 3470.11, "dtTm": "10:00:31", "prcFlcn": 0.0386304078967472619977686600},
                {"closPric": 3473.27, "dtTm": "10:05:01", "prcFlcn": 0.1297289817428079693954917700},
                {"closPric": 3471.36, "dtTm": "10:06:31", "prcFlcn": 0.0746662361586383646076274900},
            ]
        },
    }
}
B3_YEAR = {
    "results": [
        {"day": 30, "rateValue11": None, "rateValue12": "3.775,31"},
        {"day": 31, "rateValue10": "3.593,58", "rateValue12": None},
    ]
}


@pytest.fixture
def b3_cache(monkeypatch):
    store: dict[str, object] = {}

    async def read(kind, key):
        return store.get(f"{kind}:{key}")

    async def write(kind, key, value, ttl):
        store[f"{kind}:{key}"] = value

    monkeypatch.setattr(b3_index.market_data_guard, "read", read)
    monkeypatch.setattr(b3_index.market_data_guard, "write", write)
    # These tests read through the provider itself, not the stub.
    for name, real in _B3_REAL.items():
        monkeypatch.setattr(b3_index, name, real)
    return store


async def test_b3_provider_reads_the_quote_the_day_and_the_year(b3_cache, monkeypatch):
    asked: list[str] = []
    answers = {"InstrumentQuotation": B3_QUOTE, "DailyFluctuationHistory": B3_DAY, "GetPortfolioDay": B3_YEAR}

    async def get_json(url):
        asked.append(url)
        return next(body for name, body in answers.items() if name in url)

    monkeypatch.setattr(b3_index, "_get_json", get_json)

    quote = await b3_index.get_quote("IFIX")
    again = await b3_index.get_quote("IFIX")
    day = await b3_index.get_day("IFIX")
    year = await b3_index.get_year_close("IFIX", 2025)

    assert quote == again
    assert quote is not None
    assert (quote.price, quote.previous, quote.on) == (Decimal("3531.76"), Decimal("3468.63"), date(2026, 12, 21))
    assert day is not None
    # One point per five minutes, the last one kept; the close before to the cent.
    assert [str(price) for _, price in day.points] == ["3469.14", "3473.27", "3471.36"]
    assert day.points[0][0] == datetime(2026, 12, 21, 13, 0, 1, tzinfo=timezone.utc)
    assert day.previous == Decimal("3468.77")
    assert year == Decimal("3775.31")
    # Cached: the quote was asked once.
    assert len(asked) == 3
    assert "GetPortfolioDay/eyJpbmRleCI6IklGSVgiLCJsYW5ndWFnZSI6InB0LWJyIiwieWVhciI6IjIwMjUifQ==" in asked[2]


async def test_b3_provider_remembers_a_failure_and_never_raises(b3_cache, monkeypatch):
    calls: list[str] = []

    async def broken(url):
        calls.append(url)
        raise OSError("B3 is down")

    async def odd(url):
        calls.append(url)
        return {"Trad": [{"scty": {"SctyQtn": {"curPrc": "n/a"}}}], "TradgFlr": {"date": "?"}}

    monkeypatch.setattr(b3_index, "_get_json", broken)
    assert await b3_index.get_quote("IFIX") is None
    assert await b3_index.get_quote("IFIX") is None
    assert len(calls) == 1

    monkeypatch.setattr(b3_index, "_get_json", odd)
    assert await b3_index.get_day("IFIX") is None
    assert await b3_index.get_year_close("IFIX", 2025) is None

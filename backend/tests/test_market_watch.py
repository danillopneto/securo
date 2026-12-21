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
from app.providers import market_intraday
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


async def test_the_ifix_moves_with_the_fund_that_tracks_it(benchmarks):
    today = app_today()
    provider = FakeMarket(
        {
            # Yahoo's IFIX has a level and no usable previous close.
            "IFIX.SA": ("3526.15", None, today),
            "XFIX11.SA": ("12.40", "12.25", today),
        },
        year_end={"XFIX11.SA": "13.00", "IFIX.SA": "9999"},
    )

    read = await market_watch_service.get_market("BRL", market_provider=provider)

    ifix = next(item for item in read.items if item.key == "ifix")
    assert ifix.price == Decimal("3526.15")
    assert (ifix.day_change_pct, ifix.ytd_pct) == (Decimal("1.22"), Decimal("-4.62"))
    assert "IFIX.SA" not in provider.histories
    assert "XFIX11.SA" in provider.asked[0]

    with patch.object(market_intraday, "get_intraday", return_value=_day(today)):
        day = await market_watch_service.get_intraday("IFIX.SA", market_provider=provider)
    # 3526.15 x 12.25 / 12.40: the level less the fund's move since its close.
    assert day.previous_close == Decimal("3483.49")

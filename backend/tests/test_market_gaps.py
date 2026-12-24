"""Closes Yahoo leaves out of its daily bars, read from its quote (ADR F0034).

The numbers are the ones seen on 2026-12-22 and 23: the 22nd was missing from
the Ibovespa's bars, and the 21st from BOVA11's.
"""

from datetime import date, datetime, timezone
from decimal import Decimal
from types import MappingProxyType
from unittest.mock import patch

import pandas as pd
import pytest

from app.providers import market_data_guard, market_gaps
from app.providers.market_gaps import Quote, fill, with_quote
from app.providers.market_price import (
    LatestClose,
    MarketPriceRateLimitedError,
    YFinanceProvider,
    _close_from_cache,
    _close_to_cache,
    _last_decimal_close,
)

TODAY = date(2026, 12, 23)
# 09:36 in São Paulo, before the market opens.
MORNING = datetime(2026, 12, 23, 12, 36, tzinfo=timezone.utc)
AFTERNOON = datetime(2026, 12, 23, 18, 0, tzinfo=timezone.utc)


def _close(price: str, on: date, previous: str, previous_on: date, **kwargs) -> LatestClose:
    return LatestClose(Decimal(price), on, Decimal(previous), previous_on=previous_on, **kwargs)


IBOV_STALE = _close("167388", date(2026, 12, 21), "165061", date(2026, 12, 18))
IBOV_OPEN = _close("165837.70", TODAY, "167388", date(2026, 12, 21))
BOVA = _close("163.16", date(2026, 12, 22), "162.62", date(2026, 12, 18))


@pytest.fixture(autouse=True)
def today():
    with patch.object(market_gaps, "app_today", return_value=TODAY):
        yield


@pytest.fixture
def cache():
    """The shared cache in a dict, with every call allowed."""
    data: dict[tuple[str, str], object] = {}

    async def read(kind, key):
        return data.get((kind, key))

    async def write(kind, key, value, ttl):
        data[(kind, key)] = value

    async def slot():
        return True

    with (
        patch.object(market_data_guard, "read", read),
        patch.object(market_data_guard, "write", write),
        patch.object(market_data_guard, "take_call_slot", slot),
    ):
        yield data


@pytest.fixture
def quotes():
    """What Yahoo's quote answers by symbol, and the symbols asked."""
    answers: dict[str, Quote] = {}
    asked: list[str] = []

    def download(symbol):
        asked.append(symbol)
        return answers.get(symbol)

    with patch.object(market_gaps, "_download_quote", download):
        yield answers, asked


async def test_a_missing_latest_close_comes_from_the_quote(cache, quotes):
    answers, asked = quotes
    answers["^BVSP"] = Quote(Decimal("165944.88"), date(2026, 12, 22), Decimal("167388"))

    closes, refused = await fill({"^BVSP": IBOV_STALE}, now=MORNING)

    close = closes["^BVSP"]
    assert close is not None and not refused and asked == ["^BVSP"]
    assert (close.price, close.on) == (Decimal("165944.88"), date(2026, 12, 22))
    assert (close.previous, close.previous_on) == (Decimal("167388"), date(2026, 12, 21))


async def test_todays_price_is_measured_from_the_missing_close(cache, quotes):
    answers, asked = quotes
    answers["^BVSP"] = Quote(Decimal("165900"), TODAY, Decimal("165944.88"))

    first, _ = await fill({"^BVSP": IBOV_OPEN}, now=AFTERNOON)
    second, _ = await fill({"^BVSP": IBOV_OPEN._replace(price=Decimal("166000"))}, now=AFTERNOON)

    assert first["^BVSP"] == IBOV_OPEN._replace(previous=Decimal("165944.88"), previous_on=date(2026, 12, 22))
    # The close before a day does not change: it is asked once.
    assert second["^BVSP"] is not None
    assert (second["^BVSP"].price, second["^BVSP"].previous) == (Decimal("166000"), Decimal("165944.88"))
    assert asked == ["^BVSP"]


async def test_a_day_missing_between_the_last_two_closes(cache, quotes):
    answers, _ = quotes
    answers["BOVA11.SA"] = Quote(Decimal("163.16"), date(2026, 12, 22), Decimal("165.10"))

    closes, _ = await fill({"BOVA11.SA": BOVA}, now=MORNING)

    assert closes["BOVA11.SA"] is not None
    assert (closes["BOVA11.SA"].price, closes["BOVA11.SA"].previous) == (Decimal("163.16"), Decimal("165.10"))


async def test_complete_bars_ask_nothing(cache, quotes):
    _, asked = quotes
    whole = {
        # Before the open, the latest close is yesterday's.
        "PETR4.SA": _close("40.80", date(2026, 12, 22), "41.57", date(2026, 12, 21)),
        # Over a weekend.
        "VALE3.SA": _close("55.75", date(2026, 12, 21), "55.02", date(2026, 12, 18)),
        "NEW.SA": LatestClose(Decimal("10"), date(2026, 12, 1)),
        "GONE": None,
    }
    tuesday_morning = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)

    assert await fill(whole, now=tuesday_morning) == (whole, False)
    assert asked == []


@pytest.mark.parametrize(("hour", "asks"), [(20, False), (22, True)])
async def test_todays_close_is_expected_once_the_exchanges_closed(cache, quotes, hour, asks):
    """The daily refresh runs at 22:30 UTC and stores what it reads as the day's close."""
    _, asked = quotes
    close = _close("342.01", date(2026, 12, 21), "337.76", date(2026, 12, 18))

    await fill({"AAPL": close}, now=datetime(2026, 12, 22, hour, 30, tzinfo=timezone.utc))

    assert asked == (["AAPL"] if asks else [])


async def test_a_holiday_changes_nothing(cache, quotes):
    answers, _ = quotes
    # Monday after Christmas, before the open: Friday had no trading.
    close = _close("10", date(2026, 12, 24), "9", date(2026, 12, 23))
    answers["PETR4.SA"] = Quote(Decimal("10"), date(2026, 12, 24), Decimal("9"))

    closes, _ = await fill({"PETR4.SA": close}, now=datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc))

    assert closes["PETR4.SA"] == close


async def test_no_answer_keeps_the_bars(cache, quotes):
    assert await fill({"^BVSP": IBOV_STALE}, now=MORNING) == ({"^BVSP": IBOV_STALE}, False)


async def test_a_refusal_stops_asking_and_keeps_the_bars(cache):
    asked = []

    def refuse(symbol):
        asked.append(symbol)
        raise MarketPriceRateLimitedError("429")

    with (
        patch.object(market_gaps, "_download_quote", refuse),
        patch.object(market_data_guard, "start_cooldown") as cooldown,
    ):
        closes, refused = await fill({"^BVSP": IBOV_STALE, "BOVA11.SA": BOVA}, now=MORNING)

    assert (closes, refused) == ({"^BVSP": IBOV_STALE, "BOVA11.SA": BOVA}, True)
    assert asked == ["^BVSP"]
    cooldown.assert_called_once()


def test_the_periods_start_from_the_recovered_close():
    """Friday is missing: on Monday the week starts from it."""
    friday, monday = date(2026, 12, 18), date(2026, 12, 21)
    bars = _close(
        "110", monday, "100", date(2026, 12, 17),
        before_week=Decimal("100"), before_month=Decimal("90"), before_year=Decimal("80"),
    )
    open_market = with_quote(bars, Quote(Decimal("111"), monday, Decimal("105")), monday)
    assert (open_market.previous_on, open_market.before_week) == (friday, Decimal("105"))
    assert (open_market.before_month, open_market.before_year) == (Decimal("90"), Decimal("80"))

    stale = _close("100", date(2026, 12, 17), "99", date(2026, 12, 16), before_week=Decimal("100"))
    before_open = with_quote(stale, Quote(Decimal("105"), friday, Decimal("100")), monday)
    assert (before_open.price, before_open.previous) == (Decimal("105"), Decimal("100"))
    assert before_open.before_week == Decimal("105")


def test_an_older_quote_is_not_used():
    assert with_quote(IBOV_OPEN, Quote(Decimal("1"), date(2026, 12, 21), None), TODAY) == IBOV_OPEN


def test_the_quote_is_read_from_the_charts_metadata():
    at = pd.Timestamp("2026-12-22 18:18:00", tz="America/Sao_Paulo")
    meta = {"regularMarketPrice": 165944.88, "regularMarketTime": at, "previousClose": 167388.0}

    # yfinance hands over a mapping that is not a dict.
    assert market_gaps._parse_quote(MappingProxyType(meta)) == Quote(Decimal("165944.88"), date(2026, 12, 22), Decimal("167388.0"))
    assert market_gaps._parse_quote({**meta, "regularMarketPrice": float("nan")}) is None
    assert market_gaps._parse_quote({**meta, "regularMarketTime": None}) is None
    assert market_gaps._parse_quote({}) is None


def test_the_day_of_the_close_before_comes_with_the_bars_and_the_cache():
    days = pd.DatetimeIndex(["2026-12-18", "2026-12-21", "2026-12-22"])
    close = _last_decimal_close(pd.Series([165061.0, 167388.0, float("nan")], index=days))

    assert close is not None
    assert (close.on, close.previous_on) == (date(2026, 12, 21), date(2026, 12, 18))
    assert _close_from_cache(_close_to_cache(close)) == close


async def test_the_shared_lookup_fills_before_it_scales_pence(cache, quotes):
    answers, _ = quotes
    answers["IITU.L"] = Quote(Decimal("3561"), TODAY, Decimal("3521"))
    bars = _close("3561", TODAY, "3500", date(2026, 12, 18))
    with (
        patch.object(YFinanceProvider, "_download_closes_sync", return_value=({"IITU.L": bars}, False)),
        patch.object(YFinanceProvider, "_get_currencies_sync", return_value={"IITU.L": "GBp"}),
    ):
        closes = await YFinanceProvider().get_latest_closes(["IITU.L"])

    assert closes["IITU.L"] is not None
    assert (closes["IITU.L"].price, closes["IITU.L"].previous) == (Decimal("35.61"), Decimal("35.21"))


# Seen on 2026-12-24: the bar of the 23rd says 5.6582, about what the day began
# with, and the rate ended that day at 5.6463.
CHRISTMAS_EVE = date(2026, 12, 24)
USD = _close("5.6483", CHRISTMAS_EVE, "5.6582", TODAY)


async def test_a_rates_close_before_comes_from_the_quote(cache, quotes):
    answers, asked = quotes
    answers["USDBRL=X"] = Quote(Decimal("5.6483"), CHRISTMAS_EVE, Decimal("5.6463"))
    morning = datetime(2026, 12, 24, 12, 28, tzinfo=timezone.utc)

    first, _ = await fill({"USDBRL=X": USD}, now=morning)
    second, _ = await fill({"USDBRL=X": USD._replace(price=Decimal("5.6500"))}, now=morning)

    assert first["USDBRL=X"] == USD._replace(previous=Decimal("5.6463"))
    # Asked once a day: the price of the day under way is the bar's.
    assert second["USDBRL=X"] == USD._replace(price=Decimal("5.6500"), previous=Decimal("5.6463"))
    assert asked == ["USDBRL=X"]


async def test_a_rates_day_that_is_over_takes_the_quotes_price(cache, quotes):
    """After midnight in London, and until the new day has a price."""
    answers, _ = quotes
    answers["USDBRL=X"] = Quote(Decimal("5.6463"), TODAY, Decimal("5.6594"))
    bars = _close("5.6582", TODAY, "5.6404", date(2026, 12, 22))

    closes, _ = await fill({"USDBRL=X": bars}, now=datetime(2026, 12, 24, 0, 30, tzinfo=timezone.utc))

    assert closes["USDBRL=X"] is not None
    assert (closes["USDBRL=X"].price, closes["USDBRL=X"].previous) == (Decimal("5.6463"), Decimal("5.6594"))


async def test_a_rate_without_an_answer_shows_no_change(cache, quotes):
    closes, _ = await fill({"USDBRL=X": USD}, now=datetime(2026, 12, 24, 12, 28, tzinfo=timezone.utc))

    assert closes["USDBRL=X"] == USD._replace(previous=None, previous_on=None)


async def test_a_rate_after_a_refusal_shows_no_change(cache):
    def refuse(symbol):
        raise MarketPriceRateLimitedError("429")

    with (
        patch.object(market_gaps, "_download_quote", refuse),
        patch.object(market_data_guard, "start_cooldown"),
    ):
        closes, refused = await fill({"EURBRL=X": USD, "USDBRL=X": USD}, now=MORNING)

    assert refused
    assert [close and close.previous for close in closes.values()] == [None, None]

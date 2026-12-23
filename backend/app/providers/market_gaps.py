"""Closes missing from Yahoo's daily bars, read from its quote (ADR F0034).

Yahoo sometimes leaves a trading day out of a symbol's daily bars, empty or
absent, for a day or more. The latest close is then a day old, or the day's
change is measured against the wrong day. The quote that comes with a chart
answer has both numbers right, so a symbol whose bars skip a weekday is asked
for it: one request, only for that symbol, through the same cache and throttle
as every other lookup (``market_data_guard``).

A holiday skips a weekday too. The quote then says what the bars said, and
nothing changes.

Kept out of ``market_price.py`` so the fork's lookup stays out of a shared file.
"""

import asyncio
import logging
from collections.abc import Mapping
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, NamedTuple, Optional

from app.core.app_clock import app_today
from app.providers import market_data_guard
from app.providers.market_price import (
    LatestClose,
    MarketPriceRateLimitedError,
    _rate_limit_exception_types,
)

logger = logging.getLogger(__name__)

_CACHE_KIND = "close_before"
# The close before a given day does not change once that day has a price.
_BEFORE_TTL = market_data_guard.INFO_TTL_SECONDS
# B3 and the New York exchanges are closed by 21:00 UTC all year round.
_SESSIONS_OVER_UTC = timedelta(hours=21)


class Quote(NamedTuple):
    price: Decimal
    # The exchange's own day of the price.
    on: date
    # The close of the trading day before ``on``.
    previous: Optional[Decimal]


def _weekday_between(start: date, end: date) -> bool:
    """Whether a Monday to Friday falls strictly between the two days."""
    day = start + timedelta(days=1)
    while day < end:
        if day.weekday() < 5:
            return True
        day += timedelta(days=1)
    return False


def _last_finished_day(now: datetime) -> date:
    """The latest day whose trading is over, for the exchanges the app follows."""
    return (now.astimezone(timezone.utc) - _SESSIONS_OVER_UTC).date()


def _latest_missing(close: LatestClose, now: datetime) -> bool:
    return close.on is not None and _weekday_between(
        close.on, _last_finished_day(now) + timedelta(days=1)
    )


def _previous_missing(close: LatestClose) -> bool:
    return (
        close.on is not None
        and close.previous_on is not None
        and _weekday_between(close.previous_on, close.on)
    )


def with_quote(close: LatestClose, quote: Quote, today: date) -> LatestClose:
    """``close`` with the days its bars skipped taken from ``quote``."""
    if close.on is None or quote.on < close.on:
        return close
    newer = quote.on > close.on
    bar_before = close.on if newer else close.previous_on
    skipped = bar_before is not None and _weekday_between(bar_before, quote.on)
    if not newer and not skipped:
        return close
    previous, previous_on = (close.price, close.on) if newer else (close.previous, close.previous_on)
    if skipped and quote.previous is not None:
        # The quote does not say the day; it is the weekday before its own.
        previous, previous_on = quote.previous, quote.on - timedelta(days=1)
        while previous_on.weekday() >= 5:
            previous_on -= timedelta(days=1)

    def before(start: date, known: Optional[Decimal]) -> Optional[Decimal]:
        """The last close before ``start``, the recovered ones included."""
        if quote.on < start:
            return quote.price if newer else close.price
        if skipped and quote.previous is not None and previous_on is not None and previous_on < start:
            return quote.previous
        return known

    return close._replace(
        price=quote.price if newer else close.price,
        on=quote.on,
        previous=previous,
        previous_on=previous_on,
        before_week=before(today - timedelta(days=today.weekday()), close.before_week),
        before_month=before(today.replace(day=1), close.before_month),
        before_year=before(date(today.year, 1, 1), close.before_year),
    )


async def fill(
    closes: dict[str, Optional[LatestClose]], *, now: Optional[datetime] = None
) -> tuple[dict[str, Optional[LatestClose]], bool]:
    """The closes with skipped days filled in, and whether Yahoo refused.

    A close that cannot be checked stays as the bars gave it. Prices are in
    the unit Yahoo quotes in, so this runs before pence become pounds.
    """
    now = now or datetime.now(timezone.utc)
    today = app_today()
    out = dict(closes)
    for symbol, close in closes.items():
        # With no close before it, the symbol was just listed: nothing skipped.
        if close is None or close.on is None or close.previous_on is None:
            continue
        latest_missing = _latest_missing(close, now)
        if not latest_missing and not _previous_missing(close):
            continue
        key = f"{symbol}:{close.on.isoformat()}"
        if not latest_missing:
            known = _number(await market_data_guard.read(_CACHE_KIND, key))
            if known is not None:
                out[symbol] = with_quote(close, Quote(close.price, close.on, known), today)
                continue
        if not await market_data_guard.take_call_slot():
            logger.info("Skipped days not checked, no free call: %s", symbol)
            return out, False
        try:
            quote = await asyncio.to_thread(_download_quote, symbol)
        except MarketPriceRateLimitedError:
            await market_data_guard.start_cooldown()
            return out, True
        except Exception:
            logger.warning("Quote lookup failed for %s", symbol, exc_info=True)
            continue
        if quote is None:
            continue
        out[symbol] = with_quote(close, quote, today)
        if quote.on == close.on and quote.previous is not None:
            await market_data_guard.write(_CACHE_KIND, key, str(quote.previous), _BEFORE_TTL)
    return out, False


def _number(value: Any) -> Optional[Decimal]:
    if value is None:
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() and number > 0 else None


def _parse_quote(meta: Any) -> Optional[Quote]:
    """The quote in a chart answer's metadata, its time in the exchange's zone."""
    # yfinance's own read-only mapping, not a dict.
    if not isinstance(meta, Mapping):
        return None
    price, at = _number(meta.get("regularMarketPrice")), meta.get("regularMarketTime")
    if price is None or not isinstance(at, datetime):
        return None
    return Quote(price, at.date(), _number(meta.get("previousClose")))


def _download_quote(symbol: str) -> Optional[Quote]:
    import yfinance as yf

    ticker = yf.Ticker(symbol)
    try:
        # Hourly bars: a daily chart's metadata leaves ``previousClose`` out.
        ticker.history(period="5d", interval="1h", auto_adjust=False, raise_errors=True)
        return _parse_quote(ticker.get_history_metadata())
    except _rate_limit_exception_types() as error:
        raise MarketPriceRateLimitedError(f"Yahoo Finance rate-limited the quote of {symbol}") from error
    except Exception as error:
        logger.info("No quote for %s: %s", symbol, error)
        return None

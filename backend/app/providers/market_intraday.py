"""A symbol's prices through its last trading day, from Yahoo Finance (ADR F0021).

Kept out of ``market_price.py`` so the fork's lookup stays out of a shared file.
It goes through the same ``market_data_guard``: one cache entry per public
symbol for the whole instance, the same throttle and the same cooldown.
"""

import asyncio
import logging
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import NamedTuple, Optional

from app.providers import market_data_guard
from app.providers.market_price import (
    _MINOR_UNIT_SUFFIXES,
    MarketPriceRateLimitedError,
    _rate_limit_exception_types,
)

logger = logging.getLogger(__name__)

_CACHE_KIND = "intraday"
# Yahoo's own quotes are up to 15 minutes late; asking sooner shows nothing new.
_TTL_SECONDS = market_data_guard.PRICE_TTL_SECONDS
# Five-minute bars of the last five days hold the last trading day whatever
# the weekday, before the market opens included.
_PERIOD = "5d"
_INTERVAL = "5m"


class Intraday(NamedTuple):
    # The exchange's own day of the bars.
    day: date
    # Ascending, in UTC.
    points: list[tuple[datetime, Decimal]]


async def get_intraday(symbol: str) -> Optional[Intraday]:
    """The last trading day's five-minute prices, or None when Yahoo has none
    or cannot be asked now. Never raises."""
    sym = (symbol or "").strip().upper()
    # Quoted in pence or cents: the bars would be 100 times the price shown.
    if not sym or sym.endswith(_MINOR_UNIT_SUFFIXES):
        return None
    hit = _from_cache(await market_data_guard.read(_CACHE_KIND, sym))
    if hit is not None:
        return hit
    if not await market_data_guard.take_call_slot():
        logger.info("Intraday lookup throttled for %s", sym)
        return None
    try:
        found = await asyncio.to_thread(_download, sym)
    except MarketPriceRateLimitedError:
        await market_data_guard.start_cooldown()
        return None
    except Exception:
        logger.warning("Intraday lookup failed for %s", sym, exc_info=True)
        return None
    if found is not None:
        await market_data_guard.write(_CACHE_KIND, sym, _to_cache(found), _TTL_SECONDS)
    return found


def _to_cache(value: Intraday) -> dict:
    return {
        "day": value.day.isoformat(),
        "points": [[at.isoformat(), str(price)] for at, price in value.points],
    }


def _from_cache(raw: object) -> Optional[Intraday]:
    if not isinstance(raw, dict):
        return None
    try:
        return Intraday(
            date.fromisoformat(raw["day"]),
            [(datetime.fromisoformat(at), Decimal(price)) for at, price in raw["points"]],
        )
    except (KeyError, TypeError, ValueError, ArithmeticError):
        return None


def _download(symbol: str) -> Optional[Intraday]:
    import pandas as pd
    import yfinance as yf

    try:
        frame = yf.Ticker(symbol).history(
            period=_PERIOD, interval=_INTERVAL, auto_adjust=False, raise_errors=True,
        )
    except _rate_limit_exception_types() as error:
        raise MarketPriceRateLimitedError(f"Yahoo Finance rate-limited the day of {symbol}") from error
    except Exception as error:
        logger.info("No intraday prices for %s: %s", symbol, error)
        return None
    if frame is None or frame.empty or "Close" not in frame.columns:
        return None
    closes = frame["Close"].dropna()
    if closes.empty:
        return None
    # The index is in the exchange's time zone, so its date is the trading day.
    last_day = closes.index[-1].date()
    points: list[tuple[datetime, Decimal]] = []
    for label, close in closes.items():
        if label.date() != last_day:
            continue
        number = float(close)
        if pd.isna(number) or number <= 0:
            continue
        points.append((label.to_pydatetime().astimezone(timezone.utc), Decimal(str(round(number, 6)))))
    return Intraday(last_day, points) if points else None

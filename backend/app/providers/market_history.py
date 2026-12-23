"""A symbol's prices over a period longer than its last day, from Yahoo
Finance (ADR F0028).

Beside ``market_intraday.py`` and on the same terms: one cache entry per
public symbol and range for the whole instance, the same throttle and the same
cooldown.

The prices are the ones Yahoo adjusts for splits, so a split is not drawn as a
fall. ``MarketPriceProvider.get_daily_closes`` takes that adjustment back out,
which is why it is not used here. Payouts are not in them.
"""

import asyncio
import logging
from datetime import date, datetime, time, timezone
from decimal import Decimal
from typing import NamedTuple, Optional

from app.core.app_clock import app_today
from app.providers import market_data_guard
from app.providers.market_price import (
    _MINOR_UNIT_SUFFIXES,
    MarketPriceRateLimitedError,
    _rate_limit_exception_types,
)

logger = logging.getLogger(__name__)

_CACHE_KIND = "range"
_HOUR = 60 * 60


class RangeSpec(NamedTuple):
    # Yahoo's name of the period; None for the year so far, asked by date.
    period: Optional[str]
    # Yahoo's bar, and the step the page is told.
    interval: str
    step: str
    ttl: int


RANGES: dict[str, RangeSpec] = {
    "5d": RangeSpec("5d", "30m", "30m", market_data_guard.PRICE_TTL_SECONDS),
    "1m": RangeSpec("1mo", "1d", "1d", market_data_guard.PRICE_TTL_SECONDS),
    "6m": RangeSpec("6mo", "1d", "1d", market_data_guard.PRICE_TTL_SECONDS),
    "ytd": RangeSpec(None, "1d", "1d", market_data_guard.PRICE_TTL_SECONDS),
    "1y": RangeSpec("1y", "1d", "1d", market_data_guard.PRICE_TTL_SECONDS),
    "5y": RangeSpec("5y", "1wk", "1w", _HOUR),
    "max": RangeSpec("max", "1mo", "1mo", _HOUR),
}


class History(NamedTuple):
    # "30m", "1d", "1w" or "1mo".
    step: str
    # Ascending, in UTC. A bar of a day or longer is at noon UTC of its date,
    # which is the same date in every time zone the page is read in.
    points: list[tuple[datetime, Decimal]]
    # What the period's change is measured against, and its day.
    baseline: Optional[Decimal]
    baseline_on: Optional[date]


def at_noon(day: date) -> datetime:
    return datetime.combine(day, time(12), timezone.utc)


async def get_history(symbol: str, range_: str) -> Optional[History]:
    """The symbol's prices over the range, or None when Yahoo has none or
    cannot be asked now. Never raises."""
    sym = (symbol or "").strip().upper()
    # Quoted in pence or cents: the bars would be 100 times the price shown.
    if not sym or sym.endswith(_MINOR_UNIT_SUFFIXES):
        return None
    today = app_today()
    key = f"{sym}:{range_}:{today.year}" if range_ == "ytd" else f"{sym}:{range_}"
    hit = _from_cache(await market_data_guard.read(_CACHE_KIND, key))
    if hit is not None:
        return hit
    if not await market_data_guard.take_call_slot():
        logger.info("History lookup throttled for %s", sym)
        return None
    try:
        found = await asyncio.to_thread(_download, sym, range_, today)
    except MarketPriceRateLimitedError:
        await market_data_guard.start_cooldown()
        return None
    except Exception:
        logger.warning("History lookup failed for %s", sym, exc_info=True)
        return None
    if found is not None:
        await market_data_guard.write(_CACHE_KIND, key, _to_cache(found), RANGES[range_].ttl)
    return found


def _to_cache(value: History) -> dict:
    return {
        "step": value.step,
        "points": [[at.isoformat(), str(price)] for at, price in value.points],
        "baseline": str(value.baseline) if value.baseline is not None else None,
        "baseline_on": value.baseline_on.isoformat() if value.baseline_on else None,
    }


def _from_cache(raw: object) -> Optional[History]:
    if not isinstance(raw, dict):
        return None
    try:
        return History(
            raw["step"],
            [(datetime.fromisoformat(at), Decimal(price)) for at, price in raw["points"]],
            Decimal(raw["baseline"]) if raw["baseline"] is not None else None,
            date.fromisoformat(raw["baseline_on"]) if raw["baseline_on"] else None,
        )
    except (KeyError, TypeError, ValueError, ArithmeticError):
        return None


def _download(symbol: str, range_: str, today: date) -> Optional[History]:
    import yfinance as yf

    spec = RANGES[range_]
    # The year is measured against the last close of the one before, read in
    # the same answer so a split since then is taken out of both.
    span: dict = {"period": spec.period} if spec.period else {"start": f"{today.year - 1}-12-10"}
    try:
        frame = yf.Ticker(symbol).history(
            **span, interval=spec.interval, auto_adjust=False, raise_errors=True,
        )
    except _rate_limit_exception_types() as error:
        raise MarketPriceRateLimitedError(f"Yahoo Finance rate-limited the history of {symbol}") from error
    except Exception as error:
        logger.info("No %s history for %s: %s", range_, symbol, error)
        return None
    if frame is None or frame.empty or "Close" not in frame.columns:
        return None
    return _build(frame["Close"].dropna(), range_, today)


def _build(closes, range_: str, today: date) -> Optional[History]:
    """The range's points out of a pandas series of closes by exchange time."""
    spec = RANGES[range_]
    points: list[tuple[datetime, Decimal]] = []
    before: Optional[tuple[date, Decimal]] = None
    for label, close in closes.items():
        number = float(close)
        if not 0 < number < float("inf"):
            continue
        price = Decimal(str(round(number, 6)))
        # The index is in the exchange's time zone, so its date is the trading day.
        day = label.date()
        if range_ == "ytd" and day.year < today.year:
            before = (day, price)
            continue
        points.append((
            label.to_pydatetime().astimezone(timezone.utc) if spec.step == "30m" else at_noon(day),
            price,
        ))
    if not points:
        return None
    on, baseline = before or (points[0][0].date(), points[0][1])
    return History(spec.step, points, baseline, on)

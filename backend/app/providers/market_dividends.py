"""What each listed symbol paid in the last year, from Yahoo Finance (ADR F0013).

Kept out of ``market_price.py`` so the fork's lookup stays out of a shared file.
It goes through the same ``market_data_guard``: one cache entry per public
symbol for the whole instance, the same throttle and the same cooldown.
"""

import asyncio
import logging
from datetime import date, timedelta
from decimal import Decimal
from typing import NamedTuple, Optional

from app.core.app_clock import app_today
from app.providers import market_data_guard
from app.providers.market_price import (
    _MINOR_UNIT_SUFFIXES,
    MarketPriceRateLimitedError,
    _BatchRateLimitCapture,
    _rate_limit_exception_types,
    _trading_day,
)

logger = logging.getLogger(__name__)

_CACHE_KIND = "dividends"
# A dividend shows up on its ex-date, so twice a day would do; four is cheap.
_TTL_SECONDS = 6 * 60 * 60
_CHUNK = 50
# A little over a year, so the twelve months are whole whatever the day.
_DAYS = 400


class Dividend(NamedTuple):
    ex_date: date
    # Per unit, before tax, in the symbol's currency and in today's units:
    # Yahoo restates the ones from before a split.
    amount: Decimal


async def get_dividends(symbols: list[str]) -> dict[str, list[Dividend]]:
    """The last thirteen months' dividends of each symbol, oldest first.

    A symbol that paid nothing has an empty list. One Yahoo did not answer for
    is left out, so "unknown" never reads as "pays nothing". Never raises.
    """
    out: dict[str, list[Dividend]] = {}
    missing = []
    for symbol in dict.fromkeys(s.strip().upper() for s in symbols if s.strip()):
        # Quoted in pence or cents, and Yahoo does not say if the dividend is too.
        if symbol.endswith(_MINOR_UNIT_SUFFIXES):
            continue
        hit = _from_cache(await market_data_guard.read(_CACHE_KIND, symbol))
        if hit is None:
            missing.append(symbol)
        else:
            out[symbol] = hit

    for start in range(0, len(missing), _CHUNK):
        if not await market_data_guard.take_call_slot():
            logger.warning("Dividend lookup throttled; %d symbols left out", len(missing) - start)
            break
        try:
            found, refused = await asyncio.to_thread(
                _download, missing[start : start + _CHUNK], app_today() - timedelta(days=_DAYS)
            )
        except MarketPriceRateLimitedError:
            found, refused = {}, True
        except Exception:
            logger.warning("Dividend lookup failed", exc_info=True)
            break
        for symbol, dividends in found.items():
            out[symbol] = dividends
            await market_data_guard.write(
                _CACHE_KIND, symbol,
                [[d.ex_date.isoformat(), str(d.amount)] for d in dividends], _TTL_SECONDS,
            )
        if refused:
            logger.warning("Yahoo refused the dividend lookup")
            await market_data_guard.start_cooldown()
            break
    return out


def _from_cache(raw: object) -> Optional[list[Dividend]]:
    if not isinstance(raw, list):
        return None
    try:
        return [Dividend(date.fromisoformat(day), Decimal(amount)) for day, amount in raw]
    except (TypeError, ValueError, ArithmeticError):
        return None


def _download(symbols: list[str], start: date) -> tuple[dict[str, list[Dividend]], bool]:
    """The symbols Yahoo answered for, and whether it refused any of them."""
    import yfinance as yf

    yf_logger = logging.getLogger("yfinance")
    capture = _BatchRateLimitCapture()
    yf_logger.addHandler(capture)
    try:
        frame = yf.download(
            tickers=symbols, start=start.isoformat(), interval="1d", actions=True,
            auto_adjust=False, group_by="ticker", progress=False, threads=False,
        )
    except _rate_limit_exception_types() as error:
        raise MarketPriceRateLimitedError("Yahoo Finance rate-limited the dividends") from error
    finally:
        yf_logger.removeHandler(capture)
    out: dict[str, list[Dividend]] = {}
    if frame is None or frame.empty:
        return out, capture.rate_limited
    answered = set(frame.columns.get_level_values(0))
    for symbol in symbols:
        if symbol not in answered:
            continue
        rows = frame[symbol]
        # With no price there was no answer, and no dividend says nothing.
        if "Close" not in rows or rows["Close"].dropna().empty:
            continue
        paid = rows["Dividends"].dropna() if "Dividends" in rows else {}
        out[symbol] = [
            Dividend(day, Decimal(str(round(float(amount), 6))))
            for label, amount in paid.items()
            if amount > 0 and (day := _trading_day(label)) is not None
        ]
    return out, capture.rate_limited

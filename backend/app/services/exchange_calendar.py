"""Whether an exchange trades on a day, and when it does next (ADR F0065).

The days come from the ``holidays`` package, computed offline like the bank
calendars in ``business_days``. A close called at short notice is not there.
"""

from collections.abc import Iterable
from datetime import date, timedelta
from functools import lru_cache
from typing import Literal, Optional

import holidays

from app.schemas.stock_market import ExchangeDay

ExchangeKey = Literal["b3", "new_york"]

# The package's names. NASDAQ keeps the New York Stock Exchange's days.
_CALENDARS: dict[ExchangeKey, str] = {"b3": "BVMF", "new_york": "XNYS"}
# Longer than any run of closed days either exchange has.
_LOOK_AHEAD_DAYS = 14


def exchange_of(ticker: Optional[str]) -> Optional[ExchangeKey]:
    """Where a symbol trades, by Yahoo's suffix. None for an exchange whose
    days are not known here."""
    symbol = (ticker or "").strip().upper()
    if symbol.endswith(".SA"):
        return "b3"
    return "new_york" if symbol and "." not in symbol else None


@lru_cache(maxsize=16)
def _closed_days(calendar: str, year: int) -> frozenset[date]:
    return frozenset(holidays.financial_holidays(calendar, years=year))


def is_open_on(exchange: ExchangeKey, day: date) -> bool:
    return day.weekday() < 5 and day not in _closed_days(_CALENDARS[exchange], day.year)


def last_session(exchange: ExchangeKey, day: date) -> date:
    """``day``, or the last day the exchange traded before it."""
    back = (day - timedelta(days=n) for n in range(_LOOK_AHEAD_DAYS + 1))
    return next((d for d in back if is_open_on(exchange, d)), day)


def exchange_day(exchange: ExchangeKey, day: date) -> ExchangeDay:
    if is_open_on(exchange, day):
        return ExchangeDay(exchange=exchange, is_open=True)
    ahead = (day + timedelta(days=n) for n in range(1, _LOOK_AHEAD_DAYS + 1))
    return ExchangeDay(
        exchange=exchange,
        is_open=False,
        next_session=next((d for d in ahead if is_open_on(exchange, d)), None),
    )


def exchange_days(tickers: Iterable[Optional[str]], day: date) -> list[ExchangeDay]:
    """How ``day`` is on each exchange the tickers trade on."""
    held = {exchange_of(ticker) for ticker in tickers}
    return [exchange_day(exchange, day) for exchange in _CALENDARS if exchange in held]

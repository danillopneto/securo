"""A symbol over a period, and the Treasury bonds on sale (ADR F0028).

Reads public quotes only, through the instance's shared cache, like
``market_watch_service``. Three sources give the same shape: Yahoo Finance,
B3 for the IFIX (ADR F0022), and the Treasury for its bonds' rates.
"""

from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from app.core.app_clock import app_today
from app.core.config import get_settings
from app.providers import b3_index, market_history, treasury_offers
from app.providers.market_history import RANGES, History, at_noon
from app.providers.tesouro_direto import is_tesouro_symbol
from app.schemas.stock_market import (
    HistoryRange,
    HistoryRead,
    IntradayPoint,
    TreasuryBond,
    TreasuryRead,
)
from app.services.market_watch_service import FROM_B3

_MONTHS = {"1m": 1, "6m": 6, "1y": 12, "5y": 60}
# Days of the year before that surely hold its last close.
_YEAR_END_DAYS = 21


def treasury_enabled() -> bool:
    """The switch the Treasury's prices already follow."""
    return get_settings().tesouro_direto_enabled


def _months_before(day: date, months: int) -> date:
    """The same day of an earlier month, or that month's last day."""
    year, month = divmod(day.year * 12 + day.month - 1 - months, 12)
    return date(year, month + 1, min(day.day, monthrange(year, month + 1)[1]))


def _start_of(range_: str, today: date) -> date:
    """The first day to read for a range out of daily values."""
    if range_ == "max":
        return date.min
    if range_ == "ytd":
        return date(today.year, 1, 1) - timedelta(days=_YEAR_END_DAYS)
    if range_ == "5d":
        # Wide enough for a long weekend; cut to five days of values after.
        return today - timedelta(days=14)
    return _months_before(today, _MONTHS[range_])


def _bucket(day: date, step: str) -> tuple[int, ...]:
    if step == "1w":
        return tuple(day.isocalendar()[:2])
    return (day.year, day.month)


def from_daily(values: list[tuple[date, Decimal]], range_: str, today: date) -> Optional[History]:
    """A range out of ascending daily values, in the steps Yahoo's would have:
    the last value of each week over five years, of each month over all of them."""
    start = _start_of(range_, today)
    kept = [(day, value) for day, value in values if day >= start]
    before: Optional[tuple[date, Decimal]] = None
    if range_ == "ytd":
        before = next(((d, v) for d, v in reversed(kept) if d.year < today.year), None)
        kept = [(d, v) for d, v in kept if d.year == today.year]
    elif range_ == "5d":
        kept = kept[-5:]
    if not kept:
        return None
    # No half hours in daily values.
    step = "1d" if range_ == "5d" else RANGES[range_].step
    first = kept[0]
    if step in ("1w", "1mo"):
        last_of = {_bucket(day, step): (day, value) for day, value in kept}
        kept = list(last_of.values())
        # The period still starts where it starts.
        if kept[0] != first:
            kept.insert(0, first)
    on, baseline = before or first
    return History(step, [(at_noon(day), value) for day, value in kept], baseline, on)


def _with_latest(
    values: list[tuple[date, Decimal]], on: date, latest: Decimal
) -> list[tuple[date, Decimal]]:
    """The daily values with today's, which the daily tables do not have yet."""
    return [(day, value) for day, value in values if day < on] + [(on, latest)]


async def _index_history(index: str, range_: str, today: date) -> Optional[History]:
    closes = await b3_index.get_closes(index, _start_of(range_, today), today)
    if closes is None:
        return None
    quote = await b3_index.get_quote(index)
    if quote is not None and quote.on >= closes[-1][0]:
        closes = _with_latest(closes, quote.on, quote.price)
    return from_daily(closes, range_, today)


async def _treasury_history(symbol: str, range_: str, today: date) -> Optional[History]:
    offers = await treasury_offers.get_offers()
    offer = next((offer for offer in offers if offer.symbol == symbol), None)
    if offer is None:
        return None
    rates = (await treasury_offers.get_histories(offers, {symbol})).get(symbol)
    if not rates:
        return None
    on = treasury_offers.priced_on(offer)
    if on >= rates[-1][0]:
        rates = _with_latest(rates, on, treasury_offers.rounded_rate(offer))
    return from_daily(rates, range_, today)


async def is_offered_bond(symbol: str) -> bool:
    """Whether the symbol is a Treasury bond the market tab lists."""
    if not treasury_enabled() or not is_tesouro_symbol(symbol):
        return False
    return any(offer.symbol == symbol for offer in await treasury_offers.get_offers())


async def get_history(symbol: str, range_: HistoryRange) -> HistoryRead:
    today = app_today()
    if is_tesouro_symbol(symbol):
        found = await _treasury_history(symbol, range_, today)
    elif symbol in FROM_B3:
        found = await _index_history(FROM_B3[symbol], range_, today)
    else:
        found = await market_history.get_history(symbol, range_)
    if found is None:
        return HistoryRead(symbol=symbol, range=range_, points=[])
    return HistoryRead(
        symbol=symbol,
        range=range_,
        step=found.step,
        baseline=found.baseline,
        baseline_on=found.baseline_on,
        points=[IntradayPoint(at=at, price=price) for at, price in found.points],
    )


async def get_treasury() -> TreasuryRead:
    """The bonds on sale, each with its rate's move since the business day before
    and since the year before's last rate, as the year's chart is measured."""
    offers = await treasury_offers.get_offers()
    histories = await treasury_offers.get_histories(offers)
    bonds = []
    for offer in offers:
        on = treasury_offers.priced_on(offer)
        rates = histories.get(offer.symbol, [])
        rate = treasury_offers.rounded_rate(offer)
        before = next((value for day, value in reversed(rates) if day < on), None)
        year_start, oldest = date(on.year, 1, 1), _start_of("ytd", on)
        year_end = next((value for day, value in reversed(rates) if oldest <= day < year_start), None)
        bonds.append(
            TreasuryBond(
                symbol=offer.symbol,
                name=offer.name,
                maturity=offer.maturity,
                indexer=offer.indexer,
                rate=offer.rate,
                day_change=rate - before if before is not None else None,
                ytd_change=rate - year_end if year_end is not None else None,
                price=offer.price,
                priced_at=offer.priced_at,
            )
        )
    return TreasuryRead(bonds=bonds)

"""Totals of the investment pages, for whoever cannot add rows up (ADR F0040).

The stock market, investments and payouts pages total their rows in the
browser. The assistant's tools answer with the same totals from here, so a
model never adds a list up. It only reads what the pages' own services gave.
"""

import unicodedata
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal, Optional, TypeVar

from app.schemas.asset import FixedIncomeTermsRead
from app.schemas.investments import InvestmentPosition
from app.schemas.payouts import PayoutAsset, PayoutRead
from app.schemas.stock_market import IntradayPoint, MarketItem, StockPosition

Position = StockPosition | InvestmentPosition
P = TypeVar("P", StockPosition, InvestmentPosition)
Period = Literal["day", "week", "month", "year"]
PERIODS: tuple[Period, ...] = ("day", "week", "month", "year")

_CENT = Decimal("0.01")
_ZERO = Decimal(0)


def percent(part: Optional[Decimal], whole: Optional[Decimal]) -> Optional[Decimal]:
    if part is None or whole is None or whole <= 0:
        return None
    return (part / whole * 100).quantize(_CENT)


def fold(text: Optional[str]) -> str:
    """Without accents or case, as the pages' search boxes compare."""
    plain = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in plain if not unicodedata.combining(c)).casefold()


def matches(search: Optional[str], *texts: Optional[str]) -> bool:
    return not search or fold(search.strip()) in fold(" ".join(text for text in texts if text))


# --- Holdings ---------------------------------------------------------------


def profit_primary(position: Position) -> Optional[Decimal]:
    """Cost and value both at today's exchange rate, as the pages show it."""
    if position.invested_primary is None or position.value_primary is None:
        return None
    return position.value_primary - position.invested_primary


@dataclass(frozen=True)
class Totals:
    """In the primary currency. Profit only counts holdings with a known cost."""

    count: int
    invested: Decimal
    value: Decimal
    profit: Decimal
    profit_pct: Optional[Decimal]
    payouts: Decimal
    profit_with_payouts: Decimal
    profit_with_payouts_pct: Optional[Decimal]
    # How far the holdings have to rise to be worth their cost; null when they are.
    rise_to_cost_pct: Optional[Decimal]
    # Holdings missing from a sum: no cost, no price or no exchange rate.
    without_cost: int
    without_value: int
    without_payout_rate: int


def totals(positions: Sequence[Position]) -> Totals:
    invested = value = profit = payouts = with_payouts = cost = _ZERO
    for position in positions:
        invested += position.invested_primary or _ZERO
        value += position.value_primary or _ZERO
        payouts += position.payouts_primary or _ZERO
        gain = profit_primary(position)
        if gain is not None and position.invested_primary is not None:
            profit += gain
            with_payouts += gain + (position.payouts_primary or _ZERO)
            cost += position.invested_primary
    worth = cost + profit
    return Totals(
        count=len(positions),
        invested=invested,
        value=value,
        profit=profit,
        profit_pct=percent(profit, cost),
        payouts=payouts,
        profit_with_payouts=with_payouts,
        profit_with_payouts_pct=percent(with_payouts, cost),
        rise_to_cost_pct=percent(cost - worth, worth) if worth < cost else None,
        without_cost=sum(p.invested_primary is None for p in positions),
        without_value=sum(p.value_primary is None for p in positions),
        without_payout_rate=sum(p.payouts_primary is None for p in positions),
    )


def group_totals(
    positions: Iterable[P], key_of: Callable[[P], Optional[str]]
) -> list[tuple[str, Totals]]:
    """Totals per group, the most valuable first. A holding with no key is left out."""
    groups: dict[str, list[P]] = defaultdict(list)
    for position in positions:
        key = key_of(position)
        if key is not None:
            groups[key].append(position)
    summed = [(key, totals(rows)) for key, rows in groups.items()]
    return sorted(summed, key=lambda group: (-group[1].value, group[0]))


def _sum(values: Iterable[Optional[Decimal]]) -> Optional[Decimal]:
    """None when any is missing: a part is not the whole."""
    known = list(values)
    return None if any(value is None for value in known) else sum((v for v in known if v is not None), _ZERO)


def merge_wallets(positions: Sequence[StockPosition]) -> list[tuple[StockPosition, list[StockPosition]]]:
    """One position per asset, with the holdings it adds up (ADR F0069).

    One the bank stopped showing keeps its last known price, and one outside the
    session has not moved, so neither is added to a holding at today's quote.
    """
    groups: dict[tuple[str, str, bool, bool], list[StockPosition]] = defaultdict(list)
    for p in positions:
        groups[p.ticker.upper(), p.currency, p.outside_session, p.unconfirmed_withdrawal].append(p)
    merged = []
    for held in groups.values():
        if len(held) == 1:
            merged.append((held[0], held))
            continue
        summed = {
            field: _sum(getattr(p, field) for p in held)
            for field in (
                "units", "day_change", "day_change_primary", "week_change_primary", "month_change_primary",
                "year_change_primary", "invested", "value", "profit", "invested_primary", "value_primary",
                "payouts", "payouts_primary",
            )
        }
        units, invested = summed["units"], summed["invested"]
        merged.append((held[0].model_copy(update={
            **summed,
            "average_price": (invested / units).quantize(_CENT) if invested is not None and units else None,
            "profit_pct": percent(summed["profit"], invested),
            "is_saved_price": any(p.is_saved_price for p in held),
        }), held))
    return merged


@dataclass(frozen=True)
class PeriodResult:
    """What the holdings moved by since the period began, in the primary currency."""

    amount: Decimal
    pct: Optional[Decimal]
    up: int
    down: int
    # The latest trading day among the quotes.
    as_of: Optional[date]
    # Holdings missing from the sum: no quote, no price at the start or no rate.
    missing: int
    # Left out of the day: their last price is from an earlier session.
    outside_session: int = 0


def period_result(
    positions: Sequence[StockPosition], period: Period, by_asset: bool = False
) -> Optional[PeriodResult]:
    """None when no holding has a result to add up. The day's is of one session only.

    `by_asset` counts an asset held in several wallets once in `up` and `down`."""
    outside = 0
    amount = before = _ZERO
    missing = 0
    moves: dict[object, Decimal] = defaultdict(Decimal)
    as_of: Optional[date] = None
    for position in positions:
        change: Optional[Decimal] = getattr(position, f"{period}_change_primary")
        if change is None or position.value_primary is None:
            missing += 1
            continue
        if period == "day" and position.outside_session:
            outside += 1
            continue
        amount += change
        before += position.value_primary - change
        moves[(position.ticker.upper(), position.currency) if by_asset else position.asset_id] += change
        if position.price_date is not None and (as_of is None or position.price_date > as_of):
            as_of = position.price_date
    if missing == len(positions):
        return None
    up, down = sum(move > 0 for move in moves.values()), sum(move < 0 for move in moves.values())
    return PeriodResult(amount, percent(amount, before), up, down, as_of, missing, outside)


# Each part of the portfolio and the index it is read against.
_COMPARED = (("brazilian_stocks", "ibovespa"), ("brazilian_reits", "ifix"), ("us_holdings", "sp500"))


def _part_of(position: StockPosition) -> Optional[str]:
    if position.currency == "USD":
        return "us_holdings"
    if position.currency != "BRL":
        return None
    if position.type == "reit":
        return "brazilian_reits"
    # A BDR follows a foreign company, so the Ibovespa is not its measure.
    return "brazilian_stocks" if position.type in ("stock", "etf") else None


def against_indices(
    positions: Sequence[StockPosition], items: Sequence[MarketItem]
) -> list[tuple[str, str, Decimal, Decimal]]:
    """(part, index, its move today, the index's), each in its own currency.

    Only the holdings of the latest session, like today's result."""
    change: dict[str, Decimal] = defaultdict(Decimal)
    before: dict[str, Decimal] = defaultdict(Decimal)
    for position in positions:
        part = _part_of(position)
        if part is None or position.outside_session or position.day_change is None or position.value is None:
            continue
        change[part] += position.day_change
        before[part] += position.value - position.day_change
    indices = {item.key: item.day_change_pct for item in items if not item.outside_session}
    compared = []
    for part, index in _COMPARED:
        mine, theirs = percent(change[part], before[part]), indices.get(index)
        if mine is not None and theirs is not None:
            compared.append((part, index, mine, theirs))
    return compared


def rate_text(terms: Optional[FixedIncomeTermsRead]) -> Optional[str]:
    """What a fixed-income holding pays, in one line: "113% of CDI", "IPCA + 7.9% a year"."""
    if terms is None or terms.index is None:
        return None
    spread = f"{terms.spread:g}% a year" if terms.spread is not None else None
    if terms.index == "pre":
        return f"{spread}, fixed" if spread else None
    name = terms.index.upper()
    base = f"{terms.percent:g}% of {name}" if terms.percent is not None else name
    return f"{base} + {spread}" if spread else base


# --- Payouts ----------------------------------------------------------------


@dataclass(frozen=True)
class PayoutTotals:
    """In the primary currency, at the rate of each day it was paid."""

    count: int
    amount: Decimal
    # Paid in a currency with no known rate, so missing from `amount`.
    without_rate: int
    # Given by the statement before income tax: less reached the account.
    before_tax: int


def payout_totals(items: Sequence[PayoutRead]) -> PayoutTotals:
    return PayoutTotals(
        count=len(items),
        amount=sum((item.amount_primary or _ZERO for item in items), _ZERO),
        without_rate=sum(item.amount_primary is None for item in items),
        before_tax=sum(item.before_tax for item in items),
    )


def group_payouts(
    items: Iterable[PayoutRead], key_of: Callable[[PayoutRead], str], *, by_key: bool
) -> list[tuple[str, PayoutTotals]]:
    """Totals per group: the newest key first (`by_key`, for months and years), else the largest."""
    groups: dict[str, list[PayoutRead]] = defaultdict(list)
    for item in items:
        groups[key_of(item)].append(item)
    summed = [(key, payout_totals(rows)) for key, rows in groups.items()]
    if by_key:
        return sorted(summed, reverse=True, key=lambda group: group[0])
    return sorted(summed, key=lambda group: (-group[1].amount, group[0]))


@dataclass(frozen=True)
class IncomeTotals:
    count: int
    monthly_income: Decimal
    # The year's dividends over today's value, of the holdings where both are known.
    yield_12m_pct: Optional[Decimal]
    received: Decimal
    # Some holding has no dividends known, or no rate, and is missing from a sum.
    partial: bool


def income_totals(items: Sequence[PayoutAsset]) -> IncomeTotals:
    value = year = _ZERO
    for item in items:
        if item.yield_12m_pct is not None and item.value_primary is not None:
            value += item.value_primary
            year += item.value_primary * item.yield_12m_pct / 100
    return IncomeTotals(
        count=len(items),
        monthly_income=sum((item.monthly_income_primary or _ZERO for item in items), _ZERO),
        yield_12m_pct=percent(year, value),
        received=sum((item.received_primary or _ZERO for item in items), _ZERO),
        partial=any(
            item.received_partial or (item.units is not None and item.monthly_income_primary is None)
            for item in items
        ),
    )


# --- A symbol's history -----------------------------------------------------


@dataclass(frozen=True)
class HistorySummary:
    first: IntradayPoint
    last: IntradayPoint
    highest: IntradayPoint
    lowest: IntradayPoint
    change: Decimal
    change_pct: Optional[Decimal]


def summarize_history(
    points: Sequence[IntradayPoint], baseline: Optional[Decimal]
) -> Optional[HistorySummary]:
    """The change is against `baseline`, as the chart measures it, else the first point."""
    if not points:
        return None
    start = baseline if baseline is not None else points[0].price
    return HistorySummary(
        first=points[0],
        last=points[-1],
        highest=max(points, key=lambda point: point.price),
        lowest=min(points, key=lambda point: point.price),
        change=points[-1].price - start,
        change_pct=percent(points[-1].price - start, start),
    )


def thin(points: Sequence[IntradayPoint], most: int) -> list[IntradayPoint]:
    """At most `most` points spread over the whole period, both ends kept."""
    if len(points) <= most:
        return list(points)
    step = (len(points) - 1) / (most - 1)
    return [points[round(step * i)] for i in range(most)]

"""Which installment a recurring bill's occurrence is (ADR F0019).

The person names one occurrence's number ("this one is 37 of 350"); that
occurrence is the anchor. Every other occurrence is counted from it along the
definition's schedule, and a skipped occurrence takes no number: the
installment it would have been moves to the next one. With a total, the
definition ends on the last installment, and skipping one moves that end.
"""

from collections.abc import Iterable, Iterator
from datetime import date, timedelta
from typing import Optional

from app.models.bill import BillDetail
from app.models.recurring_transaction import RecurringTransaction
from app.services.recurring_transaction_service import (
    MAX_EFFECTIVE_SHIFT_DAYS,
    _advance_date,
    _schedule_anchor,
    adjust_weekend_date,
    occurrence_rules,
)

#: A schedule advances at least a week a step; this is over a century of them.
_MAX_STEPS = 6000


def walk(rec: RecurringTransaction) -> Iterator[tuple[date, date]]:
    """The schedule's occurrences as (nominal, effective) dates, its end date aside."""
    day = rec.day_of_month or rec.start_date.day
    rules = occurrence_rules(rec)
    current = _schedule_anchor(rec)
    for _ in range(_MAX_STEPS):
        yield current, adjust_weekend_date(current, **rules)
        current = _advance_date(current, rec.frequency, intended_day=day)


def has_plan(detail: Optional[BillDetail]) -> bool:
    return (
        detail is not None
        and detail.installment_anchor_date is not None
        and detail.installment_anchor_number is not None
    )


def numbers(
    rec: RecurringTransaction, detail: BillDetail, skipped: Iterable[date], until: date
) -> dict[date, int]:
    """Each occurrence due before ``until`` and its installment number.

    Skipped occurrences and those numbered below 1 or above the total are
    left out: they are not installments of the series.
    """
    anchor = detail.installment_anchor_date
    first = detail.installment_anchor_number
    assert anchor is not None and first is not None
    skips = set(skipped)
    horizon = max(until, anchor) + timedelta(days=MAX_EFFECTIVE_SHIFT_DAYS)
    days: list[date] = []
    for nominal, effective in walk(rec):
        if nominal > horizon:
            break
        if effective not in skips or effective == anchor:
            days.append(effective)
    before = sorted((d for d in days if d < anchor), reverse=True)
    after = sorted(d for d in days if d > anchor)
    found = {anchor: first}
    found.update({day: first - index - 1 for index, day in enumerate(before)})
    found.update({day: first + index + 1 for index, day in enumerate(after)})
    total = detail.installment_total
    return {
        day: number for day, number in found.items()
        if day < until and number >= 1 and (total is None or number <= total)
    }


def last_nominal(rec: RecurringTransaction, detail: BillDetail, skipped: Iterable[date]) -> Optional[date]:
    """The nominal date of the series' last installment, or None without a total."""
    anchor = detail.installment_anchor_date
    first = detail.installment_anchor_number
    total = detail.installment_total
    if anchor is None or first is None or total is None:
        return None
    skips = set(skipped)
    number = first
    for nominal, effective in walk(rec):
        if effective < anchor:
            continue
        if effective > anchor:
            if effective in skips:
                continue
            number += 1
        if number >= total:
            return nominal
    return None

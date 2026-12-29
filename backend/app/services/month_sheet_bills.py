"""What the bills page knows and the month sheet has to agree with (ADR F0054).

The month sheet forecasts from the recurring definitions and the cards' rows.
The bills page also knows what was paid by hand or skipped, one-off bills and
what a category's payee owes back. This reads those for the sheet, by the bills
page's own functions, so the two cannot tell different stories. Nothing here
writes.
"""

import uuid
from collections.abc import Collection
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.schemas.bills import BillRead
from app.schemas.dashboard import ProjectedTransaction
from app.schemas.month_sheet import MonthSheetOutside, MonthSheetRow
from app.services import bill_service, category_receivable_service, dashboard_service
from app.services._query_filters import money_back_ids
from app.services.fx_rate_service import convert_or_none

_ZERO = Decimal("0")
_ONE = Decimal("1")
_CENT = Decimal("0.01")


def _share_left(bill: BillRead) -> Decimal:
    """The part of a recurring occurrence still to move, from 0 to 1."""
    if bill.status == "skipped":
        return _ZERO
    # Paid by hand, a card's purchase still comes with the card's bill.
    if bill.on_card is not None or not bill.amount:
        return _ONE
    return bill.remaining / bill.amount


def _scaled(item: ProjectedTransaction, share: Decimal) -> ProjectedTransaction:
    def part(value: float) -> float:
        return float((Decimal(str(value)) * share).quantize(_CENT))

    return item.model_copy(update={
        "amount": part(item.amount),
        "amount_primary": None if item.amount_primary is None else part(item.amount_primary),
        "category_lines": [
            line.model_copy(update={"amount": part(line.amount)}) for line in item.category_lines or []
        ],
    })


async def projections(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    month: date,
    today: date,
    *,
    accounting_mode: str,
) -> list[tuple[ProjectedTransaction, bool]]:
    """The recurring transactions still to happen in the month, less what the
    bills page has as paid or skipped, each with whether its category is
    ignored: it moves the balance all the same (ADR F0032)."""
    found = [
        (item, ignored)
        for ignored in (False, True)
        for item in await dashboard_service.get_projected_transactions(
            session, workspace_id, user_id, month, accounting_mode=accounting_mode, ignored=ignored
        )
    ]
    if not found:
        return []
    days = [date.fromisoformat(item.date) for item, _ in found]
    entries = await bill_service._recurring_entries(
        session, workspace_id, min(days), max(days) + timedelta(days=1), today
    )
    left = {
        (str(entry.recurring_id), entry.due_date.isoformat()): _share_left(entry.read(today))
        for entry in entries
    }
    kept = []
    for item, ignored in found:
        share = left.get((item.recurring_id, item.date), _ONE)
        if share > 0:
            kept.append((item if share == _ONE else _scaled(item, share), ignored))
    return kept


async def bills_to_come(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    start: date,
    end: date,
    today: date,
    currency: str,
    accounts: Collection[uuid.UUID],
    everything: bool,
) -> tuple[list[MonthSheetRow], list[MonthSheetOutside]]:
    """What is still open of the month's one-off bills and of the categories
    owed back. ``accounts`` are the open cash accounts chosen; a bill that names
    none, and what a payee owes, count only when ``everything`` is chosen."""
    one_off = [
        entry.read(today)
        for entry in await bill_service._one_off_entries(session, workspace_id, start, end, today)
    ]
    receivables = (
        [entry.read(today) for entry in await category_receivable_service.bills(session, workspace_id, start, end, today)]
        if everything else []
    )
    open_bills = [bill for bill in one_off if bill.remaining > 0]
    category_ids = {bill.category_id for bill in open_bills if bill.category_id is not None}
    categories = {
        category.id: category
        for category in await session.scalars(select(Category).where(Category.id.in_(category_ids)))
    } if category_ids else {}
    money_back = await money_back_ids(session, category_ids)

    async def worth(bill: BillRead) -> Optional[Decimal]:
        if bill.currency.upper() == currency.upper():
            return bill.remaining
        amount, _ = await convert_or_none(
            session, bill.remaining, bill.currency, currency, today, allow_fetch=False
        )
        return None if amount is None else amount.quantize(_CENT)

    rows: list[MonthSheetRow] = []
    outside: list[MonthSheetOutside] = []
    for bill in open_bills:
        # One typed on a card leaves with the card's bill.
        if bill.account_id not in accounts if bill.account_id is not None else not everything:
            continue
        amount = await worth(bill)
        category = categories.get(bill.category_id) if bill.category_id is not None else None
        receives = bill.direction == "receive"
        if category is not None and (category.is_ignored or category.treat_as_transfer):
            if amount:
                outside.append(MonthSheetOutside(
                    name=bill.description, category=category.name, date=bill.due_date,
                    amount=amount if receives else -amount,
                ))
            continue
        # Money received in a spending category is money back on it (ADR 0086).
        back = receives and bill.category_id in money_back
        shown = amount if amount is not None else bill.remaining
        rows.append(MonthSheetRow(
            kind="income" if receives and not back else "variable",
            account_id=bill.account_id,
            description=bill.description,
            date=bill.due_date,
            amount=-shown if back else shown,
            remaining=_ZERO if amount is None else -amount if back else amount,
            status="planned",
            unconverted_currency=bill.currency.upper() if amount is None else None,
        ))
    for bill in receivables:
        if bill.remaining > 0 and (amount := await worth(bill)):
            outside.append(MonthSheetOutside(
                name=bill.description, category=bill.description, date=bill.due_date, amount=amount,
            ))
    return rows, outside

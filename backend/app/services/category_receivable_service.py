"""A category's spending owed back, as one bill to receive a month (ADR F0030).

A category set up here (`CategoryReceivable`) turns what was paid in it into a
bill to receive from its payee. A row is counted in the month it was paid: a
card purchase by the due date of the bill it falls in (`effective_date`), any
other by its own date. `next_month` owes that month's sum the month after.

The month's lines:

- with a `due_day`, one line for every account, due on that day;
- without one, a line per card, due with the card's bill, and one line for the
  other accounts, due on the month's last day.

What a line sums: the category's charges, less a card's refunds, pending ones
and ones ignored included. Left out:

- a row linked to a recurring item: that item is its own bill. It is listed
  under the line, marked, so it is not missed;
- a row already used to pay a bill, and a transfer;
- a credit off a card, or a card's bill payment: it is money coming in, such
  as the payee paying back, not a refund.

Nothing here writes a transaction. Paying a line is recorded as for any other
bill (`bill_service.pay`), named by the setting, the due date and the card.
"""

import calendar
import re
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.workspace_context import WorkspaceContext
from app.models.account import Account
from app.models.bill import BillPayment, CategoryReceivable
from app.models.category import Category
from app.models.payee import Payee
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.schemas.bills import (
    BillPartRead,
    BillPaymentRead,
    CategoryReceivableRead,
    CategoryReceivableWrite,
)

_ZERO = Decimal("0")
_INSTALLMENT = re.compile(r"(\d{1,3})\s*/\s*(\d{1,3})\s*$")
CARD_PAYMENT = "payment"


def _error(code: int, detail: str) -> HTTPException:
    return HTTPException(status_code=code, detail=detail)


def _month_end(day: date) -> date:
    return day.replace(day=calendar.monthrange(day.year, day.month)[1])


def _shift(day: date, months: int) -> date:
    """The same day ``months`` later, clamped to the month's last day."""
    total = day.year * 12 + day.month - 1 + months
    year, month = divmod(total, 12)
    return date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))


def _in_month(day: date, wanted: int) -> date:
    return day.replace(day=min(wanted, calendar.monthrange(day.year, day.month)[1]))


def installment_of(row: Transaction) -> tuple[Optional[int], Optional[int]]:
    """The installment a row is, from the bank's numbers or its description's "n/m"."""
    if row.installment_number and row.total_installments:
        return row.installment_number, row.total_installments
    match = _INSTALLMENT.search(row.description or "")
    if match is None:
        return None, None
    number, total = int(match.group(1)), int(match.group(2))
    if not 1 <= number <= total:
        return None, None
    return number, total


@dataclass
class _Line:
    receivable: CategoryReceivable
    due_date: date
    account_id: Optional[uuid.UUID]
    currency: str
    # Rows counted, and rows listed but left out, with why.
    counted: list[tuple[Transaction, Decimal]] = field(default_factory=list)
    left_out: list[tuple[Transaction, str]] = field(default_factory=list)
    # The month (or the card's bill) is still taking rows.
    still_open: bool = False

    @property
    def amount(self) -> Decimal:
        return sum((amount for _, amount in self.counted), _ZERO)

    @property
    def key(self) -> str:
        return f"c:{self.receivable.id}:{self.due_date.isoformat()}:{self.account_id or '-'}"


def _due(receivable: CategoryReceivable, paid_on: date, on_card: bool) -> tuple[date, bool]:
    """The line's due date for a row paid on ``paid_on``, and whether the line is per card."""
    shifted = _shift(paid_on, 1) if receivable.next_month else paid_on
    if receivable.due_day is not None:
        return _in_month(shifted, receivable.due_day), False
    if on_card:
        return shifted, True
    return _month_end(shifted), False


async def _lines(
    session: AsyncSession, workspace_id: uuid.UUID, start: date, end: date, today: date,
    only: Optional[uuid.UUID] = None,
) -> list[_Line]:
    """The lines due in ``[start, end)``, of every active setting or of ``only``."""
    conditions = [CategoryReceivable.workspace_id == workspace_id, CategoryReceivable.is_active.is_(True)]
    if only is not None:
        conditions.append(CategoryReceivable.id == only)
    receivables = (await session.execute(select(CategoryReceivable).where(*conditions))).scalars().all()
    if not receivables:
        return []
    by_category = {receivable.category_id: receivable for receivable in receivables}

    # A line due in the range holds rows paid up to a month and a half before
    # it (next month) or after it (a card's bill due early in the next month).
    paid_on = func.coalesce(Transaction.effective_date, Transaction.date)
    shared = select(BillPayment.transaction_id).where(
        BillPayment.workspace_id == workspace_id, BillPayment.transaction_id.is_not(None)
    )
    rows = (
        await session.execute(
            select(Transaction, Account.type)
            .join(Account, Account.id == Transaction.account_id)
            .where(
                Transaction.workspace_id == workspace_id,
                Transaction.category_id.in_(list(by_category)),
                Transaction.transfer_pair_id.is_(None),
                paid_on >= start - timedelta(days=46),
                paid_on < end + timedelta(days=46),
                Transaction.id.not_in(shared),
            )
        )
    ).tuples().all()
    recurring_names: dict[uuid.UUID, str] = {}
    linked = {row.recurring_transaction_id for row, _ in rows if row.recurring_transaction_id is not None}
    if linked:
        recurring_names = dict(
            (
                await session.execute(
                    select(RecurringTransaction.id, RecurringTransaction.description).where(
                        RecurringTransaction.id.in_(linked)
                    )
                )
            ).tuples().all()
        )

    lines: dict[tuple, _Line] = {}
    for row, account_type in rows:
        receivable = by_category.get(row.category_id) if row.category_id is not None else None
        if receivable is None:
            continue
        on_card = account_type == "credit_card"
        if row.type == "credit" and (not on_card or row.card_credit_kind == CARD_PAYMENT):
            continue  # Money coming in, not a refund.
        row_paid_on = row.effective_date or row.date
        due, per_card = _due(receivable, row_paid_on, on_card)
        if not start <= due < end:
            continue
        account_id = row.account_id if per_card else None
        currency = row.currency.upper()
        key = (receivable.id, due, account_id, currency)
        line = lines.get(key)
        if line is None:
            line = lines[key] = _Line(receivable, due, account_id, currency)
        if row.recurring_transaction_id is not None:
            name = recurring_names.get(row.recurring_transaction_id, "")
            line.left_out.append((row, name))
            continue
        amount = abs(row.amount)
        line.counted.append((row, amount if row.type == "debit" else -amount))
        if row.status == "pending":
            line.still_open = True
    for line in lines.values():
        # A month not over yet still takes rows; a card's bill, while it has pending ones.
        if line.account_id is None:
            paid_month_end = _month_end(_shift(line.due_date, -1) if line.receivable.next_month else line.due_date)
            if today <= paid_month_end:
                line.still_open = True
    return [line for line in lines.values() if line.amount > 0 or line.left_out]


async def bills(session: AsyncSession, workspace_id: uuid.UUID, start: date, end: date, today: date) -> list:
    """The lines due in ``[start, end)``, as the bills page's entries (``bill_service._Entry``)."""
    from app.services.bill_service import _Entry, _recorded_payments

    lines = [line for line in await _lines(session, workspace_id, start, end, today) if line.amount > 0]
    if not lines:
        return []
    names = dict(
        (
            await session.execute(
                select(Category.id, Category.name).where(
                    Category.id.in_({line.receivable.category_id for line in lines})
                )
            )
        ).tuples().all()
    )
    cards = {line.account_id for line in lines if line.account_id is not None}
    card_names: dict[uuid.UUID, str] = {}
    if cards:
        card_names = {
            account.id: account.shown_name
            for account in (await session.execute(select(Account).where(Account.id.in_(cards)))).scalars()
        }
    recorded: dict[tuple, list[BillPaymentRead]] = defaultdict(list)
    for payment, read in await _recorded_payments(
        session,
        workspace_id,
        today,
        BillPayment.category_receivable_id.in_({line.receivable.id for line in lines}),
        BillPayment.due_date >= start,
        BillPayment.due_date < end,
    ):
        recorded[(payment.category_receivable_id, payment.due_date, payment.receivable_account_id)].append(read)
    entries = []
    for line in lines:
        entry = _Entry(
            key=line.key,
            source="category",
            description=names.get(line.receivable.category_id, ""),
            direction="receive",
            due_date=line.due_date,
            amount=line.amount,
            currency=line.currency,
            payee_id=line.receivable.payee_id,
            responsible_user_id=line.receivable.responsible_user_id,
            account_id=line.account_id,
            category_id=line.receivable.category_id,
            payments=recorded.get((line.receivable.id, line.due_date, line.account_id), []),
            receivable_id=line.receivable.id,
            card_name=card_names.get(line.account_id) if line.account_id is not None else None,
            period_open=line.still_open,
            parts=_parts(line),
        )
        entries.append(entry)
    return entries


def _parts(line: _Line) -> list[BillPartRead]:
    parts = []
    for row, amount in line.counted:
        number, total = installment_of(row)
        parts.append(BillPartRead(
            transaction_id=row.id, date=row.date, description=row.description, amount=amount,
            account_id=row.account_id, pending=row.status == "pending",
            installment_number=number, installment_total=total,
        ))
    for row, name in line.left_out:
        number, total = installment_of(row)
        parts.append(BillPartRead(
            transaction_id=row.id, date=row.date, description=row.description,
            amount=abs(row.amount) if row.type == "debit" else -abs(row.amount),
            account_id=row.account_id, pending=row.status == "pending",
            installment_number=number, installment_total=total,
            left_out="recurring", left_out_name=name or None,
        ))
    parts.sort(key=lambda part: (part.left_out is not None, part.date, part.description.lower()))
    return parts


async def owed(
    session: AsyncSession, workspace_id: uuid.UUID, receivable_id: uuid.UUID, due_date: date,
    account_id: Optional[uuid.UUID], today: date,
) -> tuple[Decimal, str]:
    """A line's amount and currency, or 404 when no such line is due."""
    for line in await _lines(session, workspace_id, due_date, due_date + timedelta(days=1), today, only=receivable_id):
        if line.account_id == account_id and line.amount > 0:
            return line.amount, line.currency
    raise _error(status.HTTP_404_NOT_FOUND, "bill_not_found")


# --- The setting ------------------------------------------------------------


def _read(receivable: CategoryReceivable) -> CategoryReceivableRead:
    return CategoryReceivableRead(
        category_id=receivable.category_id,
        payee_id=receivable.payee_id,
        responsible_user_id=receivable.responsible_user_id,
        next_month=receivable.next_month,
        due_day=receivable.due_day,
        is_active=receivable.is_active,
    )


async def list_settings(session: AsyncSession, ctx: WorkspaceContext) -> list[CategoryReceivableRead]:
    rows = (
        await session.execute(select(CategoryReceivable).where(CategoryReceivable.workspace_id == ctx.id))
    ).scalars().all()
    return [_read(row) for row in rows]


async def set_setting(
    session: AsyncSession, ctx: WorkspaceContext, category_id: uuid.UUID, data: CategoryReceivableWrite
) -> CategoryReceivableRead:
    found = await session.scalar(
        select(Category.id).where(Category.id == category_id, Category.workspace_id == ctx.id)
    )
    if found is None:
        raise _error(status.HTTP_404_NOT_FOUND, "bill_category_not_found")
    if data.payee_id is not None:
        payee = await session.scalar(
            select(Payee.id).where(Payee.id == data.payee_id, Payee.workspace_id == ctx.id)
        )
        if payee is None:
            raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "bill_payee_not_found")
    from app.services.bill_service import _check_member

    await _check_member(session, ctx.id, data.responsible_user_id)
    if data.is_active and data.payee_id is None:
        raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "bill_receivable_needs_payee")
    receivable = await session.scalar(
        select(CategoryReceivable).where(
            CategoryReceivable.category_id == category_id, CategoryReceivable.workspace_id == ctx.id
        )
    )
    if receivable is None:
        receivable = CategoryReceivable(workspace_id=ctx.id, category_id=category_id)
        session.add(receivable)
    receivable.payee_id = data.payee_id
    receivable.responsible_user_id = data.responsible_user_id
    receivable.next_month = data.next_month
    receivable.due_day = data.due_day
    receivable.is_active = data.is_active
    await session.commit()
    await session.refresh(receivable)
    return _read(receivable)


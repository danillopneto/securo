"""Bills to pay and to receive (ADR F0019).

A month's bills are the occurrences of the workspace's active recurring
definitions due in it, plus the one-off bills due in it. What was paid toward
each comes from two places:

- the definition's own matching: a transaction linked to it
  (`recurring_transaction_id`) and already paid, attributed to the nearest
  occurrence in the same reach the matching uses. Whatever its amount, it pays
  that occurrence in full: a bill whose amount varies is still paid;
- payments recorded here, by hand or as shares of a transaction.

A transaction the bank reports as still to happen (pending and announced
before its day, such as a scheduled debit) makes its share *scheduled*, not
paid: a bill covered that way reads "scheduled" until the bank posts it.

Nothing here creates, changes or deletes a transaction. A recurring
definition is changed in one way only: a series numbered with a total ends on
its last installment (`bill_installments`).
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional, cast
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import get_workspace_timezone, today_in
from app.core.workspace_context import WorkspaceContext
from app.models.account import Account
from app.models.bill import Bill, BillDetail, BillPayment, BillSkip
from app.models.category import Category
from app.models.payee import Payee
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.schemas.bills import (
    BillCandidate,
    BillDetailWrite,
    BillPartRead,
    BillDirection,
    BillPaymentRead,
    BillPaymentWrite,
    BillPerson,
    BillRead,
    BillSkipWrite,
    BillSource,
    BillsRead,
    BillStatus,
    BillTarget,
    BillTotals,
    BillWrite,
)
from app.services import bill_card_service, bill_installments, category_receivable_service, recurring_match_service
from app.services.recurring_transaction_service import (
    MAX_EFFECTIVE_SHIFT_DAYS,
    _advance_months,
    _schedule_anchor,
    get_occurrences_in_range,
    late_window_for,
    occurrence_rules,
)
from app.services.workspace_service import list_members

#: How far back an unpaid bill still shows as overdue on the current month.
OVERDUE_LOOKBACK_DAYS = 62
#: How far from a bill's due date a transaction is offered to pay it.
CANDIDATE_REACH_DAYS = 31
_ZERO = Decimal("0")


def _error(code: int, detail: str) -> HTTPException:
    return HTTPException(status_code=code, detail=detail)


async def workspace_today(session: AsyncSession, workspace_id: uuid.UUID) -> date:
    return today_in(await get_workspace_timezone(session, workspace_id))


# --- Reading ----------------------------------------------------------------


@dataclass
class _Entry:
    """One bill while the list is put together."""

    key: str
    source: BillSource
    description: str
    direction: BillDirection
    due_date: date
    amount: Decimal
    currency: str
    recurring_id: Optional[uuid.UUID] = None
    bill_id: Optional[uuid.UUID] = None
    payee_id: Optional[uuid.UUID] = None
    responsible_user_id: Optional[uuid.UUID] = None
    account_id: Optional[uuid.UUID] = None
    category_id: Optional[uuid.UUID] = None
    notes: Optional[str] = None
    skipped: bool = False
    installment_number: Optional[int] = None
    installment_total: Optional[int] = None
    on_card: Optional[str] = None
    payments: list[BillPaymentRead] = field(default_factory=list)
    receivable_id: Optional[uuid.UUID] = None
    card_name: Optional[str] = None
    period_open: bool = False
    parts: list[BillPartRead] = field(default_factory=list)

    def read(self, today: date) -> BillRead:
        done = [p for p in self.payments if not p.scheduled]
        covered = sum((p.amount for p in self.payments), _ZERO)
        paid = sum((p.amount for p in done), _ZERO)
        state: BillStatus
        if self.skipped:
            state = "skipped"
        elif any(p.automatic for p in done) or paid >= self.amount:
            state = "paid"
        elif any(p.automatic for p in self.payments) or covered >= self.amount:
            state = "scheduled"
        elif covered > 0:
            state = "partial"
        else:
            state = "open"
        remaining = max(self.amount - covered, _ZERO) if state in ("open", "partial") else _ZERO
        return BillRead(
            key=self.key,
            source=self.source,
            recurring_id=self.recurring_id,
            bill_id=self.bill_id,
            description=self.description,
            payee_id=self.payee_id,
            direction=self.direction,
            due_date=self.due_date,
            amount=self.amount,
            currency=self.currency,
            paid_amount=paid,
            remaining=remaining,
            status=state,
            # Charged on a card, it is paid with the card's bill.
            overdue=state in ("open", "partial") and self.due_date < today and self.on_card is None,
            responsible_user_id=self.responsible_user_id,
            account_id=self.account_id,
            category_id=self.category_id,
            notes=self.notes,
            installment_number=self.installment_number,
            installment_total=self.installment_total if self.installment_number is not None else None,
            on_card=self.on_card,
            receivable_id=self.receivable_id,
            card_name=self.card_name,
            period_open=self.period_open,
            parts=self.parts,
            payments=sorted(self.payments, key=lambda p: (p.paid_on, str(p.id))),
        )


def _occurrences(rec: RecurringTransaction, start: date, end: date) -> list[date]:
    """The definition's due dates in ``[start, end)``, as the schedule shifts them."""
    return get_occurrences_in_range(
        start=_schedule_anchor(rec),
        frequency=rec.frequency,
        end_date=rec.end_date,
        range_start=start,
        range_end=end,
        intended_day=rec.day_of_month or rec.start_date.day,
        **occurrence_rules(rec),
    )


def is_scheduled(
    *,
    status: Optional[str],
    day: Optional[date],
    source: Optional[str],
    created_at: Optional[datetime],
    account_type: Optional[str],
    today: date,
    zone: ZoneInfo,
) -> bool:
    """A transaction the bank has yet to carry out.

    Pending and dated after today; or, once its day came, a synced one that
    arrived before that day: the bank announced it and has not posted it yet.
    A pending row that arrived on its day or later already happened, and so
    did a card's purchase. The same rule as `frontend/src/lib/bank-scheduled.ts`.
    """
    if status != "pending" or day is None:
        return False
    if day > today:
        return True
    if source != "sync" or account_type == "credit_card" or created_at is None:
        return False
    # SQLite hands the stored UTC time back without its zone.
    arrived = created_at if created_at.tzinfo is not None else created_at.replace(tzinfo=timezone.utc)
    return arrived.astimezone(zone).date() < day


async def _recorded_payments(
    session: AsyncSession, workspace_id: uuid.UUID, today: date, *conditions
) -> list[tuple[BillPayment, BillPaymentRead]]:
    zone = await get_workspace_timezone(session, workspace_id)
    rows = await session.execute(
        select(
            BillPayment, Transaction.description, Transaction.status, Transaction.date,
            Transaction.source, Transaction.created_at, Account.type,
        )
        .outerjoin(Transaction, BillPayment.transaction_id == Transaction.id)
        .outerjoin(Account, Transaction.account_id == Account.id)
        .where(BillPayment.workspace_id == workspace_id, *conditions)
    )
    return [
        (payment, _payment_read(payment, description, is_scheduled(
            status=tx_status, day=tx_date, source=source, created_at=created_at,
            account_type=account_type, today=today, zone=zone,
        )))
        for payment, description, tx_status, tx_date, source, created_at, account_type in rows.all()
    ]


def _payment_read(payment: BillPayment, description: Optional[str], scheduled: bool = False) -> BillPaymentRead:
    return BillPaymentRead(
        id=payment.id,
        amount=payment.amount,
        paid_on=payment.paid_on,
        transaction_id=payment.transaction_id,
        transaction_description=description,
        scheduled=scheduled,
    )


async def _recurring_entries(
    session: AsyncSession, workspace_id: uuid.UUID, start: date, end: date, today: date
) -> list[_Entry]:
    """The occurrences due in ``[start, end)`` of the active definitions."""
    rows = (
        await session.execute(
            select(RecurringTransaction, Account)
            .outerjoin(Account, RecurringTransaction.account_id == Account.id)
            .where(
                RecurringTransaction.workspace_id == workspace_id,
                RecurringTransaction.is_active.is_(True),
                RecurringTransaction.start_date < end + timedelta(days=MAX_EFFECTIVE_SHIFT_DAYS),
                or_(RecurringTransaction.end_date.is_(None), RecurringTransaction.end_date >= start - timedelta(days=MAX_EFFECTIVE_SHIFT_DAYS)),
                or_(Account.id.is_(None), Account.is_closed.is_(False)),
            )
        )
    ).tuples().all()
    recs = [rec for rec, _ in rows]
    cards = {rec.id: account.shown_name for rec, account in rows if account is not None and account.type == "credit_card"}
    if not recs:
        return []
    ids = [rec.id for rec in recs]

    # Each definition's reach, as its own matching links a charge.
    rule_reach = {
        frequency: await recurring_match_service.occurrence_reach(session, workspace_id, frequency)
        for frequency in {rec.frequency for rec in recs}
    }
    reach = {
        rec.id: (rule_reach[rec.frequency][0], late_window_for(rec, rule_reach[rec.frequency][1]))
        for rec in recs
    }
    widest = max(before + after for before, after in reach.values())

    details = {
        row.recurring_transaction_id: row
        for row in (
            await session.execute(select(BillDetail).where(BillDetail.recurring_transaction_id.in_(ids)))
        ).scalars()
    }
    skips = {
        (row.recurring_transaction_id, row.due_date)
        for row in (
            await session.execute(
                select(BillSkip).where(
                    BillSkip.recurring_transaction_id.in_(ids),
                    BillSkip.due_date >= start,
                    BillSkip.due_date < end,
                )
            )
        ).scalars()
    }
    # A numbered series counts from its anchor, so it needs every skip.
    numbered = [rec_id for rec_id, detail in details.items() if bill_installments.has_plan(detail)]
    series_skips: dict[uuid.UUID, set[date]] = defaultdict(set)
    if numbered:
        for rec_id, day in (
            await session.execute(
                select(BillSkip.recurring_transaction_id, BillSkip.due_date).where(
                    BillSkip.recurring_transaction_id.in_(numbered)
                )
            )
        ).tuples():
            series_skips[rec_id].add(day)
    recorded: dict[tuple[uuid.UUID, date], list[BillPaymentRead]] = defaultdict(list)
    for payment, read in await _recorded_payments(
        session,
        workspace_id,
        today,
        BillPayment.recurring_transaction_id.in_(ids),
        BillPayment.due_date >= start,
        BillPayment.due_date < end,
    ):
        assert payment.recurring_transaction_id is not None and payment.due_date is not None
        recorded[(payment.recurring_transaction_id, payment.due_date)].append(read)

    # Charges the definitions' own matching linked and that are paid. One
    # already shared out here is left to those shares, so it counts once.
    shared = select(BillPayment.transaction_id).where(
        BillPayment.workspace_id == workspace_id, BillPayment.transaction_id.is_not(None)
    )
    zone = await get_workspace_timezone(session, workspace_id)
    linked = (
        await session.execute(
            select(Transaction, Account.type)
            .join(Account, Transaction.account_id == Account.id)
            .where(
                Transaction.workspace_id == workspace_id,
                Transaction.recurring_transaction_id.in_(ids),
                Transaction.is_paid.is_(True),
                Transaction.date >= start - timedelta(days=2 * widest),
                Transaction.date < end + timedelta(days=2 * widest),
                Transaction.id.not_in(shared),
            )
        )
    ).tuples().all()
    charges: dict[uuid.UUID, list[tuple[Transaction, str]]] = defaultdict(list)
    for charge, account_type in linked:
        assert charge.recurring_transaction_id is not None
        charges[charge.recurring_transaction_id].append((charge, account_type))

    entries: list[_Entry] = []
    for rec in recs:
        before, after = reach[rec.id]
        # The occurrences around the range take their own charges first.
        around = _occurrences(rec, start - timedelta(days=widest), end + timedelta(days=widest))
        automatic: dict[date, list[BillPaymentRead]] = defaultdict(list)
        for charge, account_type in charges.get(rec.id, []):
            fits = [
                day for day in around
                if day - timedelta(days=before) <= charge.date <= day + timedelta(days=after)
            ]
            if not fits:
                continue
            nearest = min(fits, key=lambda day: (abs((charge.date - day).days), day))
            automatic[nearest].append(
                BillPaymentRead(
                    amount=abs(charge.amount),
                    paid_on=charge.date,
                    transaction_id=charge.id,
                    transaction_description=charge.description,
                    automatic=True,
                    scheduled=is_scheduled(
                        status=charge.status, day=charge.date, source=charge.source,
                        created_at=charge.created_at, account_type=account_type, today=today, zone=zone,
                    ),
                )
            )
        detail = details.get(rec.id)
        numbers: dict[date, int] = {}
        if detail is not None and bill_installments.has_plan(detail):
            numbers = bill_installments.numbers(rec, detail, series_skips[rec.id], end)
        for day in around:
            if not start <= day < end:
                continue
            entries.append(
                _Entry(
                    key=f"r:{rec.id}:{day.isoformat()}",
                    source="recurring",
                    recurring_id=rec.id,
                    description=rec.description,
                    direction="receive" if rec.type == "credit" else "pay",
                    due_date=day,
                    amount=abs(rec.amount),
                    currency=rec.currency,
                    payee_id=detail.payee_id if detail else None,
                    responsible_user_id=detail.responsible_user_id if detail else None,
                    account_id=rec.account_id,
                    category_id=rec.category_id,
                    skipped=(rec.id, day) in skips,
                    installment_number=numbers.get(day),
                    installment_total=detail.installment_total if detail else None,
                    on_card=cards.get(rec.id),
                    payments=automatic.get(day, []) + recorded.get((rec.id, day), []),
                )
            )
    return entries


async def _one_off_entries(
    session: AsyncSession, workspace_id: uuid.UUID, start: date, end: date, today: date
) -> list[_Entry]:
    bills = (
        await session.execute(
            select(Bill).where(Bill.workspace_id == workspace_id, Bill.due_date >= start, Bill.due_date < end)
        )
    ).scalars().all()
    recorded: dict[uuid.UUID, list[BillPaymentRead]] = defaultdict(list)
    if bills:
        for payment, read in await _recorded_payments(
            session, workspace_id, today, BillPayment.bill_id.in_([bill.id for bill in bills])
        ):
            assert payment.bill_id is not None
            recorded[payment.bill_id].append(read)
    return [
        _Entry(
            key=f"b:{bill.id}",
            source="one_off",
            bill_id=bill.id,
            description=bill.description,
            direction=cast(BillDirection, bill.direction),
            due_date=bill.due_date,
            amount=bill.amount,
            currency=bill.currency,
            payee_id=bill.payee_id,
            responsible_user_id=bill.responsible_user_id,
            account_id=bill.account_id,
            category_id=bill.category_id,
            notes=bill.notes,
            payments=recorded.get(bill.id, []),
        )
        for bill in bills
    ]


async def bills_between(
    session: AsyncSession, workspace_id: uuid.UUID, start: date, end: date, today: date
) -> list[BillRead]:
    entries = await _recurring_entries(session, workspace_id, start, end, today)
    entries += await _one_off_entries(session, workspace_id, start, end, today)
    entries += await category_receivable_service.bills(session, workspace_id, start, end, today)
    items = [entry.read(today) for entry in entries]
    items += await bill_card_service.card_bills(session, workspace_id, start, end, today)
    payee_ids = {item.payee_id for item in items if item.payee_id is not None}
    if payee_ids:
        names = dict(
            (
                await session.execute(
                    select(Payee.id, Payee.name).where(Payee.id.in_(payee_ids), Payee.workspace_id == workspace_id)
                )
            ).tuples().all()
        )
        for item in items:
            if item.payee_id is not None:
                item.payee_name = names.get(item.payee_id)
    return items


async def _people(session: AsyncSession, workspace_id: uuid.UUID) -> list[BillPerson]:
    return [
        BillPerson(
            user_id=user.id,
            name=(user.preferences or {}).get("display_name") or user.email.split("@")[0],
        )
        for _, user in await list_members(session, workspace_id)
    ]


async def list_bills(
    session: AsyncSession, ctx: WorkspaceContext, month: Optional[date], mine: bool
) -> BillsRead:
    """The month's bills; on the current month, also those still owed from the two before."""
    today = await workspace_today(session, ctx.id)
    month_start = (month or today).replace(day=1)
    month_end = _advance_months(month_start, 1, 1)
    current = month_start <= today < month_end
    start = month_start - timedelta(days=OVERDUE_LOOKBACK_DAYS) if current else month_start
    items = [
        item for item in await bills_between(session, ctx.id, start, month_end, today)
        if item.due_date >= month_start or item.overdue
    ]
    if mine:
        items = [item for item in items if item.responsible_user_id == ctx.user_id]
    items.sort(key=lambda item: (not item.overdue, item.due_date, item.description.lower(), item.key))

    totals: dict[str, dict[str, Decimal]] = {}
    for item in items:
        # A bill charged on a card is in the card's bill already.
        if item.due_date < month_start or item.status == "skipped" or item.on_card is not None:
            continue
        bucket = totals.setdefault(
            item.currency, {"to_pay": _ZERO, "paid": _ZERO, "to_receive": _ZERO, "received": _ZERO}
        )
        settled = item.amount if item.status == "paid" else item.paid_amount
        if item.direction == "pay":
            bucket["to_pay"] += item.amount
            bucket["paid"] += settled
        else:
            bucket["to_receive"] += item.amount
            bucket["received"] += settled
    return BillsRead(
        month=month_start,
        items=items,
        totals=[BillTotals(currency=currency, **values) for currency, values in sorted(totals.items())],
        overdue_count=sum(1 for item in items if item.overdue),
        people=await _people(session, ctx.id),
    )


async def due_today(session: AsyncSession, workspace_id: uuid.UUID) -> list[BillRead]:
    """What is due today and not yet paid, for the notification."""
    today = await workspace_today(session, workspace_id)
    return [
        item for item in await bills_between(session, workspace_id, today, today + timedelta(days=1), today)
        # A card's bill is not told here yet (ADR F0024).
        if item.status in ("open", "partial") and item.on_card is None and item.source != "card"
    ]


# --- Checks -----------------------------------------------------------------


async def _check_member(session: AsyncSession, workspace_id: uuid.UUID, user_id: Optional[uuid.UUID]) -> None:
    if user_id is None:
        return
    if all(user.id != user_id for _, user in await list_members(session, workspace_id)):
        raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "bill_responsible_not_member")


async def _check_payee(session: AsyncSession, workspace_id: uuid.UUID, payee_id: Optional[uuid.UUID]) -> None:
    if payee_id is None:
        return
    found = await session.scalar(select(Payee.id).where(Payee.id == payee_id, Payee.workspace_id == workspace_id))
    if found is None:
        raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "bill_payee_not_found")


async def _check_refs(session: AsyncSession, workspace_id: uuid.UUID, data: BillWrite) -> None:
    if data.account_id is not None:
        found = await session.scalar(
            select(Account.id).where(Account.id == data.account_id, Account.workspace_id == workspace_id)
        )
        if found is None:
            raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "bill_account_not_found")
    if data.category_id is not None:
        found = await session.scalar(
            select(Category.id).where(Category.id == data.category_id, Category.workspace_id == workspace_id)
        )
        if found is None:
            raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "bill_category_not_found")
    await _check_payee(session, workspace_id, data.payee_id)
    await _check_member(session, workspace_id, data.responsible_user_id)


async def _recurring(session: AsyncSession, workspace_id: uuid.UUID, recurring_id: uuid.UUID) -> RecurringTransaction:
    rec = await session.scalar(
        select(RecurringTransaction).where(
            RecurringTransaction.id == recurring_id, RecurringTransaction.workspace_id == workspace_id
        )
    )
    if rec is None:
        raise _error(status.HTTP_404_NOT_FOUND, "bill_not_found")
    return rec


def _check_occurrence(rec: RecurringTransaction, due_date: date) -> None:
    if due_date not in _occurrences(rec, due_date, due_date + timedelta(days=1)):
        raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "bill_not_an_occurrence")


async def _bill(session: AsyncSession, workspace_id: uuid.UUID, bill_id: uuid.UUID) -> Bill:
    bill = await session.scalar(select(Bill).where(Bill.id == bill_id, Bill.workspace_id == workspace_id))
    if bill is None:
        raise _error(status.HTTP_404_NOT_FOUND, "bill_not_found")
    return bill


# --- One-off bills ----------------------------------------------------------


async def create_bill(session: AsyncSession, ctx: WorkspaceContext, data: BillWrite) -> Bill:
    await _check_refs(session, ctx.id, data)
    bill = Bill(workspace_id=ctx.id, created_by_user_id=ctx.user_id, **data.model_dump())
    session.add(bill)
    await session.commit()
    await session.refresh(bill)
    return bill


async def update_bill(session: AsyncSession, ctx: WorkspaceContext, bill_id: uuid.UUID, data: BillWrite) -> Bill:
    bill = await _bill(session, ctx.id, bill_id)
    await _check_refs(session, ctx.id, data)
    for name, value in data.model_dump().items():
        setattr(bill, name, value)
    await session.commit()
    await session.refresh(bill)
    return bill


async def delete_bill(session: AsyncSession, ctx: WorkspaceContext, bill_id: uuid.UUID) -> None:
    bill = await _bill(session, ctx.id, bill_id)
    await session.execute(delete(BillPayment).where(BillPayment.bill_id == bill.id))
    await session.delete(bill)
    await session.commit()


# --- What a recurring definition adds ---------------------------------------


async def set_detail(
    session: AsyncSession, ctx: WorkspaceContext, recurring_id: uuid.UUID, data: BillDetailWrite
) -> BillDetail:
    rec = await _recurring(session, ctx.id, recurring_id)
    await _check_payee(session, ctx.id, data.payee_id)
    await _check_member(session, ctx.id, data.responsible_user_id)
    detail = await session.scalar(select(BillDetail).where(BillDetail.recurring_transaction_id == rec.id))
    if detail is None:
        detail = BillDetail(recurring_transaction_id=rec.id, workspace_id=ctx.id)
        session.add(detail)
    detail.payee_id = data.payee_id
    detail.responsible_user_id = data.responsible_user_id
    plan = data.installment
    if plan is None:
        detail.installment_anchor_date = None
        detail.installment_anchor_number = None
        detail.installment_total = None
    else:
        _check_occurrence(rec, plan.due_date)
        skipped = await _skipped(session, rec.id)
        if plan.due_date in skipped:
            raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "bill_installment_skipped")
        detail.installment_anchor_date = plan.due_date
        detail.installment_anchor_number = plan.number
        detail.installment_total = plan.total
        _end_series(rec, detail, skipped)
    await session.commit()
    return detail


async def _skipped(session: AsyncSession, recurring_id: uuid.UUID) -> set[date]:
    return set(
        (
            await session.execute(select(BillSkip.due_date).where(BillSkip.recurring_transaction_id == recurring_id))
        ).scalars()
    )


def _end_series(rec: RecurringTransaction, detail: BillDetail, skipped: set[date]) -> None:
    """A numbered series with a total ends on its last installment."""
    last = bill_installments.last_nominal(rec, detail, skipped)
    if last is not None:
        rec.end_date = last


async def _refresh_end(session: AsyncSession, rec: RecurringTransaction) -> None:
    """After a skip or its undoing, the last installment may have moved."""
    detail = await session.scalar(select(BillDetail).where(BillDetail.recurring_transaction_id == rec.id))
    if bill_installments.has_plan(detail) and detail is not None and detail.installment_total is not None:
        _end_series(rec, detail, await _skipped(session, rec.id))


async def skip(session: AsyncSession, ctx: WorkspaceContext, data: BillSkipWrite) -> None:
    rec = await _recurring(session, ctx.id, data.recurring_id)
    _check_occurrence(rec, data.due_date)
    exists = await session.scalar(
        select(BillSkip.id).where(
            BillSkip.recurring_transaction_id == rec.id, BillSkip.due_date == data.due_date
        )
    )
    if exists is None:
        session.add(BillSkip(workspace_id=ctx.id, recurring_transaction_id=rec.id, due_date=data.due_date))
        await session.flush()
        await _refresh_end(session, rec)
        await session.commit()


async def unskip(session: AsyncSession, ctx: WorkspaceContext, recurring_id: uuid.UUID, due_date: date) -> None:
    await session.execute(
        delete(BillSkip).where(
            BillSkip.workspace_id == ctx.id,
            BillSkip.recurring_transaction_id == recurring_id,
            BillSkip.due_date == due_date,
        )
    )
    rec = await session.scalar(
        select(RecurringTransaction).where(
            RecurringTransaction.id == recurring_id, RecurringTransaction.workspace_id == ctx.id
        )
    )
    if rec is not None:
        await _refresh_end(session, rec)
    await session.commit()


# --- Payments ---------------------------------------------------------------


async def _owed(session: AsyncSession, workspace_id: uuid.UUID, target: BillTarget) -> tuple[Decimal, str, dict]:
    """What the target bill is for, its currency, and the columns that name it."""
    if target.bill_id is not None:
        bill = await _bill(session, workspace_id, target.bill_id)
        paid = await session.scalar(
            select(func.coalesce(func.sum(BillPayment.amount), 0)).where(BillPayment.bill_id == bill.id)
        )
        return bill.amount - Decimal(paid or 0), bill.currency, {"bill_id": bill.id}
    if target.receivable_id is not None:
        assert target.due_date is not None
        amount, currency = await category_receivable_service.owed(
            session, workspace_id, target.receivable_id, target.due_date, target.account_id,
            await workspace_today(session, workspace_id),
        )
        account = (
            BillPayment.receivable_account_id.is_(None)
            if target.account_id is None
            else BillPayment.receivable_account_id == target.account_id
        )
        paid = await session.scalar(
            select(func.coalesce(func.sum(BillPayment.amount), 0)).where(
                BillPayment.category_receivable_id == target.receivable_id,
                BillPayment.due_date == target.due_date,
                account,
            )
        )
        columns = {
            "category_receivable_id": target.receivable_id,
            "due_date": target.due_date,
            "receivable_account_id": target.account_id,
        }
        return amount - Decimal(paid or 0), currency, columns
    assert target.recurring_id is not None and target.due_date is not None
    rec = await _recurring(session, workspace_id, target.recurring_id)
    _check_occurrence(rec, target.due_date)
    paid = await session.scalar(
        select(func.coalesce(func.sum(BillPayment.amount), 0)).where(
            BillPayment.recurring_transaction_id == rec.id, BillPayment.due_date == target.due_date
        )
    )
    columns = {"recurring_transaction_id": rec.id, "due_date": target.due_date}
    return abs(rec.amount) - Decimal(paid or 0), rec.currency, columns


async def _allocated(session: AsyncSession, transaction_id: uuid.UUID) -> Decimal:
    total = await session.scalar(
        select(func.coalesce(func.sum(BillPayment.amount), 0)).where(BillPayment.transaction_id == transaction_id)
    )
    return Decimal(total or 0)


async def pay(session: AsyncSession, ctx: WorkspaceContext, data: BillPaymentWrite) -> list[BillPaymentRead]:
    """Record payments; with a transaction, each allocation is a share of it."""
    transaction = None
    if data.transaction_id is not None:
        transaction = await session.scalar(
            select(Transaction).where(Transaction.id == data.transaction_id, Transaction.workspace_id == ctx.id)
        )
        if transaction is None:
            raise _error(status.HTTP_404_NOT_FOUND, "bill_transaction_not_found")
    paid_on = transaction.date if transaction is not None else data.paid_on or await workspace_today(session, ctx.id)

    rows: list[BillPayment] = []
    seen: set[tuple] = set()
    for allocation in data.allocations:
        name = (allocation.bill_id, allocation.recurring_id, allocation.receivable_id, allocation.due_date, allocation.account_id)
        if name in seen:
            raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "bill_named_twice")
        seen.add(name)
        owed, currency, columns = await _owed(session, ctx.id, allocation)
        amount = allocation.amount if allocation.amount is not None else owed
        if amount <= 0:
            raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "bill_already_paid")
        if transaction is not None and transaction.currency.upper() != currency.upper():
            raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "bill_currency_mismatch")
        rows.append(
            BillPayment(
                workspace_id=ctx.id,
                transaction_id=transaction.id if transaction is not None else None,
                amount=amount,
                paid_on=paid_on,
                created_by_user_id=ctx.user_id,
                **columns,
            )
        )
    if transaction is not None:
        free = abs(transaction.amount) - await _allocated(session, transaction.id)
        if sum((row.amount for row in rows), _ZERO) > free:
            raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "bill_over_allocated")
    session.add_all(rows)
    await session.commit()
    description = transaction.description if transaction is not None else None
    scheduled = transaction is not None and is_scheduled(
        status=transaction.status, day=transaction.date, source=transaction.source,
        created_at=transaction.created_at,
        account_type=await session.scalar(select(Account.type).where(Account.id == transaction.account_id)),
        today=await workspace_today(session, ctx.id),
        zone=await get_workspace_timezone(session, ctx.id),
    )
    return [_payment_read(row, description, scheduled) for row in rows]


async def remove_payment(session: AsyncSession, ctx: WorkspaceContext, payment_id: uuid.UUID) -> None:
    result = await session.execute(
        delete(BillPayment).where(BillPayment.id == payment_id, BillPayment.workspace_id == ctx.id)
    )
    if not getattr(result, "rowcount", 0):
        raise _error(status.HTTP_404_NOT_FOUND, "bill_payment_not_found")
    await session.commit()


async def candidates(
    session: AsyncSession,
    ctx: WorkspaceContext,
    direction: str,
    around: date,
    query: Optional[str] = None,
) -> list[BillCandidate]:
    """Transactions near a due date, in the bill's direction, with money still free to share.

    One the recurring matching already linked is left out: it pays its own
    occurrence.
    """
    reach = timedelta(days=CANDIDATE_REACH_DAYS)
    allocated = (
        select(BillPayment.transaction_id, func.sum(BillPayment.amount).label("allocated"))
        .where(BillPayment.workspace_id == ctx.id, BillPayment.transaction_id.is_not(None))
        .group_by(BillPayment.transaction_id)
        .subquery()
    )
    conditions = [
        Transaction.workspace_id == ctx.id,
        Transaction.type == ("credit" if direction == "receive" else "debit"),
        Transaction.date >= around - reach,
        Transaction.date <= around + reach,
        Transaction.recurring_transaction_id.is_(None),
    ]
    if query and query.strip():
        conditions.append(Transaction.description.ilike(f"%{query.strip()}%", escape="\\"))
    rows = (
        await session.execute(
            select(Transaction, allocated.c.allocated)
            .outerjoin(allocated, allocated.c.transaction_id == Transaction.id)
            .where(*conditions)
        )
    ).all()
    found = []
    for transaction, used in rows:
        free = abs(transaction.amount) - Decimal(used or 0)
        if free <= 0:
            continue
        found.append(
            BillCandidate(
                id=transaction.id,
                date=transaction.date,
                description=transaction.description,
                amount=abs(transaction.amount),
                currency=transaction.currency,
                account_id=transaction.account_id,
                free=free,
            )
        )
    found.sort(key=lambda c: (abs((c.date - around).days), c.date, c.description))
    return found[:40]

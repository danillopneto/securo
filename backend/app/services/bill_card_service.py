"""Credit-card bills on the bills page (ADR F0024).

Each open credit card adds the bill that falls due in the month: what the bank
published, or, for a card with no published bills (or a cycle it has not
published yet), its charges in the cycle. Whether it was paid is read, never
recorded here: a published bill takes the card's own settlement (ADR 0085),
and a cycle read from rows is settled the same way by the payments the card
received after it closed. A cycle that has not closed yet is shown as open,
for what it holds so far.

The person who looks after the bill is the card's owner (`Account.user_id`)
while a member of the workspace. Nothing here writes.
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import and_, func, not_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.credit_card_bill import CreditCardBill
from app.models.transaction import Transaction
from app.schemas.bills import BillPaymentRead, BillRead, BillStatus
from app.services._query_filters import is_not_ignored, signed_amount_expr
from app.services.card_bill_status_service import (
    Payment,
    Settlement,
    _listed_payments,
    _payment_credits,
    _in_account_currency,
    get_bill_settlements,
    get_current_settlements,
    settle,
)
from app.services.credit_card_service import _clamp_day, close_date_for_bill, compute_effective_date
from app.services.workspace_service import list_members

_ZERO = Decimal("0")
_DAY = timedelta(days=1)
#: How far back a payment may sit from the cycles read here.
_CREDITS_LOOKBACK_DAYS = 100


def _status(settlement: Settlement) -> BillStatus:
    covered = settlement.paid_amount + settlement.pending_amount
    if settlement.status != "paid" and settlement.pending_amount > 0 and covered >= settlement.total_amount:
        return "scheduled"
    return settlement.status


def _read(
    card: Account,
    due: date,
    total: Decimal,
    currency: str,
    today: date,
    responsible: Optional[uuid.UUID],
    settlement: Optional[Settlement] = None,
) -> BillRead:
    """The card's bill due on ``due``; without a settlement, a cycle still open."""
    status: BillStatus = _status(settlement) if settlement else "open"
    paid = settlement.paid_amount if settlement else _ZERO
    payments = []
    if settlement is not None and settlement.paid_amount > 0 and settlement.last_payment_date is not None:
        payments.append(BillPaymentRead(amount=paid, paid_on=settlement.last_payment_date))
    remaining = settlement.remaining_amount if settlement else total
    return BillRead(
        key=f"c:{card.id}:{due.isoformat()}",
        source="card",
        description=card.shown_name,
        direction="pay",
        due_date=due,
        amount=total,
        currency=currency,
        paid_amount=paid,
        remaining=remaining if status in ("open", "partial") else _ZERO,
        status=status,
        overdue=settlement is not None and status in ("open", "partial") and due < today,
        card_open=settlement is None,
        responsible_user_id=responsible,
        account_id=card.id,
        payments=payments,
    )


def _by_its_own_list(bill: CreditCardBill, total: Decimal) -> Optional[Settlement]:
    """The bill settled by the payments the bank lists on it, if it lists any.

    The card's settlement places a payment by date: one made on the close day
    goes to the bill before, as for a card that closes on its due day. A bank
    that closes a week before the due date and is paid that same day lists the
    payment on the bill it paid, so that list is taken at its word.
    """
    listed = _listed_payments([bill]).get(bill.currency.upper(), [])
    if not listed:
        return None
    return settle(bill.due_date, total, bill.currency, listed, up_to_total=True)


def _paid_more(*settlements: Optional[Settlement]) -> Optional[Settlement]:
    """Of two readings of one bill, the one that finds more of it paid.

    On a tie the first wins, so the bank's own list keeps its payment date.
    """
    known = [s for s in settlements if s is not None]
    return max(known, key=lambda s: (s.paid_amount, s.pending_amount), default=None)


def _cycles(card: Account, start: date, end: date) -> list[tuple[date, date, date, date]]:
    """The card's cycles due in ``[start, end)``: (previous due, close, due, next close)."""
    close_day, due_day = card.statement_close_day, card.payment_due_day
    if not close_day or not due_day:
        return []
    found = []
    month = date(start.year, start.month, 1) - timedelta(days=62)
    while month < end + timedelta(days=31):
        close = _clamp_day(month.year, month.month, close_day)
        due = compute_effective_date(close - _DAY, close_day, due_day)
        if start <= due < end:
            previous = close_date_for_bill(close, close_day)
            following = compute_effective_date(close, close_day, due_day)
            found.append((
                compute_effective_date(previous - _DAY, close_day, due_day),
                close,
                due,
                close_date_for_bill(following, close_day),
            ))
        month = (month + timedelta(days=32)).replace(day=1)
    return found


async def _charges(
    session: AsyncSession, card: Account, after: date, until: date, payment_ids: list[uuid.UUID]
) -> Decimal:
    """Charges less refunds of the card's rows due in ``(after, until]``, as the card's page reads them."""
    signed = await session.scalar(
        select(func.coalesce(func.sum(signed_amount_expr(card.currency)), 0)).where(
            Transaction.account_id == card.id,
            Transaction.effective_date > after,
            Transaction.effective_date <= until,
            Transaction.source != "opening_balance",
            Transaction.id.not_in(payment_ids) if payment_ids else true(),
            is_not_ignored(),
            # A recurring payment the bank has not listed holds only a place.
            not_(and_(
                Transaction.source == "recurring",
                Transaction.status == "pending",
                Transaction.type == "credit",
            )),
        )
    )
    return -Decimal(str(signed)).quantize(Decimal("0.01"))


async def card_bills(
    session: AsyncSession, workspace_id: uuid.UUID, start: date, end: date, today: date
) -> list[BillRead]:
    """The workspace's credit-card bills due in ``[start, end)``."""
    cards = (
        await session.execute(
            select(Account).where(
                Account.workspace_id == workspace_id,
                Account.type == "credit_card",
                Account.is_closed.is_(False),
            )
        )
    ).scalars().all()
    if not cards:
        return []
    members = {user.id for _, user in await list_members(session, workspace_id)}
    published: dict[uuid.UUID, list[CreditCardBill]] = {card.id: [] for card in cards}
    for bill in await session.scalars(
        select(CreditCardBill).where(
            CreditCardBill.account_id.in_(published),
            CreditCardBill.due_date >= start - timedelta(days=_CREDITS_LOOKBACK_DAYS),
            CreditCardBill.due_date < end + timedelta(days=_CREDITS_LOOKBACK_DAYS),
        )
    ):
        published[bill.account_id].append(bill)
    has_bills = set(
        (
            await session.execute(
                select(CreditCardBill.account_id).where(CreditCardBill.account_id.in_(published)).distinct()
            )
        ).scalars()
    )
    by_id = {card.id: card for card in cards}
    current = await get_current_settlements(session, cards)
    credits = await _payment_credits(session, by_id, start - timedelta(days=2 * _CREDITS_LOOKBACK_DAYS))

    found: list[BillRead] = []
    for card in cards:
        responsible = card.user_id if card.user_id in members else None
        in_range = [bill for bill in published[card.id] if start <= bill.due_date < end]
        settled = await get_bill_settlements(session, card, in_range) if in_range else {}
        for bill in in_range:
            total = Decimal(bill.total_amount)
            if total <= 0:
                continue  # Nothing to pay.
            settlement = _paid_more(_by_its_own_list(bill, total), settled.get(bill.id))
            if settlement is None and bill.due_date < today:
                continue  # Past due, yet the card cannot tell what paid it.
            found.append(_read(card, bill.due_date, total, bill.currency, today, responsible, settlement))

        payment_ids = [credit.transaction_id for credit in credits.get(card.id, [])]
        payments = _in_account_currency(credits.get(card.id, []))
        for previous_due, close, due, next_close in _cycles(card, start, end):
            if any(abs((bill.due_date - due).days) <= 20 for bill in published[card.id]):
                continue  # The bank published this one.
            if card.id in has_bills and close <= today:
                continue  # Closed and not published: its total is the bank's to say.
            total = await _charges(session, card, previous_due, due, payment_ids)
            if total <= 0:
                continue
            settlement: Optional[Settlement] = None
            if close <= today:
                own = current.get(card.id)
                if own is not None and own.due_date == due:
                    settlement = own
                else:
                    settlement = settle(
                        due,
                        total,
                        card.currency,
                        [
                            Payment(p.amount, p.date, p.pending)
                            for p in payments
                            if close < p.date <= next_close
                        ],
                        up_to_total=True,
                    )
            found.append(_read(card, due, total, card.currency, today, responsible, settlement))
    return found

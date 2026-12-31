"""Credit-card bills on the bills page (ADR F0024).

Each open credit card adds the bill that falls due in the month: what the bank
published, or, for a card with no published bills (or a cycle it has not
published yet), its charges in the cycle. Whether it was paid is read, never
recorded here: a published bill takes the card's own settlement (ADR 0085),
and a cycle read from rows is settled the same way by the payments the card
received after it closed. A cycle that has not closed yet is shown as open,
for what it holds so far, plus the next installment of each purchase the
bank has not reported for it yet (ADR F0026).

A charge counts whatever its category: the bank bills a purchase in an
ignored category all the same. Only a row ignored on its own is left out.

The person who looks after the bill is the card's owner (`Account.user_id`)
while a member of the workspace. Nothing here writes.
"""

import re
import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import and_, func, not_, or_, select, true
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
            Transaction.is_ignored.is_(False),
            # The bank bills a charge in an ignored category all the same.
            or_(Transaction.type == "debit", is_not_ignored()),
            # A recurring payment the bank has not listed holds only a place.
            not_(and_(
                Transaction.source == "recurring",
                Transaction.status == "pending",
                Transaction.type == "credit",
            )),
        )
    )
    return -Decimal(str(signed)).quantize(Decimal("0.01"))


#: An installment suffix ("3/10") some banks write into the description.
_INSTALLMENT_SUFFIX = re.compile(r"\s*\d{1,3}\s*/\s*\d{1,3}\s*$")
#: How far apart two installments of one purchase may be priced.
_INSTALLMENT_TOLERANCE = Decimal("1.00")
#: The longest installment plan read, in days, to bound the query.
_INSTALLMENT_HORIZON_DAYS = 800
#: How far a bank may move a due date (a weekend, a holiday).
_DUE_DATE_SLACK_DAYS = 10


def _months(day: date) -> int:
    return day.year * 12 + day.month


def _purchase(tx: Transaction) -> tuple:
    """One purchase's installments: its date, its count and its description."""
    text = (tx.original_description or tx.description or "").lower()
    return (tx.installment_purchase_date, tx.total_installments, " ".join(_INSTALLMENT_SUFFIX.sub("", text).split()))


def _in_card_currency(tx: Transaction, card: Account) -> Optional[Decimal]:
    if tx.currency.upper() == card.currency.upper():
        return Decimal(tx.amount)
    return Decimal(tx.amount_account) if tx.amount_account is not None else None


async def _installments_to_come(
    session: AsyncSession, card: Account, until: date, today: date
) -> Decimal:
    """The installments due on ``until`` that the bank has not reported yet.

    Some banks report a purchase's next installment only once the bill that
    carries it closes, so an open cycle would miss every installment of the
    purchases made before it. Each purchase in the card's latest closed bill,
    or after it, whose installments go on past its newest row adds that row's
    amount for the installment that falls due in the cycle, unless a row for
    it is already there. A purchase whose newest row the person ignored adds
    nothing. Nothing is written: this is an estimate, replaced by the bank's
    rows when they come.
    """
    close_day, due_day = card.statement_close_day, card.payment_due_day
    if not close_day or not due_day:
        return _ZERO
    close = _clamp_day(today.year, today.month, close_day)
    if close > today:
        previous = today.replace(day=1) - _DAY
        close = _clamp_day(previous.year, previous.month, close_day)
    # The latest closed bill, give or take the bank moving its due date.
    last_closed = compute_effective_date(close - _DAY, close_day, due_day) - timedelta(days=_DUE_DATE_SLACK_DAYS)
    rows = (
        await session.scalars(
            select(Transaction).where(
                Transaction.account_id == card.id,
                Transaction.type == "debit",
                Transaction.total_installments > 1,
                Transaction.installment_number.is_not(None),
                Transaction.installment_purchase_date.is_not(None),
                Transaction.installment_purchase_date >= until - timedelta(days=_INSTALLMENT_HORIZON_DAYS),
            )
        )
    ).all()
    purchases: dict[tuple, list[Transaction]] = {}
    for tx in rows:
        purchases.setdefault(_purchase(tx), []).append(tx)

    def reported(newest: Transaction, number: int, amount: Decimal) -> bool:
        # Matched without the description, which a bank may write otherwise
        # once the row posts.
        return any(
            tx.installment_purchase_date == newest.installment_purchase_date
            and tx.total_installments == newest.total_installments
            and tx.installment_number == number
            and abs(Decimal(tx.amount) - amount) <= _INSTALLMENT_TOLERANCE
            for tx in rows
        )

    total = _ZERO
    for installments in purchases.values():
        newest = max(installments, key=lambda tx: (tx.installment_number or 0, tx.effective_date))
        if newest.installment_number is None or newest.total_installments is None:
            continue
        if newest.is_ignored or newest.effective_date < last_closed:
            continue  # Ignored, or ended or paid off before the latest bill.
        number = newest.installment_number + _months(until) - _months(newest.effective_date)
        amount = _in_card_currency(newest, card)
        if amount is None or number <= newest.installment_number or number > newest.total_installments:
            continue
        if not reported(newest, number, Decimal(newest.amount)):
            total += amount
    return total.quantize(Decimal("0.01"))


async def _open_total(
    session: AsyncSession, card: Account, previous_due: date, due: date, payment_ids: list[uuid.UUID], today: date
) -> Decimal:
    """What a cycle still open holds, and the installments to come in it."""
    return await _charges(session, card, previous_due, due, payment_ids) + await _installments_to_come(
        session, card, due, today
    )


async def open_cycle_total(
    session: AsyncSession, card: Account, close: date, today: date
) -> Optional[Decimal]:
    """The total the bills page gives the card's cycle that closes on ``close``,
    for the card's own figures to say the same (ADR F0063). ``None`` when that
    cycle is not open: a closed bill's total is the bank's."""
    if close <= today:
        return None
    cycle = next(
        (c for c in _cycles(card, close, close + timedelta(days=62)) if c[1] == close), None
    )
    if cycle is None:
        return None
    previous_due, _, due, _ = cycle
    credits = await _payment_credits(
        session, {card.id: card}, previous_due - timedelta(days=_CREDITS_LOOKBACK_DAYS)
    )
    payment_ids = [credit.transaction_id for credit in credits.get(card.id, [])]
    return await _open_total(session, card, previous_due, due, payment_ids, today)


async def installments_due(
    session: AsyncSession, card: Account, start: date, end: date, today: date, published: Optional[date]
) -> Optional[tuple[date, Decimal]]:
    """The due date and sum of the installments still to be reported for the
    card's open cycle due in ``[start, end)``. ``published`` is when its last
    published bill was due, which may be that very cycle's, moved by the bank."""
    for _, close, due, _ in _cycles(card, start, end):
        if close <= today or (published is not None and abs((published - due).days) <= 20):
            continue
        if amount := await _installments_to_come(session, card, due, today):
            return due, amount
    return None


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
            total = (
                await _open_total(session, card, previous_due, due, payment_ids, today)
                if close > today
                else await _charges(session, card, previous_due, due, payment_ids)
            )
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

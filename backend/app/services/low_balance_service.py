"""Accounts that will not cover what leaves them by tomorrow (ADR F0047).

For each account: the bills to pay from it due today or tomorrow, and the
payments of bills the bank already scheduled for tomorrow, against the balance
the account shows. Credit cards' bills are left out, as are bills charged on a
card. Nothing here is stored.
"""

import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import get_workspace_timezone
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import account_service, bill_service

#: Not before this hour where the workspace is, so a phone does not ring at midnight.
FIRST_HOUR = 8
#: How far from its bill's due date a scheduled payment is still found.
_AROUND = timedelta(days=7)
_CENT = Decimal("0.01")


@dataclass(frozen=True)
class _Due:
    name: str
    amount: Decimal
    currency: str
    day: date


@dataclass(frozen=True)
class Shortfall:
    account_id: uuid.UUID
    account_name: str
    currency: str
    balance: Decimal
    needed: Decimal
    missing: Decimal
    #: The last day of what is counted.
    until: date
    #: What has to be paid, the largest first.
    bills: list[str]


async def local_hour(session: AsyncSession, workspace_id: uuid.UUID) -> int:
    return datetime.now(await get_workspace_timezone(session, workspace_id)).hour


async def _dues(session: AsyncSession, workspace_id: uuid.UUID, today: date) -> dict[uuid.UUID, list[_Due]]:
    """What leaves each account by tomorrow."""
    tomorrow = today + timedelta(days=1)
    bills = [
        bill
        for bill in await bill_service.bills_between(session, workspace_id, today - _AROUND, tomorrow + _AROUND, today)
        if bill.direction == "pay" and bill.source in ("recurring", "one_off") and bill.on_card is None
        and bill.status != "skipped"
    ]
    scheduled_ids = {
        payment.transaction_id
        for bill in bills for payment in bill.payments
        if payment.scheduled and payment.transaction_id is not None
    }
    scheduled: dict[uuid.UUID, uuid.UUID] = {}
    if scheduled_ids:
        # Tomorrow's only, and from the account the bank will take it from.
        rows = await session.execute(
            select(Transaction.id, Transaction.account_id).where(
                Transaction.id.in_(scheduled_ids),
                Transaction.workspace_id == workspace_id,
                Transaction.date == tomorrow,
            )
        )
        scheduled = dict(rows.tuples().all())
    out: dict[uuid.UUID, list[_Due]] = defaultdict(list)
    for bill in bills:
        if bill.account_id is not None and today <= bill.due_date <= tomorrow and bill.remaining > 0:
            out[bill.account_id].append(_Due(bill.description, bill.remaining, bill.currency, bill.due_date))
        for payment in bill.payments:
            account_id = scheduled.get(payment.transaction_id) if payment.transaction_id else None
            if payment.scheduled and account_id is not None:
                out[account_id].append(_Due(bill.description, payment.amount, bill.currency, tomorrow))
    return out


async def shortfalls(session: AsyncSession, workspace_id: uuid.UUID) -> list[Shortfall]:
    today = await bill_service.workspace_today(session, workspace_id)
    dues = await _dues(session, workspace_id, today)
    if not dues:
        return []
    open_accounts = (
        await session.scalars(
            select(Account).where(Account.workspace_id == workspace_id, Account.is_closed.is_(False))
        )
    ).all()
    names = Counter(account.shown_name for account in open_accounts)
    found = []
    for account in open_accounts:
        if account.type in ("credit_card", "loan"):
            continue
        # A bill in another currency has no exact amount in this account.
        mine = [due for due in dues.get(account.id, []) if due.currency.upper() == account.currency.upper()]
        if not mine:
            continue
        read = await account_service.get_account_with_balances(session, account.id, workspace_id)
        if read is None:
            continue
        balance = Decimal(str(read["current_balance"])).quantize(_CENT)
        needed = sum((due.amount for due in mine), Decimal(0))
        if balance >= needed:
            continue
        name = account.shown_name
        if names[name] > 1 and account.masked_number:
            # Two accounts at one bank often carry the same name.
            name = f"{name} ({account.masked_number})"
        found.append(Shortfall(
            account_id=account.id, account_name=name, currency=account.currency, balance=balance,
            needed=needed, missing=needed - balance, until=max(due.day for due in mine),
            bills=[due.name for due in sorted(mine, key=lambda due: (-due.amount, due.name))],
        ))
    return sorted(found, key=lambda item: (item.account_name, str(item.account_id)))

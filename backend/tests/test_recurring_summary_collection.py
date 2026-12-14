"""The Recurring page's month totals follow the active Collection (ADR F0006)."""
import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.models.account import Account
from app.models.recurring_transaction import RecurringTransaction
from app.services.recurring_transaction_service import get_month_summary


def _account(session, user, workspace, name) -> Account:
    acc = Account(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id,
        name=name, type="checking", balance=Decimal("0"), currency="BRL",
    )
    session.add(acc)
    return acc


def _recurring(session, user, workspace, account, description, amount, kind):
    session.add(RecurringTransaction(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id,
        account_id=account.id if account else None, description=description,
        amount=Decimal(amount), currency="BRL", type=kind, frequency="monthly",
        start_date=date(2026, 1, 5), next_occurrence=date(2026, 1, 5),
    ))


async def _setup(session, user, workspace):
    mine = _account(session, user, workspace, "Mine")
    theirs = _account(session, user, workspace, "Theirs")
    _recurring(session, user, workspace, mine, "My salary", "5000", "credit")
    _recurring(session, user, workspace, mine, "My rent", "2000", "debit")
    _recurring(session, user, workspace, theirs, "Their gym", "150", "debit")
    _recurring(session, user, workspace, None, "No account", "40", "debit")
    await session.commit()
    return mine, theirs


@pytest.mark.asyncio
async def test_summary_counts_only_the_collections_accounts(session, test_user, test_workspace):
    mine, theirs = await _setup(session, test_user, test_workspace)
    december = date(2026, 12, 1)

    everything = await get_month_summary(session, test_workspace.id, december, "BRL")
    assert everything.expenses == Decimal("2190.00")

    only_mine = await get_month_summary(
        session, test_workspace.id, december, "BRL", account_ids=[mine.id],
    )
    assert only_mine.income == Decimal("5000.00")
    # Their gym and the definition without an account stay out.
    assert only_mine.expenses == Decimal("2000.00")

    nothing = await get_month_summary(session, test_workspace.id, december, "BRL", account_ids=[])
    assert nothing.income == Decimal("0") and nothing.expenses == Decimal("0")


@pytest.mark.asyncio
async def test_summary_route_takes_the_collections_accounts(
    client, session, auth_headers, test_user, test_workspace,
):
    mine, theirs = await _setup(session, test_user, test_workspace)

    response = await client.get(
        "/api/recurring-transactions/summary",
        params=[("month", "2026-12-01"), ("account_ids", str(theirs.id))],
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert Decimal(str(body["income"])) == Decimal("0")
    assert Decimal(str(body["expenses"])) == Decimal("150.00")

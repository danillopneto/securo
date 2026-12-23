"""An ignored category leaves the reports, never a balance (ADR F0032)."""
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.account_service import (
    get_account_summary,
    keep_balance_as_manual,
    sync_opening_balance_for_connected_account,
)
from app.services.dashboard_service import _account_balance_at, _account_balances_at
from app.services.report_service import get_income_expenses_report, get_net_worth_report

pytestmark = pytest.mark.asyncio


async def _account(session, user, workspace, balance="0", connection=None):
    account = Account(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name="Checking",
        type="checking", balance=Decimal(balance), currency="BRL",
        connection_id=connection.id if connection else None,
    )
    category = Category(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id,
        name="Lent", is_ignored=True,
    )
    session.add_all([account, category])
    await session.commit()
    return account, category


async def _txn(session, account, amount, kind, when, **extra):
    session.add(Transaction(
        id=uuid.uuid4(), user_id=account.user_id, workspace_id=account.workspace_id,
        account_id=account.id, description=f"{kind} {amount}", amount=Decimal(amount),
        currency="BRL", date=when, effective_date=when, type=kind,
        source=extra.pop("source", "sync"), **extra,
    ))
    await session.commit()


async def _opening(session, account):
    return await session.scalar(select(Transaction).where(
        Transaction.account_id == account.id, Transaction.source == "opening_balance",
    ))


async def test_money_sent_in_an_ignored_category_is_no_past_debt(
    session, test_user, test_workspace, test_connection
):
    """Income counted while the money sent on was not: a checking account that
    was never overdrawn showed the difference as a debt."""
    today = date.today()
    account, lent = await _account(session, test_user, test_workspace, "100", test_connection)
    await _txn(session, account, "1000", "credit", today - timedelta(days=70))
    await _txn(session, account, "900", "debit", today - timedelta(days=5), category_id=lent.id)

    await sync_opening_balance_for_connected_account(session, account)
    assert await _opening(session, account) is None

    cutoff = today - timedelta(days=40)
    assert await _account_balance_at(session, account, cutoff) == pytest.approx(1000.0)
    batched = await _account_balances_at(session, [account], [cutoff])
    assert batched[(account.id, cutoff)] == pytest.approx(1000.0)

    report = await get_net_worth_report(
        session, test_workspace.id, test_user.id, months=3, interval="monthly",
        account_ids=[account.id],
    )
    assert all(point.breakdowns["liabilities"] == 0 for point in report.trend)


async def test_a_wrong_opening_is_dropped_by_the_next_sync(
    session, test_user, test_workspace, test_connection
):
    today = date.today()
    account, lent = await _account(session, test_user, test_workspace, "100", test_connection)
    await _txn(session, account, "1000", "credit", today - timedelta(days=9))
    await _txn(session, account, "900", "debit", today - timedelta(days=5), category_id=lent.id)
    await _txn(session, account, "900", "debit", today - timedelta(days=10), source="opening_balance")

    await sync_opening_balance_for_connected_account(session, account)
    await session.commit()

    assert await _opening(session, account) is None


async def test_reports_still_leave_the_ignored_category_out(session, test_user, test_workspace):
    today = date.today()
    account, lent = await _account(session, test_user, test_workspace)
    await _txn(session, account, "1000", "credit", today, source="manual")
    await _txn(session, account, "300", "debit", today, source="manual", category_id=lent.id)
    await _txn(session, account, "50", "debit", today, source="manual", is_ignored=True)

    report = await get_income_expenses_report(
        session, test_workspace.id, test_user.id, months=1, interval="monthly",
    )
    assert report.summary.breakdowns
    values = {item.key: item.value for item in report.summary.breakdowns}
    assert values["income"] == pytest.approx(1000.0)
    assert values["expenses"] == pytest.approx(0.0)

    summary = await get_account_summary(session, account.id, test_workspace.id)
    assert summary is not None
    assert summary["current_balance"] == pytest.approx(700.0)
    assert summary["monthly_expenses"] == pytest.approx(0.0)


async def test_unlinking_keeps_the_balance_with_an_opening_in_an_ignored_category(
    session, test_user, test_workspace
):
    today = date.today()
    account, lent = await _account(session, test_user, test_workspace)
    await _txn(
        session, account, "500", "credit", today - timedelta(days=3),
        source="opening_balance", category_id=lent.id,
    )
    await keep_balance_as_manual(session, account, Decimal("650"))
    await session.commit()

    summary = await get_account_summary(session, account.id, test_workspace.id)
    assert summary is not None
    assert summary["current_balance"] == pytest.approx(650.0)

"""Detection makes no recurring record of what an investment pays (ADR F0053).
Every name and amount is made up."""

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.app_clock import app_today
from app.models.account import Account
from app.models.asset import Asset
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.services import recurring_detection_service

pytestmark = pytest.mark.asyncio


@pytest.fixture
async def detected(session, test_user, test_workspace):
    """The records detection makes of one description credited four months in a row."""
    account = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        name="Banco X", type="checking", balance=Decimal("0"), currency="BRL",
    )
    session.add(account)
    session.add(Asset(
        id=uuid.uuid4(), workspace_id=test_workspace.id, user_id=test_user.id, name="ABCD11",
        ticker="ABCD11", type="reit", currency="BRL", units=Decimal("10"), valuation_method="market_price",
    ))
    await session.flush()

    async def run(description: str) -> list[str]:
        for months in range(4):
            day = app_today() - timedelta(days=5 + 30 * months)
            session.add(Transaction(
                id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=account.id,
                description=description, amount=Decimal("105.30"), date=day, effective_date=day,
                type="credit", source="sync", currency="BRL",
            ))
        await session.commit()
        await recurring_detection_service.detect_and_create_recurring(
            session, test_workspace.id, [account.id], "first_sync"
        )
        return list(await session.scalars(select(RecurringTransaction.description)))

    return run


async def test_what_a_fund_pays_each_month_makes_no_record(detected):
    assert await detected("Entrada COR RENDIMENTO ABCD11") == []


@pytest.mark.parametrize("description", ["Salario Empresa Ficticia", "Entrada COR RENDIMENTO WXYZ11"])
async def test_other_credits_still_do(detected, description):
    assert len(await detected(description)) == 1

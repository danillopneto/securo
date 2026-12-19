"""A charge the bank posts before its occurrence comes due (recurring_early_charge).

The case: Itaú sends the mortgage installment due on the 27th (a Sunday, so
taken on Monday the 28th) through Pluggy on the 19th, as a pending row dated
the 28th. The bill was corrected after that row landed, so sync had not linked
it, and the dashboard projected the occurrence beside it until the 28th.
"""
import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.schemas.recurring_transaction import RecurringTransactionCreate
from app.services.dashboard_service import _get_recurring_projections
from app.services.recurring_transaction_service import (
    create_recurring_transaction,
    generate_pending,
)

TODAY = date(2026, 12, 19)


@pytest_asyncio.fixture
async def account(session: AsyncSession, test_user, test_workspace) -> Account:
    acc = Account(
        id=uuid.uuid4(),
        user_id=test_user.id,
        workspace_id=test_workspace.id,
        name="Itaú",
        type="checking",
        balance=Decimal("10000"),
        currency="BRL",
    )
    session.add(acc)
    await session.commit()
    await session.refresh(acc)
    return acc


async def _mortgage(session, test_workspace, test_user, account, **overrides):
    data = RecurringTransactionCreate.model_validate({
        "description": "Financiamento",
        "amount": Decimal("2618.99"),
        "currency": "BRL",
        "type": "debit",
        "frequency": "monthly",
        "start_date": date(2026, 12, 27),
        "day_of_month": 27,
        "weekend_adjustment": "next_monday",
        "match_keywords": "FINANC IMOBILIARIO",
        "amount_tolerance_percent": Decimal("10"),
        "auto_generate": False,
        "account_id": account.id,
        **overrides,
    })
    return await create_recurring_transaction(session, test_workspace.id, test_user.id, data)


async def _charge(session, test_user, test_workspace, account, **kw):
    tx = Transaction(
        user_id=test_user.id,
        workspace_id=test_workspace.id,
        account_id=account.id,
        description=kw.get("description", "Saída FINANC IMOBILIARIO 037/3"),
        amount=kw.get("amount", Decimal("2614.93")),
        currency="BRL",
        date=kw.get("date", date(2026, 12, 28)),
        type="debit",
        source="sync",
        status="pending",
        external_id=str(uuid.uuid4()),
    )
    session.add(tx)
    await session.commit()
    await session.refresh(tx)
    return tx


async def _december_projections(session, test_workspace):
    return await _get_recurring_projections(
        session, test_workspace.id, date(2026, 12, 1), date(2027, 1, 1)
    )


@pytest.mark.asyncio
async def test_a_charge_posted_ahead_is_linked_before_the_day(
    session, test_user, test_workspace, account
):
    bill = await _mortgage(session, test_workspace, test_user, account)
    charge = await _charge(session, test_user, test_workspace, account)
    assert len(await _december_projections(session, test_workspace)) == 1

    count = await generate_pending(session, test_user.id, up_to=TODAY)

    assert count == 0
    await session.refresh(charge)
    await session.refresh(bill)
    assert charge.recurring_transaction_id == bill.id
    assert bill.next_occurrence == date(2027, 1, 27)
    # The occurrence is no longer projected beside the charge that pays it.
    assert await _december_projections(session, test_workspace) == []


@pytest.mark.asyncio
async def test_an_occurrence_with_no_charge_yet_stays_projected(
    session, test_user, test_workspace, account
):
    bill = await _mortgage(session, test_workspace, test_user, account)

    await generate_pending(session, test_user.id, up_to=TODAY)

    await session.refresh(bill)
    assert bill.next_occurrence == date(2026, 12, 27)
    assert len(await _december_projections(session, test_workspace)) == 1


@pytest.mark.asyncio
async def test_a_charge_the_bill_does_not_recognise_is_left_alone(
    session, test_user, test_workspace, account
):
    bill = await _mortgage(session, test_workspace, test_user, account)
    other = await _charge(
        session, test_user, test_workspace, account, description="Pix enviado Fulano",
    )

    await generate_pending(session, test_user.id, up_to=TODAY)

    await session.refresh(other)
    await session.refresh(bill)
    assert other.recurring_transaction_id is None
    assert bill.next_occurrence == date(2026, 12, 27)


@pytest.mark.asyncio
async def test_a_generated_bill_links_the_early_charge_instead_of_a_placeholder(
    session, test_user, test_workspace, account
):
    bill = await _mortgage(
        session, test_workspace, test_user, account, auto_generate=True,
    )
    charge = await _charge(session, test_user, test_workspace, account)

    count = await generate_pending(session, test_user.id, up_to=TODAY)

    assert count == 0
    await session.refresh(charge)
    await session.refresh(bill)
    assert charge.recurring_transaction_id == bill.id
    assert bill.next_occurrence == date(2027, 1, 27)
    rows = (
        await session.execute(select(Transaction).where(Transaction.account_id == account.id))
    ).scalars().all()
    assert [r.id for r in rows] == [charge.id]

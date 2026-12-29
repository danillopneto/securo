"""Investments are told apart from the other movements (ADR F0056)."""

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
import pytest_asyncio

from app.models.account import Account
from app.models.category import Category
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.services.month_sheet_service import get_month_sheet

TODAY = date(2026, 11, 12)
NOVEMBER = date(2026, 11, 1)


@pytest.fixture(autouse=True)
def frozen_today(monkeypatch):
    for service in ("month_sheet_service", "dashboard_service", "card_bill_status_service"):
        monkeypatch.setattr(f"app.services.{service}.app_today", lambda: TODAY)


@pytest.fixture
def add(session, test_user, test_workspace):
    async def _add(model, **fields):
        row = model(id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, **fields)
        session.add(row)
        await session.commit()
        return row

    return _add


@pytest.fixture
def category(add):
    async def _category(name, **fields):
        return await add(Category, name=name, icon="circle", color="#000000",
                         **{"treat_as_transfer": True, **fields})

    return _category


@pytest.fixture
def tx(add):
    async def _tx(account, day, amount, kind="debit", **fields):
        return await add(Transaction, **{
            "account_id": account.id, "date": day, "effective_date": day, "amount": Decimal(amount), "type": kind,
            "currency": "BRL", "description": "Row", "source": "manual", "status": "posted", "is_paid": True,
            "created_at": datetime.now(timezone.utc), **fields,
        })

    return _tx


@pytest_asyncio.fixture
async def checking(add, tx):
    account = await add(Account, name="Checking", type="checking", balance=Decimal("0"), currency="BRL")
    await tx(account, date(2026, 9, 1), "1000.00", "credit", source="opening_balance")
    return account


@pytest.fixture
def sheet(session, test_user, test_workspace):
    async def _sheet(month=NOVEMBER):
        return await get_month_sheet(session, test_workspace.id, test_user.id, month)

    return _sheet


@pytest.mark.parametrize("name", ["Investimentos", "Investments", "investimentos "])
async def test_what_goes_into_and_out_of_investments_is_marked(checking, category, tx, sheet, name):
    investments = await category(name)
    await tx(checking, date(2026, 11, 4), "300.00", category_id=investments.id)
    await tx(checking, date(2026, 11, 5), "100.00", "credit", category_id=investments.id)

    result = await sheet()

    assert [(item.amount, item.investment) for item in result.outside_items] == [
        (Decimal("-300.00"), True), (Decimal("100.00"), True),
    ]
    assert result.outside == Decimal("-200.00")


async def test_other_movements_and_what_nothing_names_are_not_marked(checking, category, tx, sheet):
    transfers = await category("Transferências")
    hidden = await category("Empréstimo a terceiros", treat_as_transfer=False, is_ignored=True)
    await tx(checking, date(2026, 11, 4), "50.00", category_id=transfers.id)
    await tx(checking, date(2026, 11, 5), "30.00", category_id=hidden.id)

    result = await sheet()

    assert [(item.name, item.amount, item.investment) for item in result.outside_items] == [
        ("Row", Decimal("-50.00"), False), (None, Decimal("-30.00"), False),
    ]


async def test_an_ignored_investments_category_stays_hidden(checking, category, tx, sheet):
    investments = await category("Investimentos", is_ignored=True)
    await tx(checking, date(2026, 11, 4), "50.00", category_id=investments.id)

    assert [(item.name, item.investment) for item in (await sheet()).outside_items] == [(None, False)]


@pytest.mark.parametrize("month", [NOVEMBER, date(2026, 12, 1)])
async def test_an_investment_still_to_happen_is_marked(add, checking, category, sheet, month):
    investments = await category("Investimentos")
    await add(
        RecurringTransaction, account_id=checking.id, category_id=investments.id, description="Tesouro",
        amount=Decimal("200.00"), currency="BRL", type="debit", frequency="monthly",
        start_date=date(2026, 11, 20), next_occurrence=date(2026, 11, 20), is_active=True,
    )

    result = await sheet(month)

    assert [(item.name, item.amount, item.investment) for item in result.outside_ahead] == [
        ("Tesouro", Decimal("-200.00"), True),
    ]

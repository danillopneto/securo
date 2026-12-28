"""An account that will not cover what leaves it by tomorrow (ADR F0047)."""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models.account import Account
from app.models.bill import Bill, BillPayment
from app.models.notification import Notification
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.services import bill_service, low_balance_service, notification_service
from app.services.push_text import render

TODAY = date(2026, 3, 15)
TOMORROW = TODAY + timedelta(days=1)


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    now = {"today": TODAY, "hour": 9}

    async def today(session, workspace_id):
        return now["today"]

    async def hour(session, workspace_id):
        return now["hour"]

    monkeypatch.setattr(bill_service, "workspace_today", today)
    monkeypatch.setattr(low_balance_service, "local_hour", hour)
    return now


@pytest.fixture
def add_bill(session, test_workspace, test_account):
    async def add(name: str, amount: str, day: date = TOMORROW, **values) -> Bill:
        values = {"account_id": test_account.id, "direction": "pay", "currency": "BRL"} | values
        bill = Bill(workspace_id=test_workspace.id, description=name, amount=Decimal(amount), due_date=day, **values)
        session.add(bill)
        await session.commit()
        return bill
    return add


async def _short(session, workspace):
    return await low_balance_service.shortfalls(session, workspace.id)


async def _told(session, workspace) -> list[Notification]:
    await notification_service.evaluate_workspace(session, workspace.id)
    rows = await session.scalars(
        select(Notification).where(Notification.kind == "low_balance")
        .order_by(Notification.dedup_key).execution_options(populate_existing=True)
    )
    return list(rows)


# test_account holds R$ 1,500.00.


async def test_bills_that_fit_apart_but_not_together_are_short(session, test_workspace, test_account, add_bill):
    await add_bill("Condomínio", "600.00", TODAY)
    assert await _short(session, test_workspace) == []
    await add_bill("Financiamento", "1000.00")
    [item] = await _short(session, test_workspace)
    assert (item.account_id, item.balance, item.needed, item.missing) == (
        test_account.id, Decimal("1500.00"), Decimal("1600.00"), Decimal("100.00"),
    )
    assert (item.until, item.bills) == (TOMORROW, ["Financiamento", "Condomínio"])


async def test_a_balance_that_covers_it_exactly_is_enough(session, test_workspace, add_bill):
    await add_bill("Financiamento", "1500.00")
    assert await _short(session, test_workspace) == []


@pytest.mark.parametrize("values", [
    {"day": TODAY + timedelta(days=2)},
    {"day": TODAY - timedelta(days=1)},
    {"direction": "receive"},
    {"account_id": None},
    {"currency": "USD"},
])
async def test_what_does_not_leave_the_account_by_tomorrow_is_left_out(session, test_workspace, add_bill, values):
    await add_bill("Conta", "9000.00", **values)
    assert await _short(session, test_workspace) == []


async def test_a_recurring_bill_counts_and_one_charged_on_a_card_does_not(
    session, test_workspace, test_user, test_account
):
    card = Account(
        user_id=test_user.id, workspace_id=test_workspace.id, name="Cartão", type="credit_card",
        balance=Decimal("9000.00"), currency="BRL", payment_due_day=TOMORROW.day, statement_close_day=5,
    )
    session.add(card)
    await session.flush()
    for name, account in (("Escola", test_account), ("Streaming", card)):
        session.add(RecurringTransaction(
            user_id=test_user.id, workspace_id=test_workspace.id, account_id=account.id, description=name,
            amount=Decimal("2000.00"), currency="BRL", type="debit", frequency="monthly", day_of_month=TOMORROW.day,
            start_date=date(2026, 1, TOMORROW.day), next_occurrence=TOMORROW, auto_generate=False,
        ))
    await session.commit()
    [item] = await _short(session, test_workspace)
    assert (item.account_id, item.bills) == (test_account.id, ["Escola"])


@pytest.mark.parametrize(("day", "bills"), [(TOMORROW, ["Energia"]), (TODAY + timedelta(days=2), None)])
async def test_a_debit_the_bank_scheduled_still_has_to_leave_the_account(
    session, test_workspace, test_user, test_account, add_bill, day, bills
):
    """Due on Friday and scheduled for tomorrow: the bill is covered, the money is still there."""
    bill = await add_bill("Energia", "1800.00", TODAY - timedelta(days=2))
    debit = Transaction(
        user_id=test_user.id, workspace_id=test_workspace.id, account_id=test_account.id, description="DEB AUT",
        amount=Decimal("1800.00"), currency="BRL", type="debit", date=day, status="pending", source="sync",
    )
    session.add(debit)
    await session.flush()
    session.add(BillPayment(
        workspace_id=test_workspace.id, bill_id=bill.id, transaction_id=debit.id,
        amount=Decimal("1800.00"), paid_on=day,
    ))
    await session.commit()
    assert [item.bills for item in await _short(session, test_workspace)] == ([bills] if bills else [])


async def test_two_accounts_of_the_same_name_are_told_apart(
    session, test_workspace, test_user, test_account, add_bill
):
    test_account.masked_number = "1234"
    await add_bill("Financiamento", "2000.00")
    assert (await _short(session, test_workspace))[0].account_name == "Conta Corrente"
    session.add(Account(
        user_id=test_user.id, workspace_id=test_workspace.id, name="Conta Corrente", type="checking",
        balance=Decimal("0"), currency="BRL",
    ))
    await session.commit()
    assert (await _short(session, test_workspace))[0].account_name == "Conta Corrente (1234)"


async def test_another_workspace_s_bills_stay_there(session, test_workspace, add_bill):
    await add_bill("Financiamento", "2000.00")
    assert await low_balance_service.shortfalls(session, uuid.uuid4()) == []


async def test_told_the_day_before_and_on_the_day_until_there_is_enough(
    session, test_workspace, test_user, test_account, add_bill, clock
):
    await add_bill("Financiamento", "2000.00")
    clock["hour"] = 7
    assert await _told(session, test_workspace) == []

    clock["hour"] = 8
    [row] = await _told(session, test_workspace)
    assert row.user_id == test_user.id and row.resolved_at is None
    assert row.data == {
        "account_id": str(test_account.id), "name": "Conta Corrente", "missing": "500.00", "balance": "1500.00",
        "currency": "BRL", "date": TOMORROW.isoformat(), "bills": ["Financiamento"], "more": 0,
    }
    assert len(await _told(session, test_workspace)) == 1

    clock.update(today=TOMORROW, hour=0)
    [row] = await _told(session, test_workspace)
    assert row.resolved_at is None
    clock["hour"] = 8
    before, on_the_day = await _told(session, test_workspace)
    assert before.resolved_at is not None and on_the_day.resolved_at is None

    test_account.balance = Decimal("2000.00")
    await session.commit()
    assert all(row.resolved_at for row in await _told(session, test_workspace))


async def test_many_bills_are_named_up_to_three(session, test_workspace, add_bill):
    for number in range(1, 6):
        await add_bill(f"Conta {number}", f"{number}000.00")
    [row] = await _told(session, test_workspace)
    assert (row.data["bills"], row.data["more"]) == (["Conta 5", "Conta 4", "Conta 3"], 2)


def test_the_phone_says_how_much_is_missing():
    data = {
        "account_id": "a1", "name": "Itaú (1234)", "missing": "422.43", "balance": "2196.56", "currency": "BRL",
        "date": "2026-03-16", "bills": ["Financiamento", "Água"], "more": 2,
    }
    text = render("low_balance", data, "pt-BR", "Meu Bolso")
    assert (text.title, text.url) == ("Saldo insuficiente: Itaú (1234)", "/accounts/a1")
    assert "422,43" in text.body and "2.196,56" in text.body
    assert "Financiamento, Água (+2)" in text.body
    assert render("low_balance", data, "en", "Securo").title == "Balance too low: Itaú (1234)"

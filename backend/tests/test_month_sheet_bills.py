"""The month sheet agrees with the bills page (ADR F0054).

Today is November 12. The card closes on the 4th and falls due on the 11th, so
what is charged now falls due on December 11.
"""

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
import pytest_asyncio

from app.models.account import Account
from app.models.bill import Bill, BillPayment, BillSkip, CategoryReceivable
from app.models.category import Category
from app.models.credit_card_bill import CreditCardBill
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.services import bill_service
from app.services.credit_card_service import compute_effective_date
from app.services.month_sheet_service import get_month_sheet

TODAY = date(2026, 11, 12)
OCTOBER = date(2026, 10, 1)
NOVEMBER = date(2026, 11, 1)
DECEMBER = date(2026, 12, 1)
JANUARY = date(2027, 1, 1)


@pytest.fixture(autouse=True)
def frozen_today(monkeypatch):
    for service in ("month_sheet_service", "dashboard_service", "card_bill_status_service"):
        monkeypatch.setattr(f"app.services.{service}.app_today", lambda: TODAY)


@pytest.fixture
def add(session, test_user, test_workspace):
    async def _add(model, **fields):
        if hasattr(model, "user_id"):
            fields.setdefault("user_id", test_user.id)
        row = model(id=uuid.uuid4(), workspace_id=test_workspace.id, **fields)
        session.add(row)
        await session.commit()
        return row

    return _add


@pytest_asyncio.fixture
async def checking(add):
    account = await add(Account, name="Checking", type="checking", balance=Decimal("0"), currency="BRL")
    await add(
        Transaction, account_id=account.id, date=date(2026, 9, 1), effective_date=date(2026, 9, 1),
        amount=Decimal("5000"), type="credit", currency="BRL", description="Opening",
        source="opening_balance", status="posted", created_at=datetime.now(timezone.utc),
    )
    return account


@pytest_asyncio.fixture
async def card(add):
    """A card whose bank publishes its bills; October's was the last one."""
    account = await add(
        Account, name="Card", type="credit_card", balance=Decimal("0"), currency="BRL",
        statement_close_day=4, payment_due_day=11,
    )
    await add(
        CreditCardBill, account_id=account.id, external_id="nov", due_date=date(2026, 11, 11),
        total_amount=Decimal("0"), currency="BRL",
    )
    return account


@pytest_asyncio.fixture
async def hidden(add):
    return await add(Category, name="Lent", icon="circle", color="#000000", is_ignored=True)


@pytest.fixture
def charge(add):
    async def _charge(card, on, amount, **fields):
        return await add(Transaction, **{
            "account_id": card.id, "date": on, "amount": Decimal(amount), "type": "debit", "currency": "BRL",
            "effective_date": compute_effective_date(on, card.statement_close_day, card.payment_due_day),
            "description": "Shop", "source": "sync", "status": "pending", "is_paid": True,
            "created_at": datetime.now(timezone.utc), **fields,
        })

    return _charge


@pytest.fixture
def recurring(add, checking):
    async def _recurring(**fields):
        return await add(RecurringTransaction, **{
            "account_id": checking.id, "description": "Health plan", "amount": Decimal("300.00"),
            "currency": "BRL", "type": "debit", "frequency": "monthly", "day_of_month": 20,
            "start_date": date(2026, 11, 20), "next_occurrence": date(2026, 11, 20),
            "is_active": True, "created_at": datetime.now(timezone.utc), **fields,
        })

    return _recurring


@pytest.fixture
def sheet(session, test_user, test_workspace):
    async def _sheet(month=NOVEMBER, account_ids=None):
        return await get_month_sheet(session, test_workspace.id, test_user.id, month, account_ids)

    return _sheet


@pytest.fixture
def card_on_bills_page(session, test_workspace):
    async def _total(start, end):
        found = await bill_service.bills_between(session, test_workspace.id, start, end, TODAY)
        return [item.amount for item in found if item.source == "card"]

    return _total


async def test_an_open_card_bill_counts_ignored_categories(card, hidden, charge, sheet, card_on_bills_page):
    await charge(card, date(2026, 11, 8), "100.00")
    await charge(card, date(2026, 11, 9), "40.00", category_id=hidden.id)
    await charge(card, date(2026, 11, 9), "7.00", is_ignored=True)
    # A payment filed in an ignored category is no refund.
    await charge(card, date(2026, 11, 9), "900.00", type="credit", category_id=hidden.id)

    result = await sheet(DECEMBER)

    assert [row.amount for row in result.cards.rows] == [Decimal("140.00")]
    assert await card_on_bills_page(DECEMBER, JANUARY) == [Decimal("140.00")]


async def test_a_card_without_published_bills_still_leaves_ignored_categories_out(add, hidden, charge, sheet):
    card = await add(
        Account, name="Manual", type="credit_card", balance=Decimal("0"), currency="BRL",
        statement_close_day=4, payment_due_day=11,
    )
    await charge(card, date(2026, 11, 8), "100.00", status="posted", source="manual")
    await charge(card, date(2026, 11, 9), "40.00", category_id=hidden.id, status="posted", source="manual")

    assert [row.amount for row in (await sheet(DECEMBER)).cards.rows] == [Decimal("100.00")]


async def test_a_past_month_without_a_published_bill_stays_as_it_was(add, card, hidden, charge, sheet):
    await add(
        CreditCardBill, account_id=card.id, external_id="aug", due_date=date(2026, 8, 11),
        total_amount=Decimal("0"), currency="BRL",
    )
    await charge(card, date(2026, 9, 9), "40.00", category_id=hidden.id, status="posted")
    assert (await sheet(OCTOBER)).cards.rows == []


async def test_an_open_card_bill_adds_the_installments_to_come(card, charge, sheet, card_on_bills_page):
    # In the bill due in November: two more to come.
    await charge(
        card, date(2026, 10, 20), "50.00", status="posted", installment_number=1, total_installments=3,
        installment_purchase_date=date(2026, 10, 20),
    )

    december, january = await sheet(DECEMBER), await sheet(JANUARY)
    february = await sheet(date(2027, 2, 1))

    # With no row of its own yet, the bill is due when the card says.
    assert [(row.date, row.amount, row.status) for row in december.cards.rows] == [
        (date(2026, 12, 11), Decimal("50.00"), "open")
    ]
    assert [row.amount for row in january.cards.rows] == [Decimal("50.00")]
    assert february.cards.rows == []
    assert await card_on_bills_page(DECEMBER, JANUARY) == [Decimal("50.00")]

    # The bank reports it: counted once.
    await charge(
        card, date(2026, 11, 10), "50.00", installment_number=2, total_installments=3,
        installment_purchase_date=date(2026, 10, 20),
    )
    assert [row.amount for row in (await sheet(DECEMBER)).cards.rows] == [Decimal("50.00")]


async def test_an_occurrence_paid_by_hand_is_not_expected_again(add, recurring, sheet):
    plan = await recurring()
    assert (await sheet()).expected_balance == Decimal("4700.00")

    await add(
        BillPayment, recurring_transaction_id=plan.id, due_date=date(2026, 11, 20),
        amount=Decimal("100.00"), paid_on=TODAY,
    )
    partly = await sheet()
    assert [(row.amount, row.remaining) for row in partly.fixed.rows] == [(Decimal("200.00"), Decimal("200.00"))]

    await add(
        BillPayment, recurring_transaction_id=plan.id, due_date=date(2026, 11, 20),
        amount=Decimal("200.00"), paid_on=TODAY,
    )
    paid = await sheet()
    assert paid.fixed.rows == []
    assert paid.expected_balance == Decimal("5000.00")
    # The next one is still to pay.
    assert [row.date for row in (await sheet(DECEMBER)).fixed.rows] == [date(2026, 12, 20)]


async def test_a_skipped_occurrence_is_not_expected(add, recurring, sheet):
    plan = await recurring()
    await add(BillSkip, recurring_transaction_id=plan.id, due_date=date(2026, 11, 20))

    assert (await sheet()).fixed.rows == []


async def test_a_purchase_on_a_card_marked_paid_still_comes_with_its_bill(add, card, recurring, sheet):
    plan = await recurring(account_id=card.id)
    await add(
        BillPayment, recurring_transaction_id=plan.id, due_date=date(2026, 11, 20),
        amount=Decimal("300.00"), paid_on=TODAY,
    )
    assert [row.amount for row in (await sheet(DECEMBER)).cards.rows] == [Decimal("300.00")]


async def test_a_recurring_item_in_an_ignored_category_moves_the_balance_only(hidden, recurring, sheet):
    await recurring(description="Loan paid back", type="credit", category_id=hidden.id)

    result = await sheet()

    assert result.income.rows == result.fixed.rows == []
    assert [(item.name, item.category, item.amount) for item in result.outside_ahead] == [
        ("Loan paid back", "Lent", Decimal("300.00"))
    ]
    assert result.expected_balance == Decimal("5300.00")


async def test_an_ignored_bill_payment_is_not_taken_beside_the_card_bill(add, card, charge, recurring, sheet):
    payments = await add(Category, name="Fatura Cartão", icon="circle", color="#000000", is_ignored=True)
    await recurring(description="Pagamento de fatura", category_id=payments.id, amount=Decimal("80.00"))
    await charge(card, date(2026, 11, 8), "80.00")

    assert (await sheet()).outside_ahead == []


async def test_what_a_payee_owes_back_is_expected(add, card, hidden, charge, checking, sheet):
    receivable = await add(CategoryReceivable, category_id=hidden.id)
    await charge(card, date(2026, 11, 9), "40.00", category_id=hidden.id)

    result = await sheet(DECEMBER)

    assert [(item.name, item.date, item.amount) for item in result.outside_ahead] == [
        ("Lent", date(2026, 12, 11), Decimal("40.00"))
    ]
    # It pays back what the card charges.
    assert result.expected_balance == Decimal("5000.00")
    # Nothing says which account it comes to.
    assert (await sheet(DECEMBER, [checking.id])).outside_ahead == []

    await add(
        BillPayment, category_receivable_id=receivable.id, receivable_account_id=card.id,
        due_date=date(2026, 12, 11), amount=Decimal("40.00"), paid_on=TODAY,
    )
    assert (await sheet(DECEMBER)).outside_ahead == []


async def test_one_off_bills_are_expected(add, session, checking, card, hidden, sheet):
    async def bill(description, amount, direction="pay", **fields):
        return await add(
            Bill, description=description, amount=Decimal(amount), direction=direction,
            currency=fields.pop("currency", "BRL"), due_date=date(2026, 11, 25), **fields,
        )

    tax = await bill("Tax", "120.00", account_id=checking.id)
    await bill("Refund", "30.00", "receive")
    await bill("On the card", "999.00", account_id=card.id)
    await bill("Lent to a friend", "50.00", category_id=hidden.id)
    await bill("No rate", "10.00", currency="XAU")

    result = await sheet()

    assert {(row.description, row.amount, row.unconverted_currency) for row in result.variable.rows} == {
        ("Tax", Decimal("120.00"), None), ("No rate", Decimal("10.00"), "XAU"),
    }
    assert [(row.description, row.status) for row in result.income.rows] == [("Refund", "planned")]
    assert [(item.name, item.amount) for item in result.outside_ahead] == [("Lent to a friend", Decimal("-50.00"))]
    assert result.expected_balance == Decimal("4860.00")
    # A collection has only the bills on its accounts.
    chosen = await sheet(account_ids=[checking.id])
    assert [row.description for row in chosen.variable.rows] == ["Tax"]
    assert chosen.income.rows == []

    await add(BillPayment, bill_id=tax.id, amount=Decimal("120.00"), paid_on=TODAY)
    assert "Tax" not in [row.description for row in (await sheet()).variable.rows]


async def test_money_expected_back_in_a_spending_category_is_not_income(add, sheet):
    food = await add(Category, name="Food", icon="circle", color="#000000")
    await add(
        Bill, description="Half the dinner", amount=Decimal("30.00"), direction="receive", currency="BRL",
        due_date=date(2026, 11, 25), category_id=food.id,
    )
    result = await sheet()
    assert result.income.rows == []
    assert [(row.amount, row.remaining) for row in result.variable.rows] == [(Decimal("-30.00"), Decimal("-30.00"))]


async def test_a_past_month_expects_no_bill(add, sheet):
    await add(
        Bill, description="Forgotten", amount=Decimal("30.00"), direction="pay", currency="BRL",
        due_date=date(2026, 10, 25),
    )
    assert (await sheet(OCTOBER)).variable.rows == []

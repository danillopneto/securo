"""A card payment in an ignored category counts in its month (ADR F0055)."""

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
import pytest_asyncio

from app.models.account import Account
from app.models.category import Category
from app.models.credit_card_bill import CreditCardBill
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


@pytest_asyncio.fixture
async def hidden(add):
    return await add(Category, name="Fatura Cartão", icon="circle", color="#000000", is_ignored=True)


@pytest.fixture
def card(add):
    """A card with a published bill of 300 due on November 11, paid on the 5th."""

    async def _card(name, amount="300.00"):
        account = await add(
            Account, name=name, type="credit_card", balance=Decimal("0"), currency="BRL",
            statement_close_day=4, payment_due_day=11,
        )
        await add(
            CreditCardBill, account_id=account.id, external_id=f"nov-{name}", due_date=date(2026, 11, 11),
            total_amount=Decimal(amount), currency="BRL",
            payments=[{"external_id": f"p-{name}", "amount": amount, "date": "2026-11-05", "currency": "BRL"}],
        )
        return account

    return _card


@pytest.fixture
def sheet(session, test_user, test_workspace):
    async def _sheet(account_ids=None):
        return await get_month_sheet(session, test_workspace.id, test_user.id, NOVEMBER, account_ids)

    return _sheet


def _received(tx, card, hidden, amount="300.00", day=date(2026, 11, 5), **fields):
    return tx(card, day, amount, "credit", description="Pagamento recebido", card_credit_kind="payment",
              category_id=hidden.id, **fields)


async def test_a_payment_of_the_amount_the_card_received_pays_its_bill(card, checking, hidden, tx, sheet):
    visa = await card("Visa")
    await _received(tx, visa, hidden)
    before = await sheet()
    assert before.cards.total == 0

    await tx(checking, date(2026, 11, 4), "300.00", description="Pagamento de fatura", category_id=hidden.id)
    result = await sheet()

    assert result.cards.total == Decimal("300.00")
    assert result.cards.rows[0].paid_outside_month == 0
    assert result.outside == 0
    assert result.outside_items == []
    assert result.balance == Decimal("700.00")


async def test_a_paired_payment_pays_its_bill_whatever_its_words(add, card, checking, tx, sheet):
    transfers = await add(
        Category, name="Transfers", icon="circle", color="#000000", is_ignored=True, treat_as_transfer=True,
    )
    visa = await card("Visa")
    pair = uuid.uuid4()
    await _received(tx, visa, transfers, transfer_pair_id=pair)
    await tx(checking, date(2026, 11, 5), "300.00", category_id=transfers.id, transfer_pair_id=pair)

    assert (await sheet()).cards.total == Decimal("300.00")


async def test_a_payment_given_back_and_made_again_counts_once(card, checking, hidden, tx, sheet):
    visa = await card("Visa")
    await _received(tx, visa, hidden)
    await tx(checking, date(2026, 11, 4), "300.00", description="Fatura cartão", category_id=hidden.id)
    await tx(checking, date(2026, 11, 4), "300.00", "credit", description="Estorno fatura", category_id=hidden.id)
    await tx(checking, date(2026, 11, 5), "300.00", description="Fatura cartão", category_id=hidden.id)

    result = await sheet()

    assert result.cards.total == Decimal("300.00")
    assert result.outside == 0


async def test_equal_bills_of_two_cards_take_a_payment_each(card, checking, hidden, tx, sheet):
    for name in ("Visa", "Master"):
        await _received(tx, await card(name), hidden)
    await tx(checking, date(2026, 11, 5), "300.00", description="Pagamento de fatura", category_id=hidden.id)
    assert (await sheet()).cards.total == Decimal("300.00")

    await tx(checking, date(2026, 11, 5), "300.00", description="Pagamento de fatura", category_id=hidden.id)
    assert (await sheet()).cards.total == Decimal("600.00")


async def test_a_payment_that_names_its_card_needs_no_credit(card, checking, hidden, tx, sheet):
    await card("Azul Platinum")
    await tx(checking, date(2026, 11, 5), "300.00", description="Fatura Azul Platinum", category_id=hidden.id)
    assert (await sheet()).cards.total == Decimal("300.00")


async def test_what_is_no_payment_of_a_bill_pays_none(add, card, checking, hidden, tx, sheet):
    lent = await add(Category, name="Lent", icon="circle", color="#000000", is_ignored=True)
    visa = await card("Visa")
    await _received(tx, visa, hidden)
    # The same amount, for something else; a row ignored on its own; too far.
    await tx(checking, date(2026, 11, 5), "300.00", description="Loan to a friend", category_id=lent.id)
    await tx(checking, date(2026, 11, 5), "300.00", description="Fatura", category_id=hidden.id, is_ignored=True)
    await tx(checking, date(2026, 11, 11), "300.00", description="Fatura", category_id=hidden.id)
    assert (await sheet()).cards.total == 0


async def test_only_the_chosen_accounts_pay(add, card, checking, hidden, tx, sheet):
    other = await add(Account, name="Other", type="checking", balance=Decimal("0"), currency="BRL")
    visa = await card("Visa")
    await _received(tx, visa, hidden)
    await tx(other, date(2026, 11, 5), "300.00", description="Pagamento de fatura", category_id=hidden.id)

    assert (await sheet([checking.id, visa.id])).cards.total == 0
    assert (await sheet([other.id, visa.id])).cards.total == Decimal("300.00")

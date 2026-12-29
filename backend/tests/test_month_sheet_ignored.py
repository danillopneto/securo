"""What an ignored category or a new account moved has a name (ADR F0059)."""

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.models.account import Account
from app.models.category import Category
from tests.test_month_sheet_card_payments import (  # noqa: F401  (fixtures)
    _received,
    add,
    card,
    checking,
    frozen_today,
    hidden,
    sheet,
    tx,
)


@pytest.fixture
def lent(add):  # noqa: F811
    async def _lent(name="Lent", **fields):
        return await add(Category, name=name, icon="circle", color="#000000", is_ignored=True, **fields)

    return _lent


def _named(result):
    return [(item.name, item.category, item.amount) for item in result.outside_items]


async def test_each_movement_in_an_ignored_category_is_listed(checking, tx, sheet, lent):  # noqa: F811
    loans = await lent()
    await tx(checking, date(2026, 11, 4), "80.00", description="To Ana", category_id=loans.id)
    await tx(checking, date(2026, 11, 6), "30.00", "credit", description="From Ana", category_id=loans.id)

    result = await sheet()

    assert _named(result) == [
        ("To Ana", "Lent", Decimal("-80.00")), ("From Ana", "Lent", Decimal("30.00")),
    ]
    assert result.outside == Decimal("-50.00")
    assert (result.income.total, result.variable.total) == (0, 0)


async def test_a_row_ignored_on_its_own_is_not_listed(checking, tx, sheet):  # noqa: F811
    await tx(checking, date(2026, 11, 4), "80.00", is_ignored=True)
    assert _named(await sheet()) == []


async def test_a_transfer_between_two_accounts_is_not_listed(add, checking, tx, sheet, lent):  # noqa: F811
    other = await add(Account, name="Other", type="checking", balance=Decimal("0"), currency="BRL")
    transfers, pair = await lent("Transfers", treat_as_transfer=True), uuid.uuid4()
    await tx(checking, date(2026, 11, 4), "80.00", category_id=transfers.id, transfer_pair_id=pair)
    await tx(other, date(2026, 11, 4), "80.00", "credit", category_id=transfers.id, transfer_pair_id=pair)

    assert _named(await sheet()) == []


async def test_only_what_a_card_payment_leaves_beyond_the_bill_is_listed(  # noqa: F811
    checking, card, tx, hidden, sheet,  # noqa: F811
):
    visa = await card("Visa")
    await _received(tx, visa, hidden)
    await tx(checking, date(2026, 11, 5), "300.00", description="Fatura", category_id=hidden.id)
    await tx(checking, date(2026, 11, 6), "0.20", description="Fatura Visa", category_id=hidden.id)

    result = await sheet()

    assert result.cards.total == Decimal("300.00")
    assert _named(result) == [("Fatura Visa", "Fatura Cartão", Decimal("-0.20"))]


async def test_an_account_opened_in_the_month_says_what_it_began_with(add, checking, tx, sheet):  # noqa: F811
    company = await add(
        Account, name="Bank name", display_name="Company", type="checking", balance=Decimal("0"), currency="BRL",
    )
    await tx(
        company, date(2026, 11, 3), "500.00", "credit", description="Opening balance", source="opening_balance",
    )

    result = await sheet()

    assert _named(result) == [("Opening balance (Company)", None, Decimal("500.00"))]
    assert result.income.total == 0


async def test_a_card_payment_the_bank_gave_back_is_not_listed(checking, card, tx, hidden, sheet):  # noqa: F811
    """Paid, given back and paid again: one payment is the bill's (ADR F0060)."""
    visa = await card("Visa")
    await _received(tx, visa, hidden)
    await tx(checking, date(2026, 11, 4), "300.00", description="Fatura cartão", category_id=hidden.id)
    await tx(checking, date(2026, 11, 4), "300.00", "credit", description="Estorno - fatura", category_id=hidden.id)
    await tx(checking, date(2026, 11, 5), "300.00", description="Pagamento fatura", category_id=hidden.id)

    result = await sheet()

    assert result.cards.total == Decimal("300.00")
    assert (_named(result), result.outside) == ([], 0)


@pytest.mark.parametrize("back", [
    {"amount": "299.00"},
    {"day": date(2026, 11, 11)},
    {"day": date(2026, 11, 3)},
    {"description": "Fatura recebida"},
])
async def test_a_credit_that_does_not_undo_the_payment_is_listed(checking, tx, hidden, sheet, back):  # noqa: F811
    given = {"day": date(2026, 11, 6), "amount": "300.00", "description": "Estorno fatura", **back}
    await tx(checking, date(2026, 11, 4), "300.00", description="Fatura cartão", category_id=hidden.id)
    await tx(
        checking, given["day"], given["amount"], "credit",
        description=given["description"], category_id=hidden.id,
    )

    assert len((await sheet()).outside_items) == 2


async def test_a_loan_given_back_stays_listed(checking, tx, sheet, lent):  # noqa: F811
    loans = await lent()
    await tx(checking, date(2026, 11, 4), "80.00", description="To Ana", category_id=loans.id)
    await tx(checking, date(2026, 11, 4), "80.00", "credit", description="Estorno Ana", category_id=loans.id)

    assert len((await sheet()).outside_items) == 2

"""Card payments in an ignored category, for the month sheet (ADR F0055).

The sheet counts a card's bill in the month its payment left the accounts, and
finds that payment among rows no category hides. An ignored category stays in
the balances (ADR F0032), so a payment filed in one left the accounts just the
same. Nothing here writes.
"""

import uuid
from collections.abc import Collection
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import dashboard_service
from app.services.card_credits import is_card_payment_credit, tx_amount_in_account_currency

#: How far apart a bank may date the two sides of one card payment.
_SIDES_APART = timedelta(days=5)


async def ignored_card_payments(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    account_ids: Optional[Collection[uuid.UUID]],
    start: date,
    until: date,
    currency: str,
    today: date,
) -> dict[uuid.UUID, tuple[uuid.UUID, Decimal]]:
    """The card each payment in an ignored category paid, and how much left, by
    the payment's id.

    The card is the other side of the payment's pair, else the one that
    received the same amount within a few days, one payment for one credit,
    else the only one the payment's words name.
    """
    from app.services import month_sheet_service as sheet

    chosen = [] if account_ids is None else [Transaction.account_id.in_(account_ids)]
    found = (
        await session.execute(
            select(Transaction, Account, Category)
            .join(Account, Account.id == Transaction.account_id)
            .join(Category, Category.id == Transaction.category_id)
            .where(
                Transaction.workspace_id == workspace_id,
                Account.type.in_(dashboard_service._CASH_ACCOUNT_TYPES),
                Transaction.type == "debit",
                Transaction.date >= start,
                Transaction.date <= until,
                Transaction.source != "opening_balance",
                Transaction.is_ignored.is_(False),
                Category.is_ignored.is_(True),
                *chosen,
            )
            .order_by(Transaction.date, Transaction.id)
        )
    ).unique().tuples().all()
    debits = [row for row in found if sheet._in_balance(row[0], row[1], today)]
    if not debits:
        return {}
    cards = {
        card.id: card
        for card in await session.scalars(
            select(Account).where(Account.workspace_id == workspace_id, Account.type == "credit_card")
        )
    }
    sides = await sheet._card_sides(session, workspace_id, [tx for tx, _, _ in debits], set(cards))
    paired = {side.id for side in sides.values()}
    credits = [
        tx
        for tx, category in (
            await session.execute(
                select(Transaction, Category)
                .outerjoin(Category, Category.id == Transaction.category_id)
                .where(
                    Transaction.account_id.in_(cards),
                    Transaction.type == "credit",
                    Transaction.is_ignored.is_(False),
                    Transaction.source != "opening_balance",
                    Transaction.date >= start - _SIDES_APART,
                    Transaction.date <= until + _SIDES_APART,
                )
            )
        ).unique().tuples().all()
        if tx.id not in paired and is_card_payment_credit(tx, category)
    ]
    paid_card: dict[uuid.UUID, uuid.UUID] = {}
    alone = []
    for tx, account, category in debits:
        if tx.transfer_pair_id is not None:
            if (side := sides.get(tx.transfer_pair_id)) is not None:
                paid_card[tx.id] = side.account_id
        elif sheet._pays_a_card(category.name, tx.description, tx.original_description):
            alone.append((tx, account))
    # The nearest two first: a payment the bank gave back and took again the
    # next day has one credit on the card.
    near = sorted(
        (
            (abs((tx.date - credit.date).days), str(tx.id), str(credit.id), tx, credit)
            for tx, account in alone
            for credit in credits
            if abs(tx.date - credit.date) <= _SIDES_APART
            and account.currency.upper() == cards[credit.account_id].currency.upper()
            and tx_amount_in_account_currency(tx, account.currency)
            == tx_amount_in_account_currency(credit, cards[credit.account_id].currency)
        ),
        key=lambda pair: pair[:3],
    )
    taken: set[uuid.UUID] = set()
    for _, _, _, tx, credit in near:
        if tx.id not in paid_card and credit.id not in taken:
            paid_card[tx.id] = credit.account_id
            taken.add(credit.id)
    words = {card_id: sheet._card_name_words(card) for card_id, card in cards.items()}
    for tx, _ in alone:
        if tx.id not in paid_card:
            named = sheet._named_card(words, tx.description, tx.original_description)
            if named is not None:
                paid_card[tx.id] = named
    rates: dict[str, Optional[Decimal]] = {}
    return {
        tx.id: (paid_card[tx.id], await sheet._cash_worth(session, tx, account, currency, rates))
        for tx, account, _ in debits
        if tx.id in paid_card
    }

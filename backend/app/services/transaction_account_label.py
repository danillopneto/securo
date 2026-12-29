"""Which account a transaction is on, in the words the person knows it by.

"Itaú" when one account carries that name, "Itaú (Ana)" when several do, and
the card that made the charge after it: "Ultravioleta (Ana) · Virtual", or its
ending when the card has no label (ADR F0048).
"""

import uuid
from collections import Counter, defaultdict
from typing import Iterable, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.account_card import AccountCard
from app.models.transaction import Transaction
from app.services.account_owner_service import owner_first_names


async def _account_names(
    session: AsyncSession, workspace_id: uuid.UUID, shown: Iterable[Account]
) -> dict[uuid.UUID, str]:
    """Each of `shown`, told apart from the workspace's open accounts of the
    same name: by its owner, else by its ending."""
    open_accounts = await session.scalars(
        select(Account).where(Account.workspace_id == workspace_id, Account.is_closed.is_(False))
    )
    by_name: dict[str, dict[uuid.UUID, Account]] = defaultdict(dict)
    for account in open_accounts:
        by_name[account.shown_name][account.id] = account
    # A closed account, or one shared in, is not among the open ones. It is set
    # against them without changing how they are called, so an open account has
    # one name whatever else is listed.
    groups = {account: by_name[account.shown_name] | {account.id: account} for account in shown}
    owners = await owner_first_names(
        session, workspace_id, {a.user_id for group in groups.values() if len(group) > 1 for a in group.values()}
    )

    names = {}
    for account, group in groups.items():
        name = account.shown_name
        if len(group) > 1:
            owner = owners.get(account.user_id)
            theirs = Counter(owners.get(other.user_id) for other in group.values())
            mark = owner if owner and theirs[owner] == 1 else account.masked_number or owner
            if mark:
                name = f"{name} ({mark})"
        names[account.id] = name
    return names


async def account_labels(
    session: AsyncSession, workspace_id: uuid.UUID, transactions: Sequence[Transaction]
) -> dict[uuid.UUID, str]:
    """The account and card of each transaction, keyed by transaction id. The
    transactions come with their `account` loaded."""
    accounts = {tx.account.id: tx.account for tx in transactions if tx.account}
    if not accounts:
        return {}
    names = await _account_names(session, workspace_id, accounts.values())
    cards: dict[tuple[uuid.UUID, str], str] = {}
    if any(tx.card_masked_number for tx in transactions):
        # Endings repeat across accounts, so a label is looked up within its own.
        rows = await session.scalars(select(AccountCard).where(AccountCard.account_id.in_(accounts)))
        cards = {(card.account_id, card.masked_number): (card.label or "").strip() for card in rows}

    labels = {}
    for tx in transactions:
        if not tx.account:
            continue
        label = names[tx.account.id]
        if tx.card_masked_number:
            card = cards.get((tx.account.id, tx.card_masked_number)) or tx.card_masked_number
            label = f"{label} · {card}"
        labels[tx.id] = label
    return labels

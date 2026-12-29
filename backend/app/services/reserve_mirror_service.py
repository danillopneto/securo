"""Setting aside the second line a savings box movement comes with (ADR F0033).

Mercado Pago's feed prints each deposit in a savings box (a "cofrinho") twice
in the checking account: "Dinheiro reservado Cofrinho X" as a debit, the money
that left, and a bare "Dinheiro reservado" of the same amount as a credit, the
box's side of it. A withdrawal does the same the other way round with "Dinheiro
retirado". The box is not an account here, so the bare line is money the
account never saw, and counting it shifts every earlier balance.

Money taken out to pay a Mercado Livre purchase has another bare line,
"Liberação de dinheiro", and its amount is a little higher than what reaches
the account (ADR F0057).

The bare line is marked ignored, as a person would do by hand. Only a pair with
a line of the running sync is looked at: history stays as it is, and a line a
person brings back stays back.
"""
import re
import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import noload

from app.models.bank_connection import BankConnection
from app.models.transaction import Transaction

ZERO = Decimal("0")

#: The two lines are written together: 0.05 to 0.2 seconds apart in real feeds.
MAX_GAP = timedelta(seconds=1)

_WORDING = re.compile(r"^dinheiro (reservado|retirado)(?:\s+(\S.*))?$", re.IGNORECASE)

#: The bare line of money taken out to pay a purchase.
_RELEASE = re.compile(r"^libera[cç][aã]o de dinheiro$", re.IGNORECASE)

#: How much of a release may not reach the account: 0.9% to 2% in real feeds.
MAX_RELEASE_LOSS = Decimal("0.05")

#: What the line that names the box is; the bare one is the opposite.
_NAMED_TYPE = {"reservado": "debit", "retirado": "credit"}


def _movement(tx: Transaction) -> Optional[tuple[str, bool, datetime]]:
    """`(verb, names a box, moment)` of a box line, or None for any other.

    Read from what the bank sent: a rule or a person may have renamed the row.
    A line without a time of day says nothing about being written together with
    another one, so it is not read as either.
    """
    raw = tx.raw_data if isinstance(tx.raw_data, dict) else {}
    words = str(raw.get("description") or "").strip()
    match = _WORDING.match(words)
    if match is None and not _RELEASE.match(words):
        return None
    try:
        moment = datetime.fromisoformat(str(raw.get("date")))
    except ValueError:
        return None
    if moment.tzinfo is None or not (
        moment.hour or moment.minute or moment.second or moment.microsecond
    ):
        return None
    verb, named = (
        (match.group(1).lower(), match.group(2) is not None) if match else ("retirado", False)
    )
    if (tx.type == _NAMED_TYPE[verb]) != named:
        return None
    return verb, named, moment


def _same_money(bare: Transaction, named: Transaction) -> bool:
    """The two lines' amounts agree: equal, or a release a little above what
    the account received."""
    if bare.amount == named.amount:
        return True
    raw = bare.raw_data if isinstance(bare.raw_data, dict) else {}
    if not _RELEASE.match(str(raw.get("description") or "").strip()):
        return False
    return ZERO < bare.amount - named.amount <= bare.amount * MAX_RELEASE_LOSS


def is_set_aside(tx: Transaction) -> bool:
    """A bare line left out as the box's side: never half of a transfer."""
    if not tx.is_ignored:
        return False
    movement = _movement(tx)
    return movement is not None and not movement[1]


async def ignore_mirrored_reserve_lines(
    session: AsyncSession, connection: BankConnection, new_ids: Optional[list[uuid.UUID]],
) -> set[uuid.UUID]:
    """Ignore the bare line of each box movement this sync brought.

    Returns the accounts that had a row ignored, so the caller can reconcile
    their opening balance. Does not commit.
    """
    if connection.provider != "pluggy" or not new_ids:
        return set()
    fresh = set(new_ids)

    def lines():
        return (
            select(Transaction)
            .where(
                Transaction.workspace_id == connection.workspace_id,
                Transaction.source == "sync",
            )
            .options(noload(Transaction.category_lines))
        )

    arrived = [
        tx
        for tx in (await session.execute(lines().where(Transaction.id.in_(fresh)))).scalars()
        if _movement(tx) is not None
    ]
    if not arrived:
        return set()

    # The other line may have come in an earlier sync. A day of slack covers
    # two moments on either side of midnight.
    nearby = (
        await session.execute(
            lines().where(
                Transaction.account_id.in_({tx.account_id for tx in arrived}),
                Transaction.date >= min(tx.date for tx in arrived) - timedelta(days=1),
                Transaction.date <= max(tx.date for tx in arrived) + timedelta(days=1),
            )
        )
    ).scalars()
    bare: list[tuple[Transaction, str, datetime]] = []
    named: list[tuple[Transaction, str, datetime]] = []
    for tx in nearby:
        movement = _movement(tx)
        if movement is not None:
            verb, names_box, moment = movement
            (named if names_box else bare).append((tx, verb, moment))

    # Closest first, each line in one pair at most: a bare line left without a
    # partner of its own is money of its own.
    pairs = sorted(
        (
            (abs(moment - other_moment), str(tx.id), str(other.id), tx, other)
            for tx, verb, moment in bare
            for other, other_verb, other_moment in named
            if verb == other_verb
            and tx.account_id == other.account_id
            and _same_money(tx, other)
            and tx.currency == other.currency
            and abs(moment - other_moment) <= MAX_GAP
        ),
        key=lambda pair: pair[:3],
    )
    used: set[uuid.UUID] = set()
    touched: set[uuid.UUID] = set()
    for _, _, _, tx, other in pairs:
        if tx.id in used or other.id in used:
            continue
        used |= {tx.id, other.id}
        if tx.id not in fresh and other.id not in fresh:
            continue
        if tx.is_ignored or other.is_ignored:
            continue
        # Linked or split by someone: theirs to decide.
        if tx.transfer_pair_id is not None or tx.has_category_lines:
            continue
        tx.is_ignored = True
        touched.add(tx.account_id)
    return touched

"""A detected pattern already covered by a record of the same payee (ADR F0031).

Detection compares a pattern with the existing records by merchant key: the
record's description or the key it was detected under. A person who renames a
record ("Spotify (Marlla)"), or creates it by hand, and whose bank later prints
the counterparty another way (a document number, then a name), leaves no key in
common, and the same pattern is created again.

The bills page (ADR F0019) lets a record name its payee (`BillDetail.payee_id`),
and synced transactions carry the payee they were filed under. A record that
names the payee of a pattern's latest transaction, in the same direction and
cadence and an amount in the same band, stands for that pattern.
"""

import uuid
from typing import Callable, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.bill import BillDetail
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction


async def pattern_payee(session: AsyncSession, transaction_ids: list[uuid.UUID]) -> Optional[uuid.UUID]:
    """The payee of the pattern's latest transaction, if it has one."""
    if not transaction_ids:
        return None
    return await session.scalar(
        select(Transaction.payee_id)
        .where(Transaction.id.in_(transaction_ids))
        .order_by(Transaction.date.desc(), Transaction.created_at.desc())
        .limit(1)
    )


async def record_payees(session: AsyncSession, record_ids: list[uuid.UUID]) -> dict[uuid.UUID, uuid.UUID]:
    """The payee each record names on the bills page."""
    if not record_ids:
        return {}
    rows = await session.execute(
        select(BillDetail.recurring_transaction_id, BillDetail.payee_id).where(
            BillDetail.recurring_transaction_id.in_(record_ids), BillDetail.payee_id.is_not(None)
        )
    )
    return {record_id: payee_id for record_id, payee_id in rows.tuples().all() if payee_id is not None}


def covered(
    records: list[RecurringTransaction],
    payees: dict[uuid.UUID, uuid.UUID],
    payee_id: Optional[uuid.UUID],
    same_terms: Callable[[RecurringTransaction], bool],
) -> bool:
    """Whether a record naming ``payee_id`` already stands for the pattern.

    ``same_terms`` is detection's own check of direction, cadence and amount
    for a record, with its name taken as matching: the payee stands in for it.
    """
    if payee_id is None:
        return False
    return any(payees.get(record.id) == payee_id and same_terms(record) for record in records)

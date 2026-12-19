"""Link a charge that arrived before its occurrence came due.

A bank can post a scheduled debit ahead of its date: Itaú sends a mortgage
installment through Pluggy days early, as a pending row dated on the day it
will be taken. Sync links an incoming charge to its bill on arrival, but a
charge that was already there when the bill came to match it (a bill detected
or corrected after the charge landed) waited for `generate_pending` to reach
the occurrence, and that only happens once the occurrence is due. Until then
the dashboard projected the occurrence beside the charge that pays it, and
every total counted the payment twice.

`generate_pending` asks this module about the first occurrence that is not yet
due. The match is the one it already uses for a due occurrence
(`find_real_tx_for_occurrence`), with the same window, amount tolerance and
description check, so nothing links early that would not link on the day.
"""
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.services import recurring_match_service


async def link_early_charge(
    session: AsyncSession, recurring: RecurringTransaction, effective: date
) -> Transaction | None:
    """Link the unlinked real charge that already pays the occurrence on
    ``effective``, and return it; None when no charge has arrived yet."""
    real = await recurring_match_service.find_real_tx_for_occurrence(
        session, recurring, effective
    )
    if real is None:
        return None
    real.recurring_transaction_id = recurring.id
    await session.flush()
    return real

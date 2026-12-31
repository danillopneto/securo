"""Preview or correct the synced Pluggy rows stored a day late (ADR F0050).

Pluggy sends a moment and the parser once kept its UTC day, so a movement
after 21:00 in Brazil was stored on the next day. The moment is still in
``raw_data``: each row whose date is the one that parser gave takes the day in
Brazil, and an installment's purchase date likewise. A row with any other date
(one the person changed, or a manual entry the sync adopted) stays as it is.

A card row's effective date follows only when it was worked out from the old
date; one set by its bill or by hand stays. Amounts are never touched, and the
next sync re-dates the account's opening balance if its first row moved.

The default is a read-only dry run that prints counts per account.

Usage:
    cd backend
    uv run python scripts/correct_pluggy_days.py
    uv run python scripts/correct_pluggy_days.py --apply --journal days.json
    uv run python scripts/correct_pluggy_days.py --undo days.json

Stop the Celery worker while it writes, so no sync runs beside it. ``--undo``
puts back each value that still is what ``--apply`` left.
"""

import argparse
import asyncio
import json
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from typing import Any, Optional
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

# This script is called directly from ``backend/scripts``. Make the backend
# package importable without requiring callers to configure PYTHONPATH.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.database import async_session_maker
from app.models.account import Account
from app.models.bank_connection import BankConnection
from app.models.credit_card_bill import CreditCardBill
from app.models.transaction import Transaction
from app.providers.pluggy import PluggyProvider, _add_months, transaction_day
from app.services.connection_service import ADOPTED_MANUAL_KEY
from app.services.credit_card_service import apply_effective_date

FIELDS = ("date", "effective_date", "installment_purchase_date")


def _readings(raw: Any) -> Optional[dict[str, tuple[date, date]]]:
    """Each day the payload gives, as (the older reading, the one in Brazil)."""
    read = PluggyProvider().parse_raw_transaction(raw) if isinstance(raw, dict) else None
    if read is None:
        return None
    older = date.fromisoformat(raw["date"][:10])
    purchase = read.previous_installment_purchase_date or read.installment_purchase_date
    if purchase and read.date != transaction_day(raw["date"]):
        # A future installment moved to its month from the purchase day.
        older = _add_months(purchase, (read.installment_number or 1) - 1)
    days = {"date": (older, read.date)}
    if read.previous_installment_purchase_date and read.installment_purchase_date:
        days["installment_purchase_date"] = (
            read.previous_installment_purchase_date, read.installment_purchase_date,
        )
    return days


def _values(row: Transaction) -> dict[str, Optional[str]]:
    return {name: day.isoformat() if (day := getattr(row, name)) else None for name in FIELDS}


async def correct(session: AsyncSession) -> tuple[list[dict], dict[str, Counter]]:
    """Correct the rows in the session, without committing.

    Returns the journal (each row's changed values, before and after) and the
    counts per account.
    """
    pluggy = select(BankConnection.id).where(BankConnection.provider == "pluggy")
    result = await session.execute(
        select(Transaction, Account, CreditCardBill.due_date)
        .join(Account, Account.id == Transaction.account_id)
        .outerjoin(CreditCardBill, CreditCardBill.id == Transaction.bill_id)
        .where(
            Transaction.source == "sync",
            Transaction.raw_data.is_not(None),
            or_(
                Transaction.source_connection_id.in_(pluggy),
                Transaction.source_connection_id.is_(None) & Account.connection_id.in_(pluggy),
            ),
        )
        .order_by(Transaction.date, Transaction.id)
        .with_for_update(of=Transaction)
    )
    journal: list[dict] = []
    counts: dict[str, Counter] = defaultdict(Counter)
    for row, account, bill_due in result.all():
        days = _readings(row.raw_data)
        if days is None:
            continue
        count = counts[f"{account.shown_name} ({account.type})"]
        before = _values(row)
        older, read = days["date"]
        if older != read:
            if row.date != older or row.raw_data.get(ADOPTED_MANUAL_KEY):
                count["kept, another date"] += 1
            else:
                stored_effective = row.effective_date
                apply_effective_date(row, account, bill_due_date=bill_due)
                derived = row.effective_date == stored_effective
                row.date = read
                if derived:
                    apply_effective_date(row, account, bill_due_date=bill_due)
                else:
                    row.effective_date = stored_effective
                count["date"] += 1
                count["date, another month"] += older.month != read.month
                count["effective date"] += row.effective_date != stored_effective
                count["effective date, another month"] += (
                    (row.effective_date.year, row.effective_date.month)
                    != (stored_effective.year, stored_effective.month)
                )
        older, read = days.get("installment_purchase_date", (None, None))
        if older is not None and row.installment_purchase_date == older:
            row.installment_purchase_date = read
            count["purchase date"] += 1
        after = _values(row)
        changed = [name for name in FIELDS if before[name] != after[name]]
        if changed:
            journal.append({
                "id": str(row.id),
                "before": {name: before[name] for name in changed},
                "after": {name: after[name] for name in changed},
            })
    return journal, counts


async def undo(session: AsyncSession, journal: list[dict]) -> Counter:
    """Put back the values a journal lists, where nothing changed them since."""
    count: Counter = Counter()
    for entry in journal:
        row = await session.get(Transaction, UUID(entry["id"]), with_for_update=True)
        if row is None:
            count["rows gone"] += 1
            continue
        current = _values(row)
        for name, value in entry["before"].items():
            if name not in FIELDS or current[name] != entry["after"][name]:
                count["changed since, kept"] += 1
                continue
            setattr(row, name, date.fromisoformat(value) if value else None)
            count["put back"] += 1
    return count


async def main(apply: bool, journal_path: Optional[Path], undo_path: Optional[Path]) -> int:
    async with async_session_maker() as session:
        if undo_path is not None:
            count = await undo(session, json.loads(undo_path.read_text(encoding="utf-8")))
            await session.commit()
            print(dict(count))
            return 0
        if apply and journal_path is None:
            print("Refusing --apply without --journal: it is what --undo reads.")
            return 2
        journal, counts = await correct(session)
        print(f"--- Pluggy days ({'APPLY' if apply else 'DRY RUN'}) ---")
        for name in sorted(counts):
            if found := {key: number for key, number in counts[name].items() if number}:
                print(f"{name}: {found}")
        print(f"rows to change: {len(journal)}")
        if not apply or journal_path is None:
            await session.rollback()
            return 0
        # Written before the commit, and never over an earlier journal.
        with journal_path.open("x", encoding="utf-8") as file:
            json.dump(journal, file, indent=1)
        await session.commit()
        print(f"done; undo with --undo {journal_path}")
        return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--apply", action="store_true", help="write the corrections")
    action.add_argument("--undo", type=Path, metavar="JOURNAL", help="put a journal's values back")
    parser.add_argument("--journal", type=Path, help="where --apply writes what it changed")
    arguments = parser.parse_args()
    raise SystemExit(asyncio.run(main(arguments.apply, arguments.journal, arguments.undo)))

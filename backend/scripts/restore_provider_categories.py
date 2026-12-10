"""Put synced Pluggy transactions back in the category they arrived with.

One-off repair for a workspace whose categories were changed by hand and
should go back to what the sync gave. Nothing records the category a posted
row arrived with, so it is worked out again the way the sync does it when a
row first lands (`connection_service.sync_connection`):

1. the first active rule, in priority order, whose conditions match the row
   and whose `set_category` names a category the workspace can use;
2. otherwise Pluggy's own category, from the payload kept in `raw_data`,
   mapped through `PLUGGY_CATEGORY_MAP` (only while the instance setting
   `use_provider_categories` is on).

`--pluggy-only` skips step 1. Only `category_id` is written: description,
payee, notes and the ignored flag stay as they are.

Left alone: rows split across categories, rows not from a Pluggy connection,
and, unless `--clear-unmatched`, rows for which neither step gives a category.

Known differences from the first sync, which this cannot reproduce:
- an installment took the category of the previous installment; here it is
  worked out like any other row;
- a generic transfer the sync read against the account holder's name or
  document is read without the holder (it is not stored), so it keeps
  Pluggy's generic label;
- the rules are today's rules, not the ones active when the row landed.

The default is a read-only dry run that prints counts only.

Usage (the backend container mounts ./backend at /app):
    docker compose exec backend python scripts/restore_provider_categories.py --workspace-id <uuid>
    docker compose exec backend python scripts/restore_provider_categories.py --workspace-id <uuid> --apply
"""

import argparse
import asyncio
from collections import Counter
from collections.abc import Callable, Collection, Iterable
from pathlib import Path
import sys
from typing import Optional
from uuid import UUID

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.database import async_session_maker  # noqa: E402
from app.models.account import Account  # noqa: E402
from app.models.bank_connection import BankConnection  # noqa: E402
from app.models.category import Category  # noqa: E402
from app.models.rule import Rule  # noqa: E402
from app.models.transaction import Transaction  # noqa: E402
from app.providers.pluggy import _transfer_category  # noqa: E402
from app.services import admin_service  # noqa: E402
from app.services.category_service import get_assignable_category_ids  # noqa: E402
from app.services.connection_service import PLUGGY_CATEGORY_MAP  # noqa: E402
from app.services.rule_engine import evaluate_conditions  # noqa: E402
from app.services.rule_service import get_transfer_unsafe_category_ids  # noqa: E402


def rule_category(
    tx: Transaction,
    rules: Iterable[Rule],
    assignable: Collection[UUID],
    transfer_unsafe: Collection[UUID],
) -> Optional[UUID]:
    """The category the rules give the row, as `apply_rule_actions` picks it."""
    is_transfer_leg = tx.transfer_pair_id is not None
    for rule in rules:
        if not evaluate_conditions(rule.conditions_op, rule.conditions or [], tx):
            continue
        for action in rule.actions or []:
            if action.get("op") != "set_category":
                continue
            try:
                category_id = UUID(str(action.get("value")))
            except (ValueError, AttributeError):
                continue
            if category_id not in assignable:
                continue
            if is_transfer_leg and category_id in transfer_unsafe:
                continue
            return category_id
    return None


def pluggy_app_name(label: Optional[str]) -> Optional[str]:
    """Pluggy's label as the app's category name (`_match_pluggy_category`)."""
    if not label:
        return None
    name = PLUGGY_CATEGORY_MAP.get(label)
    if not name and " - " in label:
        name = PLUGGY_CATEGORY_MAP.get(label.split(" - ")[0])
    return name


def original_category(
    tx: Transaction,
    *,
    rules: Iterable[Rule],
    assignable: Collection[UUID],
    transfer_unsafe: Collection[UUID],
    category_by_name: Callable[[str], Optional[UUID]],
    use_rules: bool,
    use_provider_categories: bool,
) -> Optional[UUID]:
    """The category the sync would give the row: rules first, then Pluggy."""
    if use_rules:
        found = rule_category(tx, rules, assignable, transfer_unsafe)
        if found is not None:
            return found
    if not use_provider_categories or not isinstance(tx.raw_data, dict):
        return None
    name = pluggy_app_name(_transfer_category(tx.raw_data, tx.type, None))
    return category_by_name(name) if name else None


async def main(
    workspace_id: UUID, apply: bool, use_rules: bool, clear_unmatched: bool
) -> int:
    async with async_session_maker() as session:
        categories = (
            await session.execute(
                select(Category.id, Category.name).where(Category.workspace_id == workspace_id)
            )
        ).all()
        if not categories:
            print("No categories in that workspace: check the --workspace-id.")
            return 2
        names = {cid: name for cid, name in categories}
        ids_by_name: dict[str, UUID] = {}
        for cid, name in categories:
            ids_by_name.setdefault(name, cid)

        transactions = list(
            (
                await session.execute(
                    select(Transaction)
                    .join(Account, Account.id == Transaction.account_id)
                    .join(BankConnection, BankConnection.id == Account.connection_id)
                    .where(
                        Transaction.workspace_id == workspace_id,
                        Transaction.source == "sync",
                        BankConnection.provider == "pluggy",
                    )
                )
            )
            .scalars()
            .all()
        )
        rules = (
            (
                await session.execute(
                    select(Rule)
                    .where(Rule.workspace_id == workspace_id, Rule.is_active == True)  # noqa: E712
                    .order_by(Rule.priority, Rule.id)
                )
            )
            .scalars()
            .all()
        )
        assignable = await get_assignable_category_ids(session, workspace_id)
        transfer_unsafe = await get_transfer_unsafe_category_ids(
            session, workspace_id, transactions
        )
        use_provider = await admin_service.use_provider_categories(session)

        totals: Counter[str] = Counter(scanned=len(transactions))
        moves: Counter[tuple[str, str]] = Counter()
        changes: list[tuple[Transaction, Optional[UUID]]] = []
        for tx in transactions:
            if tx.has_category_lines:
                totals["split, left alone"] += 1
                continue
            target = original_category(
                tx,
                rules=rules,
                assignable=assignable,
                transfer_unsafe=transfer_unsafe,
                category_by_name=ids_by_name.get,
                use_rules=use_rules,
                use_provider_categories=use_provider,
            )
            if target is None and not clear_unmatched:
                totals["no original found, left alone"] += 1
                continue
            if target == tx.category_id:
                totals["already in its original category"] += 1
                continue
            totals["would change"] += 1
            changes.append((tx, target))
            moves[
                (
                    names.get(tx.category_id, "(none)") if tx.category_id else "(none)",
                    names.get(target, "(none)") if target else "(none)",
                )
            ] += 1

        mode = "APPLY" if apply else "DRY RUN"
        print(f"--- restore provider categories ({mode}) ---")
        print(f"rules used: {'yes' if use_rules else 'no'} ({len(rules)} active)")
        print(f"provider categories setting: {'on' if use_provider else 'off'}")
        for key in (
            "scanned",
            "split, left alone",
            "no original found, left alone",
            "already in its original category",
            "would change",
        ):
            print(f"{key}: {totals[key]}")
        if moves:
            print("\nfrom -> to:")
            for (old, new), count in moves.most_common():
                print(f"  {old} -> {new}: {count}")

        if not apply:
            print("\nNothing written. Run again with --apply to write.")
            return 0

        for tx, target in changes:
            tx.category_id = target
        await session.commit()
        print(f"\nupdated: {len(changes)}")
        return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--workspace-id", type=UUID, required=True)
    parser.add_argument("--apply", action="store_true", help="write; omit for a dry run")
    parser.add_argument(
        "--pluggy-only",
        action="store_true",
        help="ignore rules and use only Pluggy's category",
    )
    parser.add_argument(
        "--clear-unmatched",
        action="store_true",
        help="uncategorize rows for which no original category is found",
    )
    args = parser.parse_args()
    raise SystemExit(
        asyncio.run(
            main(args.workspace_id, args.apply, not args.pluggy_only, args.clear_unmatched)
        )
    )

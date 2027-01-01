"""Finding purchases by what was bought (ADR F0035).

Apart from `purchase_item_service` because the transaction list and the global
search import it, and need nothing of how a receipt is read.
"""

import unicodedata
import uuid
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Optional, Union

from pydantic import ValidationError
from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.purchase_item import PurchaseItem, PurchaseItemRead, PurchaseReceipt
from app.models.transaction import Transaction
from app.schemas.purchase_items import PurchaseItemLine


def normalize_text(value: str) -> str:
    """Lower case, no accents, single spaces."""
    plain = unicodedata.normalize("NFKD", value)
    return " ".join("".join(c for c in plain if not unicodedata.combining(c)).lower().split())


def _like(term: str) -> str:
    escaped = normalize_text(term).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def has_item_like(workspace_id: uuid.UUID, term: str) -> ColumnElement[bool]:
    """Transactions of this workspace with an item whose name holds `term`."""
    return Transaction.id.in_(
        select(PurchaseItem.transaction_id).where(
            PurchaseItem.workspace_id == workspace_id,
            PurchaseItem.search_key.like(_like(term), escape="\\"),
        )
    )


async def items_like(
    session: AsyncSession, workspace_id: uuid.UUID, term: str, transaction_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[tuple[str, Optional[Decimal], str]]]:
    """The items `has_item_like` found each of these transactions by: name,
    amount and the receipt's currency, in the receipt's order."""
    if not transaction_ids or not normalize_text(term):
        return {}
    rows = await session.execute(
        select(
            PurchaseItem.transaction_id, PurchaseItem.description, PurchaseItem.amount,
            func.coalesce(PurchaseReceipt.currency, Transaction.currency),
        )
        .join(Transaction, Transaction.id == PurchaseItem.transaction_id)
        .outerjoin(PurchaseReceipt, PurchaseReceipt.transaction_id == PurchaseItem.transaction_id)
        .where(
            PurchaseItem.workspace_id == workspace_id,
            PurchaseItem.transaction_id.in_(transaction_ids),
            PurchaseItem.search_key.like(_like(term), escape="\\"),
        )
        .order_by(PurchaseItem.transaction_id, PurchaseItem.position)
    )
    found: dict[uuid.UUID, list[tuple[str, Optional[Decimal], str]]] = {}
    for transaction_id, description, amount, currency in rows:
        found.setdefault(transaction_id, []).append((description, amount, currency))
    return found


def _found(item: Union[PurchaseItem, PurchaseItemLine], transaction: Transaction, currency: Optional[str]) -> dict[str, Any]:
    unit_price = item.unit_price
    if unit_price is None and item.quantity and item.amount:
        unit_price = (item.amount / item.quantity).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    return {
        "description": item.description,
        "quantity": item.quantity,
        "unit": item.unit,
        "unit_price": unit_price,
        "amount": item.amount,
        "currency": currency or transaction.currency,
        "date": transaction.date,
        "bought_at": transaction.payee or transaction.description,
        "transaction_id": transaction.id,
    }


async def find_items(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    query: str,
    *,
    from_date: Optional[date] = None,
    to_date: Optional[date] = None,
    limit: int = 30,
    account_ids: Optional[list[uuid.UUID]] = None,
) -> tuple[list[dict[str, Any]], int]:
    """Items holding every word of `query`, the latest purchase first, and how many there are."""
    words = normalize_text(query).split()
    if not words:
        return [], 0
    where = [
        PurchaseItem.workspace_id == workspace_id,
        Transaction.workspace_id == workspace_id,
        *(PurchaseItem.search_key.like(_like(word), escape="\\") for word in words),
    ]
    if account_ids is not None:
        where.append(Transaction.account_id.in_(account_ids))
    if from_date:
        where.append(Transaction.date >= from_date)
    if to_date:
        where.append(Transaction.date <= to_date)
    total = await session.scalar(
        select(func.count(PurchaseItem.id))
        .join(Transaction, Transaction.id == PurchaseItem.transaction_id)
        .where(*where)
    )
    rows = await session.execute(
        select(PurchaseItem, Transaction, PurchaseReceipt.currency)
        .join(Transaction, Transaction.id == PurchaseItem.transaction_id)
        .outerjoin(PurchaseReceipt, PurchaseReceipt.transaction_id == PurchaseItem.transaction_id)
        .where(*where)
        .order_by(Transaction.date.desc(), Transaction.created_at.desc(), PurchaseItem.position)
        .limit(limit)
    )
    return [_found(item, transaction, currency) for item, transaction, currency in rows], total or 0


async def find_unchecked_items(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    query: str,
    *,
    from_date: Optional[date] = None,
    to_date: Optional[date] = None,
    account_ids: Optional[list[uuid.UUID]] = None,
) -> list[dict[str, Any]]:
    """`find_items` among what was read from a receipt and waits for a person to
    save it (ADR F0071). A purchase with saved items answers with those alone."""
    words = normalize_text(query).split()
    if not words:
        return []
    saved = select(PurchaseReceipt.id).where(
        PurchaseReceipt.transaction_id == PurchaseItemRead.transaction_id,
        PurchaseReceipt.workspace_id == workspace_id,
    )
    where = [
        PurchaseItemRead.workspace_id == workspace_id,
        Transaction.workspace_id == workspace_id,
        PurchaseItemRead.status == "done",
        ~saved.exists(),
    ]
    if account_ids is not None:
        where.append(Transaction.account_id.in_(account_ids))
    if from_date:
        where.append(Transaction.date >= from_date)
    if to_date:
        where.append(Transaction.date <= to_date)
    rows = await session.execute(
        select(PurchaseItemRead.result, Transaction)
        .join(Transaction, Transaction.id == PurchaseItemRead.transaction_id)
        .where(*where)
        .order_by(Transaction.date.desc(), Transaction.created_at.desc())
    )
    found = []
    for result, transaction in rows:
        for raw in (result or {}).get("items") or []:
            try:
                item = PurchaseItemLine.model_validate(raw)
            except ValidationError:
                continue
            name = normalize_text(item.description)
            if all(word in name for word in words):
                found.append(_found(item, transaction, result.get("currency")))
    return found

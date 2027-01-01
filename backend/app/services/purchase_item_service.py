"""The items of a purchase: kept by a person, proposed by a read (ADR F0035).

They hang off a transaction and change nothing of it but an empty note,
filled in with what the read says was bought (ADR F0070). A read of the receipt's
photos leaves a proposal; nothing is kept until the person saves it. The
receipt queue alone keeps items by itself, when they add up (ADR F0039).
"""

import logging
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.document_extraction import DocumentExtraction
from app.models.purchase_item import PurchaseItem, PurchaseItemRead, PurchaseReceipt
from app.models.transaction import Transaction
from app.models.transaction_attachment import TransactionAttachment
from app.providers import get_storage_provider
from app.schemas.purchase_items import (
    PurchaseItemLine,
    PurchaseItemsContent,
    PurchaseItemsRead,
    PurchaseItemsWrite,
    PurchaseReadStatus,
)
from app.services import document_ai_settings_service as ai_settings
from app.services.purchase_item_search import normalize_text
from app.services.receipt_note import person_locale, write_note
from app.services.workspace_status_service import hold_active

logger = logging.getLogger(__name__)

READABLE = ("application/pdf", "image/jpeg", "image/png", "image/webp")
_BUSY = ("pending", "processing")
MAX_PHOTOS = 12
# Nothing takes this long: the worker that had it is gone.
STUCK_AFTER = timedelta(minutes=15)


class PurchaseItemsError(Exception):
    """A refusal, with a code the UI translates."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def _transaction(session: AsyncSession, workspace_id: uuid.UUID, transaction_id: uuid.UUID) -> Transaction:
    found = await session.scalar(
        select(Transaction).where(Transaction.id == transaction_id, Transaction.workspace_id == workspace_id)
    )
    if found is None:
        raise PurchaseItemsError("not_found", "Transaction not found.", 404)
    return found


async def _current_read(
    session: AsyncSession, workspace_id: uuid.UUID, transaction_id: uuid.UUID
) -> Optional[PurchaseItemRead]:
    return await session.scalar(
        select(PurchaseItemRead)
        .where(PurchaseItemRead.transaction_id == transaction_id, PurchaseItemRead.workspace_id == workspace_id)
        .execution_options(populate_existing=True)
    )


def _is_stuck(read: PurchaseItemRead) -> bool:
    """Its worker was lost: nothing will ever finish it."""
    updated = read.updated_at if read.updated_at.tzinfo else read.updated_at.replace(tzinfo=timezone.utc)
    return read.status in _BUSY and _now() - updated > STUCK_AFTER


def _proposal(result: dict[str, Any], transaction: Transaction) -> PurchaseItemsContent:
    return PurchaseItemsContent(
        items=[PurchaseItemLine.model_validate(item) for item in result.get("items") or []],
        currency=result.get("currency") or transaction.currency,
        total=result.get("total"),
        discount=result.get("discount") or Decimal("0"),
        extra=result.get("extra") or Decimal("0"),
    )


async def _from_receipt_reader(session: AsyncSession, transaction: Transaction) -> Optional[PurchaseItemsContent]:
    """What the receipt reader (ADR 0037) had already read of this purchase.

    It keeps the lines with the document and shows them nowhere, so a receipt
    attached through it needs no second read.
    """
    result = await session.scalar(
        select(DocumentExtraction.result)
        .where(
            DocumentExtraction.workspace_id == transaction.workspace_id,
            DocumentExtraction.transaction_id == transaction.id,
            DocumentExtraction.kind == "receipt",
            DocumentExtraction.status == "done",
        )
        .order_by(DocumentExtraction.created_at.desc())
        .limit(1)
    )
    if not result or not result.get("items"):
        return None
    return _proposal({**result, "discount": None, "extra": None}, transaction)


async def get_items(session: AsyncSession, workspace_id: uuid.UUID, transaction_id: uuid.UUID) -> PurchaseItemsRead:
    transaction = await _transaction(session, workspace_id, transaction_id)
    out = PurchaseItemsRead(transaction_id=transaction_id)

    receipt = await session.scalar(
        select(PurchaseReceipt).where(
            PurchaseReceipt.transaction_id == transaction_id, PurchaseReceipt.workspace_id == workspace_id
        )
    )
    if receipt is not None:
        items = await session.scalars(
            select(PurchaseItem)
            .where(PurchaseItem.transaction_id == transaction_id, PurchaseItem.workspace_id == workspace_id)
            .order_by(PurchaseItem.position)
        )
        out.saved = PurchaseItemsContent(
            items=[PurchaseItemLine.model_validate(item, from_attributes=True) for item in items],
            currency=receipt.currency, total=receipt.total, discount=receipt.discount, extra=receipt.extra,
        )

    read = await _current_read(session, workspace_id, transaction_id)
    if read is not None:
        stuck = _is_stuck(read)
        out.read = PurchaseReadStatus.model_validate({
            "status": "failed" if stuck else read.status,
            "attachment_ids": read.attachment_ids,
            "error_code": "timeout" if stuck else read.error_code,
        })
        if read.status == "done" and read.result:
            out.proposal = _proposal(read.result, transaction)
    elif out.saved is None:
        out.proposal = await _from_receipt_reader(session, transaction)
    return out


async def save_items(
    session: AsyncSession, workspace_id: uuid.UUID, transaction_id: uuid.UUID, data: PurchaseItemsWrite
) -> PurchaseItemsRead:
    """Keep these items in place of whatever was there. None at all forgets the receipt."""
    transaction = await _transaction(session, workspace_id, transaction_id)
    # Before `put_items`, which ends the read.
    read = await _current_read(session, workspace_id, transaction_id)
    summary = (read.result or {}).get("summary") if read is not None and data.items else None
    await put_items(session, transaction, data)
    note = None
    if summary:
        note = await write_note(session, transaction, summary, await person_locale(session, transaction.user_id))
    try:
        await session.commit()
    except IntegrityError as exc:  # two saves at once
        await session.rollback()
        raise PurchaseItemsError("changed_meanwhile", "These items were just saved by someone else.", 409) from exc
    out = await get_items(session, workspace_id, transaction_id)
    out.note = note
    return out


async def put_items(
    session: AsyncSession, transaction: Transaction, data: PurchaseItemsWrite
) -> Optional[PurchaseReceipt]:
    """`save_items` for a caller with more to write: does not commit."""
    workspace_id, transaction_id = transaction.workspace_id, transaction.id
    currency = data.currency or transaction.currency
    receipt: Optional[PurchaseReceipt] = None
    for model in (PurchaseItem, PurchaseReceipt, PurchaseItemRead):
        await session.execute(
            delete(model).where(model.transaction_id == transaction_id, model.workspace_id == workspace_id)
        )
    if data.items:
        receipt = PurchaseReceipt(
            id=uuid.uuid4(), workspace_id=workspace_id, transaction_id=transaction_id, currency=currency,
            total=data.total, discount=data.discount, extra=data.extra,
        )
        session.add(receipt)
        session.add_all(
            PurchaseItem(
                workspace_id=workspace_id, transaction_id=transaction_id, position=position,
                description=item.description, search_key=normalize_text(item.description)[:400],
                quantity=item.quantity, unit=item.unit, unit_price=item.unit_price, amount=item.amount,
            )
            for position, item in enumerate(data.items)
        )
    return receipt


async def transactions_with_items(session: AsyncSession, workspace_id: uuid.UUID) -> list[uuid.UUID]:
    rows = await session.scalars(
        select(PurchaseReceipt.transaction_id).where(PurchaseReceipt.workspace_id == workspace_id)
    )
    return list(rows)


# --- Reading the photos ----------------------------------------------------------


async def start_read(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    transaction_id: uuid.UUID,
    attachment_ids: list[uuid.UUID],
) -> PurchaseItemRead:
    """Record what is to be read, for the caller to queue."""
    await _transaction(session, workspace_id, transaction_id)
    ids = list(dict.fromkeys(attachment_ids))
    if len(ids) > MAX_PHOTOS:
        raise PurchaseItemsError("too_many_photos", f"At most {MAX_PHOTOS} photos can be read at once.")
    files = {
        file.id: file
        for file in await session.scalars(
            select(TransactionAttachment).where(
                TransactionAttachment.id.in_(ids),
                TransactionAttachment.transaction_id == transaction_id,
                TransactionAttachment.workspace_id == workspace_id,
            )
        )
    }
    if len(files) != len(ids):
        raise PurchaseItemsError("not_found", "Attachment not found.", 404)
    if any(file.content_type not in READABLE for file in files.values()):
        raise PurchaseItemsError("unsupported_file", "Only PDF, PNG, JPEG and WebP files can be read.")

    resolved = await ai_settings.resolve_model(session, workspace_id)
    if not resolved.configured:
        raise PurchaseItemsError("not_configured", "No model is set up to read documents.", 409)
    if (await ai_settings.vision_for(resolved)).vision == "no":
        raise PurchaseItemsError("vision_required", f"The model {resolved.model} does not read images.", 409)

    current = await _current_read(session, workspace_id, transaction_id)
    if current is not None:
        if current.status in _BUSY and not _is_stuck(current):
            raise PurchaseItemsError("already_reading", "The photos are already being read.", 409)
        await session.delete(current)
        await session.flush()
    # A new row, not the old one again: a worker still holding the old id
    # finds nothing and writes nothing.
    read = PurchaseItemRead(
        workspace_id=workspace_id, transaction_id=transaction_id,
        attachment_ids=[str(i) for i in ids], status="pending", model=resolved.model,
    )
    session.add(read)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise PurchaseItemsError("already_reading", "The photos are already being read.", 409) from exc
    return read


async def discard_read(session: AsyncSession, workspace_id: uuid.UUID, transaction_id: uuid.UUID) -> None:
    await _transaction(session, workspace_id, transaction_id)
    await session.execute(
        delete(PurchaseItemRead).where(
            PurchaseItemRead.transaction_id == transaction_id, PurchaseItemRead.workspace_id == workspace_id
        )
    )
    await session.commit()


async def _finish(session: AsyncSession, workspace_id: uuid.UUID, read_id: uuid.UUID, **values: Any) -> None:
    """Write a read's outcome, unless it was discarded or its workspace suspended (ADR 0052)."""
    if workspace_id not in await hold_active(session, [workspace_id]):
        await session.rollback()
        return
    read = await session.get(PurchaseItemRead, read_id, populate_existing=True)
    if read is not None:
        for name, value in values.items():
            setattr(read, name, value)
    await session.commit()


async def mark_unqueued(session: AsyncSession, read: PurchaseItemRead, exc: Exception) -> None:
    logger.error("Could not queue the read of purchase items %s: %s", read.id, exc)
    read.status, read.error_code = "failed", "queue_unavailable"
    await session.commit()


async def run_read(session: AsyncSession, workspace_id: uuid.UUID, read_id: uuid.UUID) -> None:
    """Called by the worker. Every outcome is recorded."""
    # Only where a read runs: they bring the agents module's providers in,
    # and the API process has no use for them with the module off (ADR 0004).
    from app.services.document_reader import ReaderError
    from app.services.purchase_items_reader import read_items

    read = await session.scalar(
        select(PurchaseItemRead).where(PurchaseItemRead.id == read_id, PurchaseItemRead.workspace_id == workspace_id)
    )
    if read is None or read.status not in _BUSY:
        return
    if workspace_id not in await hold_active(session, [workspace_id]):
        await session.rollback()
        return
    ids = [uuid.UUID(value) for value in read.attachment_ids]
    transaction_id = read.transaction_id
    owner_id = await session.scalar(
        select(Transaction.user_id).where(Transaction.id == transaction_id, Transaction.workspace_id == workspace_id)
    )
    locale = await person_locale(session, owner_id)
    read.status = "processing"
    await session.commit()
    try:
        keys = {
            row.id: row.storage_key
            for row in await session.execute(
                select(TransactionAttachment.id, TransactionAttachment.storage_key).where(
                    TransactionAttachment.id.in_(ids),
                    TransactionAttachment.transaction_id == transaction_id,
                    TransactionAttachment.workspace_id == workspace_id,
                )
            )
        }
        if len(keys) != len(ids):
            raise ReaderError("photo_missing", "A photo was deleted before it was read.")
        resolved = await ai_settings.resolve_model(session, workspace_id)
        if not resolved.configured:
            raise ReaderError("not_configured", "No model is set up to read documents.")
        provider = ai_settings.build_provider(resolved)
        # No transaction stays open while the model answers.
        await session.commit()
        storage = get_storage_provider()
        files = [await storage.download(keys[i]) for i in ids]
        result = await read_items(provider, resolved.model, files, locale=locale)
    except ReaderError as exc:
        logger.warning("Purchase items %s could not be read: %s", read_id, exc.code)
        await session.rollback()
        await _finish(
            session, workspace_id, read_id, status="failed", error_code=exc.code, error=exc.message[:2000],
        )
        return
    except Exception as exc:  # the worker must always leave a final state
        logger.exception("Reading purchase items %s failed", read_id)
        await session.rollback()
        await _finish(
            session, workspace_id, read_id, status="failed", error_code="internal_error", error=str(exc)[:2000],
        )
        return
    await _finish(session, workspace_id, read_id, status="done", model=resolved.model, result=result)

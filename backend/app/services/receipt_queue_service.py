"""Receipts sent before their transaction arrives (ADR F0039).

A receipt is read once, when it is sent. Its transaction is looked for right
after and again whenever transactions land. When exactly one is possible and
the shop's name or the card confirms it, the photos become its attachments and
the items its purchase items; in every other case a person decides.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import uuid
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Optional

from pydantic import ValidationError
from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.config import get_settings
from app.models.account import Account
from app.models.purchase_item import PurchaseItem, PurchaseItemRead, PurchaseReceipt
from app.models.queued_receipt import QueuedReceipt
from app.models.transaction import Transaction
from app.models.transaction_attachment import TransactionAttachment
from app.providers import get_storage_provider
from app.schemas.purchase_items import PurchaseItemsWrite
from app.schemas.receipt_queue import (
    QueuedReceiptRead,
    ReceiptCandidate,
    ReceiptFile,
    ReceiptQueueRead,
    ReceiptTransaction,
    TypedReceipt,
)
from app.schemas.transaction import TransactionCreate
from app.services import attachment_service, notification_service, purchase_item_service
from app.services import document_ai_settings_service as ai_settings
from app.services.photo_shrink import shrink_photo
from app.services.receipt_note import clean_summary, person_locale, take_note_back, write_note
from app.services.receipt_queue_matching import Candidate, find_candidates, items_add_up, verdict
from app.services.workspace_status_service import hold_active

logger = logging.getLogger(__name__)

# Read, and still without its transaction.
OPEN = ("waiting", "review")
MAX_PHOTOS = 12
MAX_OPEN = 200
# Nothing takes this long: the worker that had it is gone.
STUCK_AFTER = timedelta(minutes=15)
# A purchase that has not arrived by now probably never will on its own.
GIVE_UP_AFTER = timedelta(days=10)
# How long a linked receipt can still be undone. Its attachments stay.
KEEP_LINKED = timedelta(days=30)
# Failures that may pass on their own, tried again by the hourly search.
_PASSING = ("provider_error", "timeout", "queue_unavailable")
MAX_ATTEMPTS = 3
_LINKED_SHOWN = 50
# In a receipt's items once a person saved them: they are right even when they
# don't add up.
_CHECKED = "checked"


class ReceiptQueueError(Exception):
    """A refusal, with a code the UI translates."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def max_photos() -> int:
    """All of a receipt's photos have to fit on its transaction."""
    return min(MAX_PHOTOS, get_settings().storage_max_attachments_per_transaction)


async def _get(
    session: AsyncSession, workspace_id: uuid.UUID, receipt_id: uuid.UUID, *, lock: bool = False
) -> QueuedReceipt:
    query = (
        select(QueuedReceipt)
        .where(QueuedReceipt.id == receipt_id, QueuedReceipt.workspace_id == workspace_id)
        .execution_options(populate_existing=True)
    )
    receipt = await session.scalar(query.with_for_update() if lock else query)
    if receipt is None:
        raise ReceiptQueueError("not_found", "Receipt not found.", 404)
    return receipt


def _is_stuck(receipt: QueuedReceipt) -> bool:
    return (
        receipt.status in ("pending", "processing", "linking")
        and _now() - _aware(receipt.updated_at) > STUCK_AFTER
    )


# --- Sending -----------------------------------------------------------------------


async def _check_room(session: AsyncSession, workspace_id: uuid.UUID) -> None:
    waiting = await session.scalar(
        select(func.count()).where(QueuedReceipt.workspace_id == workspace_id, QueuedReceipt.status != "linked")
    )
    if (waiting or 0) >= MAX_OPEN:
        raise ReceiptQueueError("queue_full", f"The queue holds at most {MAX_OPEN} receipts.", 409)


async def _check_new(session: AsyncSession, workspace_id: uuid.UUID, fingerprint: str) -> None:
    if await session.scalar(
        select(QueuedReceipt.id).where(
            QueuedReceipt.workspace_id == workspace_id, QueuedReceipt.fingerprint == fingerprint
        ).limit(1)
    ):
        raise ReceiptQueueError("already_queued", "This receipt was already sent.", 409)


async def add_receipt(
    session: AsyncSession, workspace_id: uuid.UUID, user_id: uuid.UUID, uploads: list[tuple[str, bytes]]
) -> QueuedReceipt:
    """Store the photos of one receipt, for the caller to queue its read."""
    # Only where documents are read: it brings the agents module in (ADR 0004).
    from app.services.document_extraction_service import _CONTENT_TYPES, stored_filename
    from app.services.document_reader import sniff

    if not uploads:
        raise ReceiptQueueError("empty_document", "The file is empty.")
    if len(uploads) > max_photos():
        raise ReceiptQueueError("too_many_photos", f"A receipt takes at most {max_photos()} photos.")
    limit = get_settings().document_ai_max_file_size_mb
    checked: list[tuple[str, str, bytes]] = []
    for filename, content in uploads:
        if not content:
            raise ReceiptQueueError("empty_document", "The file is empty.")
        if len(content) > limit * 1024 * 1024:
            raise ReceiptQueueError("file_too_large", f"File too large. Maximum size is {limit} MB.", 413)
        file_type = sniff(content)
        if file_type is None:
            raise ReceiptQueueError("unsupported_file", "Only PDF, PNG, JPEG and WebP files can be read.")
        name = stored_filename(filename, file_type)
        try:
            # What the transaction would refuse later is refused now.
            attachment_service._validate_file(name, len(content))
        except ValueError as exc:
            raise ReceiptQueueError("attachment_refused", str(exc)) from exc
        checked.append((name, _CONTENT_TYPES[file_type], content))

    resolved = await ai_settings.resolve_model(session, workspace_id)
    if not resolved.configured:
        raise ReceiptQueueError("not_configured", "No model is set up to read documents.", 409)
    if (await ai_settings.vision_for(resolved)).vision == "no":
        raise ReceiptQueueError("vision_required", f"The model {resolved.model} does not read images.", 409)

    await _check_room(session, workspace_id)
    hashes = sorted(hashlib.sha256(content).hexdigest() for _, _, content in checked)
    fingerprint = hashlib.sha256("".join(hashes).encode()).hexdigest()
    await _check_new(session, workspace_id, fingerprint)

    receipt_id = uuid.uuid4()
    storage = get_storage_provider()
    files: list[dict[str, Any]] = []
    try:
        for position, (name, content_type, content) in enumerate(checked):
            # After the fingerprint, which is of the files as they were sent.
            name, smaller = await asyncio.to_thread(shrink_photo, name, content)
            if smaller is not content:
                content, content_type = smaller, "image/jpeg"
            stored = await storage.upload(
                f"{workspace_id}/receipts/{receipt_id}/{position}_{name}", content, content_type
            )
            files.append(
                {"key": stored.storage_key, "name": name, "content_type": content_type, "size": stored.size}
            )
        receipt = QueuedReceipt(
            id=receipt_id, workspace_id=workspace_id, user_id=user_id, status="pending",
            files=files, fingerprint=fingerprint, model=resolved.model,
        )
        session.add(receipt)
        await session.commit()
    except Exception:
        await session.rollback()
        await attachment_service.delete_storage_files([file["key"] for file in files])
        raise
    return receipt


def typed_items(data: TypedReceipt) -> dict[str, Any]:
    """The items as a read leaves them."""
    content = data.model_dump(mode="json", include={"currency", "total", "discount", "extra", "items"})
    lines = sum((line.amount for line in data.items if line.amount is not None), Decimal("0"))
    if lines == data.total:
        # Already in the prices, as in `clean_answer`: nothing to take off or add.
        content["discount"] = content["extra"] = "0"
    return content


def _typed_fingerprint(data: TypedReceipt) -> str:
    # What the paper says, whatever the app wrote differently the second time.
    lines = sorted(str(line.amount.quantize(Decimal("0.01"))) for line in data.items if line.amount is not None)
    parts = [data.purchased_on.isoformat(), str(data.total.quantize(Decimal("0.01"))), data.currency, data.kind, *lines]
    return hashlib.sha256("|".join(["typed", *parts]).encode()).hexdigest()


async def check_typed(session: AsyncSession, workspace_id: uuid.UUID, data: TypedReceipt) -> None:
    """Refuse what `add_typed` would, before the person is asked."""
    if not ai_settings.document_ai_available():
        raise ReceiptQueueError("not_available", "This Securo has no receipts queue.", 404)
    # The rule the reader follows: a day further off is a misread one.
    today = app_today()
    if not today - timedelta(days=400) <= data.purchased_on <= today + timedelta(days=1):
        raise ReceiptQueueError("invalid_date", "The receipt's date is in the future or more than 400 days ago.")
    await _check_room(session, workspace_id)
    await _check_new(session, workspace_id, _typed_fingerprint(data))


async def look_alikes(session: AsyncSession, workspace_id: uuid.UUID, data: TypedReceipt) -> int:
    """How many receipts of the same day and total are here already, perhaps this one's photos."""
    return await session.scalar(
        select(func.count()).where(
            QueuedReceipt.workspace_id == workspace_id,
            QueuedReceipt.purchased_on == data.purchased_on,
            QueuedReceipt.total == data.total,
        )
    ) or 0


async def add_typed(
    session: AsyncSession, workspace_id: uuid.UUID, user_id: uuid.UUID, data: TypedReceipt
) -> QueuedReceipt:
    """Keep a receipt another app read, for the caller to queue the search.

    It has no photos. Its items are a read like any other: kept with the
    purchase when they add up, left there as a proposal when they don't."""
    await check_typed(session, workspace_id, data)
    receipt = QueuedReceipt(
        id=uuid.uuid4(), workspace_id=workspace_id, user_id=user_id, status="waiting", files=[],
        fingerprint=_typed_fingerprint(data), merchant=data.merchant, purchased_on=data.purchased_on,
        total=data.total, currency=data.currency, kind=data.kind, card_digits=data.card_digits,
        items=typed_items(data), summary=clean_summary(data.summary),
    )
    session.add(receipt)
    await session.commit()
    return receipt


async def mark_unqueued(session: AsyncSession, receipt: QueuedReceipt, exc: Exception) -> None:
    logger.error("Could not queue the read of receipt %s: %s", receipt.id, exc)
    _fail(receipt, "queue_unavailable", str(exc))
    await session.commit()


def _fail(receipt: QueuedReceipt, code: str, message: str = "") -> None:
    receipt.status, receipt.reason = "failed", None
    receipt.error_code, receipt.error = code, message[:2000] or None
    # One that may pass on its own is tried again first, without bothering anyone.
    waits = code in _PASSING and receipt.attempts < MAX_ATTEMPTS
    receipt.attention_at = None if waits else (receipt.attention_at or _now())


async def retry(session: AsyncSession, workspace_id: uuid.UUID, receipt_id: uuid.UUID) -> QueuedReceipt:
    """Have a failed read tried again, for the caller to queue."""
    receipt = await _get(session, workspace_id, receipt_id, lock=True)
    if receipt.status != "failed" and not (_is_stuck(receipt) and receipt.status != "linking"):
        raise ReceiptQueueError("not_retryable", "Only a failed read can be tried again.", 409)
    receipt.status, receipt.error_code, receipt.error = "pending", None, None
    receipt.attention_at, receipt.attempts, receipt.updated_at = None, 0, _now()
    await session.commit()
    return receipt


# --- Reading, in the worker ----------------------------------------------------------


async def run_read(session: AsyncSession, workspace_id: uuid.UUID, receipt_id: uuid.UUID) -> None:
    """Read one receipt, then look for its transaction. Every outcome is recorded."""
    from app.services.document_reader import ReaderError
    from app.services.receipt_queue_reader import read_receipt

    if workspace_id not in await hold_active(session, [workspace_id]):
        await session.rollback()
        return
    # Of two workers given the same receipt, one gets it.
    claimed = await session.execute(
        update(QueuedReceipt)
        .where(
            QueuedReceipt.id == receipt_id,
            QueuedReceipt.workspace_id == workspace_id,
            QueuedReceipt.status == "pending",
        )
        .values(status="processing", attempts=QueuedReceipt.attempts + 1, updated_at=_now())
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    if getattr(claimed, "rowcount", 0) != 1:
        return
    receipt = await _get(session, workspace_id, receipt_id)
    attempt = receipt.attempts
    keys = [file["key"] for file in receipt.files]
    values: dict[str, Any] = {}
    failure: Optional[tuple[str, str]] = None
    model = None
    try:
        resolved = await ai_settings.resolve_model(session, workspace_id)
        if not resolved.configured:
            raise ReaderError("not_configured", "No model is set up to read documents.")
        model = resolved.model
        provider = ai_settings.build_provider(resolved)
        locale = await person_locale(session, receipt.user_id)
        # No transaction stays open while the model answers.
        await session.commit()
        storage = get_storage_provider()
        values = await read_receipt(
            provider, resolved.model, [await storage.download(key) for key in keys], locale
        )
    except ReaderError as exc:
        logger.warning("Receipt %s could not be read: %s", receipt_id, exc.code)
        failure = (exc.code, exc.message)
    except Exception as exc:  # the worker must always leave a final state
        logger.exception("Reading receipt %s failed", receipt_id)
        failure = ("internal_error", str(exc))
    await session.rollback()

    if workspace_id not in await hold_active(session, [workspace_id]):
        await session.rollback()
        return
    try:
        receipt = await _get(session, workspace_id, receipt_id, lock=True)
    except ReceiptQueueError:  # discarded while it was read
        await session.rollback()
        return
    if receipt.status != "processing" or receipt.attempts != attempt:  # given up on, and tried again since
        await session.rollback()
        return
    if failure is not None:
        _fail(receipt, *failure)
    else:
        for name, value in values.items():
            setattr(receipt, name, value)
        receipt.status, receipt.model = "waiting", model
        receipt.error_code = receipt.error = receipt.attention_at = None
    await session.commit()
    linked = [receipt_id] if failure is None and await _settle(session, workspace_id, receipt_id) else []
    await _tell(session, workspace_id, linked)


# --- Looking for the transaction ------------------------------------------------------


async def _settle(session: AsyncSession, workspace_id: uuid.UUID, receipt_id: uuid.UUID) -> bool:
    """Link this receipt if it can be, or say what it waits for. True when it was linked."""
    if workspace_id not in await hold_active(session, [workspace_id]):
        await session.rollback()
        return False
    receipt = await _get(session, workspace_id, receipt_id, lock=True)
    if receipt.status not in OPEN:
        await session.rollback()
        return False
    found = await find_candidates(session, receipt)
    match, reason = verdict(receipt, found)
    if match is not None:
        try:
            await _link(session, workspace_id, receipt_id, match.transaction.id, by="auto")
            return True
        except ReceiptQueueError as exc:
            # Someone attached a file meanwhile, or storage failed: the next search tries again.
            logger.warning("Receipt %s was not linked: %s", receipt_id, exc.code)
            return False
    if reason is None and _now() - _aware(receipt.created_at) > GIVE_UP_AFTER:
        reason = "not_found"
    status = "review" if reason else "waiting"
    if (receipt.status, receipt.reason) != (status, reason):
        receipt.status, receipt.reason = status, reason
        receipt.attention_at = _now() if reason else None
    await session.commit()
    return False


async def search(session: AsyncSession, workspace_id: uuid.UUID) -> list[uuid.UUID]:
    """Look for every open receipt's transaction, after a sync and every hour.

    Returns the receipts to be read again, for the caller to queue."""
    if workspace_id not in await hold_active(session, [workspace_id]):
        await session.rollback()
        return []
    again = await _tidy(session, workspace_id)
    ids = (
        await session.scalars(
            select(QueuedReceipt.id)
            .where(QueuedReceipt.workspace_id == workspace_id, QueuedReceipt.status.in_(OPEN))
            .order_by(QueuedReceipt.created_at, QueuedReceipt.id)
        )
    ).all()
    await session.commit()
    linked = []
    for receipt_id in ids:
        try:
            if await _settle(session, workspace_id, receipt_id):
                linked.append(receipt_id)
        except Exception:  # one receipt never keeps the others waiting
            await session.rollback()
            logger.exception("Looking for the transaction of receipt %s failed", receipt_id)
    await _tell(session, workspace_id, linked)
    return again


async def _tidy(session: AsyncSession, workspace_id: uuid.UUID) -> list[uuid.UUID]:
    """What time alone changes: lost workers, reads to repeat, deleted
    transactions, and links too old to undo. Commits."""
    mine = QueuedReceipt.workspace_id == workspace_id
    again: list[uuid.UUID] = []
    old_files: list[str] = []
    rows = await session.scalars(
        select(QueuedReceipt)
        .where(mine, or_(
            QueuedReceipt.status.in_(("pending", "processing", "linking", "failed")),
            and_(QueuedReceipt.status == "linked", or_(
                QueuedReceipt.transaction_id.is_(None), QueuedReceipt.linked_at < _now() - KEEP_LINKED,
            )),
        ))
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    )
    for receipt in rows.all():
        if receipt.status == "linked":
            if receipt.linked_at is not None and _aware(receipt.linked_at) < _now() - KEEP_LINKED:
                old_files += [file["key"] for file in receipt.files]
                await session.delete(receipt)
            else:
                # Its transaction was deleted, attachments and all: look for another.
                _reopen(receipt)
            continue
        if receipt.status == "linking":
            if _is_stuck(receipt):
                receipt.status = "waiting"
            continue
        if _is_stuck(receipt):
            _fail(receipt, "timeout")
        if receipt.status == "failed" and receipt.error_code in _PASSING and receipt.attempts < MAX_ATTEMPTS:
            receipt.status, receipt.updated_at = "pending", _now()
            receipt.error_code = receipt.error = None
            again.append(receipt.id)
    await session.commit()
    await attachment_service.delete_storage_files(old_files)
    return again


def _reopen(receipt: QueuedReceipt) -> None:
    receipt.status, receipt.reason = "waiting", None
    receipt.transaction_id = receipt.linked_by = receipt.linked_at = receipt.placed = None


async def workspaces_with_receipts(session: AsyncSession) -> list[uuid.UUID]:
    return list(await session.scalars(select(QueuedReceipt.workspace_id).distinct()))


async def _tell(session: AsyncSession, workspace_id: uuid.UUID, linked: list[uuid.UUID]) -> None:
    receipts = []
    for receipt_id in linked:
        receipt = await session.get(QueuedReceipt, receipt_id, populate_existing=True)
        if receipt is not None:
            receipts.append(receipt)
    await notification_service.receipts_linked(session, workspace_id, receipts)
    await notification_service.receipts_changed(session, workspace_id)


# --- Correcting what was read ------------------------------------------------------------


async def save_items(
    session: AsyncSession, workspace_id: uuid.UUID, receipt_id: uuid.UUID, data: PurchaseItemsWrite
) -> QueuedReceiptRead:
    """Keep the items as the person left them. A corrected total is looked for at once."""
    receipt = await _get(session, workspace_id, receipt_id, lock=True)
    if receipt.status not in OPEN:
        await session.rollback()
        raise ReceiptQueueError("changed_meanwhile", "This receipt's items can't be changed here now.", 409)
    if data.total is not None:
        receipt.total = data.total
    content = data.model_dump(mode="json") | {
        "currency": receipt.currency or data.currency,
        "total": str(receipt.total) if receipt.total is not None else None,
        _CHECKED: True,
    }
    receipt.items = content if data.items else None
    await session.commit()
    linked = [receipt_id] if await _settle(session, workspace_id, receipt_id) else []
    await _tell(session, workspace_id, linked)
    return await read_one(session, workspace_id, receipt_id)


# --- Linking and undoing ----------------------------------------------------------------


async def _link(
    session: AsyncSession, workspace_id: uuid.UUID, receipt_id: uuid.UUID, transaction_id: uuid.UUID, *, by: str
) -> None:
    """Attach the photos, keep the items and mark the receipt, all in one commit."""
    receipt = await _get(session, workspace_id, receipt_id, lock=True)
    if receipt.status not in (*OPEN, "linking", "failed"):
        await session.rollback()
        raise ReceiptQueueError("already_linked", "This receipt can't be linked now.", 409)
    # Locked, so a sync that removes a cancelled hold and another receipt wait.
    transaction = await session.scalar(
        select(Transaction)
        .where(Transaction.id == transaction_id, Transaction.workspace_id == workspace_id)
        .with_for_update()
    )
    if transaction is None:
        await session.rollback()
        raise ReceiptQueueError("transaction_not_found", "Transaction not found.", 404)
    attached = await session.scalar(
        select(func.count()).where(
            TransactionAttachment.transaction_id == transaction_id, TransactionAttachment.workspace_id == workspace_id
        )
    ) or 0
    if by == "auto" and attached:
        await session.rollback()
        raise ReceiptQueueError("changed_meanwhile", "The transaction already has a file.", 409)
    if attached + len(receipt.files) > get_settings().storage_max_attachments_per_transaction:
        await session.rollback()
        raise ReceiptQueueError("too_many_attachments", "The transaction has no room for these files.", 409)

    storage = get_storage_provider()
    keys: list[str] = []
    try:
        attachments = []
        for file in receipt.files:
            stored = await storage.upload(
                f"{workspace_id}/{transaction_id}/{uuid.uuid4().hex[:8]}_{file['name']}",
                await storage.download(file["key"]),
                file["content_type"],
            )
            keys.append(stored.storage_key)
            attachments.append(TransactionAttachment(
                id=uuid.uuid4(), workspace_id=workspace_id, user_id=receipt.user_id, transaction_id=transaction_id,
                filename=file["name"], storage_key=stored.storage_key, content_type=file["content_type"],
                size=stored.size,
            ))
        session.add_all(attachments)
        await session.flush()
        placed: dict[str, Any] = {"attachments": [str(attachment.id) for attachment in attachments]}
        placed |= await _place_items(session, receipt, transaction, placed["attachments"])
        note = await write_note(
            session, transaction, receipt.summary, await person_locale(session, receipt.user_id)
        )
        if note:
            placed["note"] = note
        receipt.status, receipt.reason, receipt.attention_at = "linked", None, None
        receipt.error_code = receipt.error = None
        receipt.transaction_id, receipt.linked_by, receipt.linked_at = transaction_id, by, _now()
        receipt.placed = placed
        await session.commit()
    except Exception as exc:
        await session.rollback()
        await attachment_service.delete_storage_files(keys)
        if isinstance(exc, IntegrityError):
            raise ReceiptQueueError("changed_meanwhile", "The transaction changed meanwhile.", 409) from exc
        logger.exception("Linking receipt %s failed", receipt_id)
        raise ReceiptQueueError("attachment_refused", "The files could not be stored with the transaction.") from exc


async def _place_items(
    session: AsyncSession, receipt: QueuedReceipt, transaction: Transaction, attachment_ids: list[str]
) -> dict[str, str]:
    """Keep the items when a person saved them or they add up to the receipt's
    total; leave them as a proposal to check otherwise. Never over items the
    purchase already has."""
    if not receipt.items:
        return {}
    for model in (PurchaseReceipt, PurchaseItemRead):
        if await session.scalar(select(model.id).where(
            model.transaction_id == transaction.id, model.workspace_id == transaction.workspace_id
        )):
            return {}
    if receipt.items.get(_CHECKED) or items_add_up(receipt.items, receipt.total):
        try:
            data = PurchaseItemsWrite.model_validate({**receipt.items, "currency": receipt.currency})
        except ValidationError:
            data = None
        if data is not None:
            kept = await purchase_item_service.put_items(session, transaction, data)
            return {"receipt": str(kept.id)} if kept is not None else {}
    read = PurchaseItemRead(
        id=uuid.uuid4(), workspace_id=transaction.workspace_id, transaction_id=transaction.id,
        attachment_ids=attachment_ids, status="done", model=receipt.model, result=receipt.items,
    )
    session.add(read)
    return {"read": str(read.id)}


async def link(
    session: AsyncSession, workspace_id: uuid.UUID, receipt_id: uuid.UUID, transaction_id: uuid.UUID
) -> QueuedReceiptRead:
    """The person chose the transaction."""
    await _link(session, workspace_id, receipt_id, transaction_id, by="person")
    await notification_service.receipts_changed(session, workspace_id)
    return await read_one(session, workspace_id, receipt_id)


async def create_transaction(
    session: AsyncSession, workspace_id: uuid.UUID, user_id: uuid.UUID, receipt_id: uuid.UUID, data: ReceiptTransaction
) -> QueuedReceiptRead:
    """Create the transaction this receipt paid for, and link it."""
    from app.services import transaction_service

    before = await _get(session, workspace_id, receipt_id)
    status = before.status
    # Taken first: creating commits, so two clicks would leave two transactions.
    claimed = await session.execute(
        update(QueuedReceipt)
        .where(
            QueuedReceipt.id == receipt_id,
            QueuedReceipt.workspace_id == workspace_id,
            QueuedReceipt.status == status,
            QueuedReceipt.status.in_((*OPEN, "failed")),
        )
        .values(status="linking", updated_at=_now())
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    if getattr(claimed, "rowcount", 0) != 1:
        raise ReceiptQueueError("already_linked", "This receipt can't be linked now.", 409)
    try:
        # A receipt is the proof the money already moved.
        transaction = await transaction_service.create_transaction(
            session, workspace_id, user_id, TransactionCreate(**data.model_dump(), is_paid=True)
        )
        await _link(session, workspace_id, receipt_id, transaction.id, by="person")
    except Exception as exc:
        await session.rollback()
        await session.execute(
            update(QueuedReceipt)
            .where(
                QueuedReceipt.id == receipt_id,
                QueuedReceipt.workspace_id == workspace_id,
                QueuedReceipt.status == "linking",
            )
            .values(status=status)
            .execution_options(synchronize_session=False)
        )
        await session.commit()
        if isinstance(exc, ValueError):
            raise ReceiptQueueError("invalid_transaction", str(exc)) from exc
        raise
    await notification_service.receipts_changed(session, workspace_id)
    return await read_one(session, workspace_id, receipt_id)


async def undo(session: AsyncSession, workspace_id: uuid.UUID, receipt_id: uuid.UUID) -> QueuedReceiptRead:
    """Take back what linking left on the transaction, and only that: items
    corrected since then and files added by hand stay."""
    receipt = await _get(session, workspace_id, receipt_id, lock=True)
    if receipt.status != "linked":
        raise ReceiptQueueError("not_linked", "This receipt is not linked.", 409)
    placed, transaction_id = receipt.placed or {}, receipt.transaction_id
    keys: list[str] = []
    if transaction_id is not None:
        attachments = await session.scalars(
            select(TransactionAttachment).where(
                TransactionAttachment.id.in_([uuid.UUID(value) for value in placed.get("attachments", [])]),
                TransactionAttachment.transaction_id == transaction_id,
                TransactionAttachment.workspace_id == workspace_id,
            )
        )
        for attachment in attachments.all():
            keys.append(attachment.storage_key)
            await session.delete(attachment)
        await take_note_back(session, workspace_id, transaction_id, placed.get("note"))
        if placed.get("read"):
            await session.execute(delete(PurchaseItemRead).where(
                PurchaseItemRead.id == uuid.UUID(placed["read"]), PurchaseItemRead.workspace_id == workspace_id
            ))
        # Saving items again gives them a new receipt row, so this one is only
        # still there when nobody touched them.
        if placed.get("receipt"):
            kept = await session.scalar(select(PurchaseReceipt).where(
                PurchaseReceipt.id == uuid.UUID(placed["receipt"]), PurchaseReceipt.workspace_id == workspace_id
            ))
            if kept is not None:
                await session.execute(delete(PurchaseItem).where(
                    PurchaseItem.transaction_id == transaction_id, PurchaseItem.workspace_id == workspace_id
                ))
                await session.delete(kept)
    _reopen(receipt)
    receipt.automatic = False
    await session.commit()
    await attachment_service.delete_storage_files(keys)
    await _settle(session, workspace_id, receipt_id)
    await notification_service.receipts_changed(session, workspace_id)
    return await read_one(session, workspace_id, receipt_id)


async def discard(session: AsyncSession, workspace_id: uuid.UUID, receipt_id: uuid.UUID) -> None:
    receipt = await _get(session, workspace_id, receipt_id, lock=True)
    if receipt.status in ("linked", "linking"):
        raise ReceiptQueueError("already_linked", "A linked receipt stays with its transaction. Undo it first.", 409)
    keys = [file["key"] for file in receipt.files]
    await session.delete(receipt)
    await session.commit()
    await attachment_service.delete_storage_files(keys)
    await notification_service.receipts_changed(session, workspace_id)


# --- Showing ------------------------------------------------------------------------------


def _shown(transaction: Transaction, account: Account, candidate: Optional[Candidate] = None) -> ReceiptCandidate:
    return ReceiptCandidate(
        transaction_id=transaction.id, date=transaction.date, description=transaction.description,
        amount=transaction.amount, currency=transaction.currency, type=transaction.type,
        account_name=account.shown_name,
        attachments=candidate.attachments if candidate else 0,
        confirmed=candidate.confirmed if candidate else False,
        installments=candidate.installments if candidate else None,
    )


def _read(
    receipt: QueuedReceipt,
    candidates: Iterable[Candidate] = (),
    transaction: Optional[ReceiptCandidate] = None,
    items_state: Optional[str] = None,
) -> QueuedReceiptRead:
    stuck = _is_stuck(receipt) and receipt.status != "linking"
    return QueuedReceiptRead.model_validate({
        "id": receipt.id,
        "status": "failed" if stuck else receipt.status,
        "reason": receipt.reason,
        "error_code": "timeout" if stuck else receipt.error_code,
        "files": [ReceiptFile.model_validate(file) for file in receipt.files],
        "merchant": receipt.merchant,
        "purchased_on": receipt.purchased_on,
        "total": receipt.total,
        "currency": receipt.currency,
        "kind": receipt.kind or "purchase",
        "card_digits": receipt.card_digits,
        "item_count": len((receipt.items or {}).get("items") or []),
        "items": {**receipt.items, "currency": receipt.currency or receipt.items.get("currency") or ""}
        if receipt.items else None,
        "candidates": [_shown(c.transaction, c.account, c) for c in candidates],
        "transaction": transaction,
        "linked_by": receipt.linked_by,
        "linked_at": receipt.linked_at,
        "items_state": items_state if transaction else None,
        "created_at": receipt.created_at,
    })


async def _linked_transactions(
    session: AsyncSession, workspace_id: uuid.UUID, receipts: list[QueuedReceipt]
) -> dict[uuid.UUID, ReceiptCandidate]:
    ids = [receipt.transaction_id for receipt in receipts if receipt.transaction_id is not None]
    if not ids:
        return {}
    rows = await session.execute(
        select(Transaction, Account)
        .join(Account, Account.id == Transaction.account_id)
        .where(Transaction.workspace_id == workspace_id, Transaction.id.in_(ids))
    )
    return {transaction.id: _shown(transaction, account) for transaction, account in rows.tuples()}


async def _items_states(
    session: AsyncSession, workspace_id: uuid.UUID, transaction_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, str]:
    """Whether each purchase's items are saved or still wait to be checked, as it
    is now: the person may have saved them since the receipt was attached."""
    ids = list(transaction_ids)
    if not ids:
        return {}
    proposed = await session.scalars(select(PurchaseItemRead.transaction_id).where(
        PurchaseItemRead.workspace_id == workspace_id, PurchaseItemRead.transaction_id.in_(ids),
        PurchaseItemRead.status == "done",
    ))
    states = dict.fromkeys(proposed, "proposed")
    saved = await session.scalars(select(PurchaseReceipt.transaction_id).where(
        PurchaseReceipt.workspace_id == workspace_id, PurchaseReceipt.transaction_id.in_(ids),
    ))
    return states | dict.fromkeys(saved, "saved")


async def read_one(session: AsyncSession, workspace_id: uuid.UUID, receipt_id: uuid.UUID) -> QueuedReceiptRead:
    receipt = await _get(session, workspace_id, receipt_id)
    found = (await find_candidates(session, receipt))[:5] if receipt.status in OPEN else []
    linked = await _linked_transactions(session, workspace_id, [receipt])
    if receipt.transaction_id is None:
        return _read(receipt, found)
    states = await _items_states(session, workspace_id, linked)
    return _read(receipt, found, linked.get(receipt.transaction_id), states.get(receipt.transaction_id))


async def list_queue(session: AsyncSession, workspace_id: uuid.UUID) -> ReceiptQueueRead:
    """What waits, the newest first, then what was linked lately."""
    mine = select(QueuedReceipt).where(QueuedReceipt.workspace_id == workspace_id)
    waiting = list(await session.scalars(
        mine.where(QueuedReceipt.status != "linked").order_by(QueuedReceipt.created_at.desc(), QueuedReceipt.id)
    ))
    linked = list(await session.scalars(
        mine.where(QueuedReceipt.status == "linked").order_by(QueuedReceipt.linked_at.desc()).limit(_LINKED_SHOWN)
    ))
    out = []
    for receipt in waiting:
        found = (await find_candidates(session, receipt))[:5] if receipt.status == "review" else []
        out.append(_read(receipt, found))
    transactions = await _linked_transactions(session, workspace_id, linked)
    states = await _items_states(session, workspace_id, transactions)
    out += [
        _read(r, (), transactions.get(r.transaction_id), states.get(r.transaction_id)) if r.transaction_id else _read(r)
        for r in linked
    ]
    return ReceiptQueueRead(receipts=out, max_photos=max_photos())


async def candidates_for(
    session: AsyncSession, workspace_id: uuid.UUID, receipt_id: uuid.UUID, search_text: Optional[str]
) -> list[ReceiptCandidate]:
    receipt = await _get(session, workspace_id, receipt_id)
    found = await find_candidates(session, receipt, search=search_text)
    return [_shown(c.transaction, c.account, c) for c in found[:20]]


async def read_file(
    session: AsyncSession, workspace_id: uuid.UUID, receipt_id: uuid.UUID, position: int
) -> tuple[str, bytes]:
    receipt = await _get(session, workspace_id, receipt_id)
    if not 0 <= position < len(receipt.files):
        raise ReceiptQueueError("not_found", "File not found.", 404)
    file = receipt.files[position]
    try:
        return file["name"], await get_storage_provider().download(file["key"])
    except FileNotFoundError as exc:
        raise ReceiptQueueError("not_found", "The file is missing from storage.", 404) from exc


async def waiting_for_people(session: AsyncSession, workspace_id: uuid.UUID) -> tuple[int, Optional[datetime]]:
    """How many receipts need someone, and since when the newest does."""
    count, newest = (
        await session.execute(
            select(func.count(), func.max(QueuedReceipt.attention_at)).where(
                QueuedReceipt.workspace_id == workspace_id, QueuedReceipt.attention_at.is_not(None)
            )
        )
    ).one()
    return count, newest


def queue_search(workspace_id: uuid.UUID) -> None:
    """Look for the receipts' transactions, once new ones were committed.
    Never raises."""
    try:
        from app.tasks.receipt_queue_tasks import search_receipts

        search_receipts.delay(str(workspace_id))
    except Exception:
        logger.exception("Could not queue the receipt search of workspace %s", workspace_id)

"""Receipts waiting for their transaction (ADR F0039).

Mounted with the agents module, as document reading is, and answers 404 while
documents are not read. The client polls the list while a read is going.
"""

import uuid
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_session
from app.core.workspace_context import WorkspaceContext, current_workspace, current_writable_workspace
from app.models.queued_receipt import QueuedReceipt
from app.schemas.purchase_items import PurchaseItemsWrite
from app.schemas.receipt_queue import (
    LinkReceipt,
    QueuedReceiptRead,
    ReceiptCandidate,
    ReceiptQueueRead,
    ReceiptTransaction,
)
from app.services import attachment_service
from app.services import receipt_queue_service as service
from app.services.document_ai_settings_service import document_ai_available
from app.services.receipt_queue_service import ReceiptQueueError


def _available() -> None:
    if not document_ai_available():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document reading is not enabled")


router = APIRouter(prefix="/api/receipt-queue", tags=["receipt-queue"], dependencies=[Depends(_available)])


def _refuse(exc: ReceiptQueueError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail={"code": exc.code, "message": exc.message})


async def _dispatch(session: AsyncSession, receipt: QueuedReceipt) -> None:
    from app.tasks.receipt_queue_tasks import read_receipt

    try:
        read_receipt.delay(str(receipt.workspace_id), str(receipt.id))
    except Exception as exc:  # broker down past Celery's own publish retries
        await service.mark_unqueued(session, receipt, exc)


@router.get("", response_model=ReceiptQueueRead)
async def list_receipts(
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> ReceiptQueueRead:
    return await service.list_queue(session, ctx.id)


@router.post("", response_model=QueuedReceiptRead, status_code=status.HTTP_201_CREATED)
async def send_receipt(
    files: list[UploadFile] = File(...),
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> QueuedReceiptRead:
    """One receipt: its photos, from the top of the paper to its bottom."""
    try:
        # Counted before any is read into memory.
        if len(files) > service.max_photos():
            raise ReceiptQueueError("too_many_photos", f"A receipt takes at most {service.max_photos()} photos.")
        uploads = [(file.filename or "receipt", await file.read()) for file in files]
        receipt = await service.add_receipt(session, ctx.id, ctx.user_id, uploads)
        await _dispatch(session, receipt)
        return await service.read_one(session, ctx.id, receipt.id)
    except ReceiptQueueError as exc:
        raise _refuse(exc) from exc


@router.get("/{receipt_id}/files/{position}")
async def get_receipt_file(
    receipt_id: uuid.UUID,
    position: int,
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> Response:
    try:
        name, content = await service.read_file(session, ctx.id, receipt_id, position)
    except ReceiptQueueError as exc:
        raise _refuse(exc) from exc
    return Response(
        content=content,
        media_type=attachment_service.served_content_type(name),
        headers=attachment_service.served_headers(name),
    )


@router.get("/{receipt_id}/candidates", response_model=list[ReceiptCandidate])
async def list_candidates(
    receipt_id: uuid.UUID,
    search: Optional[str] = Query(default=None, max_length=100),
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> list[ReceiptCandidate]:
    try:
        return await service.candidates_for(session, ctx.id, receipt_id, search)
    except ReceiptQueueError as exc:
        raise _refuse(exc) from exc


@router.post("/{receipt_id}/retry", response_model=QueuedReceiptRead)
async def retry_receipt(
    receipt_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> QueuedReceiptRead:
    try:
        receipt = await service.retry(session, ctx.id, receipt_id)
        await _dispatch(session, receipt)
        return await service.read_one(session, ctx.id, receipt_id)
    except ReceiptQueueError as exc:
        raise _refuse(exc) from exc


@router.put("/{receipt_id}/items", response_model=QueuedReceiptRead)
async def save_receipt_items(
    receipt_id: uuid.UUID,
    data: PurchaseItemsWrite,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> QueuedReceiptRead:
    try:
        return await service.save_items(session, ctx.id, receipt_id, data)
    except ReceiptQueueError as exc:
        raise _refuse(exc) from exc


@router.post("/{receipt_id}/link", response_model=QueuedReceiptRead)
async def link_receipt(
    receipt_id: uuid.UUID,
    data: LinkReceipt,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> QueuedReceiptRead:
    try:
        return await service.link(session, ctx.id, receipt_id, data.transaction_id)
    except ReceiptQueueError as exc:
        raise _refuse(exc) from exc


@router.post("/{receipt_id}/transaction", response_model=QueuedReceiptRead, status_code=status.HTTP_201_CREATED)
async def create_receipt_transaction(
    receipt_id: uuid.UUID,
    data: ReceiptTransaction,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> QueuedReceiptRead:
    try:
        return await service.create_transaction(session, ctx.id, ctx.user_id, receipt_id, data)
    except ReceiptQueueError as exc:
        raise _refuse(exc) from exc


@router.post("/{receipt_id}/undo", response_model=QueuedReceiptRead)
async def undo_receipt(
    receipt_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> QueuedReceiptRead:
    try:
        return await service.undo(session, ctx.id, receipt_id)
    except ReceiptQueueError as exc:
        raise _refuse(exc) from exc


@router.delete("/{receipt_id}", status_code=status.HTTP_204_NO_CONTENT)
async def discard_receipt(
    receipt_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> None:
    try:
        await service.discard(session, ctx.id, receipt_id)
    except ReceiptQueueError as exc:
        raise _refuse(exc) from exc

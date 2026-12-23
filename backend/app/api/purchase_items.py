"""The items of a purchase (ADR F0035): what its receipt lists, for looking up.

Typing and reading them back works on every instance. Having the photos read
needs the agents module and the workspace's document reading connection.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_session
from app.core.workspace_context import WorkspaceContext, current_workspace, current_writable_workspace
from app.schemas.purchase_items import (
    PurchaseItemsRead,
    PurchaseItemsWrite,
    PurchasePhotosRead,
    PurchasesWithItems,
)
from app.services import purchase_item_service as service
from app.services.document_ai_settings_service import document_ai_available
from app.services.purchase_item_service import PurchaseItemsError

router = APIRouter(prefix="/api/purchase-items", tags=["purchase-items"])


def _refuse(exc: PurchaseItemsError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail={"code": exc.code, "message": exc.message})


@router.get("", response_model=PurchasesWithItems)
async def list_purchases_with_items(
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> PurchasesWithItems:
    """Which transactions have items, for the mark on the list."""
    return PurchasesWithItems(transaction_ids=await service.transactions_with_items(session, ctx.id))


@router.get("/{transaction_id}", response_model=PurchaseItemsRead)
async def get_purchase_items(
    transaction_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> PurchaseItemsRead:
    try:
        return await service.get_items(session, ctx.id, transaction_id)
    except PurchaseItemsError as exc:
        raise _refuse(exc) from exc


@router.put("/{transaction_id}", response_model=PurchaseItemsRead)
async def save_purchase_items(
    transaction_id: uuid.UUID,
    data: PurchaseItemsWrite,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> PurchaseItemsRead:
    try:
        return await service.save_items(session, ctx.id, transaction_id, data)
    except PurchaseItemsError as exc:
        raise _refuse(exc) from exc


@router.post("/{transaction_id}/read", response_model=PurchaseItemsRead, status_code=status.HTTP_202_ACCEPTED)
async def read_purchase_photos(
    transaction_id: uuid.UUID,
    data: PurchasePhotosRead,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> PurchaseItemsRead:
    """Have the photos read in the background. The client polls the purchase."""
    if not document_ai_available():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document reading is not enabled")
    from app.tasks.purchase_item_tasks import read_purchase_items

    try:
        read = await service.start_read(session, ctx.id, transaction_id, data.attachment_ids)
        try:
            read_purchase_items.delay(str(ctx.id), str(read.id))
        except Exception as exc:  # broker down past Celery's own publish retries
            await service.mark_unqueued(session, read, exc)
        return await service.get_items(session, ctx.id, transaction_id)
    except PurchaseItemsError as exc:
        raise _refuse(exc) from exc


@router.delete("/{transaction_id}/read", status_code=status.HTTP_204_NO_CONTENT)
async def discard_purchase_read(
    transaction_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> None:
    try:
        await service.discard_read(session, ctx.id, transaction_id)
    except PurchaseItemsError as exc:
        raise _refuse(exc) from exc

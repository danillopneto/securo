"""Payouts (ADR F0012): dividends, interest and other money investments paid.

Part of the assets module. Typed by hand or imported from a statement.
"""

import uuid
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_session
from app.core.module_gate import require_module
from app.core.workspace_context import WorkspaceContext, current_workspace, current_writable_workspace
from app.schemas.payouts import (
    PayoutAssetsRead,
    PayoutImportRead,
    PayoutImportResult,
    PayoutPlaceWrite,
    PayoutPreviewRead,
    PayoutRead,
    PayoutsRead,
    PayoutWrite,
)
from app.services import payout_assets_service, payout_service
from app.services.module_service import ModuleId

router = APIRouter(
    prefix="/api/payouts",
    tags=["payouts"],
    dependencies=[Depends(require_module(ModuleId.ASSETS))],
)


async def _contents(files: list[UploadFile]) -> list[tuple[str, bytes]]:
    # One byte over the limit is enough for the service to refuse the file.
    limit = payout_service.MAX_FILE_BYTES + 1
    return [
        (file.filename or "", await file.read(limit))
        for file in files[: payout_service.MAX_FILES + 1]
    ]


@router.get("", response_model=PayoutsRead)
async def list_payouts(
    collection_id: Optional[uuid.UUID] = None,
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> PayoutsRead:
    return await payout_service.list_payouts(session, ctx, collection_id)


@router.get("/assets", response_model=PayoutAssetsRead)
async def list_payout_assets(
    collection_id: Optional[uuid.UUID] = None,
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> PayoutAssetsRead:
    """What each open holding pays, and what it has paid so far."""
    return await payout_assets_service.list_payout_assets(session, ctx, collection_id)


@router.post("", response_model=PayoutRead, status_code=status.HTTP_201_CREATED)
async def create_payout(
    data: PayoutWrite,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> PayoutRead:
    return await payout_service.create_payout(session, ctx, data)


@router.post("/import/preview", response_model=PayoutPreviewRead)
async def preview_import(
    files: list[UploadFile] = File(...),
    user_id: uuid.UUID = Form(...),
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> PayoutPreviewRead:
    """What importing these statements for `user_id` would do. Writes nothing."""
    return await payout_service.preview_import(session, ctx, user_id, await _contents(files))


@router.post("/import", response_model=PayoutImportResult)
async def import_payouts(
    files: list[UploadFile] = File(...),
    user_id: uuid.UUID = Form(...),
    duplicates: payout_service.DuplicateChoice = Form("keep_manual"),
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> PayoutImportResult:
    """Store the payouts not stored yet. One unreadable file stops them all."""
    return await payout_service.import_payouts(
        session, ctx, user_id, await _contents(files), duplicates
    )


@router.get("/imports", response_model=list[PayoutImportRead])
async def list_imports(
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> list[PayoutImportRead]:
    return await payout_service.list_imports(session, ctx)


@router.delete("/imports/{import_id}", status_code=status.HTTP_204_NO_CONTENT)
async def undo_import(
    import_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> None:
    await payout_service.undo_import(session, ctx, import_id)


@router.put("/{payout_id}", response_model=PayoutRead)
async def update_payout(
    payout_id: uuid.UUID,
    data: PayoutWrite,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> PayoutRead:
    return await payout_service.update_payout(session, ctx, payout_id, data)


@router.post("/{payout_id}/confirm", response_model=PayoutRead)
async def confirm_payout(
    payout_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> PayoutRead:
    """Count a bank credit that was waiting for an answer."""
    return await payout_service.confirm_payout(session, ctx, payout_id)


@router.post("/{payout_id}/place", response_model=PayoutRead)
async def place_payout(
    payout_id: uuid.UUID,
    data: PayoutPlaceWrite,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> PayoutRead:
    """Say whether an imported payout is of the holding here or of units kept apart."""
    return await payout_service.place_payout(session, ctx, payout_id, data.in_holding)


@router.delete("/{payout_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_payout(
    payout_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> None:
    """Delete one. An imported row stays away when its statement is imported again."""
    await payout_service.delete_payout(session, ctx, payout_id)

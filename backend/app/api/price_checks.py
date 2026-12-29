"""Comparing a product's price (ADR F0046).

Mounted with the agents module, as document reading is, and answers 404 while
documents are not read. The client polls a check while it is being looked up.
"""

import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import current_active_user
from app.core.database import get_async_session
from app.core.module_gate import require_module, require_module_write
from app.core.rate_limit import RateLimiter
from app.core.workspace_context import WorkspaceContext
from app.models.price_check import PriceCheck
from app.models.user import User
from app.providers import serpapi
from app.schemas.price_check import CompareRequest, KeyStatus, KeyUsage, PriceCheckRead, RecentCheck
from app.services import attachment_service
from app.services import price_check_service as service
from app.services import serpapi_key_service as keys
from app.services.document_ai_settings_service import document_ai_available
from app.services.module_service import ModuleId
from app.services.price_check_service import PriceCheckError


def _available() -> None:
    if not document_ai_available():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document reading is not enabled")


router = APIRouter(prefix="/api/price-checks", tags=["price-checks"], dependencies=[Depends(_available)])

_read = require_module(ModuleId.TRANSACTIONS)
_write = require_module_write(ModuleId.TRANSACTIONS)
# Each one asks the model, and may spend a search.
_check_limit = RateLimiter(max_requests=20, window_seconds=60, scope="price_checks", unavailable_status=503)
# Each one asks SerpApi whether it takes the key.
_key_limit = RateLimiter(max_requests=10, window_seconds=60, scope="price_checks_key", unavailable_status=503)


def _refuse(exc: PriceCheckError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail={"code": exc.code, "message": exc.message})


async def _dispatch(session: AsyncSession, check: PriceCheck, *, fresh: bool = False) -> None:
    from app.tasks.price_check_tasks import compare_prices, read_photo

    try:
        if check.status == "read_pending":
            read_photo.delay(str(check.workspace_id), str(check.id))
        else:
            compare_prices.delay(str(check.workspace_id), str(check.id), fresh)
    except Exception as exc:  # broker down past Celery's own publish retries
        await service.mark_unqueued(session, check, exc)


# --- The person's own key: about the caller alone, no workspace is entered -----------------


@router.get("/key", response_model=KeyStatus)
async def get_key_status(
    user: User = Depends(current_active_user), session: AsyncSession = Depends(get_async_session)
) -> dict[str, bool]:
    return await keys.key_status(session, user.id)


@router.get("/key/usage", response_model=KeyUsage)
async def get_key_usage(
    user: User = Depends(current_active_user), session: AsyncSession = Depends(get_async_session)
) -> KeyUsage:
    key = await keys.get_key(session, user.id)
    if not key:
        return KeyUsage(searches_left=None, error_code="key_missing")
    try:
        return KeyUsage(searches_left=await serpapi.searches_left(key))
    except serpapi.SerpApiError as exc:
        return KeyUsage(searches_left=None, error_code=exc.code)


@router.put("/key", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(_key_limit)])
async def set_key(
    request: Request, user: User = Depends(current_active_user), session: AsyncSession = Depends(get_async_session)
) -> None:
    # Parsed here so that no validation error echoes the key.
    try:
        body = await request.json()
    except ValueError:
        body = None
    key = body.get("key") if isinstance(body, dict) else None
    key = key.strip() if isinstance(key, str) else ""
    if not key or len(key) > 200 or not key.isascii() or not key.isalnum():
        raise _refuse(PriceCheckError("key_rejected", "This is not a SerpApi key."))
    if not (await keys.key_status(session, user.id))["can_store_secrets"]:
        raise _refuse(PriceCheckError("cannot_store", "Set a SECRET_KEY of at least 32 characters first.", 409))
    try:
        await keys.save_key(session, user.id, key)
    except serpapi.SerpApiError as exc:
        rejected = exc.code == "key_rejected"
        raise _refuse(PriceCheckError(exc.code, "The key was not saved.", 400 if rejected else 502)) from None


@router.delete("/key", status_code=status.HTTP_204_NO_CONTENT)
async def remove_key(
    user: User = Depends(current_active_user), session: AsyncSession = Depends(get_async_session)
) -> None:
    await keys.remove_key(session, user.id)


# --- The checks ----------------------------------------------------------------------------


@router.get("", response_model=list[RecentCheck])
async def list_checks(
    ctx: WorkspaceContext = Depends(_read), session: AsyncSession = Depends(get_async_session)
) -> list[RecentCheck]:
    return await service.list_recent(session, ctx.id)


@router.post(
    "/photo", response_model=PriceCheckRead, status_code=status.HTTP_201_CREATED, dependencies=[Depends(_check_limit)]
)
async def send_photo(
    file: UploadFile = File(...),
    ctx: WorkspaceContext = Depends(_write),
    session: AsyncSession = Depends(get_async_session),
) -> PriceCheckRead:
    try:
        check = await service.add_photo(session, ctx.id, ctx.user_id, await file.read())
        await _dispatch(session, check)
        return await service.read_one(session, ctx.id, check.id)
    except PriceCheckError as exc:
        raise _refuse(exc) from exc


@router.post(
    "", response_model=PriceCheckRead, status_code=status.HTTP_201_CREATED, dependencies=[Depends(_check_limit)]
)
async def compare_typed(
    data: CompareRequest,
    ctx: WorkspaceContext = Depends(_write),
    session: AsyncSession = Depends(get_async_session),
) -> PriceCheckRead:
    """A product typed by hand, without a photo."""
    try:
        check = await service.compare(session, ctx.id, ctx.user_id, data)
        await _dispatch(session, check, fresh=data.fresh)
        return await service.read_one(session, ctx.id, check.id)
    except PriceCheckError as exc:
        raise _refuse(exc) from exc


@router.get("/{check_id}", response_model=PriceCheckRead)
async def get_check(
    check_id: uuid.UUID, ctx: WorkspaceContext = Depends(_read), session: AsyncSession = Depends(get_async_session)
) -> PriceCheckRead:
    try:
        return await service.read_one(session, ctx.id, check_id)
    except PriceCheckError as exc:
        raise _refuse(exc) from exc


@router.get("/{check_id}/photo")
async def get_photo(
    check_id: uuid.UUID,
    thumbnail: bool = False,
    ctx: WorkspaceContext = Depends(_read),
    session: AsyncSession = Depends(get_async_session),
) -> Response:
    try:
        content = await service.read_photo_file(session, ctx.id, check_id, thumbnail=thumbnail)
    except PriceCheckError as exc:
        raise _refuse(exc) from exc
    return Response(
        content=content,
        media_type=attachment_service.served_content_type("photo.jpg"),
        headers=attachment_service.served_headers("photo.jpg"),
    )


@router.delete("/{check_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_check(
    check_id: uuid.UUID, ctx: WorkspaceContext = Depends(_write), session: AsyncSession = Depends(get_async_session)
) -> None:
    try:
        await service.delete_check(session, ctx.id, check_id)
    except PriceCheckError as exc:
        raise _refuse(exc) from exc


@router.post("/{check_id}/compare", response_model=PriceCheckRead, dependencies=[Depends(_check_limit)])
async def compare_check(
    check_id: uuid.UUID,
    data: CompareRequest,
    ctx: WorkspaceContext = Depends(_write),
    session: AsyncSession = Depends(get_async_session),
) -> PriceCheckRead:
    """The product read off a photo, or compared before, as the person confirmed it."""
    try:
        check = await service.compare(session, ctx.id, ctx.user_id, data, check_id)
        await _dispatch(session, check, fresh=data.fresh)
        return await service.read_one(session, ctx.id, check.id)
    except PriceCheckError as exc:
        raise _refuse(exc) from exc

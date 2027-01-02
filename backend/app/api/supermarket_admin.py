"""The admin's page about supermarket prices (ADR F0072). Mounted only with
SUPERMARKET_PRICES_ENABLED."""
import logging
import uuid
from dataclasses import replace

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import current_superuser
from app.core.config import get_settings
from app.core.database import get_async_session
from app.models.user import User
from app.providers.supermarkets import SUPERMARKETS
from app.schemas.supermarket_admin import OfferAnswer, PairAnswer, SupermarketAdminRead, SupermarketAdminUpdate
from app.services import supermarket_admin_service, supermarket_match_service, supermarket_price_service
from app.services import supermarket_settings_service as chosen_settings

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/admin/supermarket-prices", tags=["admin"])


def _settle() -> None:
    """Saving prices and asking the AI take a while, so the worker does them. An
    answer stays when there is no worker to tell: the next collection uses it."""
    from app.tasks.supermarket_price_tasks import settle

    try:
        settle.delay()
    except Exception:
        logger.exception("Supermarket prices: the answer waits for the next collection")


def _not_waiting(code: str) -> HTTPException:
    missing = code == "not_found"
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND if missing else status.HTTP_409_CONFLICT, detail={"code": code}
    )


@router.get("", response_model=SupermarketAdminRead)
async def read_state(
    session: AsyncSession = Depends(get_async_session), user: User = Depends(current_superuser)
):
    return await supermarket_admin_service.read(session, user.id)


@router.patch("", response_model=SupermarketAdminRead)
async def update_choices(
    data: SupermarketAdminUpdate,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(current_superuser),
):
    if get_settings().managed_instance:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail={"code": "instance_managed"})
    chosen = await chosen_settings.choices(session)
    if data.collect is not None:
        chosen = replace(chosen, collect=data.collect)
    if data.markets:
        if not data.markets.keys() <= SUPERMARKETS.keys():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"code": "not_found"})
        turned_off = {key for key, on in data.markets.items() if not on}
        chosen = replace(chosen, off=(chosen.off - data.markets.keys()) | turned_off)
    picked = "connection_id" in data.model_fields_set and data.connection_id != chosen.connection_id
    if picked:
        # A key is its owner's to spend, never another admin's.
        own = {connection.id for connection in await chosen_settings.connections(session, user.id)}
        if data.connection_id is not None and data.connection_id not in own:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"code": "not_found"})
        chosen = replace(chosen, connection_id=data.connection_id)
        await chosen_settings.note_ai_error(session, None)
    await chosen_settings.save(session, chosen)
    if picked and data.connection_id is not None:
        _settle()
    return await supermarket_admin_service.read(session, user.id)


@router.post("/pairs/{pair_id}/answer", status_code=status.HTTP_204_NO_CONTENT)
async def answer_pair(
    pair_id: uuid.UUID,
    data: PairAnswer,
    session: AsyncSession = Depends(get_async_session),
    _user: User = Depends(current_superuser),
):
    try:
        await supermarket_match_service.answer(session, pair_id, data.answer)
    except supermarket_match_service.MatchError as error:
        raise _not_waiting(error.code) from None


@router.delete("/pairs/{pair_id}/answer", status_code=status.HTTP_204_NO_CONTENT)
async def undo_pair(
    pair_id: uuid.UUID,
    session: AsyncSession = Depends(get_async_session),
    _user: User = Depends(current_superuser),
):
    try:
        await supermarket_match_service.undo(session, pair_id)
    except supermarket_match_service.MatchError as error:
        raise _not_waiting(error.code) from None


@router.post("/offers/{item_id}/answer", status_code=status.HTTP_204_NO_CONTENT)
async def answer_offer(
    item_id: uuid.UUID,
    data: OfferAnswer,
    session: AsyncSession = Depends(get_async_session),
    _user: User = Depends(current_superuser),
):
    if not await supermarket_price_service.answer_flyer_item(
        session, item_id, use=data.use, name=data.name, price=data.price, unit=data.unit
    ):
        raise _not_waiting("already_answered")
    if data.use:
        _settle()


@router.delete("/offers/{item_id}/answer", status_code=status.HTTP_204_NO_CONTENT)
async def undo_offer(
    item_id: uuid.UUID,
    session: AsyncSession = Depends(get_async_session),
    _user: User = Depends(current_superuser),
):
    if not await supermarket_price_service.undo_flyer_item(session, item_id):
        raise _not_waiting("not_found")
    _settle()

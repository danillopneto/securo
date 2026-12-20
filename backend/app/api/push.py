"""The devices a person turned Web Push on for (ADR F0018).

Mounted only with WEB_PUSH_ENABLED. About the caller alone: no workspace is
entered, and nobody can see or remove another person's devices. Which kinds
reach the devices is chosen per workspace with the other preferences, on the
"web_push" channel.
"""
import uuid
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import current_active_user
from app.core.database import get_async_session
from app.core.rate_limit import RateLimiter
from app.models.user import User
from app.services import web_push_service

router = APIRouter(prefix="/api/push", tags=["push"])

_test_limit = RateLimiter(5, 60, scope="push-test")


class PushKeyRead(BaseModel):
    public_key: str


class PushKeys(BaseModel):
    p256dh: str = Field(max_length=255)
    auth: str = Field(max_length=255)


class PushSubscriptionCreate(BaseModel):
    endpoint: str = Field(max_length=1000)
    keys: PushKeys
    locale: Optional[str] = Field(default=None, max_length=16)


class PushDeviceRead(BaseModel):
    id: uuid.UUID
    endpoint: str
    user_agent: Optional[str]
    created_at: datetime
    last_sent_at: Optional[datetime]


class PushTestResult(BaseModel):
    sent: int


@router.get("/key", response_model=PushKeyRead)
async def get_push_key(user: User = Depends(current_active_user)):
    """The key a browser subscribes with: the instance's, the same for everyone."""
    return PushKeyRead(public_key=web_push_service.public_key())


@router.get("/devices", response_model=list[PushDeviceRead])
async def list_push_devices(
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    return await web_push_service.devices(session, user)


@router.post("/devices", response_model=PushDeviceRead, status_code=status.HTTP_201_CREATED)
async def add_push_device(
    body: PushSubscriptionCreate,
    request: Request,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    try:
        return await web_push_service.subscribe(
            session,
            user,
            endpoint=body.endpoint,
            p256dh=body.keys.p256dh,
            auth=body.keys.auth,
            user_agent=request.headers.get("user-agent"),
            locale=body.locale,
        )
    except web_push_service.InvalidSubscription as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": f"push_{exc}", "message": "Not a push subscription this instance accepts"},
        ) from None


@router.delete("/devices/{device_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_push_device(
    device_id: uuid.UUID,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    if not await web_push_service.remove(session, user, device_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")


@router.post("/test", response_model=PushTestResult, dependencies=[Depends(_test_limit)])
async def send_push_test(
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """A push to each of the caller's devices now, to see that it arrives."""
    try:
        sent = await web_push_service.send_test(session, user)
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"code": "push_failed", "message": "The push service did not take it"},
        ) from None
    return PushTestResult(sent=sent)

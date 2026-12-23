"""Web Push to the app installed on a phone or computer (ADR F0018).

Imported only with WEB_PUSH_ENABLED (ADR 0004). Each device a person turns on
is a `PushSubscription`; a notification they want on "web_push" goes to all
of them, encrypted for each device and signed with the instance's own VAPID
key, through the push service of the device's browser (Apple, Google,
Mozilla, Microsoft). Those services are the only hosts it calls: an endpoint
elsewhere is refused when the device is added, so the server never posts to
an address a client made up.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import time
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Optional
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid02
from pywebpush import WebPushException, webpush
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.push_subscription import PushSubscription
from app.models.user import User
from app.services import notification_channels
from app.services.push_text import render

logger = logging.getLogger(__name__)

CHANNEL = "web_push"
#: How long a push service keeps trying a device that is off: a day.
_TTL_SECONDS = 24 * 60 * 60
_TIMEOUT_SECONDS = 10
#: The push services of the browsers that install apps. A host is one of
#: these or ends with "." and one of these.
_PUSH_HOSTS = (
    "push.apple.com",
    "fcm.googleapis.com",
    "android.googleapis.com",
    "push.services.mozilla.com",
    "notify.windows.com",
)
#: Most devices one person may have on at once.
MAX_DEVICES = 10


class InvalidSubscription(ValueError):
    """What the browser handed over can't be a push subscription."""


class Gone(Exception):
    """The push service says the device is no longer there."""


@lru_cache(maxsize=1)
def _vapid() -> Vapid02:
    key = get_settings().web_push_vapid_private_key.get_secret_value()
    return Vapid02.from_string(key)


def public_key() -> str:
    """The application server key a browser subscribes with (base64url, unpadded)."""
    raw = _vapid().public_key.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _is_push_host(host: str) -> bool:
    host = host.lower().rstrip(".")
    return any(host == known or host.endswith("." + known) for known in _PUSH_HOSTS)


def _decoded_length(value: str) -> int:
    try:
        return len(base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)))
    except (ValueError, TypeError):
        return -1


def check_subscription(endpoint: str, p256dh: str, auth: str) -> None:
    """Raise unless this is a push service's address and a device's keys."""
    parts = urlsplit(endpoint)
    if parts.scheme != "https" or not parts.hostname or not _is_push_host(parts.hostname):
        raise InvalidSubscription("endpoint")
    if parts.username or parts.password or (parts.port not in (None, 443)):
        raise InvalidSubscription("endpoint")
    # An uncompressed P-256 point, and a 16-byte secret (RFC 8291).
    if _decoded_length(p256dh) != 65 or _decoded_length(auth) != 16:
        raise InvalidSubscription("keys")


async def subscribe(
    session: AsyncSession,
    user: User,
    *,
    endpoint: str,
    p256dh: str,
    auth: str,
    user_agent: Optional[str],
    locale: Optional[str] = None,
) -> PushSubscription:
    """Turn push on for this device, for this person.

    The same device again takes its row over, even from someone who signed in
    there before: a device gets the notifications of whoever turned it on last.
    """
    check_subscription(endpoint, p256dh, auth)
    row = await session.scalar(select(PushSubscription).where(PushSubscription.endpoint == endpoint))
    if row is None:
        count = len(await devices(session, user))
        if count >= MAX_DEVICES:
            raise InvalidSubscription("too_many")
        row = PushSubscription(endpoint=endpoint, user_id=user.id, p256dh=p256dh, auth=auth)
        session.add(row)
    row.user_id, row.p256dh, row.auth = user.id, p256dh, auth
    row.user_agent = (user_agent or "")[:255] or None
    row.locale = (locale or "")[:16] or None
    await session.commit()
    await session.refresh(row)
    return row


async def devices(session: AsyncSession, user: User) -> list[PushSubscription]:
    rows = await session.scalars(
        select(PushSubscription)
        .where(PushSubscription.user_id == user.id)
        .order_by(PushSubscription.created_at, PushSubscription.id)
    )
    return list(rows)


async def remove(session: AsyncSession, user: User, subscription_id: uuid.UUID) -> bool:
    result = await session.execute(
        delete(PushSubscription).where(
            PushSubscription.id == subscription_id, PushSubscription.user_id == user.id
        )
    )
    await session.commit()
    return bool(getattr(result, "rowcount", 0))


def _post(row: PushSubscription, payload: str) -> None:
    """One push, blocking: run in a thread."""
    try:
        webpush(
            subscription_info={"endpoint": row.endpoint, "keys": {"p256dh": row.p256dh, "auth": row.auth}},
            data=payload,
            vapid_private_key=_vapid(),
            # A fresh signature each time, good for an hour: within what
            # every push service accepts (Apple's limit is a day).
            vapid_claims={"sub": get_settings().web_push_subject, "exp": int(time.time()) + 3600},
            ttl=_TTL_SECONDS,
            timeout=_TIMEOUT_SECONDS,
        )
    except WebPushException as exc:
        status = getattr(exc.response, "status_code", None)
        if status in (404, 410):
            raise Gone() from None
        # Never the service's words: they may echo the endpoint.
        raise RuntimeError(f"push service answered {status}") from None


async def push(
    session: AsyncSession,
    user: User,
    kind: str,
    data: dict[str, Any],
    *,
    tag: str,
    locale: Optional[str] = None,
) -> int:
    """Send to each of the person's devices; forget those that are gone.

    Each device reads it in the language it was turned on in, else the
    person's. Returns how many took it. Raises when no device took it and
    one failed for a reason that may pass, so the delivery is tried again.
    """
    from app.services.branding_service import app_name, icon_url

    # The instance's own logo (ADR F0007), else the service worker's default.
    icon = icon_url(192)
    rows = await devices(session, user)
    sent, gone, failed = 0, [], None
    for row in rows:
        text = render(kind, data, row.locale or locale, app_name())
        payload = json.dumps(
            {"title": text.title, "body": text.body, "url": text.url, "tag": tag, "icon": icon},
            ensure_ascii=False,
        )
        try:
            await asyncio.to_thread(_post, row, payload)
        except Gone:
            gone.append(row.id)
            continue
        except Exception as exc:
            failed = exc
            continue
        row.last_sent_at = datetime.now(timezone.utc)
        sent += 1
    if gone:
        await session.execute(delete(PushSubscription).where(PushSubscription.id.in_(gone)))
    # Kept whatever the delivery's own outcome: the rows are the devices'.
    await session.commit()
    if failed is not None and sent == 0:
        raise failed
    return sent


async def send_test(session: AsyncSession, user: User) -> int:
    """A push to each of the person's devices, to see that it arrives."""
    return await push(session, user, "push_test", {}, tag=f"test-{uuid.uuid4()}")


def _tag(message: notification_channels.Message) -> str:
    """The same news again replaces itself on the phone; other news stays."""
    facts = json.dumps(message.data, sort_keys=True, default=str)
    digest = hashlib.sha256(f"{message.workspace_id}:{message.kind}:{facts}".encode()).hexdigest()
    return f"{message.kind}:{digest[:16]}"


class WebPushChannel(notification_channels.Channel):
    name = CHANNEL

    async def reaches(self, session: AsyncSession, user: User) -> bool:
        found = await session.scalar(
            select(PushSubscription.id).where(PushSubscription.user_id == user.id).limit(1)
        )
        return found is not None

    async def send(self, session: AsyncSession, message: notification_channels.Message) -> None:
        sent = await push(
            session, message.user, message.kind, message.data, tag=_tag(message), locale=message.locale
        )
        if sent == 0:
            raise notification_channels.Refused("no_device")

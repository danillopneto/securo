"""What the instance's admin chose about supermarket prices (ADR F0072)."""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.services import document_ai_settings_service as ai_settings
from app.services.admin_service import delete_app_setting, get_app_setting, set_app_setting

_KEY = "supermarket_prices"
# Kept apart: the job writes it, and must not undo what the admin just chose.
_AI_ERROR_KEY = "supermarket_prices_ai_error"


@dataclass(frozen=True)
class Choices:
    collect: bool = True
    # Supermarkets turned off. A new one starts on.
    off: frozenset[str] = frozenset()
    connection_id: Optional[uuid.UUID] = None

    def reads(self, market_key: str) -> bool:
        return self.collect and market_key not in self.off


async def choices(session: AsyncSession) -> Choices:
    row = await get_app_setting(session, _KEY)
    if row is None:
        return Choices()
    saved = json.loads(row.value)
    connection = saved.get("connection_id")
    return Choices(
        collect=saved.get("collect", True), off=frozenset(saved.get("off", [])),
        connection_id=uuid.UUID(connection) if connection else None,
    )


async def save(session: AsyncSession, chosen: Choices) -> None:
    await set_app_setting(session, _KEY, json.dumps({
        "collect": chosen.collect, "off": sorted(chosen.off),
        "connection_id": str(chosen.connection_id) if chosen.connection_id else None,
    }))


async def connections(session: AsyncSession, user_id: uuid.UUID) -> list:
    """The person's own connections that name a model to ask."""
    if not ai_settings.document_ai_available():
        return []
    from app.agents.models.connection import LlmConnection

    rows = await session.scalars(
        select(LlmConnection).where(LlmConnection.user_id == user_id).order_by(LlmConnection.name)
    )
    return [row for row in rows if (row.default_model or "").strip()]


async def suggester(session: AsyncSession) -> ai_settings.ResolvedModel:
    """The AI that suggests equal products, or OFF. It is its owner's key, so it
    stops when they are no longer an active admin."""
    chosen = (await choices(session)).connection_id
    if chosen is None or not ai_settings.document_ai_available():
        return ai_settings.OFF
    from app.agents.models.connection import LlmConnection
    from app.agents.services.crypto import decrypt

    connection = await session.get(LlmConnection, chosen)
    owner = await session.get(User, connection.user_id) if connection is not None else None
    if connection is None or owner is None or not (owner.is_superuser and owner.is_active):
        return ai_settings.OFF
    return ai_settings.ResolvedModel(
        provider=connection.kind, base_url=connection.base_url or "", model=(connection.default_model or "").strip(),
        api_key=decrypt(connection.api_key_encrypted) or "", vision_setting="auto", connection_id=connection.id,
        connection_name=connection.name, connection_owner_id=connection.user_id,
    )


async def ai_error(session: AsyncSession) -> Optional[str]:
    row = await get_app_setting(session, _AI_ERROR_KEY)
    return row.value if row else None


async def note_ai_error(session: AsyncSession, code: Optional[str]) -> None:
    if code is None:
        await delete_app_setting(session, _AI_ERROR_KEY)
    else:
        await set_app_setting(session, _AI_ERROR_KEY, code)

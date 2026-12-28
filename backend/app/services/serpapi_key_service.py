"""A person's own SerpApi key (ADR F0046), kept as their Pluggy client is (ADR F0003).

It is about the person alone: nothing here falls back to another person's, a
workspace's or the instance's key, and the key is never answered back.
"""
from __future__ import annotations

import uuid
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.services.crypto import decrypt, encrypt
from app.models.user_provider_credential import UserProviderCredential
from app.providers import serpapi
from app.services.provider_settings import can_store_secrets

FIELD = "serpapi_api_key"


async def _row(session: AsyncSession, user_id: uuid.UUID) -> Optional[UserProviderCredential]:
    return await session.get(UserProviderCredential, (user_id, FIELD))


async def key_status(session: AsyncSession, user_id: uuid.UUID) -> dict[str, bool]:
    row = await _row(session, user_id)
    return {
        "has_key": row is not None,
        # Saved, and no longer readable: the person has to type it again.
        "invalid": row is not None and not decrypt(row.value),
        "can_store_secrets": can_store_secrets(),
    }


async def get_key(session: AsyncSession, user_id: Optional[uuid.UUID]) -> Optional[str]:
    if user_id is None:
        return None
    row = await _row(session, user_id)
    return (decrypt(row.value) or None) if row is not None else None


async def save_key(session: AsyncSession, user_id: uuid.UUID, key: str) -> None:
    """Keep the key once SerpApi has accepted it. Raises SerpApiError when it hasn't."""
    # Nothing is held open while SerpApi answers.
    await session.commit()
    await serpapi.searches_left(key)
    stored = encrypt(key)
    if stored is None:
        raise ValueError("The key cannot be empty")
    row = await _row(session, user_id)
    if row is None:
        session.add(UserProviderCredential(user_id=user_id, key=FIELD, value=stored))
    else:
        row.value = stored
    await session.commit()


async def remove_key(session: AsyncSession, user_id: uuid.UUID) -> None:
    row = await _row(session, user_id)
    if row is not None:
        await session.delete(row)
        await session.commit()

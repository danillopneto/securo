"""The accounts and wallets of one collection, to narrow a query to (ADR F0038)."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.collection import Collection


@dataclass(frozen=True)
class CollectionScope:
    id: uuid.UUID
    name: str
    account_ids: tuple[uuid.UUID, ...]
    wallet_ids: tuple[uuid.UUID, ...]


async def load_scope(
    session: AsyncSession, workspace_id: uuid.UUID, collection_id: uuid.UUID
) -> Optional[CollectionScope]:
    """The collection's members, or None when this workspace has no such collection."""
    collection = await session.scalar(
        select(Collection).where(Collection.id == collection_id, Collection.workspace_id == workspace_id)
    )
    if collection is None:
        return None
    return CollectionScope(
        id=collection.id,
        name=collection.name,
        account_ids=tuple(a.id for a in collection.accounts),
        wallet_ids=tuple(g.id for g in collection.asset_groups),
    )

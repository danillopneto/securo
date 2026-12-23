"""Celery task: read the photos of one purchase's receipt (ADR F0035).

Dispatched only by the purchase items route, which answers 404 to a read while
AGENTS_ENABLED is off.
"""
from __future__ import annotations

import asyncio
import uuid

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.row_security import maker_for_row
from app.core.config import get_settings
from app.worker import celery_app


@celery_app.task(name="app.tasks.purchase_item_tasks.read_purchase_items")
def read_purchase_items(workspace_id: str, read_id: str) -> None:
    asyncio.run(_read(uuid.UUID(workspace_id), uuid.UUID(read_id)))


async def _read(workspace_id: uuid.UUID, read_id: uuid.UUID) -> None:
    from app.services.purchase_item_service import run_read

    # A fresh engine per task: a pooled asyncpg connection is bound to the
    # event loop that created it, and asyncio.run() closes that loop.
    engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    try:
        bound = await maker_for_row(maker, "purchase_item_reads", read_id)
        async with bound() as session:
            await run_read(session, workspace_id, read_id)
    finally:
        await engine.dispose()

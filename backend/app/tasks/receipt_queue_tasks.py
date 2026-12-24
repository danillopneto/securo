"""Celery tasks of the receipt queue (ADR F0039), used only with AGENTS_ENABLED."""
from __future__ import annotations

import asyncio
import uuid

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from app.core.row_security import scoped_maker, workspace_makers
from app.worker import celery_app


def _engine_and_maker():
    # A fresh engine per task: a pooled asyncpg connection is bound to the
    # event loop that created it, and asyncio.run() closes that loop.
    engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
    return engine, async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


@celery_app.task(name="app.tasks.receipt_queue_tasks.read_receipt")
def read_receipt(workspace_id: str, receipt_id: str) -> None:
    asyncio.run(_read(uuid.UUID(workspace_id), uuid.UUID(receipt_id)))


async def _read(workspace_id: uuid.UUID, receipt_id: uuid.UUID) -> None:
    from app.services.receipt_queue_service import run_read

    engine, maker = _engine_and_maker()
    try:
        async with scoped_maker(maker, workspace_id)() as session:
            await run_read(session, workspace_id, receipt_id)
    finally:
        await engine.dispose()


@celery_app.task(name="app.tasks.receipt_queue_tasks.search_receipts")
def search_receipts(workspace_id: str) -> None:
    for receipt_id in asyncio.run(_search(uuid.UUID(workspace_id))):
        read_receipt.delay(workspace_id, str(receipt_id))


async def _search(workspace_id: uuid.UUID) -> list[uuid.UUID]:
    from app.services.receipt_queue_service import search

    engine, maker = _engine_and_maker()
    try:
        async with scoped_maker(maker, workspace_id)() as session:
            return await search(session, workspace_id)
    finally:
        await engine.dispose()


@celery_app.task(name="app.tasks.receipt_queue_tasks.sweep")
def sweep() -> dict:
    """Every hour: rows typed by hand, reads to repeat and receipts nobody's sync answers."""
    workspaces = asyncio.run(_workspaces())
    for workspace_id in workspaces:
        search_receipts.delay(workspace_id)
    return {"workspaces": len(workspaces)}


async def _workspaces() -> list[str]:
    from app.services.receipt_queue_service import workspaces_with_receipts

    engine, maker = _engine_and_maker()
    found: list[str] = []
    try:
        for scoped in await workspace_makers(maker):
            async with scoped() as session:
                found += [str(workspace_id) for workspace_id in await workspaces_with_receipts(session)]
    finally:
        await engine.dispose()
    return list(dict.fromkeys(found))

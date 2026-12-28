"""Celery tasks of the price checks (ADR F0046), used only with AGENTS_ENABLED."""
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


@celery_app.task(name="app.tasks.price_check_tasks.read_photo")
def read_photo(workspace_id: str, check_id: str) -> None:
    asyncio.run(_run("read", uuid.UUID(workspace_id), uuid.UUID(check_id)))


@celery_app.task(name="app.tasks.price_check_tasks.compare_prices")
def compare_prices(workspace_id: str, check_id: str, fresh: bool = False) -> None:
    asyncio.run(_run("compare", uuid.UUID(workspace_id), uuid.UUID(check_id), fresh))


async def _run(what: str, workspace_id: uuid.UUID, check_id: uuid.UUID, fresh: bool = False) -> None:
    from app.services import price_check_service as service

    engine, maker = _engine_and_maker()
    try:
        async with scoped_maker(maker, workspace_id)() as session:
            if what == "read":
                await service.run_read(session, workspace_id, check_id)
            else:
                await service.run_compare(session, workspace_id, check_id, fresh)
    finally:
        await engine.dispose()


@celery_app.task(name="app.tasks.price_check_tasks.tidy")
def tidy() -> dict:
    """Every hour: checks older than 30 days, and photos a lost worker left behind."""
    return {"deleted": asyncio.run(_tidy())}


async def _tidy() -> int:
    from app.services.price_check_service import tidy as tidy_checks

    engine, maker = _engine_and_maker()
    deleted = 0
    try:
        for scoped in await workspace_makers(maker):
            async with scoped() as session:
                deleted += await tidy_checks(session)
    finally:
        await engine.dispose()
    return deleted

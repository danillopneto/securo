"""The daily collection of supermarket prices (ADR F0072).

Scheduled and registered only with SUPERMARKET_PRICES_ENABLED.
"""
from __future__ import annotations

import asyncio

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from app.worker import celery_app


@celery_app.task(name="app.tasks.supermarket_price_tasks.collect")
def collect() -> dict[str, str]:
    return asyncio.run(_collect())


async def _collect() -> dict[str, str]:
    from app.services import supermarket_price_service

    # A fresh engine per task: a pooled asyncpg connection is bound to the
    # event loop that created it, and asyncio.run() closes that loop.
    engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
    try:
        async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as session:
            return await supermarket_price_service.collect(session)
    finally:
        await engine.dispose()

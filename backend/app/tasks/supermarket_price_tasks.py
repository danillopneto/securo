"""The daily collection of supermarket prices (ADR F0072).

Scheduled and registered only with SUPERMARKET_PRICES_ENABLED.
"""
from __future__ import annotations

import asyncio

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from app.worker import celery_app


# One run at a time: a scheduled one may come while the flyers are still being read.
_LOCK = 720_072


@celery_app.task(name="app.tasks.supermarket_price_tasks.collect")
def collect() -> dict[str, str]:
    done = asyncio.run(_collect())
    if "reading" in done.values():
        collect.apply_async(countdown=30)
    return done


async def _collect() -> dict[str, str]:
    from app.services import supermarket_price_service

    # A fresh engine per task: a pooled asyncpg connection is bound to the
    # event loop that created it, and asyncio.run() closes that loop.
    engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
    try:
        # The lock lives as long as this connection, so a worker that dies leaves none behind.
        async with engine.connect() as holder:
            holder = await holder.execution_options(isolation_level="AUTOCOMMIT")
            if not await holder.scalar(select(func.pg_try_advisory_lock(_LOCK))):
                return {}
            async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as session:
                return await supermarket_price_service.collect(session)
    finally:
        await engine.dispose()

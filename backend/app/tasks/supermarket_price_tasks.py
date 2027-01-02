"""The daily collection of supermarket prices (ADR F0072).

Scheduled and registered only with SUPERMARKET_PRICES_ENABLED.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Awaitable, Callable, Optional, TypeVar

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from app.worker import celery_app

logger = logging.getLogger(__name__)

T = TypeVar("T")


# One run at a time: a scheduled one may come while the flyers are still being read.
_LOCK = 720_072


# How many times an answer waits a minute for the collection to end.
_WAITS = 45


@celery_app.task(name="app.tasks.supermarket_price_tasks.collect")
def collect() -> dict[str, str]:
    done = asyncio.run(_alone(_collect)) or {}
    if "reading" in done.values():
        collect.apply_async(countdown=30)
    return done


@celery_app.task(name="app.tasks.supermarket_price_tasks.settle")
def settle(waited: int = 0) -> None:
    """After the admin answers or picks an AI: save the prices confirmed, join
    the products and ask the AI about the new doubts."""
    if asyncio.run(_alone(_settle)) is None and waited < _WAITS:
        settle.apply_async(args=[waited + 1], countdown=60)


async def _collect(session: AsyncSession) -> dict[str, str]:
    from app.services import supermarket_match_service, supermarket_price_service, supermarket_tidy_service

    done = await supermarket_price_service.collect(session)
    if done:
        try:
            await supermarket_tidy_service.settle(session)
            await supermarket_match_service.group(session)
            await supermarket_match_service.suggest(session)
        except Exception:
            # The day's prices are saved; the next run compares the names again.
            logger.exception("Supermarket products: the names were not compared")
    return done


async def _settle(session: AsyncSession) -> bool:
    from app.services import supermarket_match_service, supermarket_price_service, supermarket_tidy_service

    await supermarket_price_service.save_answered(session)
    await supermarket_tidy_service.settle(session)
    await supermarket_match_service.group(session)
    await supermarket_match_service.suggest(session)
    return True


async def _alone(work: Callable[[AsyncSession], Awaitable[T]]) -> Optional[T]:
    """Run it with the lock, or answer None while another run has it."""
    # A fresh engine per task: a pooled asyncpg connection is bound to the
    # event loop that created it, and asyncio.run() closes that loop.
    engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
    try:
        # The lock lives as long as this connection, so a worker that dies leaves none behind.
        async with engine.connect() as holder:
            holder = await holder.execution_options(isolation_level="AUTOCOMMIT")
            if not await holder.scalar(select(func.pg_try_advisory_lock(_LOCK))):
                return None
            async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as session:
                return await work(session)
    finally:
        await engine.dispose()

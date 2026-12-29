"""Keep the payouts read from the bank (ADR F0052) and counted in returns (ADR
F0051) as credits land and the holdings change.

The payouts page refreshes them itself. This covers the rest: a sync that
brings a holding or a credit, a trade typed in, an asset renamed, and the first run.
"""

import asyncio
import logging
import uuid

from sqlalchemy import select, union
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.row_security import in_session_workspace, scoped_maker, workspace_makers
from app.models.asset import Asset
from app.models.payout import Payout
from app.models.workspace import Workspace
from app.services import payout_income_service
from app.services.workspace_status_service import is_held
from app.worker import celery_app

logger = logging.getLogger(__name__)


async def refresh_one(session: AsyncSession, workspace_id: uuid.UUID) -> int:
    workspace = await session.get(Workspace, workspace_id, populate_existing=True)
    if workspace is None or is_held(workspace):
        await session.rollback()
        return 0
    changed = await payout_income_service.refresh(session, workspace_id)
    await session.commit()
    return changed


async def refresh_all(session_maker) -> int:
    """Refresh every workspace with payouts or assets. One that fails is logged and the
    others go on. Returns how many rows changed."""
    changed = 0
    for maker in await workspace_makers(session_maker):
        async with maker() as session:
            workspace_ids = list(
                await session.scalars(
                    union(*(
                        select(model.workspace_id).where(in_session_workspace(session, model.workspace_id))
                        for model in (Payout, Asset)
                    ))
                )
            )
            for workspace_id in workspace_ids:
                try:
                    changed += await refresh_one(session, workspace_id)
                except Exception:
                    await session.rollback()
                    logger.exception("Payouts in returns: could not refresh workspace %s", workspace_id)
    return changed


async def _run_one(workspace_id: uuid.UUID) -> int:
    engine = create_async_engine(get_settings().database_url)
    try:
        maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with scoped_maker(maker, workspace_id)() as session:
            return await refresh_one(session, workspace_id)
    finally:
        await engine.dispose()


async def _run() -> int:
    engine = create_async_engine(get_settings().database_url)
    try:
        return await refresh_all(async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False))
    finally:
        await engine.dispose()


@celery_app.task(name="app.tasks.payout_income_tasks.refresh_payout_incomes")
def refresh_payout_incomes() -> int:
    changed = asyncio.run(_run())
    if changed:
        logger.info("Payouts in returns: %d rows changed", changed)
    return changed


@celery_app.task(name="app.tasks.payout_income_tasks.refresh_workspace_payouts")
def refresh_workspace_payouts(workspace_id: str) -> int:
    """After a sync or an import brought new transactions."""
    return asyncio.run(_run_one(uuid.UUID(workspace_id)))

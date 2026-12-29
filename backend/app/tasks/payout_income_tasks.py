"""Keep the payouts counted in returns as the holdings change (ADR F0051).

The payouts page refreshes them itself. This covers the rest: a sync that
brings a holding, a trade typed in, an asset renamed, and the first run.
"""

import asyncio
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.row_security import in_session_workspace, workspace_makers
from app.models.payout import Payout
from app.models.workspace import Workspace
from app.services import payout_income_service
from app.services.workspace_status_service import is_held
from app.worker import celery_app

logger = logging.getLogger(__name__)


async def refresh_all(session_maker) -> int:
    """Refresh every workspace with payouts. One that fails is logged and the
    others go on. Returns how many rows changed."""
    changed = 0
    for maker in await workspace_makers(session_maker):
        async with maker() as session:
            workspace_ids = list(
                await session.scalars(
                    select(Payout.workspace_id)
                    .where(in_session_workspace(session, Payout.workspace_id))
                    .distinct()
                )
            )
            for workspace_id in workspace_ids:
                try:
                    workspace = await session.get(Workspace, workspace_id, populate_existing=True)
                    if workspace is None or is_held(workspace):
                        await session.rollback()
                        continue
                    changed += await payout_income_service.refresh(session, workspace_id)
                    await session.commit()
                except Exception:
                    await session.rollback()
                    logger.exception("Payouts in returns: could not refresh workspace %s", workspace_id)
    return changed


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

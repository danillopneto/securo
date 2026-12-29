"""Which transactions arrived since a routine's last report (ADR F0049).

The database answers it, not the model comparing its own past texts: a
transaction is new to a run when it was stored after the last run that
finished, whatever its own date says.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.models.routine import AgentRoutineRun
from app.models.transaction import Transaction

#: A sync stamps its rows before it commits them, so a row can become visible
#: after a run that started later than its stamp. Each run notes the rows it
#: could see from this far back, and the next one reads the same stretch again.
OVERLAP = timedelta(hours=1)
#: Where a run keeps them, in its `data`.
SEEN_KEY = "seen_transactions"
#: Bounds both the note and the query's parameters.
MAX_ROWS = 5000


class NotARoutineRun(ValueError):
    """The conversation is not one a routine's run wrote in."""


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


async def _stored_since(session: AsyncSession, workspace_id: uuid.UUID, since: datetime) -> list[uuid.UUID]:
    return list((await session.scalars(
        select(Transaction.id)
        .where(Transaction.workspace_id == workspace_id, Transaction.created_at >= since)
        .order_by(Transaction.created_at.desc())
        .limit(MAX_ROWS)
    )).all())


async def note_seen(session: AsyncSession, run: AgentRoutineRun) -> None:
    """Keep in the run the latest rows it can see, for the next run to leave out."""
    started = _aware(run.started_at or datetime.now(timezone.utc))
    seen = await _stored_since(session, run.workspace_id, started - OVERLAP)
    run.data = {**(run.data or {}), SEEN_KEY: [str(row) for row in seen]}


async def arrived_since_last_report(
    session: AsyncSession, workspace_id: uuid.UUID, conversation_id: Optional[uuid.UUID]
) -> Optional[list[uuid.UUID]]:
    """The transactions stored since the routine's previous finished run, or
    None on its first one, when nothing was reported yet.

    A failed run told nothing, so it does not count as a report. A silent one
    does: it looked, and found nothing to tell.
    """
    run = None
    if conversation_id is not None:
        run = await session.scalar(
            select(AgentRoutineRun).where(
                AgentRoutineRun.workspace_id == workspace_id,
                AgentRoutineRun.conversation_id == conversation_id,
            ).limit(1)
        )
    if run is None or run.started_at is None:
        raise NotARoutineRun
    previous = await session.scalar(
        select(AgentRoutineRun)
        .where(
            AgentRoutineRun.workspace_id == workspace_id,
            AgentRoutineRun.routine_id == run.routine_id,
            AgentRoutineRun.id != run.id,
            AgentRoutineRun.status.in_(("reported", "silent")),
            AgentRoutineRun.started_at < run.started_at,
        )
        .order_by(AgentRoutineRun.started_at.desc())
        .limit(1)
    )
    if previous is None or previous.started_at is None:
        return None
    started = _aware(previous.started_at)
    seen = (previous.data or {}).get(SEEN_KEY)
    if seen is None:  # a run from before the note existed
        return await _stored_since(session, workspace_id, started)
    known = set(seen)
    return [row for row in await _stored_since(session, workspace_id, started - OVERLAP) if str(row) not in known]

"""Whose totals a request is computing: the accounts its member only tracks.

A member can mark an account of the workspace as one they only track
(ADR F0001, model `AccountViewPreference`). For that member the account stays
on the accounts screen with its balance, but it is left out of their available
balance, net worth, income and expenses, reports, forecast and transaction
list. Another member of the same workspace still counts it normally.

`current_workspace` (and the MCP server, for each tool call) runs the request
inside `viewing_as(workspace_id, user_id)`. Queries that sum or list for the
person add `counts_for_viewer(<account id column>)`, which is a subquery on
the preferences, so it costs no extra round trip. Outside a request (Celery
jobs, notifications, sync) nobody is viewing, and every account counts: those
jobs compute the workspace's numbers, not a member's.
"""
from __future__ import annotations

import uuid
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from sqlalchemy import ColumnElement, Select, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class Viewer:
    workspace_id: uuid.UUID
    user_id: uuid.UUID


_viewer: ContextVar[Viewer | None] = ContextVar("viewer", default=None)


@contextmanager
def viewing_as(workspace_id: uuid.UUID | None, user_id: uuid.UUID | None) -> Generator[None]:
    """Run the block computing totals for this member; None for either clears it."""
    viewer = Viewer(workspace_id, user_id) if workspace_id and user_id else None
    token = _viewer.set(viewer)
    try:
        yield
    finally:
        _viewer.reset(token)


def current_viewer() -> Viewer | None:
    return _viewer.get()


def tracking_only_ids_query(viewer: Viewer) -> Select:
    """The ids of the accounts `viewer` only tracks, as a subquery."""
    from app.models.account_view_preference import TRACKING_ONLY, AccountViewPreference

    return select(AccountViewPreference.account_id).where(
        AccountViewPreference.workspace_id == viewer.workspace_id,
        AccountViewPreference.user_id == viewer.user_id,
        AccountViewPreference.mode == TRACKING_ONLY,
    )


def counts_for_viewer(account_column: Any) -> ColumnElement[bool]:
    """`account_column` names an account the viewer counts; always true when
    nobody is viewing.

    A row with no account (a share of an expense another workspace holds, for
    one) is kept: only an account the viewer marked leaves their totals.
    """
    viewer = _viewer.get()
    if viewer is None:
        return true()
    return or_(account_column.is_(None), account_column.not_in(tracking_only_ids_query(viewer)))


async def tracking_only_account_ids(session: AsyncSession) -> set[uuid.UUID]:
    """The accounts the current viewer only tracks, loaded, for code that
    filters rows already in memory. Empty when nobody is viewing."""
    viewer = _viewer.get()
    if viewer is None:
        return set()
    result = await session.execute(tracking_only_ids_query(viewer))
    return set(result.scalars().all())

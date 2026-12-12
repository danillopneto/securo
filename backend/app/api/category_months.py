"""Categories by month (ADR F0004): the chosen categories' net amount per month."""

import uuid
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.database import get_async_session
from app.core.workspace_context import WorkspaceContext, current_workspace
from app.schemas.category_months import (
    CategoryMonthTransactionsResponse,
    CategoryMonthsResponse,
)
from app.services import category_months_service

router = APIRouter(prefix="/api/reports/category-months", tags=["reports"])


@router.get("", response_model=CategoryMonthsResponse)
async def get_category_months(
    category_ids: list[uuid.UUID] = Query(default=[]),
    month: str | None = Query(None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    months: int = Query(12, ge=1, le=category_months_service.MAX_MONTHS),
    account_ids: Optional[list[uuid.UUID]] = Query(None),
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """Net amount per category in `category_ids` for `month` (YYYY-MM,
    default the current month) and the `months - 1` months before it.

    Counts the accounts the viewer only tracks, and leaves ignored rows
    out; see `category_months_service` for why."""
    selected = (
        date.fromisoformat(f"{month}-01") if month else app_today().replace(day=1)
    )
    return await category_months_service.get_category_months(
        session,
        ctx.workspace.id,
        selected,
        months,
        category_ids,
        primary_currency=ctx.user.primary_currency,
        account_ids=account_ids,
    )


@router.get("/transactions", response_model=CategoryMonthTransactionsResponse)
async def get_category_month_transactions(
    month: str = Query(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    category_ids: list[uuid.UUID] = Query(default=[]),
    account_ids: Optional[list[uuid.UUID]] = Query(None),
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """The rows behind `month` (YYYY-MM) of the report, read with the same
    rules as its totals, so they add up to the month's value."""
    return await category_months_service.get_category_month_transactions(
        session,
        ctx.workspace.id,
        date.fromisoformat(f"{month}-01"),
        category_ids,
        primary_currency=ctx.user.primary_currency,
        account_ids=account_ids,
    )

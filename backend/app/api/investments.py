"""The investments report (ADR F0011): a read-only view of the assets module."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_session
from app.core.module_gate import require_module
from app.core.workspace_context import WorkspaceContext, current_workspace
from app.schemas.investments import InvestmentsRead
from app.services import investments_service
from app.services.module_service import ModuleId
from app.services.payout_totals_service import add_payouts

router = APIRouter(
    prefix="/api/investments",
    tags=["assets"],
    dependencies=[Depends(require_module(ModuleId.ASSETS))],
)


@router.get("", response_model=InvestmentsRead)
async def get_investments(
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> InvestmentsRead:
    """Every open investment with its class, at the values the other screens show.

    Exchange-traded holdings use the stock market page's quotes, under the same
    15-minute cache."""
    read = await investments_service.get_investments(
        session, ctx.workspace.id, ctx.user.primary_currency
    )
    await add_payouts(session, ctx.id, ctx.user.primary_currency, read.positions)
    return read

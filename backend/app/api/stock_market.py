"""The stock market page (ADR F0009): a read-only view of the assets module."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_session
from app.core.module_gate import require_module
from app.core.workspace_context import WorkspaceContext, current_workspace
from app.schemas.stock_market import StockMarketRead
from app.services import stock_market_service
from app.services.module_service import ModuleId
from app.services.payout_totals_service import add_payouts

router = APIRouter(
    prefix="/api/stock-market",
    tags=["assets"],
    dependencies=[Depends(require_module(ModuleId.ASSETS))],
)


@router.get("", response_model=StockMarketRead)
async def get_stock_market(
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> StockMarketRead:
    """Open exchange-traded holdings at the latest shared quote.

    Asks Yahoo Finance only for quotes the instance has not read in the last
    15 minutes, and writes nothing to the holdings."""
    read = await stock_market_service.get_stock_market(
        session, ctx.workspace.id, ctx.user.primary_currency
    )
    await add_payouts(session, ctx.id, ctx.user.primary_currency, read.positions)
    return read

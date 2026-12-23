"""The stock market page (ADR F0009): a read-only view of the assets module."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_session
from app.core.module_gate import require_module
from app.core.workspace_context import WorkspaceContext, current_workspace
from app.schemas.stock_market import (
    HistoryRange,
    HistoryRead,
    IntradayRead,
    MarketRead,
    StockMarketRead,
    TreasuryRead,
)
from app.services import market_history_service, market_watch_service, stock_market_service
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


@router.get("/market", response_model=MarketRead)
async def get_market(ctx: WorkspaceContext = Depends(current_workspace)) -> MarketRead:
    """Indices and currencies with today's change and the year's (ADR F0021).

    Behind the market indices' switch: with PERFORMANCE_BENCHMARKS_ENABLED off,
    nothing is asked and the page shows its holdings only."""
    if not market_watch_service.market_enabled():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Market indices are disabled on this server.",
        )
    return await market_watch_service.get_market(ctx.user.primary_currency)


@router.get("/intraday", response_model=IntradayRead)
async def get_intraday(
    symbol: str = Query(..., min_length=1, max_length=32),
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> IntradayRead:
    """Five-minute prices of the last trading day, for a holding of the
    workspace or a market item: any other symbol is not looked up."""
    symbol = symbol.strip().upper()
    if not await market_watch_service.is_allowed_symbol(
        session, ctx.workspace.id, ctx.user.primary_currency, symbol
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown symbol.")
    return await market_watch_service.get_intraday(symbol)


@router.get("/history", response_model=HistoryRead)
async def get_history(
    symbol: str = Query(..., min_length=1, max_length=32),
    range_: HistoryRange = Query(..., alias="range"),
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> HistoryRead:
    """A holding, a market item or an offered Treasury bond over a period (ADR
    F0028): any other symbol is not looked up."""
    symbol = symbol.strip().upper()
    if not await market_history_service.is_offered_bond(
        symbol
    ) and not await market_watch_service.is_allowed_symbol(
        session, ctx.workspace.id, ctx.user.primary_currency, symbol
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown symbol.")
    return await market_history_service.get_history(symbol, range_)


@router.get("/treasury", response_model=TreasuryRead)
async def get_treasury(ctx: WorkspaceContext = Depends(current_workspace)) -> TreasuryRead:
    """The Brazilian Treasury bonds on sale now and their rates (ADR F0028).

    Behind the switch of the Treasury's prices, TESOURO_DIRETO_ENABLED."""
    if not market_history_service.treasury_enabled():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Treasury bonds are disabled on this server.",
        )
    return await market_history_service.get_treasury()

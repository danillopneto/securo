"""What each open holding has paid (ADR F0014), for the pages that show profit.

Which payouts are its own is one rule for every page (ADR F0061)."""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.models.payout import Payout, counted
from app.schemas.investments import InvestmentPosition
from app.schemas.stock_market import StockPosition
from app.services.fx_rate_service import convert_or_none
from app.services.payout_holdings import load_placement
from app.services.stock_market_service import period_starts

_CENT = Decimal("0.01")


async def add_payouts(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    primary_currency: str,
    positions: Sequence[StockPosition | InvestmentPosition],
) -> None:
    """Fill in what each position received: zero when nothing is recorded, and
    nothing at all when an exchange rate is missing.

    On the stock market page's positions, also what they received this week,
    month and year (ADR F0062)."""
    if not positions:
        return
    payouts = (
        await session.scalars(
            select(Payout).where(Payout.workspace_id == workspace_id, counted())
        )
    ).all()
    placed = await load_placement(session, workspace_id)
    rates: dict[tuple[str, str, date], Optional[Decimal]] = {}

    async def converted(payout: Payout, currency: str) -> Optional[Decimal]:
        key = (payout.currency, currency, payout.date)
        if key not in rates:
            # Stored rates only: opening a page never calls the rate provider.
            _, rates[key] = await convert_or_none(
                session, Decimal(1), payout.currency, currency, payout.date, allow_fetch=False
            )
        rate = rates[key]
        return None if rate is None else payout.amount * rate

    own: dict[uuid.UUID, Optional[Decimal]] = defaultdict(Decimal)
    primary: dict[uuid.UUID, Optional[Decimal]] = defaultdict(Decimal)
    today = app_today()
    starts = period_starts(today)
    week: dict[uuid.UUID, Optional[Decimal]] = defaultdict(Decimal)
    month: dict[uuid.UUID, Optional[Decimal]] = defaultdict(Decimal)
    year: dict[uuid.UUID, Optional[Decimal]] = defaultdict(Decimal)
    periods = ((starts.week, week), (starts.month, month), (starts.year, year))
    for payout in payouts:
        in_periods = [
            (sums, primary_currency) for start, sums in periods if start <= payout.date <= today
        ]
        for asset, share in placed.payers.get(payout.id, []):
            for sums, currency in (
                (own, asset.currency), (primary, primary_currency), *in_periods
            ):
                amount, so_far = await converted(payout, currency), sums[asset.id]
                sums[asset.id] = (
                    None if amount is None or so_far is None else so_far + amount * share
                )

    def total(sums: dict[uuid.UUID, Optional[Decimal]], asset_id: uuid.UUID) -> Optional[Decimal]:
        amount = sums[asset_id]
        return None if amount is None else amount.quantize(_CENT)

    for position in positions:
        position.payouts = total(own, position.asset_id)
        position.payouts_primary = total(primary, position.asset_id)
        if isinstance(position, StockPosition):
            position.week_payouts_primary = total(week, position.asset_id)
            position.month_payouts_primary = total(month, position.asset_id)
            position.year_payouts_primary = total(year, position.asset_id)

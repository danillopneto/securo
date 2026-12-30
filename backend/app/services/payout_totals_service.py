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

from app.models.payout import Payout, counted
from app.schemas.investments import InvestmentPosition
from app.schemas.stock_market import StockPosition
from app.services.fx_rate_service import convert_or_none
from app.services.payout_holdings import load_placement

_CENT = Decimal("0.01")


async def add_payouts(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    primary_currency: str,
    positions: Sequence[StockPosition | InvestmentPosition],
) -> None:
    """Fill in what each position received: zero when nothing is recorded, and
    nothing at all when an exchange rate is missing."""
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
    for payout in payouts:
        for asset, share in placed.payers.get(payout.id, []):
            for sums, currency in ((own, asset.currency), (primary, primary_currency)):
                amount, so_far = await converted(payout, currency), sums[asset.id]
                sums[asset.id] = (
                    None if amount is None or so_far is None else so_far + amount * share
                )

    for position in positions:
        received, in_primary = own[position.asset_id], primary[position.asset_id]
        position.payouts = None if received is None else received.quantize(_CENT)
        position.payouts_primary = None if in_primary is None else in_primary.quantize(_CENT)

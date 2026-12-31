"""What each holding pays (ADR F0013). It only reads.

Quotes and average prices come from the stock market page's own read, what was received
from the payouts' record, and what each unit pays from the market.
"""

import asyncio
import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.workspace_context import WorkspaceContext
from app.models.asset import Asset
from app.models.collection import Collection
from app.providers.market_dividends import Dividend, get_dividends
from app.schemas.investments import InvestmentPosition
from app.schemas.payouts import PayoutAsset, PayoutAssetsRead, PayoutRead
from app.schemas.stock_market import StockPosition
from app.services.investments_service import get_investments
from app.services.payout_holdings import load_placement
from app.services.payout_service import (
    _is_held,
    asset_code,
    class_of,
    list_payouts,
    wallet_names,
    wallets_of,
)
from app.services.stock_market_service import get_stock_market, is_exchange_traded

_CENT = Decimal("0.01")
_UNIT = Decimal("0.000001")
# Two ex-dates this close are a month apart, and a last one older than this
# means the payments stopped.
_MONTHLY_GAP = timedelta(days=45)

_DIVIDENDS = ("dividend", "interest_on_equity", "yield")
# The market and a statement round the same dividend differently.
_SAME_AMOUNT = Decimal("0.01")

# One row: a person's holding of one code, in every wallet it is in.
_Key = tuple[uuid.UUID, str, str]


def _key(asset: Asset) -> _Key:
    return asset.user_id, asset_code(asset), asset.currency


def _sum(amounts: list[Optional[Decimal]]) -> Optional[Decimal]:
    """None when any is not known: part of a sum would read as all of it."""
    known = [amount for amount in amounts if amount is not None]
    return sum(known, Decimal(0)) if known and len(known) == len(amounts) else None


def _percent(part: Optional[Decimal], whole: Optional[Decimal]) -> Optional[Decimal]:
    if part is None or whole is None or whole <= 0:
        return None
    return (part / whole * 100).quantize(_CENT)


def monthly_dividend(
    dividends: list[Dividend], is_fund: bool, today: date
) -> tuple[Decimal, bool]:
    """What a unit pays in a month, and whether that is the last dividend.

    A real-estate fund that pays every month is read by its last dividend, as
    its holders do. Anything else is the year's average: one quarter's dividend
    would count three times over.
    """
    year = sum((d.amount for d in dividends if d.ex_date > _year_ago(today)), Decimal(0))
    if (
        is_fund
        and len(dividends) > 1
        and dividends[-1].ex_date - dividends[-2].ex_date <= _MONTHLY_GAP
        and today - dividends[-1].ex_date <= _MONTHLY_GAP
    ):
        return dividends[-1].amount, True
    return (year / 12).quantize(_UNIT), False


def paid_on(last: Dividend, payouts: list[PayoutRead]) -> Optional[date]:
    """The day the record has the last dividend received. The market gives none.

    The amount per unit tells it from an earlier one paid after this ex-date. A
    payout typed by hand has none, so only one close to the ex-date counts.
    """
    days = [
        payout.date
        for payout in payouts
        if payout.kind in _DIVIDENDS
        and payout.date >= last.ex_date
        and (
            abs(payout.unit_amount - last.amount) <= last.amount * _SAME_AMOUNT
            if payout.unit_amount is not None
            else payout.date - last.ex_date <= _MONTHLY_GAP
        )
    ]
    return min(days, default=None)


def _year_ago(today: date) -> date:
    return today - timedelta(days=365)


async def list_payout_assets(
    session: AsyncSession, ctx: WorkspaceContext, collection_id: Optional[uuid.UUID] = None
) -> PayoutAssetsRead:
    """The open holdings that pay, of the workspace or of one collection in it."""
    paid = await list_payouts(session, ctx, collection_id)
    assets = {
        asset.id: asset
        for asset in (
            await session.scalars(select(Asset).where(Asset.workspace_id == ctx.id))
        ).all()
        if _is_held(asset)
    }
    if collection_id is not None:
        collection = await session.scalar(
            select(Collection).where(
                Collection.id == collection_id, Collection.workspace_id == ctx.id
            )
        )
        if collection is None:
            raise HTTPException(status_code=404, detail="Collection not found")
        wallets = {group.id for group in collection.asset_groups}
        assets = {id_: asset for id_, asset in assets.items() if asset.group_id in wallets}

    payouts: dict[_Key, list[PayoutRead]] = defaultdict(list)
    placed = await load_placement(session, ctx.id)
    for item in paid.items:
        # Two wallets with the ticker are one row, so the payout counts once in it.
        for key in {_key(a) for a, _ in placed.payers.get(item.id, []) if a.id in assets}:
            payouts[key].append(item)

    primary = paid.primary_currency
    symbols = [
        asset.ticker for asset in assets.values() if asset.ticker and is_exchange_traded(asset)
    ]
    market, dividends = await asyncio.gather(
        get_stock_market(session, ctx.id, primary), get_dividends(symbols)
    )
    stocks: dict[_Key, list[StockPosition]] = defaultdict(list)
    for position in market.positions:
        if position.asset_id in assets:
            stocks[_key(assets[position.asset_id])].append(position)

    today = app_today()
    items = []
    for key, positions in stocks.items():
        asset = assets[positions[0].asset_id]
        known = dividends.get(positions[0].ticker.upper())
        if known == [] and key not in payouts:
            continue  # It pays nothing, so it has nothing to say here.
        items.append(_listed(asset, positions, known, payouts.get(key, []), today))

    others = {key for key in payouts if key not in stocks}
    if others:
        # Bonds and the like: no dividend to announce, only what they paid.
        held: dict[_Key, list[InvestmentPosition]] = defaultdict(list)
        for investment in (await get_investments(session, ctx.id, primary)).positions:
            if investment.asset_id in assets:
                held[_key(assets[investment.asset_id])].append(investment)
        for key in others & held.keys():
            asset = assets[held[key][0].asset_id]
            items.append(_row(asset, held[key], payouts[key]))

    names = await wallet_names(session, ctx.id)
    in_row: dict[_Key, list[Asset]] = defaultdict(list)
    for asset in assets.values():
        in_row[_key(asset)].append(asset)
    for item in items:
        item.wallets = wallets_of(in_row[_key(assets[item.asset_id])], names)

    return PayoutAssetsRead(primary_currency=primary, people=paid.people, items=items)


def _row(
    asset: Asset,
    positions: list[InvestmentPosition] | list[StockPosition],
    payouts: list[PayoutRead],
) -> PayoutAsset:
    in_own = all(payout.currency == asset.currency for payout in payouts)
    received = sum((payout.amount for payout in payouts), Decimal(0)) if in_own else None
    converted = [p.amount_primary for p in payouts if p.amount_primary is not None]
    received_primary = sum(converted, Decimal(0)) if converted or not payouts else None

    code = asset_code(asset)
    return PayoutAsset(
        asset_id=asset.id,
        user_id=asset.user_id,
        code=code,
        name=asset.display_label,
        asset_class=class_of(asset, code, asset.name),
        currency=asset.currency,
        value=_sum([position.value for position in positions]),
        value_primary=_sum([position.value_primary for position in positions]),
        payout_ids=[payout.id for payout in payouts],
        received=received,
        received_primary=received_primary,
        before_tax=any(payout.before_tax for payout in payouts),
        received_partial=len(converted) < len(payouts),
    )


def _listed(
    asset: Asset,
    positions: list[StockPosition],
    dividends: Optional[list[Dividend]],
    payouts: list[PayoutRead],
    today: date,
) -> PayoutAsset:
    row = _row(asset, positions, payouts)
    row.units = sum((position.units for position in positions), Decimal(0))
    row.price = positions[0].price
    if len(positions) == 1:
        row.average_price = positions[0].average_price
    elif (invested := _sum([position.invested for position in positions])) is not None:
        row.average_price = (invested / row.units).quantize(_UNIT)
    if dividends is None:
        return row

    if dividends:
        row.last_dividend, row.last_ex_date = dividends[-1].amount, dividends[-1].ex_date
        row.last_paid_on = paid_on(dividends[-1], payouts)
    row.dividend_12m = sum(
        (d.amount for d in dividends if d.ex_date > _year_ago(today)), Decimal(0)
    )
    row.monthly_dividend, row.is_monthly = monthly_dividend(
        dividends, row.asset_class == "reit", today
    )
    row.monthly_income = (row.monthly_dividend * row.units).quantize(_CENT)
    if row.value and row.value_primary is not None:
        # The quote's own rate, already in the two values.
        row.monthly_income_primary = (
            row.monthly_dividend * row.units * row.value_primary / row.value
        ).quantize(_CENT)
    row.yield_on_cost_pct = _percent(row.monthly_dividend, row.average_price)
    row.yield_pct = _percent(row.monthly_dividend, row.price)
    row.yield_12m_pct = _percent(row.dividend_12m, row.price)
    return row

"""Exchange-traded holdings at the latest quote (ADR F0009).

A second view of holdings the assets page already has. It only reads: the
quotes come from the cache every market lookup of the instance shares
(``market_data_guard``) and are never written to the assets, whose saved
price stays with the daily refresh.
"""

import logging
import re
import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import NamedTuple, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.models.asset import ASSET_PRICE_DECIMALS, Asset
from app.models.asset_group import AssetGroup
from app.models.asset_transaction import AssetTransaction
from app.models.asset_value import MARKET_HISTORY_SOURCE, AssetValue
from app.providers.market_price import (
    LatestClose,
    MarketPriceProvider,
    MarketPriceRateLimitedError,
    get_market_price_provider,
)
from app.schemas.stock_market import StockMarketRead, StockPosition
from app.services.asset_service import (
    _last_split_dates,
    entered_average_price,
    held_cost,
    held_on,
    withdrawal_unconfirmed,
)
from app.services.exchange_calendar import exchange_days, exchange_of
from app.services.fx_rate_service import convert_or_none

logger = logging.getLogger(__name__)

_CENT = Decimal("0.01")
# How far before a period a saved close still is the last one before it: longer
# than any run of days the exchanges are closed.
_SAVED_CLOSE_REACH = timedelta(days=10)
_PRICE = Decimal(1).scaleb(-ASSET_PRICE_DECIMALS)

# Priced from a symbol, but not traded on an exchange: Tesouro Direto bonds
# (TD:...), mutual funds by Morningstar id (0P0001XF40.F) and coins (BTC-USD).
_OFF_EXCHANGE = re.compile(r"^TD:|^0P[0-9A-Z]{8}(\.[A-Z]+)?$|-[A-Z]{3}$")


def is_exchange_traded(asset: Asset) -> bool:
    return (
        bool(asset.ticker)
        and asset.type != "crypto"
        and not _OFF_EXCHANGE.search((asset.ticker or "").upper())
    )


def _fx_symbol(source: str, target: str) -> str:
    return f"{source}{target}=X"


async def _latest_closes(
    provider: MarketPriceProvider, symbols: list[str]
) -> dict[str, Optional[LatestClose]]:
    """The quotes, or none of them: the page then shows the saved prices."""
    try:
        return await provider.get_latest_closes(symbols)
    except MarketPriceRateLimitedError:
        logger.warning("Quotes rate-limited; showing saved prices")
    except Exception:
        logger.warning("Quote lookup failed; showing saved prices", exc_info=True)
    return {}


async def _rate(
    session: AsyncSession,
    closes: dict[str, Optional[LatestClose]],
    source: str,
    target: str,
) -> Optional[Decimal]:
    """Units of ``target`` per unit of ``source``: the shared quote first, then
    the instance's own rates. None when neither has one."""
    if source == target:
        return Decimal(1)
    close = closes.get(_fx_symbol(source, target))
    if close is not None and close.price > 0:
        return close.price
    _, rate = await convert_or_none(session, Decimal(1), source, target)
    return rate


def _money(amount: Optional[Decimal], rate: Optional[Decimal] = Decimal(1)) -> Optional[Decimal]:
    if amount is None or rate is None:
        return None
    return (amount * rate).quantize(_CENT)


def _percent(part: Decimal, whole: Optional[Decimal]) -> Optional[Decimal]:
    if not whole or whole <= 0:
        return None
    return (part / whole * 100).quantize(_CENT)


class PeriodStarts(NamedTuple):
    """The first day of this week (Monday), this month and this year."""

    week: date
    month: date
    year: date


def period_starts(today: date) -> PeriodStarts:
    return PeriodStarts(
        week=today - timedelta(days=today.weekday()),
        month=today.replace(day=1),
        year=date(today.year, 1, 1),
    )


class _Buy(NamedTuple):
    on: date
    # In the units and at the price of after every later split.
    units: Decimal
    price: Decimal


async def _recent_buys(
    session: AsyncSession, workspace_id: uuid.UUID, asset_ids: list[uuid.UUID], since: date
) -> dict[uuid.UUID, list[_Buy]]:
    """Each holding's purchases from ``since`` to today."""
    rows = await session.execute(
        select(AssetTransaction).where(
            AssetTransaction.workspace_id == workspace_id,
            AssetTransaction.asset_id.in_(asset_ids),
            AssetTransaction.kind.in_(("buy", "split")),
            AssetTransaction.date >= since,
            AssetTransaction.date <= app_today(),
        )
    )
    entries = rows.scalars().all()
    out: dict[uuid.UUID, list[_Buy]] = {}
    for buy in entries:
        if buy.kind != "buy":
            continue
        units, price = Decimal(str(buy.quantity)), Decimal(str(buy.price))
        if units <= 0:
            continue
        # With the fee, as the cost behind the holding's profit has it.
        price += Decimal(str(buy.fee or 0)) / units
        for split in entries:
            # A split comes ahead of the trades of its own day.
            if split.asset_id != buy.asset_id or split.date <= buy.date:
                continue
            if split.old_units and split.new_units:
                units = units * split.new_units / split.old_units
                price = price * split.old_units / split.new_units
        out.setdefault(buy.asset_id, []).append(_Buy(buy.date, units, price))
    return out


async def _start_close(
    session: AsyncSession, asset_id: uuid.UUID, start: date, known: Optional[Decimal], split_on: Optional[date]
) -> Optional[Decimal]:
    """The last close before ``start``: the source's, or the one saved for the
    holding when the source has none (ADR F0067).

    Only closes filled in from a market (ADR 0080) count: a refreshed row can
    hold a price from before the market closed. They are kept as quoted that
    day, so one from before a split is on another scale than today's units.
    """
    if known is not None:
        return known
    saved = (
        await session.execute(
            select(AssetValue.price, AssetValue.date)
            .where(
                AssetValue.asset_id == asset_id,
                AssetValue.source == MARKET_HISTORY_SOURCE,
                AssetValue.price.is_not(None),
                AssetValue.date < start,
                AssetValue.date >= start - _SAVED_CLOSE_REACH,
            )
            .order_by(AssetValue.date.desc())
            .limit(1)
        )
    ).first()
    if saved is None or (split_on is not None and split_on > saved.date):
        return None
    return saved.price


def _change_since(
    start: date, price: Decimal, units: Decimal, before: Optional[Decimal], buys: list[_Buy]
) -> Optional[Decimal]:
    """What the units held moved by since ``before``, the last close ahead of
    ``start``. Units bought from ``start`` on count from what was paid for them;
    a sale takes the older units first."""
    bought = [buy for buy in buys if buy.on >= start]
    bought_units = sum((buy.units for buy in bought), Decimal(0))
    recent = min(units, bought_units)
    older = units - recent
    change = Decimal(0)
    if older > 0:
        if before is None or before <= 0:
            return None
        change += (price - before) * older
    if recent > 0:
        paid = sum((buy.units * buy.price for buy in bought), Decimal(0)) / bought_units
        change += (price - paid) * recent
    return change


async def get_stock_market(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    primary_currency: str,
    *,
    market_provider: Optional[MarketPriceProvider] = None,
) -> StockMarketRead:
    """Every open exchange-traded holding of a workspace, at the latest quote."""
    rows = (
        await session.execute(
            select(Asset, AssetGroup.name)
            .outerjoin(AssetGroup, AssetGroup.id == Asset.group_id)
            .where(
                Asset.workspace_id == workspace_id,
                Asset.valuation_method == "market_price",
                Asset.is_archived.is_(False),
                Asset.ticker.is_not(None),
                Asset.units > 0,
                held_on(),
            )
            .order_by(AssetGroup.position, Asset.position, Asset.name, Asset.id)
        )
    ).all()
    holdings = [(asset, wallet) for asset, wallet in rows if is_exchange_traded(asset)]
    if not holdings:
        return StockMarketRead(primary_currency=primary_currency, positions=[])

    currencies = {asset.currency for asset, _ in holdings} | {"USD"}
    symbols = [asset.ticker.upper() for asset, _ in holdings] + [
        _fx_symbol(currency, primary_currency)
        for currency in sorted(currencies)
        if currency != primary_currency
    ]
    closes = await _latest_closes(
        market_provider or get_market_price_provider(), list(dict.fromkeys(symbols))
    )
    rates = {
        currency: await _rate(session, closes, currency, primary_currency)
        for currency in currencies
    }
    asset_ids = [asset.id for asset, _ in holdings]
    split_dates = await _last_split_dates(session, dict.fromkeys(asset_ids, app_today()))
    week_start, month_start, year_start = period_starts(app_today())
    buys = await _recent_buys(session, workspace_id, asset_ids, min(week_start, year_start))

    positions = []
    for asset, wallet in holdings:
        close = closes.get(asset.ticker.upper())
        split_on = split_dates.get(asset.id)
        units_on = close.units_on if close is not None else None
        if units_on is not None and split_on is not None and units_on < split_on:
            # Before the market opens on a split day, a close the source has not
            # divided by it yet is per unit before the split, and the quantity
            # is already after it.
            close = None
        if withdrawal_unconfirmed(asset):
            # It keeps its last value until the sale is settled (ADR 0106).
            close = None
        position = _position(asset, wallet, close, rates)
        if close is not None:
            rate, bought = rates[asset.currency], buys.get(asset.id, [])
            before_week = await _start_close(session, asset.id, week_start, close.before_week, split_on)
            before_month = await _start_close(session, asset.id, month_start, close.before_month, split_on)
            before_year = await _start_close(session, asset.id, year_start, close.before_year, split_on)
            position.week_change_primary = _money(
                _change_since(week_start, close.price, position.units, before_week, bought), rate
            )
            position.month_change_primary = _money(
                _change_since(month_start, close.price, position.units, before_month, bought), rate
            )
            position.year_change_primary = _money(
                _change_since(year_start, close.price, position.units, before_year, bought), rate
            )
        positions.append(position)
    _settle_session(positions)
    return StockMarketRead(
        primary_currency=primary_currency,
        positions=positions,
        exchanges=exchange_days((asset.ticker for asset, _ in holdings), app_today()),
    )


def _settle_session(positions: list[StockPosition]) -> None:
    """Keep today's move of the latest session only (ADR F0066).

    While one exchange trades and another does not, the other's last move is
    of an earlier day: its holdings have not moved today.
    """
    moved = [p for p in positions if p.price_date is not None and p.day_change is not None]
    latest = max((p.price_date for p in moved if p.price_date), default=None)
    for position in moved:
        if latest and position.price_date and position.price_date < latest:
            position.outside_session = True
            position.day_change_pct = position.day_change = Decimal("0.00")
            if position.day_change_primary is not None:
                position.day_change_primary = Decimal("0.00")


def _position(
    asset: Asset,
    wallet: Optional[str],
    close: Optional[LatestClose],
    rates: dict[str, Optional[Decimal]],
) -> StockPosition:
    units = Decimal(str(asset.units))
    # What the held units cost: the ledger's basis, or what the person or the
    # bank recorded for a holding without one.
    cost = held_cost(asset)
    invested = Decimal(str(cost)) if cost is not None else None
    entered = entered_average_price(asset)
    average = entered if entered is not None else asset.average_price
    if average is None and invested is not None:
        average = (invested / units).quantize(_PRICE)

    price = close.price if close is not None else asset.last_price
    value = _money(price * units) if price is not None else None
    profit = value - invested if value is not None and invested is not None else None

    to_primary = rates[asset.currency]
    # Every unit held today against the previous close: units bought today
    # count from that close too, not from what was paid for them.
    day_change = (
        _money((close.price - close.previous) * units)
        if close is not None and close.previous is not None and close.previous > 0
        else None
    )
    usd_to_primary = rates["USD"]
    if asset.currency == "USD":
        value_usd = value
    elif value is not None and to_primary is not None and usd_to_primary:
        value_usd = _money(value * to_primary / usd_to_primary)
    else:
        value_usd = None

    return StockPosition(
        asset_id=asset.id,
        name=asset.display_label,
        ticker=asset.ticker or "",
        exchange=exchange_of(asset.ticker),
        type=asset.type,
        logo_url=asset.logo_url,
        group_id=asset.group_id,
        wallet_name=wallet,
        currency=asset.currency,
        units=units,
        average_price=average,
        average_price_entered=entered is not None,
        price=price.quantize(_PRICE) if price is not None else None,
        day_change_pct=(
            _percent(close.price - close.previous, close.previous)
            if close is not None and close.previous is not None
            else None
        ),
        day_change=day_change,
        day_change_primary=_money(day_change, to_primary),
        price_date=close.on if close is not None else None,
        quoted_at=close.fetched_at if close is not None else asset.last_price_at,
        is_saved_price=close is None and price is not None,
        unconfirmed_withdrawal=withdrawal_unconfirmed(asset),
        invested=invested,
        value=value,
        profit=profit,
        profit_pct=_percent(profit, invested) if profit is not None else None,
        invested_primary=_money(invested, to_primary),
        value_primary=_money(value, to_primary),
        value_usd=value_usd,
    )

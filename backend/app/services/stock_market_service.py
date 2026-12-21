"""Exchange-traded holdings at the latest quote (ADR F0009).

A second view of holdings the assets page already has. It only reads: the
quotes come from the cache every market lookup of the instance shares
(``market_data_guard``) and are never written to the assets, whose saved
price stays with the daily refresh.
"""

import logging
import re
import uuid
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset import ASSET_PRICE_DECIMALS, Asset
from app.models.asset_group import AssetGroup
from app.providers.market_price import (
    LatestClose,
    MarketPriceProvider,
    MarketPriceRateLimitedError,
    get_market_price_provider,
)
from app.schemas.stock_market import DollarQuote, StockMarketRead, StockPosition
from app.services.asset_service import (
    _last_split_dates,
    entered_average_price,
    held_cost,
    held_on,
)
from app.services.fx_rate_service import convert_or_none

logger = logging.getLogger(__name__)

_CENT = Decimal("0.01")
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
    split_dates = await _last_split_dates(session, [asset.id for asset, _ in holdings])

    positions = []
    for asset, wallet in holdings:
        close = closes.get(asset.ticker.upper())
        split_on = split_dates.get(asset.id)
        if close is not None and close.on is not None and split_on is not None and close.on < split_on:
            # Before the market opens on a split day, the latest close is per
            # unit before the split and the quantity is already after it.
            close = None
        positions.append(_position(asset, wallet, close, rates))
    return StockMarketRead(
        primary_currency=primary_currency,
        positions=positions,
        dollar=_dollar(closes, primary_currency),
    )


def _dollar(
    closes: dict[str, Optional[LatestClose]], primary_currency: str
) -> Optional[DollarQuote]:
    """The dollar's quote the conversions already read: no lookup of its own."""
    if primary_currency == "USD":
        return None
    close = closes.get(_fx_symbol("USD", primary_currency))
    if close is None or close.price <= 0:
        return None
    return DollarQuote(
        currency=primary_currency,
        price=close.price.quantize(Decimal("0.0001")),
        day_change_pct=(
            _percent(close.price - close.previous, close.previous)
            if close.previous is not None
            else None
        ),
        price_date=close.on,
        quoted_at=close.fetched_at,
    )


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
        name=asset.name,
        ticker=asset.ticker or "",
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
        invested=invested,
        value=value,
        profit=profit,
        profit_pct=_percent(profit, invested) if profit is not None else None,
        invested_primary=_money(invested, to_primary),
        value_primary=_money(value, to_primary),
        value_usd=value_usd,
    )

"""Every investment of a workspace, sorted into classes (ADR F0011).

It only reads. Exchange-traded holdings come from the stock market page's own
read, so both screens show one number; everything else is worth what the assets
page says.
"""

import re
import uuid
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset import RESERVE_ASSET_EXTERNAL_ID_PREFIX, Asset
from app.models.asset_group import AssetGroup
from app.providers.market_price import MarketPriceProvider
from app.schemas.investments import AssetClass, InvestmentPosition, InvestmentsRead
from app.services.asset_service import (
    _compute_current_value,
    _get_latest_value,
    held_cost,
    held_on,
)
from app.services.fx_rate_service import convert_or_none
from app.services.stock_market_service import get_stock_market

# Property, not investments: worth a lot, and would hide everything else.
_NOT_INVESTMENTS = ("real_estate", "vehicle", "valuable")

# The types that say what a holding is. "investment" and "other" do not.
_CLASS_OF_TYPE: dict[str, AssetClass] = {
    "stock": "stock", "bdr": "stock", "reit": "reit", "etf": "etf",
    "fund": "fund", "crypto": "crypto",
}

# What a bank reports a holding as, when the asset only says "investment".
_CLASS_OF_PROVIDER_TYPE: dict[str, AssetClass] = {
    "FIXED_INCOME": "fixed_income", "COE": "fixed_income", "MUTUAL_FUND": "fund",
}

# A title typed by hand says what it is in its first word ("LCD BNDES 2030").
_TITLE = re.compile(
    r"^\s*(CDB|RDB|LCI|LCA|LCD|LIG|LC|LF|CRI|CRA|DEB[EÊ]NTURES?|TESOURO)\b", re.IGNORECASE
)
_TITLE_KINDS = {"TESOURO": "TREASURY"}


def _text(value: object) -> str:
    return value.strip().upper() if isinstance(value, str) else ""


def classify(asset: Asset) -> tuple[AssetClass, str]:
    """The class of a holding and its kind inside it.

    The asset's own type wins, as the person can correct it (ADR F0010)."""
    if (asset.external_id or "").startswith(RESERVE_ASSET_EXTERNAL_ID_PREFIX):
        return "reserve", "reserve"
    if (asset.ticker or "").upper().startswith("TD:"):
        return "fixed_income", "TREASURY"
    known = _CLASS_OF_TYPE.get(asset.type)
    if known is not None:
        return known, asset.type

    metadata = asset.external_metadata if isinstance(asset.external_metadata, dict) else {}
    reported = _CLASS_OF_PROVIDER_TYPE.get(_text(metadata.get("type")))
    if reported == "fund":
        return "fund", "fund"
    if reported is not None:
        kind = _text(metadata.get("subtype")) or _text(metadata.get("type"))
        return reported, kind
    title = _TITLE.match(asset.name or "")
    if title is not None:
        kind = title.group(1).upper()
        return "fixed_income", "DEBENTURES" if kind.startswith("DEB") else _TITLE_KINDS.get(kind, kind)
    return "other", "other"


async def get_investments(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    primary_currency: str,
    *,
    market_provider: Optional[MarketPriceProvider] = None,
) -> InvestmentsRead:
    rows = (
        await session.execute(
            select(Asset, AssetGroup.name)
            .outerjoin(AssetGroup, AssetGroup.id == Asset.group_id)
            .where(
                Asset.workspace_id == workspace_id,
                Asset.is_archived.is_(False),
                Asset.type.not_in(_NOT_INVESTMENTS),
                held_on(),
            )
            .order_by(AssetGroup.position, Asset.position, Asset.name, Asset.id)
        )
    ).all()
    quoted = {
        position.asset_id: position
        for position in (
            await get_stock_market(
                session, workspace_id, primary_currency, market_provider=market_provider
            )
        ).positions
    }

    positions = []
    for asset, wallet in rows:
        asset_class, kind = classify(asset)
        stock = quoted.get(asset.id)
        if stock is not None:
            invested, value = stock.invested, stock.value
            invested_primary, value_primary = stock.invested_primary, stock.value_primary
        else:
            invested = held_cost(asset)
            current = _compute_current_value(asset, await _get_latest_value(session, asset.id))
            value = Decimal(str(current)).quantize(Decimal("0.01")) if current is not None else None
            invested_primary, value_primary = [
                (await convert_or_none(session, amount, asset.currency, primary_currency))[0]
                if amount is not None
                else None
                for amount in (invested, value)
            ]
        positions.append(
            InvestmentPosition(
                asset_id=asset.id,
                name=asset.display_label,
                ticker=asset.ticker,
                asset_class=asset_class,
                type=kind,
                group_id=asset.group_id,
                wallet_name=wallet,
                currency=asset.currency,
                invested=invested,
                value=value,
                invested_primary=invested_primary,
                value_primary=value_primary,
            )
        )
    return InvestmentsRead(primary_currency=primary_currency, positions=positions)

"""The investments report (ADR F0011): every investment, by what it is."""

import uuid
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel

AssetClass = Literal[
    "fixed_income", "stock", "reit", "etf", "fund", "crypto", "reserve", "other"
]


class InvestmentPosition(BaseModel):
    """One open holding. Amounts are in its own ``currency``; the ``_primary``
    ones are converted, and null when no rate is known."""

    asset_id: uuid.UUID
    name: str
    ticker: Optional[str] = None
    asset_class: AssetClass
    # The kind inside the class: a fixed-income title ("CDB", "TREASURY", "LCA"),
    # else the asset's own type.
    type: str
    group_id: Optional[uuid.UUID] = None
    wallet_name: Optional[str] = None
    currency: str
    # Null when nobody recorded what was paid, as for a bank's savings boxes.
    invested: Optional[Decimal] = None
    value: Optional[Decimal] = None
    invested_primary: Optional[Decimal] = None
    value_primary: Optional[Decimal] = None
    # What it has paid so far, as recorded in payouts (ADR F0014). Set by the routes.
    payouts: Optional[Decimal] = None
    payouts_primary: Optional[Decimal] = None


class InvestmentsRead(BaseModel):
    primary_currency: str
    positions: list[InvestmentPosition]

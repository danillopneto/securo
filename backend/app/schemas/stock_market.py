"""The stock market page (ADR F0009): exchange-traded holdings at a live quote."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel


class StockPosition(BaseModel):
    """One holding in one wallet, valued at the latest shared quote.

    Amounts are in the holding's own ``currency``; the ``_primary`` and
    ``_usd`` ones are converted, and null when no rate is known.
    """

    asset_id: uuid.UUID
    name: str
    ticker: str
    type: str
    logo_url: Optional[str] = None
    group_id: Optional[uuid.UUID] = None
    # The wallet's name: the broker, when there is one wallet per broker.
    wallet_name: Optional[str] = None
    currency: str
    units: Decimal
    average_price: Optional[Decimal] = None
    # Typed by the person on the assets page, not derived from trades.
    average_price_entered: bool = False
    price: Optional[Decimal] = None
    # Percent against the previous trading day's close.
    day_change_pct: Optional[Decimal] = None
    # What the units held moved by since that close, in the holding's currency
    # and converted at today's rate: today's result of the holding.
    day_change: Optional[Decimal] = None
    day_change_primary: Optional[Decimal] = None
    # The trading day of `price`, and when the source was asked for it.
    price_date: Optional[date] = None
    quoted_at: Optional[datetime] = None
    # The quote could not be read: `price` is the one saved on the asset.
    is_saved_price: bool = False
    invested: Optional[Decimal] = None
    value: Optional[Decimal] = None
    profit: Optional[Decimal] = None
    profit_pct: Optional[Decimal] = None
    invested_primary: Optional[Decimal] = None
    value_primary: Optional[Decimal] = None
    value_usd: Optional[Decimal] = None
    # What it has paid so far, as recorded in payouts (ADR F0014). Set by the routes.
    payouts: Optional[Decimal] = None
    payouts_primary: Optional[Decimal] = None


class DollarQuote(BaseModel):
    """The dollar in the primary currency, from the quote the conversions use."""

    currency: str
    price: Decimal
    day_change_pct: Optional[Decimal] = None
    price_date: Optional[date] = None
    quoted_at: Optional[datetime] = None


class StockMarketRead(BaseModel):
    primary_currency: str
    positions: list[StockPosition]
    # Null in a workspace kept in dollars, or when the quote could not be read.
    dollar: Optional[DollarQuote] = None


class MarketItem(BaseModel):
    """An index or a currency on the stock market page's market tab (ADR F0021)."""

    # A fixed name the page translates: "ibovespa", "usd", "btc"...
    key: str
    kind: str  # "index" or "currency"
    symbol: str
    # What the price is in: the primary currency for a rate, the dollar for
    # bitcoin, and none for an index, which is in points.
    currency: Optional[str] = None
    price: Optional[Decimal] = None
    day_change_pct: Optional[Decimal] = None
    # Against the last close of the year before.
    ytd_pct: Optional[Decimal] = None
    price_date: Optional[date] = None
    quoted_at: Optional[datetime] = None


class MarketRead(BaseModel):
    items: list[MarketItem]


class IntradayPoint(BaseModel):
    at: datetime
    price: Decimal


class IntradayRead(BaseModel):
    """A symbol's five-minute prices through its last trading day."""

    symbol: str
    day: Optional[date] = None
    # The line the day is drawn against.
    previous_close: Optional[Decimal] = None
    points: list[IntradayPoint]

"""The stock market page (ADR F0009): exchange-traded holdings at a live quote."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel


class StockPosition(BaseModel):
    """One holding in one wallet, valued at the latest shared quote.

    Amounts are in the holding's own ``currency``; the ``_primary`` and
    ``_usd`` ones are converted, and null when no rate is known.
    """

    asset_id: uuid.UUID
    name: str
    ticker: str
    # Where it trades, when that exchange's days are known (ADR F0065).
    exchange: Optional[Literal["b3", "new_york"]] = None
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
    # Its last price is from an earlier session than the latest one here, so it
    # has not moved today: the three above are zero (ADR F0066).
    outside_session: bool = False
    # The same since the last close before this week, month and year, with units
    # bought since then counted from the price paid (ADR F0029).
    week_change_primary: Optional[Decimal] = None
    month_change_primary: Optional[Decimal] = None
    year_change_primary: Optional[Decimal] = None
    # What it paid in the same periods, by the day it was paid (ADR F0062). Zero
    # when nothing is recorded, null with no exchange rate. Set by the route.
    week_payouts_primary: Optional[Decimal] = None
    month_payouts_primary: Optional[Decimal] = None
    year_payouts_primary: Optional[Decimal] = None
    # The trading day of `price`, and when the source was asked for it.
    price_date: Optional[date] = None
    quoted_at: Optional[datetime] = None
    # The quote could not be read: `price` is the one saved on the asset.
    is_saved_price: bool = False
    # The bank stopped showing it with no proof of a sale (ADR 0106), so
    # `price` stays the last known one, whatever the market does.
    unconfirmed_withdrawal: bool = False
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


class ExchangeDay(BaseModel):
    """Today on an exchange (ADR F0065): a whole day, not its hours."""

    exchange: Literal["b3", "new_york"]
    is_open: bool
    # The next day it trades, when closed today.
    next_session: Optional[date] = None


class StockMarketRead(BaseModel):
    primary_currency: str
    positions: list[StockPosition]
    # The exchanges the positions trade on.
    exchanges: list[ExchangeDay] = []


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
    # An index that did not trade in the latest session of the indices: the
    # change above is zero (ADR F0066).
    outside_session: bool = False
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


HistoryRange = Literal["5d", "1m", "6m", "ytd", "1y", "5y", "max"]


class HistoryRead(BaseModel):
    """A symbol over a period (ADR F0028): prices, or a Treasury bond's rate."""

    symbol: str
    range: HistoryRange
    # "30m", "1d", "1w" or "1mo". From a day up, a point is at noon UTC of its date.
    step: Optional[str] = None
    # What the period's change is measured against, and its day.
    baseline: Optional[Decimal] = None
    baseline_on: Optional[date] = None
    points: list[IntradayPoint]


class TreasuryBond(BaseModel):
    """A Treasury bond on sale now (ADR F0028)."""

    symbol: str
    name: str
    maturity: date
    # Paid on top of the rate: "SELIC", "IPCA", or none for a fixed rate.
    indexer: Optional[str] = None
    # Percent a year, for who buys now.
    rate: Decimal
    # In percentage points, against the business day before.
    day_change: Optional[Decimal] = None
    # The same, against the last rate of the year before; none for a bond that
    # was not on sale then.
    ytd_change: Optional[Decimal] = None
    price: Decimal
    priced_at: datetime


class TreasuryRead(BaseModel):
    bonds: list[TreasuryBond]

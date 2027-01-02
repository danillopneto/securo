"""Supermarket prices as "Comparar preços" shows them (ADR F0072)."""
import uuid
from datetime import date
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel


class MarketRead(BaseModel):
    key: str
    name: str
    city: str
    prices_since: Optional[date] = None
    last_collected_on: Optional[date] = None
    collected_today: bool
    # Today's offers still to come from flyers not read yet.
    flyers_not_read_yet: int
    still_collected: bool


class PriceRead(BaseModel):
    market: str
    market_name: str
    # As this supermarket writes it.
    name: str
    price: Decimal
    normal_price: Optional[Decimal] = None
    currency: str
    unit: str
    # What a kilo or a litre of it costs, when the name says the size.
    per_measure: Optional[Decimal] = None
    measure: Optional[str] = None
    club: bool
    # On offer today. Otherwise it is the last price seen.
    current: bool
    valid_until: Optional[date] = None
    last_seen_on: date
    flyer_url: Optional[str] = None


class ProductRead(BaseModel):
    id: uuid.UUID
    name: str
    # Today's first, the lowest first.
    prices: list[PriceRead]


class SimilarRead(ProductRead):
    # Its name says everything that was asked.
    exact: bool


class OverviewRead(BaseModel):
    markets: list[MarketRead]
    ending_today: list[ProductRead]
    ending_total: int


class SearchRead(BaseModel):
    products: list[ProductRead]
    total: int


class PeriodRead(BaseModel):
    market: str
    market_name: str
    unit: str
    price: Decimal
    club: bool
    first_seen_on: date
    last_seen_on: date
    flyer_url: Optional[str] = None


class PaidRead(BaseModel):
    date: date
    price: Decimal
    currency: str
    description: str
    shop: str


class ProductDetailRead(ProductRead):
    listed: bool
    # Oldest first. Between two of a market there was no offer.
    periods: list[PeriodRead]
    # By this workspace, oldest first.
    paid: list[PaidRead]

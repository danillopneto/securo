import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, Field, StringConstraints

from app.services.price_check_reader import LIMITS

_Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=LIMITS["name"])]
_Brand = Annotated[str, StringConstraints(strip_whitespace=True, max_length=LIMITS["brand"])]
_Line = Annotated[str, StringConstraints(strip_whitespace=True, max_length=LIMITS["line"])]
_Size = Annotated[str, StringConstraints(strip_whitespace=True, max_length=LIMITS["size"])]


class Product(BaseModel):
    """As read off the photo: any field may be missing."""

    name: Optional[str] = None
    brand: Optional[str] = None
    line: Optional[str] = None
    size: Optional[str] = None


class CompareRequest(BaseModel):
    """The product as the person confirmed or typed it."""

    name: _Name
    brand: Optional[_Brand] = None
    line: Optional[_Line] = None
    size: Optional[_Size] = None
    store_price: Optional[Decimal] = Field(default=None, gt=0, lt=10**9, max_digits=11, decimal_places=2)
    #: Search again although an answer from the last 24 hours is here.
    fresh: bool = False


class PastPurchase(BaseModel):
    shop: str
    date: date
    description: str
    price: Decimal
    currency: str
    #: By the litre or kilo, when the size or the receipt says how much it holds.
    unit_price: Optional[Decimal]
    unit: Optional[str]
    lowest: bool


class Listing(BaseModel):
    title: str
    shop: str
    price: Decimal
    unit_price: Optional[Decimal]
    unit: Optional[str]
    #: For a pack: how many it holds, and what each one costs.
    units: Optional[int]
    each: Optional[Decimal]
    url: Optional[str]
    thumbnail: Optional[str]
    verdict: str
    cheapest: bool
    suspicious: bool


class PriceCheckRead(BaseModel):
    id: uuid.UUID
    status: Literal["reading", "read", "comparing", "done", "failed"]
    error_code: Optional[str]
    product: Optional[Product]
    store_price: Optional[Decimal]
    store_unit_price: Optional[Decimal]
    unit: Optional[str]
    #: None until they were looked for.
    past: Optional[list[PastPurchase]]
    searched_at: Optional[datetime]
    same: list[Listing]
    packs: list[Listing]
    #: Other versions, and the ones the title doesn't settle.
    others: list[Listing]
    #: Whether the photo can be asked for.
    has_photo: bool
    created_at: datetime


class RecentCheck(BaseModel):
    id: uuid.UUID
    label: str
    cheapest: Optional[Decimal]
    has_photo: bool
    updated_at: datetime


class KeyStatus(BaseModel):
    """The key itself is never answered."""

    has_key: bool
    invalid: bool
    can_store_secrets: bool


class KeyUsage(BaseModel):
    searches_left: Optional[int]
    error_code: Optional[str] = None

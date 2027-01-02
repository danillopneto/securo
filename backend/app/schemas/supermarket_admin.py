"""The admin's page about supermarket prices (ADR F0072)."""
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class MarketState(BaseModel):
    key: str
    name: str
    city: str
    on: bool
    # False for one that publishes flyers where there is no OCR to read them.
    can_read: bool
    # Of the last day tried.
    day: Optional[date] = None
    today: bool = False
    status: Optional[Literal["ok", "failed"]] = None
    error_code: Optional[str] = None
    finished_at: Optional[datetime] = None
    offers: int = 0
    # None for one that answers its prices without flyers.
    flyers_read: Optional[int] = None
    flyers_waiting: int = 0
    flyers_failed: int = 0


class ConnectionChoice(BaseModel):
    id: uuid.UUID
    name: str
    model: str


class SuggesterState(BaseModel):
    # False where the instance has no AI connections at all.
    available: bool
    connection_id: Optional[uuid.UUID] = None
    # Its name, when it is another admin's and so not among `choices`.
    others_name: Optional[str] = None
    error_code: Optional[str] = None
    choices: list[ConnectionChoice] = []


class ProductSide(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    supermarkets: list[str]


class PairQuestion(BaseModel):
    id: uuid.UUID
    one: ProductSide
    other: ProductSide
    suggestion: Optional[Literal["same", "different", "unsure"]] = None


class FlyerQuestion(BaseModel):
    id: uuid.UUID
    supermarket: str
    name: str
    price: Decimal
    other_price: Optional[Decimal] = None
    currency: str
    unit: Literal["KG", "UN"]
    valid_until: date
    flyer_url: str


class Answered(BaseModel):
    """One of the latest answers. `pair` or `offer` says which question it was."""

    id: uuid.UUID
    kind: Literal["pair", "offer"]
    answer: Literal["same", "different", "use", "leave_out"]
    by_rule: bool = False
    answered_at: datetime
    one: str
    other: Optional[str] = None
    price: Optional[Decimal] = None
    currency: Optional[str] = None


class SupermarketAdminRead(BaseModel):
    collect: bool
    markets: list[MarketState]
    suggester: SuggesterState
    pairs: list[PairQuestion]
    offers: list[FlyerQuestion]
    answered: list[Answered]


class SupermarketAdminUpdate(BaseModel):
    """Only what is sent changes. `connection_id` null turns the suggestions off."""

    model_config = ConfigDict(extra="forbid")

    collect: Optional[bool] = None
    markets: dict[str, bool] = {}
    connection_id: Optional[uuid.UUID] = None


class PairAnswer(BaseModel):
    answer: Literal["same", "different"]


class OfferAnswer(BaseModel):
    """Use the offer, as read or as corrected here, or leave it out."""

    use: bool
    name: Optional[str] = Field(default=None, max_length=200)
    price: Optional[Decimal] = Field(default=None, gt=0, max_digits=15, decimal_places=2)
    unit: Optional[Literal["KG", "UN"]] = None

    @field_validator("name")
    @classmethod
    def _plain(cls, value: Optional[str]) -> Optional[str]:
        value = " ".join(value.split()) if value is not None else None
        if value == "":
            raise ValueError("The name cannot be empty")
        return value

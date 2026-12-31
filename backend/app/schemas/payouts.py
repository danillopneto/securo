"""What investments paid (ADR F0012)."""

import uuid
from datetime import date
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

from app.schemas.investments import AssetClass

PayoutKind = Literal[
    "dividend", "interest_on_equity", "yield", "interest", "reimbursement", "fraction", "other"
]
PayoutSource = Literal["manual", "b3", "inter_us", "bank"]


class PayoutRead(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    date: date
    kind: PayoutKind
    code: str
    name: str
    asset_class: AssetClass
    # The asset it belongs to, when the workspace has one, and whether it is still held.
    asset_id: Optional[uuid.UUID] = None
    is_held: bool
    # What was received, after `tax`, in `currency`.
    amount: Decimal
    tax: Decimal
    # The statement gives this one before income tax, so less reached the account.
    before_tax: bool
    currency: str
    # At the rate of the day it was paid; null when no rate is known.
    amount_primary: Optional[Decimal] = None
    quantity: Optional[Decimal] = None
    unit_amount: Optional[Decimal] = None
    institution: Optional[str] = None
    notes: Optional[str] = None
    source: PayoutSource
    # The wallets of the holdings it counts in (ADR F0061), by name. Empty when
    # it counts in none. Filled in on the list, not in the answer to a write.
    wallets: list[str] = []


class PayoutPerson(BaseModel):
    user_id: uuid.UUID
    name: str


class PayoutsRead(BaseModel):
    primary_currency: str
    people: list[PayoutPerson]
    items: list[PayoutRead]
    # Bank credits the statement seems to contradict. They count nowhere until
    # the person confirms them (ADR F0052).
    to_review: list[PayoutRead] = []
    # Also in `items`: what no ledger says is of the holding here or of units
    # kept apart. In no holding's sum until the person answers (ADR F0061).
    to_place: list[PayoutRead] = []


class PayoutPlaceWrite(BaseModel):
    in_holding: bool


class PayoutWrite(BaseModel):
    """A payout typed by hand. `asset_id` or `code` says what paid it."""

    asset_id: Optional[uuid.UUID] = None
    code: Optional[str] = Field(None, max_length=255)
    user_id: Optional[uuid.UUID] = None
    date: date
    kind: PayoutKind = "dividend"
    amount: Decimal = Field(..., gt=0, max_digits=15, decimal_places=2)
    tax: Decimal = Field(Decimal("0"), ge=0, max_digits=15, decimal_places=2)
    currency: Optional[str] = Field(None, pattern=r"^[A-Z]{3}$")
    notes: Optional[str] = Field(None, max_length=500)

    @field_validator("code", "notes")
    @classmethod
    def _blank_is_none(cls, value: Optional[str]) -> Optional[str]:
        return (value or "").strip() or None


FileError = Literal["unknown_format", "unreadable", "no_period", "total_mismatch", "too_large"]


class PayoutFileRead(BaseModel):
    name: str
    source: Optional[PayoutSource] = None
    error: Optional[FileError] = None
    first: Optional[date] = None
    last: Optional[date] = None
    payouts: int = 0


class CurrencyTotal(BaseModel):
    currency: str
    amount: Decimal


class UnreadKind(BaseModel):
    """Rows with money in them of a kind the import does not know."""

    kind: str
    count: int
    total: Decimal


class PossibleDuplicate(BaseModel):
    """A row of the file that looks like one typed by hand."""

    payout_id: uuid.UUID
    code: str
    date: date
    amount: Decimal
    currency: str


class YearGap(BaseModel):
    """What a statement says the year paid and no imported statement shows."""

    year: int
    missing: Decimal
    currency: str


class PayoutPreviewRead(BaseModel):
    files: list[PayoutFileRead]
    new_count: int
    existing_count: int
    totals: list[CurrencyTotal]
    unread: list[UnreadKind]
    duplicates: list[PossibleDuplicate]
    year_gaps: list[YearGap]


class PayoutImportResult(BaseModel):
    import_id: Optional[uuid.UUID] = None
    created: int
    existing: int


class PayoutImportRead(BaseModel):
    import_id: uuid.UUID
    user_id: uuid.UUID
    source: PayoutSource
    imported_on: date
    first: date
    last: date
    count: int


class PayoutAsset(BaseModel):
    """One person's holding of one asset, and what it pays (ADR F0013).

    Amounts are in the holding's own ``currency``; the ``_primary`` ones are
    converted, and null when no rate is known. What is null is not known: a
    holding that pays nothing has zeros.
    """

    asset_id: uuid.UUID
    user_id: uuid.UUID
    code: str
    name: str
    asset_class: AssetClass
    currency: str
    # Every wallet the holding is in, by name.
    wallets: list[str] = []
    # Null for what is not traded on an exchange, like a CDB.
    units: Optional[Decimal] = None
    average_price: Optional[Decimal] = None
    price: Optional[Decimal] = None
    value: Optional[Decimal] = None
    value_primary: Optional[Decimal] = None
    # Per unit and before tax, by ex-date.
    last_dividend: Optional[Decimal] = None
    last_ex_date: Optional[date] = None
    # The day the record has it received; null until that statement is imported.
    last_paid_on: Optional[date] = None
    dividend_12m: Optional[Decimal] = None
    monthly_dividend: Optional[Decimal] = None
    # `monthly_dividend` is the last one, not the year's average.
    is_monthly: bool = False
    monthly_income: Optional[Decimal] = None
    monthly_income_primary: Optional[Decimal] = None
    # Percent: a month's dividend over the average price and over today's,
    # and the year's over today's.
    yield_on_cost_pct: Optional[Decimal] = None
    yield_pct: Optional[Decimal] = None
    yield_12m_pct: Optional[Decimal] = None
    # What the record has: after tax, except where `before_tax`.
    received: Optional[Decimal] = None
    received_primary: Optional[Decimal] = None
    before_tax: bool = False
    # The payouts `received` adds up, newest first.
    payout_ids: list[uuid.UUID] = []
    # Some payout has no rate and is missing from `received_primary`.
    received_partial: bool = False


class PayoutAssetsRead(BaseModel):
    primary_currency: str
    people: list[PayoutPerson]
    items: list[PayoutAsset]

"""The items of a purchase, read from its receipt (ADR F0035)."""

import uuid
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator


class PurchaseItemLine(BaseModel):
    description: str = Field(min_length=1, max_length=200)
    quantity: Optional[Decimal] = Field(default=None, gt=0, max_digits=12, decimal_places=3)
    unit: Optional[str] = Field(default=None, max_length=12)
    unit_price: Optional[Decimal] = Field(default=None, ge=0, max_digits=15, decimal_places=4)
    # None for a line printed without a price; negative for something returned.
    amount: Optional[Decimal] = Field(default=None, max_digits=15, decimal_places=2)

    @field_validator("description")
    @classmethod
    def _one_line(cls, value: str) -> str:
        text = " ".join(value.split())
        if not text:
            raise ValueError("description is required")
        return text

    @field_validator("unit")
    @classmethod
    def _capitals(cls, value: Optional[str]) -> Optional[str]:
        return (value or "").strip().upper() or None


class PurchaseItemsWrite(BaseModel):
    items: list[PurchaseItemLine] = Field(max_length=400)
    # The transaction's own when left out.
    currency: Optional[str] = Field(default=None, pattern=r"^[A-Z]{3}$")
    total: Optional[Decimal] = Field(default=None, gt=0, max_digits=15, decimal_places=2)
    discount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=15, decimal_places=2)
    extra: Decimal = Field(default=Decimal("0"), ge=0, max_digits=15, decimal_places=2)


class PurchaseItemsContent(BaseModel):
    """A receipt's items and what they should add up to: kept, or proposed by a read."""

    items: list[PurchaseItemLine]
    currency: str
    total: Optional[Decimal] = None
    discount: Decimal = Decimal("0")
    extra: Decimal = Decimal("0")


class PurchaseReadStatus(BaseModel):
    status: Literal["pending", "processing", "done", "failed"]
    # The photos it was asked to read, in order.
    attachment_ids: list[uuid.UUID]
    error_code: Optional[str] = None


class PurchaseItemsRead(BaseModel):
    transaction_id: uuid.UUID
    # None until someone keeps items for the purchase.
    saved: Optional[PurchaseItemsContent] = None
    read: Optional[PurchaseReadStatus] = None
    # What a finished read found, for the person to correct and keep.
    proposal: Optional[PurchaseItemsContent] = None
    # Answering a save only: the note it left on the transaction (ADR F0070).
    note: Optional[str] = None


class PurchasePhotosRead(BaseModel):
    """The photos to read, from the top of the receipt to its bottom."""

    attachment_ids: list[uuid.UUID] = Field(min_length=1, max_length=12)


class PurchasesWithItems(BaseModel):
    transaction_ids: list[uuid.UUID]

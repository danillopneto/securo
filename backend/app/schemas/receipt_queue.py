"""Receipts waiting for their transaction (ADR F0039)."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

from app.schemas.purchase_items import PurchaseItemLine, PurchaseItemsContent

ReceiptStatus = Literal["pending", "processing", "failed", "waiting", "review", "linking", "linked"]
ReceiptReason = Literal["several", "unconfirmed", "has_receipt", "unread", "undone", "not_found"]


class ReceiptFile(BaseModel):
    name: str
    content_type: str
    size: int


class ReceiptCandidate(BaseModel):
    transaction_id: uuid.UUID
    date: date
    description: str
    amount: Decimal
    currency: str
    type: str
    account_name: str
    attachments: int = 0
    # The shop's name or the card says it is this one.
    confirmed: bool = False
    # How many the purchase was paid in, when the amount is the first of them.
    installments: Optional[int] = None


class QueuedReceiptRead(BaseModel):
    id: uuid.UUID
    status: ReceiptStatus
    reason: Optional[ReceiptReason] = None
    error_code: Optional[str] = None
    files: list[ReceiptFile]
    merchant: Optional[str] = None
    purchased_on: Optional[date] = None
    total: Optional[Decimal] = None
    currency: Optional[str] = None
    kind: Literal["purchase", "refund"] = "purchase"
    card_digits: Optional[str] = None
    item_count: int = 0
    # What was read, or what a person made of it. Once linked, the transaction's
    # own items are the ones that count.
    items: Optional[PurchaseItemsContent] = None
    # Open receipts only: the transactions it may belong to, the likeliest first.
    candidates: list[ReceiptCandidate] = []
    # Linked receipts only.
    transaction: Optional[ReceiptCandidate] = None
    linked_by: Optional[Literal["auto", "person"]] = None
    linked_at: Optional[datetime] = None
    # Of a linked receipt's purchase, as it is now: saved, or a proposal to check.
    items_state: Optional[Literal["saved", "proposed"]] = None
    created_at: datetime


class ReceiptQueueRead(BaseModel):
    receipts: list[QueuedReceiptRead]
    # As many photos as one receipt takes.
    max_photos: int


class TypedReceipt(BaseModel):
    """A receipt another app read, sent without its photos (ADR F0045)."""

    merchant: str = Field(min_length=1, max_length=200)
    purchased_on: date
    total: Decimal = Field(gt=0, max_digits=15, decimal_places=2)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    kind: Literal["purchase", "refund"] = "purchase"
    card_digits: Optional[str] = Field(default=None, pattern=r"^[0-9]{4}$")
    items: list[PurchaseItemLine] = Field(min_length=1, max_length=400)
    discount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=15, decimal_places=2)
    extra: Decimal = Field(default=Decimal("0"), ge=0, max_digits=15, decimal_places=2)
    summary: Optional[str] = Field(default=None, max_length=200)

    @field_validator("merchant")
    @classmethod
    def _one_line(cls, value: str) -> str:
        text = " ".join(value.split())
        if not text:
            raise ValueError("merchant is required")
        return text


class LinkReceipt(BaseModel):
    transaction_id: uuid.UUID


class ReceiptTransaction(BaseModel):
    """The transaction to create from a receipt whose own never came."""

    account_id: uuid.UUID
    description: str = Field(min_length=1, max_length=500)
    amount: Decimal = Field(gt=0, max_digits=15, decimal_places=2)
    date: date
    type: Literal["debit", "credit"]
    currency: Optional[str] = Field(default=None, pattern=r"^[A-Z]{3}$")
    category_id: Optional[uuid.UUID] = None

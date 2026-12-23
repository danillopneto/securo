import uuid
from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class PurchaseReceipt(Base):
    """What a purchase's receipt adds up to, one per transaction (ADR F0035).

    Only for looking up and checking the items against: the transaction's own
    amount, currency and category never come from here.
    """

    __tablename__ = "purchase_receipts"
    __table_args__ = (UniqueConstraint("transaction_id", name="uq_purchase_receipts_transaction"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    transaction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("transactions.id", ondelete="CASCADE")
    )
    # The receipt's, which abroad is not the one the bank charged in.
    currency: Mapped[str] = mapped_column(String(3))
    # As printed. Items, less `discount`, plus `extra`, should give `total`.
    total: Mapped[Optional[Decimal]] = mapped_column(Numeric(precision=15, scale=2), nullable=True)
    discount: Mapped[Decimal] = mapped_column(Numeric(precision=15, scale=2), default=Decimal("0"), server_default="0")
    # Added on top of the items: service, delivery, a tax not in the prices.
    extra: Mapped[Decimal] = mapped_column(Numeric(precision=15, scale=2), default=Decimal("0"), server_default="0")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class PurchaseItem(Base):
    """One line of a purchase's receipt, as the person kept it (ADR F0035)."""

    __tablename__ = "purchase_items"
    __table_args__ = (Index("ix_purchase_items_transaction_position", "transaction_id", "position"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    transaction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("transactions.id", ondelete="CASCADE")
    )
    position: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(String(200))
    # `description` without case or accents, which is what a search compares.
    search_key: Mapped[str] = mapped_column(String(400))
    quantity: Mapped[Optional[Decimal]] = mapped_column(Numeric(precision=12, scale=3), nullable=True)
    # As printed ("KG", "UN"), in capitals.
    unit: Mapped[Optional[str]] = mapped_column(String(12), nullable=True)
    # Fuel and goods by weight are priced past the cent.
    unit_price: Mapped[Optional[Decimal]] = mapped_column(Numeric(precision=15, scale=4), nullable=True)
    # None for a line printed without a price, such as part of a combo.
    amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(precision=15, scale=2), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PurchaseItemRead(Base):
    """A read of a purchase's photos, waiting for the person to keep it (ADR F0035).

    One per transaction. Saving the items, or discarding the read, deletes it.
    """

    __tablename__ = "purchase_item_reads"
    __table_args__ = (UniqueConstraint("transaction_id", name="uq_purchase_item_reads_transaction"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    transaction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("transactions.id", ondelete="CASCADE")
    )
    # The photos, top of the receipt first.
    attachment_ids: Mapped[list] = mapped_column(JSON)
    # pending, processing, done, failed
    status: Mapped[str] = mapped_column(String(20), server_default="pending")
    model: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    result: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    # A code the UI translates, and the provider's own words for the log.
    error_code: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

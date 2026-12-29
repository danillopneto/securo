import uuid
from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Numeric, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class PriceCheck(Base):
    """A product whose price someone compared (ADR F0046). Kept for 30 days."""

    __tablename__ = "price_checks"
    __table_args__ = (Index("ix_price_checks_workspace_search", "workspace_id", "search_key"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    # Who asked last: the search runs with this person's own SerpApi key.
    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # read_pending, reading: the photo. read: waits for the person to confirm
    # the product. compare_pending, comparing: the prices. done, failed.
    status: Mapped[str] = mapped_column(String(20))
    # The photo as sent until it is read, then a small copy kept with the check.
    photo_key: Mapped[Optional[str]] = mapped_column(String(400), nullable=True)
    # {name, brand, line, size}: as read, then as the person confirmed it.
    product: Mapped[Optional[dict]] = mapped_column(JSON(none_as_null=True), nullable=True)
    # What the shop the person is in asks.
    store_price: Mapped[Optional[Decimal]] = mapped_column(Numeric(precision=15, scale=2), nullable=True)
    # The confirmed product without case or accents: the same one asked again reuses the answer.
    search_key: Mapped[Optional[str]] = mapped_column(String(400), nullable=True)

    # Purchases that are likely the same product, prices as text. None: not looked for yet.
    past: Mapped[Optional[list]] = mapped_column(JSON(none_as_null=True), nullable=True)
    # What the search answered, with each verdict (None while not judged). None: not searched yet.
    listings: Mapped[Optional[list]] = mapped_column(JSON(none_as_null=True), nullable=True)
    searched_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # A short code the UI translates, and the provider's own message for the log.
    error_code: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

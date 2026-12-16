import uuid
from datetime import date as _date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Numeric, String, false, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Payout(Base):
    """Money an investment paid its holder: a dividend, interest, a fund's yield (ADR F0012).

    It is a record of its own. It never creates a transaction nor touches an
    asset, so the same money arriving in a bank account is not counted twice.
    """

    __tablename__ = "payouts"
    __table_args__ = (Index("ix_payouts_workspace_date", "workspace_id", "date"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    # Whose investment paid, which is not always who typed or imported it.
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    # Only what the person picked by hand. An imported row finds its asset by
    # `code` when read, so it survives a bank connection being made again.
    asset_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("assets.id", ondelete="SET NULL"), nullable=True
    )
    # Ticker ("HGLG11", "SGOV"), a bond's code ("CDB4247GC9V"), or a treasury bond's name.
    code: Mapped[str] = mapped_column(String(255))
    name: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(24))
    date: Mapped[_date] = mapped_column(Date)
    # What was received, after `tax`. Negative when the payer took one back.
    amount: Mapped[Decimal] = mapped_column(Numeric(precision=15, scale=2))
    tax: Mapped[Decimal] = mapped_column(Numeric(precision=15, scale=2), default=Decimal("0"))
    currency: Mapped[str] = mapped_column(String(3))
    quantity: Mapped[Optional[Decimal]] = mapped_column(Numeric(precision=20, scale=8), nullable=True)
    unit_amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(precision=20, scale=8), nullable=True)
    institution: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    source: Mapped[str] = mapped_column(String(16))  # manual, b3, inter_us
    # The upload that wrote the row, so one made for the wrong person can be undone.
    import_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)
    # An imported row the person deleted. Kept, so that importing the same
    # statement next month does not bring it back.
    is_dismissed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

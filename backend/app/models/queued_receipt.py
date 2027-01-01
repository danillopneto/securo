import uuid
from datetime import date as _date
from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import JSON, Boolean, Date, DateTime, ForeignKey, Index, Numeric, SmallInteger, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class QueuedReceipt(Base):
    """A receipt waiting for the transaction it paid for (ADR F0039).

    Read once, when it is sent. Its transaction may only arrive days later, so
    what was read stays here and is compared again after each sync.
    """

    __tablename__ = "queued_receipts"
    __table_args__ = (Index("ix_queued_receipts_workspace_status", "workspace_id", "status"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    # Who sent it: its files become this person's attachments.
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    # pending, processing, failed: the read. waiting: no transaction yet.
    # review: a person decides. linking: a transaction is being created from
    # it. linked: attached to its transaction.
    status: Mapped[str] = mapped_column(String(20), server_default="pending")
    # Why a person decides: several, unconfirmed, has_receipt, unread, undone, not_found.
    reason: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    # The photos in reading order: [{key, name, content_type, size}].
    files: Mapped[list] = mapped_column(JSON)
    # Of the photos' contents, so the same files are not queued twice.
    fingerprint: Mapped[str] = mapped_column(String(64))

    merchant: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    purchased_on: Mapped[Optional[_date]] = mapped_column(Date, nullable=True)
    total: Mapped[Optional[Decimal]] = mapped_column(Numeric(precision=15, scale=2), nullable=True)
    currency: Mapped[Optional[str]] = mapped_column(String(3), nullable=True)
    # purchase, or refund: money that came back.
    kind: Mapped[str] = mapped_column(String(10), server_default="purchase")
    card_digits: Mapped[Optional[str]] = mapped_column(String(4), nullable=True)
    # The items as purchase_items_reader returns them; None on a receipt without any.
    items: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)

    # What was bought, in a few words: the note left on the transaction (ADR F0070).
    summary: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)

    model: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    attempts: Mapped[int] = mapped_column(SmallInteger, default=0, server_default="0")
    # A short code the UI translates, and the provider's own message.
    error_code: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Off once a person undid a link: the same match would only come back.
    automatic: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    # Since when it needs a person; None while it doesn't.
    attention_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    transaction_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # auto, person
    linked_by: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    linked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    # What linking left on the transaction, for undoing exactly that:
    # {attachments: [id], receipt: id of the kept items, read: id of a proposal,
    # note: the text written}.
    placed: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

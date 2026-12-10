import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

#: The one mode a row can hold today. An account with no row counts normally.
TRACKING_ONLY = "tracking_only"
ACCOUNT_VIEW_MODES = frozenset({TRACKING_ONLY})


class AccountViewPreference(Base):
    """How one member of a workspace sees one of its accounts (ADR F0001).

    Personal, not workspace data: the same account can count in one member's
    totals and be only tracked by another. A row exists only for an account
    that does not count normally; deleting it puts the account back.

    In ``tracking_only`` the account stays on the accounts screen with its
    balance, while its balance leaves the member's available balance and net
    worth, and its transactions leave their income, expenses, reports and
    transaction list. The filter is ``app.core.viewer_scope``.
    """

    __tablename__ = "account_view_preferences"
    __table_args__ = (
        UniqueConstraint("user_id", "account_id", name="uq_account_view_preferences_user_account"),
        Index("ix_account_view_preferences_workspace_user", "workspace_id", "user_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False
    )
    mode: Mapped[str] = mapped_column(String(20), nullable=False, default=TRACKING_ONLY)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

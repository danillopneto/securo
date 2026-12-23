"""Bills to pay and to receive (ADR F0019).

A bill is either an occurrence of a recurring definition, named by the
definition and its due date, or a one-off bill typed on its own. What was paid
toward one is a payment: by hand, or a share of a transaction. None of these
create or change a transaction, so nothing is counted twice.
"""

import uuid
from datetime import date as _date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Bill(Base):
    """A one-off bill: something to pay or receive once, by a date."""

    __tablename__ = "bills"
    __table_args__ = (
        CheckConstraint("direction IN ('pay', 'receive')", name="ck_bills_direction"),
        CheckConstraint("amount > 0", name="ck_bills_amount"),
        Index("ix_bills_workspace_due", "workspace_id", "due_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    created_by_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    description: Mapped[str] = mapped_column(String(500))
    # Who owes it, or whom it is owed to: a payee, person or company.
    payee_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("payees.id", ondelete="SET NULL"), nullable=True, index=True
    )
    direction: Mapped[str] = mapped_column(String(8))
    amount: Mapped[Decimal] = mapped_column(Numeric(precision=15, scale=2))
    currency: Mapped[str] = mapped_column(String(3))
    due_date: Mapped[_date] = mapped_column(Date)
    account_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True
    )
    category_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("categories.id", ondelete="SET NULL"), nullable=True
    )
    # The member who looks after it. Only a filter, never a permission.
    responsible_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    notes: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class BillDetail(Base):
    """What a recurring definition adds as a bill: who looks after it, and who the other side is.

    Kept beside `recurring_transactions` rather than in it, so the recurring
    screens stay as they are.
    """

    __tablename__ = "bill_details"
    __table_args__ = (
        CheckConstraint(
            "(installment_anchor_date IS NULL AND installment_anchor_number IS NULL AND installment_total IS NULL)"
            " OR (installment_anchor_date IS NOT NULL AND installment_anchor_number >= 1"
            " AND (installment_total IS NULL OR installment_total >= installment_anchor_number))",
            name="ck_bill_details_installment",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    recurring_transaction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("recurring_transactions.id", ondelete="CASCADE"),
        unique=True,
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    payee_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("payees.id", ondelete="SET NULL"), nullable=True, index=True
    )
    responsible_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # Installments: the occurrence due on the anchor date is number
    # `installment_anchor_number`; the others are counted from it, a skipped
    # occurrence taking no number. `installment_total` ends the series.
    installment_anchor_date: Mapped[Optional[_date]] = mapped_column(Date, nullable=True)
    installment_anchor_number: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    installment_total: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)


class CategoryReceivable(Base):
    """A category whose spending a payee owes back, as one bill to receive a month (ADR F0030).

    What was paid in the category is summed by the month it was paid: a card
    purchase by its bill's due date, any other by its own date. `next_month`
    owes it the month after; `due_day` gives every month one line due on that
    day, and without it a card's month is due with the card's bill and the
    other accounts' on the month's last day.
    """

    __tablename__ = "category_receivables"
    __table_args__ = (
        CheckConstraint("due_day IS NULL OR (due_day >= 1 AND due_day <= 31)", name="ck_category_receivables_due_day"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    category_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("categories.id", ondelete="CASCADE"), unique=True
    )
    payee_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("payees.id", ondelete="SET NULL"), nullable=True
    )
    # The member who charges the payee, as a bill's responsible person.
    responsible_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    next_month: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    due_day: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class BillPayment(Base):
    """Money paid toward one bill: typed by hand, or a share of a transaction.

    A transaction may pay several bills, each its own row. A row without a
    transaction only marks the bill: no money is recorded anywhere else.
    """

    __tablename__ = "bill_payments"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_bill_payments_amount"),
        CheckConstraint(
            "(bill_id IS NOT NULL AND recurring_transaction_id IS NULL AND category_receivable_id IS NULL"
            " AND due_date IS NULL)"
            " OR (bill_id IS NULL AND recurring_transaction_id IS NOT NULL AND category_receivable_id IS NULL"
            " AND due_date IS NOT NULL)"
            " OR (bill_id IS NULL AND recurring_transaction_id IS NULL AND category_receivable_id IS NOT NULL"
            " AND due_date IS NOT NULL)",
            name="ck_bill_payments_target",
        ),
        Index("ix_bill_payments_recurring", "recurring_transaction_id", "due_date"),
        Index("ix_bill_payments_receivable", "category_receivable_id", "due_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    bill_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bills.id", ondelete="CASCADE"), nullable=True, index=True
    )
    recurring_transaction_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("recurring_transactions.id", ondelete="CASCADE"), nullable=True
    )
    # A category's month owed back (ADR F0030): the setting, and the card
    # whose bill it follows, empty when the month is one line for every account.
    category_receivable_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("category_receivables.id", ondelete="CASCADE"), nullable=True
    )
    receivable_account_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="CASCADE"), nullable=True
    )
    # The occurrence's due date, as the schedule gives it; a category's month's due date.
    due_date: Mapped[Optional[_date]] = mapped_column(Date, nullable=True)
    # Gone with the transaction: what it paid is no longer known to be paid.
    transaction_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("transactions.id", ondelete="CASCADE"), nullable=True, index=True
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(precision=15, scale=2))
    paid_on: Mapped[_date] = mapped_column(Date)
    created_by_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class BillSkip(Base):
    """An occurrence that will not happen this time: off the list, not owed."""

    __tablename__ = "bill_skips"
    __table_args__ = (
        UniqueConstraint("recurring_transaction_id", "due_date", name="uq_bill_skips_occurrence"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    recurring_transaction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("recurring_transactions.id", ondelete="CASCADE")
    )
    due_date: Mapped[_date] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

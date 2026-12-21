"""Bills to pay and to receive (ADR F0019).

Revision ID: fork012
Revises: fork011

On this fork's own line (see fork001). One-off bills, what a recurring
definition adds as a bill, payments toward either, and skipped occurrences.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "fork012"
down_revision = "fork011"
branch_labels = None
depends_on = None

_UUID = postgresql.UUID(as_uuid=True)


def _workspace() -> sa.Column:
    return sa.Column(
        "workspace_id", _UUID, sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )


def _user(name: str) -> sa.Column:
    return sa.Column(name, _UUID, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


def upgrade() -> None:
    op.create_table(
        "bills",
        sa.Column("id", _UUID, primary_key=True),
        _workspace(),
        _user("created_by_user_id"),
        sa.Column("description", sa.String(length=500), nullable=False),
        sa.Column("counterparty", sa.String(length=200), nullable=True),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("amount", sa.Numeric(precision=15, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("account_id", _UUID, sa.ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("category_id", _UUID, sa.ForeignKey("categories.id", ondelete="SET NULL"), nullable=True),
        _user("responsible_user_id"),
        sa.Column("notes", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("direction IN ('pay', 'receive')", name="ck_bills_direction"),
        sa.CheckConstraint("amount > 0", name="ck_bills_amount"),
    )
    op.create_index("ix_bills_workspace_id", "bills", ["workspace_id"])
    op.create_index("ix_bills_workspace_due", "bills", ["workspace_id", "due_date"])

    op.create_table(
        "bill_details",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column(
            "recurring_transaction_id",
            _UUID,
            sa.ForeignKey("recurring_transactions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        _workspace(),
        sa.Column("counterparty", sa.String(length=200), nullable=True),
        _user("responsible_user_id"),
        sa.UniqueConstraint("recurring_transaction_id", name="bill_details_recurring_transaction_id_key"),
    )
    op.create_index("ix_bill_details_workspace_id", "bill_details", ["workspace_id"])

    op.create_table(
        "bill_payments",
        sa.Column("id", _UUID, primary_key=True),
        _workspace(),
        sa.Column("bill_id", _UUID, sa.ForeignKey("bills.id", ondelete="CASCADE"), nullable=True),
        sa.Column(
            "recurring_transaction_id",
            _UUID,
            sa.ForeignKey("recurring_transactions.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column(
            "transaction_id", _UUID, sa.ForeignKey("transactions.id", ondelete="CASCADE"), nullable=True
        ),
        sa.Column("amount", sa.Numeric(precision=15, scale=2), nullable=False),
        sa.Column("paid_on", sa.Date(), nullable=False),
        _user("created_by_user_id"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("amount > 0", name="ck_bill_payments_amount"),
        sa.CheckConstraint(
            "(bill_id IS NOT NULL AND recurring_transaction_id IS NULL AND due_date IS NULL)"
            " OR (bill_id IS NULL AND recurring_transaction_id IS NOT NULL AND due_date IS NOT NULL)",
            name="ck_bill_payments_target",
        ),
    )
    op.create_index("ix_bill_payments_workspace_id", "bill_payments", ["workspace_id"])
    op.create_index("ix_bill_payments_bill_id", "bill_payments", ["bill_id"])
    op.create_index("ix_bill_payments_transaction_id", "bill_payments", ["transaction_id"])
    op.create_index("ix_bill_payments_recurring", "bill_payments", ["recurring_transaction_id", "due_date"])

    op.create_table(
        "bill_skips",
        sa.Column("id", _UUID, primary_key=True),
        _workspace(),
        sa.Column(
            "recurring_transaction_id",
            _UUID,
            sa.ForeignKey("recurring_transactions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("recurring_transaction_id", "due_date", name="uq_bill_skips_occurrence"),
    )
    op.create_index("ix_bill_skips_workspace_id", "bill_skips", ["workspace_id"])


def downgrade() -> None:
    op.drop_index("ix_bill_skips_workspace_id", table_name="bill_skips")
    op.drop_table("bill_skips")
    for name in ("ix_bill_payments_recurring", "ix_bill_payments_transaction_id", "ix_bill_payments_bill_id",
                 "ix_bill_payments_workspace_id"):
        op.drop_index(name, table_name="bill_payments")
    op.drop_table("bill_payments")
    op.drop_index("ix_bill_details_workspace_id", table_name="bill_details")
    op.drop_table("bill_details")
    op.drop_index("ix_bills_workspace_due", table_name="bills")
    op.drop_index("ix_bills_workspace_id", table_name="bills")
    op.drop_table("bills")

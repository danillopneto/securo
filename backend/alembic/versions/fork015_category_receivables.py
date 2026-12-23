"""A category's spending owed back each month (ADR F0030).

Revision ID: fork015
Revises: fork014

On this fork's own line (see fork001). A category can be owed back by a payee:
what was paid in it each month becomes one bill to receive. Payments toward
such a month are recorded beside the other bills' payments, named by the
category's setting, the month's due date and, for a card's month, the card.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "fork015"
down_revision = "fork014"
branch_labels = None
depends_on = None

_UUID = postgresql.UUID(as_uuid=True)

_OLD_TARGET = (
    "(bill_id IS NOT NULL AND recurring_transaction_id IS NULL AND due_date IS NULL)"
    " OR (bill_id IS NULL AND recurring_transaction_id IS NOT NULL AND due_date IS NOT NULL)"
)
_NEW_TARGET = (
    "(bill_id IS NOT NULL AND recurring_transaction_id IS NULL AND category_receivable_id IS NULL"
    " AND due_date IS NULL)"
    " OR (bill_id IS NULL AND recurring_transaction_id IS NOT NULL AND category_receivable_id IS NULL"
    " AND due_date IS NOT NULL)"
    " OR (bill_id IS NULL AND recurring_transaction_id IS NULL AND category_receivable_id IS NOT NULL"
    " AND due_date IS NOT NULL)"
)


def upgrade() -> None:
    op.create_table(
        "category_receivables",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column(
            "workspace_id", _UUID, sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "category_id", _UUID, sa.ForeignKey("categories.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("payee_id", _UUID, sa.ForeignKey("payees.id", ondelete="SET NULL"), nullable=True),
        sa.Column("next_month", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("due_day", sa.Integer(), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "due_day IS NULL OR (due_day >= 1 AND due_day <= 31)", name="ck_category_receivables_due_day"
        ),
        sa.UniqueConstraint("category_id", name="category_receivables_category_id_key"),
    )
    op.create_index("ix_category_receivables_workspace_id", "category_receivables", ["workspace_id"])

    op.add_column(
        "bill_payments",
        sa.Column(
            "category_receivable_id",
            _UUID,
            sa.ForeignKey("category_receivables.id", ondelete="CASCADE"),
            nullable=True,
        ),
    )
    op.add_column(
        "bill_payments",
        sa.Column(
            "receivable_account_id", _UUID, sa.ForeignKey("accounts.id", ondelete="CASCADE"), nullable=True
        ),
    )
    op.create_index(
        "ix_bill_payments_receivable", "bill_payments", ["category_receivable_id", "due_date"]
    )
    op.drop_constraint("ck_bill_payments_target", "bill_payments", type_="check")
    op.create_check_constraint("ck_bill_payments_target", "bill_payments", _NEW_TARGET)


def downgrade() -> None:
    op.execute("DELETE FROM bill_payments WHERE category_receivable_id IS NOT NULL")
    op.drop_constraint("ck_bill_payments_target", "bill_payments", type_="check")
    op.create_check_constraint("ck_bill_payments_target", "bill_payments", _OLD_TARGET)
    op.drop_index("ix_bill_payments_receivable", table_name="bill_payments")
    op.drop_column("bill_payments", "receivable_account_id")
    op.drop_column("bill_payments", "category_receivable_id")
    op.drop_index("ix_category_receivables_workspace_id", table_name="category_receivables")
    op.drop_table("category_receivables")

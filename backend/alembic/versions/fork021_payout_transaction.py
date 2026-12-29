"""The bank credit a payout was read from, and whether it waits for an answer (ADR F0052).

Revision ID: fork021
Revises: fork020

On this fork's own line (see fork001).
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "fork021"
down_revision = "fork020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("payouts", sa.Column("transaction_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("payouts", sa.Column("review", sa.String(length=10), nullable=True))
    op.create_foreign_key(
        "fk_payouts_transaction_id", "payouts", "transactions", ["transaction_id"], ["id"], ondelete="CASCADE"
    )
    op.create_unique_constraint("uq_payouts_transaction_id", "payouts", ["transaction_id"])


def downgrade() -> None:
    # Read from the credits, which stay.
    op.execute("DELETE FROM payouts WHERE source = 'bank'")
    op.drop_constraint("uq_payouts_transaction_id", "payouts", type_="unique")
    op.drop_constraint("fk_payouts_transaction_id", "payouts", type_="foreignkey")
    op.drop_column("payouts", "review")
    op.drop_column("payouts", "transaction_id")

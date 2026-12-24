"""Receipts waiting for the transaction they paid for (ADR F0039).

Revision ID: fork018
Revises: fork017

On this fork's own line (see fork001).
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "fork018"
down_revision = "fork017"
branch_labels = None
depends_on = None

_UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.create_table(
        "queued_receipts",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("workspace_id", _UUID, sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", _UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="pending", nullable=False),
        sa.Column("reason", sa.String(length=20), nullable=True),
        sa.Column("files", sa.JSON(), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("merchant", sa.String(length=200), nullable=True),
        sa.Column("purchased_on", sa.Date(), nullable=True),
        sa.Column("total", sa.Numeric(precision=15, scale=2), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=True),
        sa.Column("kind", sa.String(length=10), server_default="purchase", nullable=False),
        sa.Column("card_digits", sa.String(length=4), nullable=True),
        sa.Column("items", sa.JSON(), nullable=True),
        sa.Column("model", sa.String(length=120), nullable=True),
        sa.Column("attempts", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column("error_code", sa.String(length=40), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("automatic", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("attention_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("transaction_id", _UUID, sa.ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("linked_by", sa.String(length=10), nullable=True),
        sa.Column("linked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("placed", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_queued_receipts_workspace_id", "queued_receipts", ["workspace_id"])
    op.create_index("ix_queued_receipts_workspace_status", "queued_receipts", ["workspace_id", "status"])
    op.create_index("ix_queued_receipts_transaction_id", "queued_receipts", ["transaction_id"])


def downgrade() -> None:
    op.drop_index("ix_queued_receipts_transaction_id", table_name="queued_receipts")
    op.drop_index("ix_queued_receipts_workspace_status", table_name="queued_receipts")
    op.drop_index("ix_queued_receipts_workspace_id", table_name="queued_receipts")
    op.drop_table("queued_receipts")

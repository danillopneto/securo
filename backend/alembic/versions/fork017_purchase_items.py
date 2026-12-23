"""The items of a purchase, read from its receipt (ADR F0035).

Revision ID: fork017
Revises: fork016

On this fork's own line (see fork001). What a receipt adds up to, its lines,
and a read of its photos waiting to be kept.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "fork017"
down_revision = "fork016"
branch_labels = None
depends_on = None

_UUID = postgresql.UUID(as_uuid=True)


def _owner() -> list[sa.Column]:
    return [
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("workspace_id", _UUID, sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("transaction_id", _UUID, sa.ForeignKey("transactions.id", ondelete="CASCADE"), nullable=False),
    ]


def _stamp(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def upgrade() -> None:
    op.create_table(
        "purchase_receipts",
        *_owner(),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("total", sa.Numeric(precision=15, scale=2), nullable=True),
        sa.Column("discount", sa.Numeric(precision=15, scale=2), server_default="0", nullable=False),
        sa.Column("extra", sa.Numeric(precision=15, scale=2), server_default="0", nullable=False),
        _stamp("updated_at"),
        sa.UniqueConstraint("transaction_id", name="uq_purchase_receipts_transaction"),
    )
    op.create_index("ix_purchase_receipts_workspace_id", "purchase_receipts", ["workspace_id"])

    op.create_table(
        "purchase_items",
        *_owner(),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("description", sa.String(length=200), nullable=False),
        sa.Column("search_key", sa.String(length=400), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column("unit", sa.String(length=12), nullable=True),
        sa.Column("unit_price", sa.Numeric(precision=15, scale=4), nullable=True),
        sa.Column("amount", sa.Numeric(precision=15, scale=2), nullable=True),
        _stamp("created_at"),
    )
    op.create_index("ix_purchase_items_workspace_id", "purchase_items", ["workspace_id"])
    op.create_index("ix_purchase_items_transaction_position", "purchase_items", ["transaction_id", "position"])

    op.create_table(
        "purchase_item_reads",
        *_owner(),
        sa.Column("attachment_ids", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="pending", nullable=False),
        sa.Column("model", sa.String(length=120), nullable=True),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("error_code", sa.String(length=40), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        _stamp("created_at"),
        _stamp("updated_at"),
        sa.UniqueConstraint("transaction_id", name="uq_purchase_item_reads_transaction"),
    )
    op.create_index("ix_purchase_item_reads_workspace_id", "purchase_item_reads", ["workspace_id"])


def downgrade() -> None:
    op.drop_index("ix_purchase_item_reads_workspace_id", table_name="purchase_item_reads")
    op.drop_table("purchase_item_reads")
    op.drop_index("ix_purchase_items_transaction_position", table_name="purchase_items")
    op.drop_index("ix_purchase_items_workspace_id", table_name="purchase_items")
    op.drop_table("purchase_items")
    op.drop_index("ix_purchase_receipts_workspace_id", table_name="purchase_receipts")
    op.drop_table("purchase_receipts")

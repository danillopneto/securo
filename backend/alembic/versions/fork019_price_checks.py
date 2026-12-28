"""Products whose price someone compared (ADR F0046).

Revision ID: fork019
Revises: fork018

On this fork's own line (see fork001).
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "fork019"
down_revision = "fork018"
branch_labels = None
depends_on = None

_UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.create_table(
        "price_checks",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("workspace_id", _UUID, sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", _UUID, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("photo_key", sa.String(length=400), nullable=True),
        sa.Column("product", sa.JSON(), nullable=True),
        sa.Column("store_price", sa.Numeric(precision=15, scale=2), nullable=True),
        sa.Column("search_key", sa.String(length=400), nullable=True),
        sa.Column("past", sa.JSON(), nullable=True),
        sa.Column("listings", sa.JSON(), nullable=True),
        sa.Column("searched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_code", sa.String(length=40), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_price_checks_workspace_id", "price_checks", ["workspace_id"])
    op.create_index("ix_price_checks_workspace_search", "price_checks", ["workspace_id", "search_key"])


def downgrade() -> None:
    op.drop_index("ix_price_checks_workspace_search", table_name="price_checks")
    op.drop_index("ix_price_checks_workspace_id", table_name="price_checks")
    op.drop_table("price_checks")

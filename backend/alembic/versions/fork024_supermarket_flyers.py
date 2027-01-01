"""Supermarket flyers read by OCR, and prices only for a shop's club (ADR F0072).

Revision ID: fork024
Revises: fork023

On this fork's own line (see fork001).
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "fork024"
down_revision = "fork023"
branch_labels = None
depends_on = None

_UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.add_column(
        "supermarket_prices", sa.Column("club", sa.Boolean(), nullable=False, server_default=sa.false())
    )
    op.create_table(
        "supermarket_flyers",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("supermarket", sa.String(length=30), nullable=False),
        sa.Column("url", sa.String(length=500), nullable=False),
        sa.Column("group_key", sa.String(length=500), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("tries", sa.Integer(), nullable=False),
        sa.Column("error_code", sa.String(length=40), nullable=True),
        sa.Column("valid_from", sa.Date(), nullable=True),
        sa.Column("valid_until", sa.Date(), nullable=True),
        sa.Column("site_valid_from", sa.Date(), nullable=True),
        sa.Column("site_valid_until", sa.Date(), nullable=True),
        sa.Column("listed_on", sa.Date(), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("supermarket", "url", name="uq_supermarket_flyer_url"),
    )
    op.create_index("ix_supermarket_flyers_listed", "supermarket_flyers", ["supermarket", "listed_on"])
    op.create_index("ix_supermarket_flyers_sha256", "supermarket_flyers", ["sha256"])
    op.create_table(
        "supermarket_flyer_items",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("flyer_id", _UUID, sa.ForeignKey("supermarket_flyers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("price", sa.Numeric(precision=15, scale=2), nullable=False),
        sa.Column("normal_price", sa.Numeric(precision=15, scale=2), nullable=True),
        sa.Column("unit", sa.String(length=2), nullable=False),
        sa.Column("club", sa.Boolean(), nullable=False),
        sa.Column("sure", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("flyer_id", "position", name="uq_supermarket_flyer_item_position"),
    )


def downgrade() -> None:
    op.drop_table("supermarket_flyer_items")
    op.drop_index("ix_supermarket_flyers_sha256", table_name="supermarket_flyers")
    op.drop_index("ix_supermarket_flyers_listed", table_name="supermarket_flyers")
    op.drop_table("supermarket_flyers")
    op.drop_column("supermarket_prices", "club")

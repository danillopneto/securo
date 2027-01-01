"""Supermarket prices, one history for the instance (ADR F0072).

Revision ID: fork023
Revises: fork022

On this fork's own line (see fork001).
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "fork023"
down_revision = "fork022"
branch_labels = None
depends_on = None

_UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.create_table(
        "supermarket_products",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("barcode", sa.String(length=13), nullable=True, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "supermarket_listings",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column(
            "product_id", _UUID, sa.ForeignKey("supermarket_products.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("supermarket", sa.String(length=30), nullable=False),
        sa.Column("external_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("search_key", sa.String(length=400), nullable=False),
        sa.Column("unit", sa.String(length=2), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("supermarket", "external_id", name="uq_supermarket_listing_external"),
    )
    op.create_index("ix_supermarket_listings_product_id", "supermarket_listings", ["product_id"])
    op.create_table(
        "supermarket_prices",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column(
            "listing_id", _UUID, sa.ForeignKey("supermarket_listings.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("price", sa.Numeric(precision=15, scale=2), nullable=False),
        sa.Column("normal_price", sa.Numeric(precision=15, scale=2), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("valid_until", sa.Date(), nullable=True),
        sa.Column("first_seen_on", sa.Date(), nullable=False),
        sa.Column("last_seen_on", sa.Date(), nullable=False),
        sa.UniqueConstraint("listing_id", "first_seen_on", name="uq_supermarket_price_day"),
    )
    op.create_table(
        "supermarket_collections",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("supermarket", sa.String(length=30), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("offers", sa.Integer(), nullable=False),
        sa.Column("error_code", sa.String(length=40), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("supermarket", "day", name="uq_supermarket_collection_day"),
    )


def downgrade() -> None:
    op.drop_table("supermarket_collections")
    op.drop_table("supermarket_prices")
    op.drop_index("ix_supermarket_listings_product_id", table_name="supermarket_listings")
    op.drop_table("supermarket_listings")
    op.drop_table("supermarket_products")

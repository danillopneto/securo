"""The admin's answers about supermarket products and flyers (ADR F0072).

Revision ID: fork025
Revises: fork024

On this fork's own line (see fork001).
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "fork025"
down_revision = "fork024"
branch_labels = None
depends_on = None

_UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.add_column("supermarket_products", sa.Column("same_as_id", _UUID, nullable=True))
    op.create_foreign_key(
        "fk_supermarket_products_same_as", "supermarket_products", "supermarket_products",
        ["same_as_id"], ["id"], ondelete="SET NULL",
    )
    op.create_index("ix_supermarket_products_same_as_id", "supermarket_products", ["same_as_id"])
    op.add_column("supermarket_listings", sa.Column("compared_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "supermarket_product_pairs",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("one_id", _UUID, sa.ForeignKey("supermarket_products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("other_id", _UUID, sa.ForeignKey("supermarket_products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("answer", sa.String(length=10), nullable=True),
        sa.Column("answered_by", sa.String(length=10), nullable=True),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("suggestion", sa.String(length=10), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("one_id", "other_id", name="uq_supermarket_product_pair"),
    )
    op.create_index("ix_supermarket_product_pairs_other_id", "supermarket_product_pairs", ["other_id"])
    op.add_column("supermarket_flyer_items", sa.Column("other_price", sa.Numeric(precision=15, scale=2), nullable=True))
    op.add_column("supermarket_flyer_items", sa.Column("answer", sa.String(length=10), nullable=True))
    op.add_column("supermarket_flyer_items", sa.Column("answer_name", sa.String(length=200), nullable=True))
    op.add_column("supermarket_flyer_items", sa.Column("answer_price", sa.Numeric(precision=15, scale=2), nullable=True))
    op.add_column("supermarket_flyer_items", sa.Column("answer_unit", sa.String(length=2), nullable=True))
    op.add_column("supermarket_flyer_items", sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    for column in ("answered_at", "answer_unit", "answer_price", "answer_name", "answer", "other_price"):
        op.drop_column("supermarket_flyer_items", column)
    op.drop_index("ix_supermarket_product_pairs_other_id", table_name="supermarket_product_pairs")
    op.drop_table("supermarket_product_pairs")
    op.drop_column("supermarket_listings", "compared_at")
    op.drop_index("ix_supermarket_products_same_as_id", table_name="supermarket_products")
    op.drop_constraint("fk_supermarket_products_same_as", "supermarket_products", type_="foreignkey")
    op.drop_column("supermarket_products", "same_as_id")

"""Supermarkets' names tidied up by the admin's AI, and their brands (ADR F0074).

Revision ID: fork027
Revises: fork026

On this fork's own line (see fork001).
"""

from alembic import op
import sqlalchemy as sa

revision = "fork027"
down_revision = "fork026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "supermarket_names",
        sa.Column("printed", sa.String(200), primary_key=True),
        sa.Column("products", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.add_column("supermarket_listings", sa.Column("brand", sa.String(80), nullable=True))


def downgrade() -> None:
    op.drop_column("supermarket_listings", "brand")
    op.drop_table("supermarket_names")

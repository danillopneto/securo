"""The supermarket products a workspace wants to buy (ADR F0072).

Revision ID: fork026
Revises: fork025

On this fork's own line (see fork001).
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "fork026"
down_revision = "fork025"
branch_labels = None
depends_on = None

_UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.create_table(
        "shopping_list_items",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("workspace_id", _UUID, sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("product_id", _UUID, sa.ForeignKey("supermarket_products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("workspace_id", "product_id", name="uq_shopping_list_item_product"),
    )
    op.create_index("ix_shopping_list_items_workspace_id", "shopping_list_items", ["workspace_id"])
    op.create_index("ix_shopping_list_items_product_id", "shopping_list_items", ["product_id"])


def downgrade() -> None:
    op.drop_index("ix_shopping_list_items_product_id", table_name="shopping_list_items")
    op.drop_index("ix_shopping_list_items_workspace_id", table_name="shopping_list_items")
    op.drop_table("shopping_list_items")

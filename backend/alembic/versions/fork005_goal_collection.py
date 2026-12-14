"""Let a net worth goal follow a Collection (ADR F0005).

Revision ID: fork005
Revises: fork004

On this fork's own line (see fork001). Empty for every existing goal, so they
keep summing the whole workspace. Deleting the collection empties it again.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "fork005"
down_revision = "fork004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "goals",
        sa.Column("collection_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "goals_collection_id_fkey",
        "goals",
        "collections",
        ["collection_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("goals_collection_id_fkey", "goals", type_="foreignkey")
    op.drop_column("goals", "collection_id")

"""Who looks after a category owed back (ADR F0030).

Revision ID: fork016
Revises: fork015

On this fork's own line (see fork001). The member who charges the payee for
the category's month, as a bill's responsible person.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "fork016"
down_revision = "fork015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "category_receivables",
        sa.Column(
            "responsible_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("category_receivables", "responsible_user_id")

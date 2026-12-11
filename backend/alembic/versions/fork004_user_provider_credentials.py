"""Let a person use their own provider credentials in every workspace (ADR F0003).

Revision ID: fork004
Revises: fork003

On this fork's own line (see fork001). Empty: until a person saves their own
client, every connection keeps the workspace's or the instance's.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "fork004"
down_revision = "fork003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_provider_credentials",
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("key", sa.String(255), primary_key=True),
        sa.Column("value", sa.Text(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("user_provider_credentials")

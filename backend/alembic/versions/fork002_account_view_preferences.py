"""Let each member choose to only track an account (ADR F0001).

Revision ID: fork002
Revises: fork001

On this fork's own line (see fork001). One row per member and account that
does not count normally in that member's totals.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "fork002"
down_revision = "fork001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "account_view_preferences",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("mode", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "user_id", "account_id", name="uq_account_view_preferences_user_account"
        ),
    )
    op.create_index(
        "ix_account_view_preferences_workspace_user",
        "account_view_preferences",
        ["workspace_id", "user_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_account_view_preferences_workspace_user", table_name="account_view_preferences"
    )
    op.drop_table("account_view_preferences")

"""Drop the per-member "only track" preferences (ADR F0006, superseding F0001).

Revision ID: fork006
Revises: fork005

On this fork's own line (see fork001). Collections give each person their own
view instead, so the table fork002 made goes, with its rows: every account
counts again for every member. Downgrade brings the empty table back.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "fork006"
down_revision = "fork005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_index(
        "ix_account_view_preferences_workspace_user", table_name="account_view_preferences"
    )
    op.drop_table("account_view_preferences")


def downgrade() -> None:
    # The table as fork002 made it, empty: the dropped rows are not restored.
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

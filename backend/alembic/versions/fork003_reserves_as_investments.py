"""Let an account count its reserved balances as investments (ADR F0002).

Revision ID: fork003
Revises: fork002

On this fork's own line (see fork001). Off for every existing account, so
reserves stay display-only (ADR 0022) until a writer turns it on.
"""

from alembic import op
import sqlalchemy as sa

revision = "fork003"
down_revision = "fork002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "accounts",
        sa.Column(
            "reserves_as_investments",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column("accounts", "reserves_as_investments")

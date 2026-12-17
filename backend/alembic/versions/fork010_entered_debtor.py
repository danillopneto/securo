"""Let a synced CRI, CRA or debenture carry the debtor the person typed (ADR F0016).

Revision ID: fork010
Revises: fork009

On this fork's own line (see fork001). One nullable column and nothing else.
"""

from alembic import op
import sqlalchemy as sa

revision = "fork010"
down_revision = "fork009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("assets", sa.Column("entered_debtor", sa.String(length=255), nullable=True))


def downgrade() -> None:
    op.drop_column("assets", "entered_debtor")

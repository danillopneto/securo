"""What was bought, in a few words, as the receipt's read said it (ADR F0070).

Revision ID: fork022
Revises: fork021

On this fork's own line (see fork001).
"""

from alembic import op
import sqlalchemy as sa

revision = "fork022"
down_revision = "fork021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("queued_receipts", sa.Column("summary", sa.String(length=120), nullable=True))


def downgrade() -> None:
    op.drop_column("queued_receipts", "summary")

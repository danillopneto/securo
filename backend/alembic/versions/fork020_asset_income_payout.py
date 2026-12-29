"""The payout an asset income was written from (ADR F0051).

Revision ID: fork020
Revises: fork019

On this fork's own line (see fork001). `asset_incomes` is upstream's, from
revision 174, which has to run first.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "fork020"
down_revision = "fork019"
branch_labels = None
depends_on = "174"


def upgrade() -> None:
    op.add_column("asset_incomes", sa.Column("payout_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.create_foreign_key(
        "fk_asset_incomes_payout_id", "asset_incomes", "payouts", ["payout_id"], ["id"], ondelete="CASCADE"
    )
    op.create_unique_constraint("uq_asset_incomes_payout_asset", "asset_incomes", ["payout_id", "asset_id"])
    op.create_check_constraint(
        "ck_asset_incomes_one_origin", "asset_incomes", "payout_id IS NULL OR cash_transaction_id IS NULL"
    )


def downgrade() -> None:
    # Written from the payouts, which stay: without the column nothing would
    # tell them from the person's own.
    op.execute("DELETE FROM asset_incomes WHERE payout_id IS NOT NULL")
    op.drop_constraint("ck_asset_incomes_one_origin", "asset_incomes", type_="check")
    op.drop_constraint("uq_asset_incomes_payout_asset", "asset_incomes", type_="unique")
    op.drop_constraint("fk_asset_incomes_payout_id", "asset_incomes", type_="foreignkey")
    op.drop_column("asset_incomes", "payout_id")

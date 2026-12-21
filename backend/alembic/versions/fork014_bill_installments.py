"""A recurring bill's installments: which one is due, of how many (ADR F0019).

Revision ID: fork014
Revises: fork013

On this fork's own line (see fork001). What a recurring definition adds as a
bill gains the number of one occurrence (its due date and number) and, when
the series ends, how many there are. Every other occurrence's number is
counted from that one, so nothing changes from month to month.
"""

from alembic import op
import sqlalchemy as sa

revision = "fork014"
down_revision = "fork013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("bill_details", sa.Column("installment_anchor_date", sa.Date(), nullable=True))
    op.add_column("bill_details", sa.Column("installment_anchor_number", sa.Integer(), nullable=True))
    op.add_column("bill_details", sa.Column("installment_total", sa.Integer(), nullable=True))
    op.create_check_constraint(
        "ck_bill_details_installment",
        "bill_details",
        "(installment_anchor_date IS NULL AND installment_anchor_number IS NULL AND installment_total IS NULL)"
        " OR (installment_anchor_date IS NOT NULL AND installment_anchor_number >= 1"
        " AND (installment_total IS NULL OR installment_total >= installment_anchor_number))",
    )


def downgrade() -> None:
    op.drop_constraint("ck_bill_details_installment", "bill_details", type_="check")
    op.drop_column("bill_details", "installment_total")
    op.drop_column("bill_details", "installment_anchor_number")
    op.drop_column("bill_details", "installment_anchor_date")

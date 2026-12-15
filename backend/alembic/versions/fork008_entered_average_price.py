"""Let a synced holding carry a typed average price, and tell FIIs and BDRs
apart from funds and stocks (ADR F0010).

Revision ID: fork008
Revises: fork007

On this fork's own line (see fork001). The sync only names the type of a
holding that still has the generic one, so the FIIs and BDRs it stored before
as `fund` and `stock` are renamed here, from the subtype Pluggy reported. A
holding whose type the user changed to something else is left alone.
"""

from alembic import op
import sqlalchemy as sa

revision = "fork008"
down_revision = "fork007"
branch_labels = None
depends_on = None

# (type stored before, Pluggy subtype, type now)
RENAMED = (("fund", "REAL_ESTATE_FUND", "reit"), ("stock", "BDR", "bdr"))


def rename_types(conn: sa.Connection) -> None:
    for before, subtype, now in RENAMED:
        conn.execute(
            sa.text(
                "UPDATE assets SET type = :now WHERE source = 'pluggy' AND type = :before "
                "AND upper(external_metadata ->> 'type') = 'EQUITY' "
                "AND upper(external_metadata ->> 'subtype') = :subtype"
            ),
            {"now": now, "before": before, "subtype": subtype},
        )


def upgrade() -> None:
    op.add_column(
        "assets",
        sa.Column("entered_average_price", sa.Numeric(precision=18, scale=6), nullable=True),
    )
    rename_types(op.get_bind())


def downgrade() -> None:
    # The app before this knows neither type.
    op.execute("UPDATE assets SET type = 'fund' WHERE type = 'reit'")
    op.execute("UPDATE assets SET type = 'stock' WHERE type = 'bdr'")
    op.drop_column("assets", "entered_average_price")

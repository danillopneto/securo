"""Let an account carry a logo the workspace uploaded.

Revision ID: fork001
Revises: 164

The first migration of this fork's own line (branch label "fork"). It
branches off 164 and is not part of the upstream numbered line, so the
migrations upstream adds after 164 never claim its id. The fork runs
`alembic upgrade heads` to apply both lines; `check_migration_chain.py`
allows this one extra line. A later fork migration is `fork002`, with
`down_revision = "fork001"`.

It was numbered 165 before upstream took that number: a database that ran
it then already has the column, hence the check below.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "fork001"
down_revision = "164"
branch_labels = ("fork",)
depends_on = None


def upgrade() -> None:
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("accounts")}
    if "logo_id" not in columns:
        op.add_column(
            "accounts",
            sa.Column("logo_id", postgresql.UUID(as_uuid=True), nullable=True),
        )


def downgrade() -> None:
    op.drop_column("accounts", "logo_id")

"""A bill's other side is a payee (ADR F0019).

Revision ID: fork013
Revises: fork012

On this fork's own line (see fork001). The counterparty typed as text on
one-off bills and on what a recurring definition adds becomes a link to a
payee, the workspace's list of people and companies. A name already typed
is kept: it is matched to the workspace's payee of that name, case and
spaces aside, or becomes a new payee.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "fork013"
down_revision = "fork012"
branch_labels = None
depends_on = None

_UUID = postgresql.UUID(as_uuid=True)
_TABLES = ("bills", "bill_details")


def upgrade() -> None:
    for table in _TABLES:
        op.add_column(
            table,
            sa.Column("payee_id", _UUID, sa.ForeignKey("payees.id", ondelete="SET NULL"), nullable=True),
        )
        op.create_index(f"ix_{table}_payee_id", table, ["payee_id"])
        op.execute(
            f"""
            INSERT INTO payees (id, workspace_id, name, source, is_favorite, created_at)
            SELECT gen_random_uuid(), t.workspace_id, MIN(TRIM(t.counterparty)), 'manual', false, now()
            FROM {table} t
            WHERE TRIM(COALESCE(t.counterparty, '')) <> ''
              AND NOT EXISTS (
                SELECT 1 FROM payees p
                WHERE p.workspace_id = t.workspace_id
                  AND LOWER(TRIM(p.name)) = LOWER(TRIM(t.counterparty))
              )
            GROUP BY t.workspace_id, LOWER(TRIM(t.counterparty))
            """
        )
        op.execute(
            f"""
            UPDATE {table} t SET payee_id = p.id
            FROM payees p
            WHERE p.workspace_id = t.workspace_id
              AND LOWER(TRIM(p.name)) = LOWER(TRIM(t.counterparty))
            """
        )
        op.drop_column(table, "counterparty")


def downgrade() -> None:
    for table in _TABLES:
        op.add_column(table, sa.Column("counterparty", sa.String(length=200), nullable=True))
        op.execute(
            f"""
            UPDATE {table} t SET counterparty = LEFT(p.name, 200)
            FROM payees p WHERE p.id = t.payee_id
            """
        )
        op.drop_index(f"ix_{table}_payee_id", table_name=table)
        op.drop_column(table, "payee_id")

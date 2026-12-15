"""Reserves count through the connection's switch (ADR F0008, superseding F0002).

Revision ID: fork007
Revises: fork006

On this fork's own line (see fork001). Upstream's `reserves_as_assets` switch
(ADR 0093) does what this fork's per-account setting did, so the setting goes
and its data moves over, without losing what it recorded:

- a connection with an account that opted in gets the switch turned on;
- each mirrored asset whose reserve is still stored takes the key the sync
  looks for, so the next sync carries it on, values included;
- one whose reserve is gone can't be matched any more: it stays as a manual
  asset, archived as it was, so the past totals keep it;
- the wallets stay, as the user's own, so collections keep holding them and
  the sync leaves the assets in them.
"""

import hashlib
import json
from urllib.parse import quote

from alembic import op
import sqlalchemy as sa

revision = "fork007"
down_revision = "fork006"
branch_labels = None
depends_on = None

RESERVED_SOURCE = "reserved_balance"


def reserve_key(account_external_id: str, reserve_id: str, currency: str) -> str:
    """The sync's key for a reserve (`_reserve_asset_external_id`), frozen here.

    A plugin connection's is the unscoped form, which the sync moves to its
    scoped one by itself.
    """
    account = quote(account_external_id, safe="")
    if len(account) > 100:
        account = "#" + hashlib.sha256(account_external_id.encode("utf-8")).hexdigest()
    key = f"reserved:{account}:{quote(reserve_id, safe='')}:{quote(currency, safe='')}"
    if len(key) <= 255:
        return key
    digest = hashlib.sha256(f"{reserve_id}\0{currency}".encode("utf-8")).hexdigest()
    return f"reserved:{account}:#{digest}"


def _as_dict(value) -> dict:
    if isinstance(value, str):
        value = json.loads(value)
    return dict(value or {})


def move_data(conn: sa.Connection) -> None:
    uid = sa.Uuid()
    accounts = sa.table(
        "accounts", sa.column("id", uid), sa.column("connection_id", uid),
        sa.column("external_id", sa.String), sa.column("reserves_as_investments", sa.Boolean),
    )
    connections = sa.table(
        "bank_connections", sa.column("id", uid), sa.column("provider", sa.String),
        sa.column("settings", sa.JSON),
    )
    reserves = sa.table(
        "account_reserved_balances", sa.column("id", uid), sa.column("account_id", uid),
        sa.column("external_id", sa.String), sa.column("currency", sa.String),
    )
    assets = sa.table(
        "assets", sa.column("id", uid), sa.column("source", sa.String),
        sa.column("external_id", sa.String), sa.column("connection_id", uid),
        sa.column("is_archived", sa.Boolean), sa.column("external_metadata", sa.JSON),
    )
    groups = sa.table(
        "asset_groups", sa.column("source", sa.String), sa.column("external_id", sa.String),
        sa.column("connection_id", uid),
    )

    opted_in = (
        sa.select(accounts.c.connection_id)
        .where(accounts.c.reserves_as_investments.is_(sa.true()), accounts.c.connection_id.is_not(None))
    )
    for row in conn.execute(
        sa.select(connections.c.id, connections.c.settings).where(connections.c.id.in_(opted_in))
    ).all():
        conn.execute(
            connections.update().where(connections.c.id == row.id)
            .values(settings={**_as_dict(row.settings), "reserves_as_assets": True})
        )

    # The mirrored asset's key was "{account id}:{stored reserve id}".
    stored = {
        f"{row.account_id}:{row.id}": row
        for row in conn.execute(
            sa.select(
                reserves.c.id, reserves.c.account_id, reserves.c.external_id, reserves.c.currency,
                accounts.c.external_id.label("account_external_id"), accounts.c.connection_id,
                connections.c.provider,
            )
            .join(accounts, accounts.c.id == reserves.c.account_id)
            .join(connections, connections.c.id == accounts.c.connection_id)
            .where(accounts.c.external_id.is_not(None))
        ).all()
    }
    for asset in conn.execute(
        sa.select(assets.c.id, assets.c.external_id, assets.c.is_archived, assets.c.external_metadata)
        .where(assets.c.source == RESERVED_SOURCE)
    ).all():
        reserve = stored.get(asset.external_id or "")
        if reserve is None:
            values = {"source": "manual", "external_id": None, "connection_id": None}
        else:
            values = {
                "source": reserve.provider,
                "external_id": reserve_key(
                    reserve.account_external_id, reserve.external_id, reserve.currency
                ),
                "connection_id": reserve.connection_id,
            }
            if asset.is_archived:
                # The setting held every stored reserve active, so this one
                # is the sync's to restore, not a choice of the user.
                values["external_metadata"] = {
                    **_as_dict(asset.external_metadata), "archived_by_sync": True
                }
        conn.execute(assets.update().where(assets.c.id == asset.id).values(**values))

    conn.execute(
        groups.update().where(groups.c.source == RESERVED_SOURCE)
        .values(source="manual", external_id=None, connection_id=None)
    )


def upgrade() -> None:
    move_data(op.get_bind())
    op.drop_column("accounts", "reserves_as_investments")


def downgrade() -> None:
    # The column as fork003 made it, off: the data stays with the connection's
    # switch, so nothing counts twice.
    op.add_column(
        "accounts",
        sa.Column(
            "reserves_as_investments", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )

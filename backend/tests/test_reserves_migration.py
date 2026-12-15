"""Migration fork007: the account setting's assets move to the connection's
switch (ADR F0008), and the next sync carries them on."""
import importlib.util
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.models.account import Account
from app.models.account_reserved_balance import AccountReservedBalance
from app.models.asset import Asset
from app.models.asset_group import AssetGroup
from app.models.asset_value import AssetValue
from app.models.bank_connection import BankConnection
from app.models.collection import Collection
from app.providers.base import ReservedBalanceData
from app.services.connection_service import _reserve_asset_external_id, _sync_reserve_assets

_PATH = (
    Path(__file__).resolve().parent.parent
    / "alembic" / "versions" / "fork007_reserves_follow_connection_switch.py"
)
_SPEC = importlib.util.spec_from_file_location("reserves_migration", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
migration = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(migration)


def _connection(user, workspace, external_id: str) -> BankConnection:
    return BankConnection(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, provider="pluggy",
        external_id=external_id, institution_name="Mercado Pago", credentials={},
        status="active", settings={"keep": "me"}, created_at=datetime.now(timezone.utc),
    )


def _account(user, workspace, connection, external_id: str) -> Account:
    return Account(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id,
        connection_id=connection.id, external_id=external_id, name="Mercado Pago",
        type="checking", balance=Decimal("0"), currency="BRL",
    )


@pytest.mark.asyncio
async def test_assets_switch_and_wallets_move_over(
    session: AsyncSession, test_user, test_workspace
):
    opted, other = (_connection(test_user, test_workspace, x) for x in ("item-1", "item-2"))
    session.add_all([opted, other])
    await session.flush()
    account = _account(test_user, test_workspace, opted, "acc:1/a")
    plain = _account(test_user, test_workspace, other, "acc-2")
    session.add_all([account, plain])
    await session.flush()
    reserve = AccountReservedBalance(
        id=uuid.uuid4(), workspace_id=test_workspace.id, account_id=account.id,
        external_id="cofrinho:1", name="Trip", currency="BRL", amount=Decimal("120.50"),
    )
    wallet = AssetGroup(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Cofrinhos",
        source="reserved_balance", external_id=str(account.id), connection_id=opted.id, position=0,
    )
    session.add_all([reserve, wallet])
    await session.flush()

    connection_id, account_id, wallet_id = opted.id, account.id, wallet.id

    def mirrored(name: str, reserve_id, archived: bool) -> Asset:
        return Asset(
            id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
            connection_id=connection_id, source="reserved_balance",
            external_id=f"{account_id}:{reserve_id}", name=name, type="investment",
            currency="BRL", valuation_method="manual", group_id=wallet_id, is_archived=archived,
        )

    held, gone = mirrored("Trip", reserve.id, False), mirrored("Old", uuid.uuid4(), True)
    session.add_all([held, gone])
    await session.flush()
    yesterday = app_today() - timedelta(days=1)
    session.add(
        AssetValue(
            asset_id=held.id, workspace_id=test_workspace.id, amount=Decimal("100"),
            date=yesterday, source="sync",
        )
    )
    collection = Collection(
        user_id=test_user.id, workspace_id=test_workspace.id, name="Mine", asset_groups=[wallet]
    )
    session.add(collection)
    await session.commit()
    ids = {
        "user": test_user.id,
        "opted": opted.id, "other": other.id, "account": account.id, "held": held.id,
        "gone": gone.id, "wallet": wallet.id, "collection": collection.id,
    }

    # The column is no longer on the model: put it back for the migration.
    await session.execute(
        text("ALTER TABLE accounts ADD COLUMN reserves_as_investments BOOLEAN NOT NULL DEFAULT 0")
    )
    try:
        await session.execute(
            text("UPDATE accounts SET reserves_as_investments = 1 WHERE external_id = 'acc:1/a'")
        )
        await (await session.connection()).run_sync(migration.move_data)
        await session.commit()
    finally:
        await session.execute(text("ALTER TABLE accounts DROP COLUMN reserves_as_investments"))
        await session.commit()
    session.expire_all()

    opted = await session.get(BankConnection, ids["opted"])
    other = await session.get(BankConnection, ids["other"])
    assert opted is not None and other is not None
    assert opted.settings == {"keep": "me", "reserves_as_assets": True}
    assert other.settings == {"keep": "me"}

    item = ReservedBalanceData(
        external_id="cofrinho:1", name="Trip", currency="BRL", amount=Decimal("130")
    )
    held = await session.get(Asset, ids["held"])
    gone = await session.get(Asset, ids["gone"])
    wallet = await session.get(AssetGroup, ids["wallet"])
    assert held is not None and gone is not None and wallet is not None
    assert (held.source, held.connection_id) == ("pluggy", opted.id)
    assert held.external_id == _reserve_asset_external_id(opted, "acc:1/a", item)
    assert (gone.source, gone.external_id, gone.connection_id) == ("manual", None, None)
    assert gone.is_archived is True
    assert (wallet.source, wallet.external_id, wallet.connection_id) == ("manual", None, None)

    # The next sync carries the same asset on, in its wallet, and adds none.
    account = await session.get(Account, ids["account"])
    assert account is not None
    await _sync_reserve_assets(session, ids["user"], opted, [(account, [item])])
    await session.commit()
    session.expire_all()
    assets = (await session.scalars(select(Asset))).all()
    assert {a.id for a in assets} == {ids["held"], ids["gone"]}
    held = await session.get(Asset, ids["held"])
    assert held is not None
    assert (held.group_id, held.is_archived) == (ids["wallet"], False)
    values = (
        await session.execute(
            select(AssetValue.date, AssetValue.amount)
            .where(AssetValue.asset_id == ids["held"]).order_by(AssetValue.date)
        )
    ).all()
    assert [tuple(v) for v in values] == [
        (yesterday, Decimal("100.00")), (app_today(), Decimal("130.00")),
    ]
    collection = await session.get(Collection, ids["collection"])
    assert collection is not None
    assert [g.id for g in collection.asset_groups] == [ids["wallet"]]


@pytest.mark.parametrize(
    "account_id, reserve_id",
    [("acc-1", "r-1"), ("a:b/c#d", "r:1"), ("x" * 150, "r-1"), ("acc-1", "r" * 300)],
)
def test_the_frozen_key_is_the_syncs(account_id, reserve_id):
    connection = BankConnection(provider="pluggy", external_id="item-1")
    item = ReservedBalanceData(
        external_id=reserve_id, name=None, currency="BRL", amount=Decimal("1")
    )
    assert migration.reserve_key(account_id, reserve_id, "BRL") == _reserve_asset_external_id(
        connection, account_id, item
    )

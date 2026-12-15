"""An account's reserved balances counted as investments (ADR F0002).

ADR 0022 keeps reserves (Mercado Pago cofrinhos) out of every total. A writer
can turn on counting one account's reserves as investments: each reserve is
then mirrored as a synced asset in a wallet of its own, follows the stored
reserves on every sync, and is removed when the setting goes off.
"""

import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.account_reserved_balance import AccountReservedBalance
from app.models.asset import Asset
from app.models.asset_group import AssetGroup
from app.models.bank_connection import BankConnection
from app.providers.base import AccountData, ReservedBalanceData
from app.services.connection_service import (
    _sync_reserve_assets,
    _sync_reserved_balances,
    holding_trade_import_status,
    update_connection_settings,
)
from app.services.reserved_investment_service import RESERVED_SOURCE

POCKETS = [("cofrinho-ml", "Cofrinho Mercado Livre", "1382.41"), ("cdb-120", "CDB 120", "10180.68")]


@pytest.fixture
async def mercado_pago(session: AsyncSession, test_user, test_workspace) -> Account:
    connection = BankConnection(
        id=uuid.uuid4(),
        user_id=test_user.id,
        workspace_id=test_workspace.id,
        provider="pluggy",
        external_id="item-mp",
        institution_name="Mercado Pago",
        credentials={},
        status="active",
        created_at=datetime.now(timezone.utc),
    )
    account = Account(
        id=uuid.uuid4(),
        user_id=test_user.id,
        workspace_id=test_workspace.id,
        connection=connection,
        external_id="mp-acc-1",
        name="Mercado Pago",
        type="checking",
        balance=Decimal("0"),
        currency="BRL",
    )
    session.add_all([connection, account])
    for external_id, name, amount in POCKETS:
        session.add(
            AccountReservedBalance(
                workspace_id=test_workspace.id,
                account_id=account.id,
                external_id=external_id,
                name=name,
                currency="BRL",
                amount=Decimal(amount),
            )
        )
    await session.commit()
    return account


async def _turn(client: AsyncClient, headers: dict, account_id, enabled: bool):
    return await client.put(
        f"/api/accounts/{account_id}/reserves-as-investments",
        json={"enabled": enabled},
        headers=headers,
    )


async def _mirrored(session: AsyncSession) -> list[Asset]:
    session.expire_all()
    return list(
        (
            await session.execute(
                select(Asset).where(Asset.source == RESERVED_SOURCE).order_by(Asset.name)
            )
        ).scalars().all()
    )


async def _fresh(session: AsyncSession, account_id) -> Account:
    """The account as the database holds it now: the route wrote through
    its own session, so the test session's copy may be stale."""
    session.expire_all()
    account = await session.get(Account, account_id)
    assert account is not None
    return account


async def _assets_value(client: AsyncClient, headers: dict) -> dict:
    response = await client.get("/api/dashboard/summary", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["assets_value"]


def _pluggy_read(*pockets) -> AccountData:
    return AccountData(
        external_id="mp-acc-1",
        name="Mercado Pago",
        type="checking",
        balance=Decimal("0"),
        currency="BRL",
        reserved_balances=[
            ReservedBalanceData(external_id=e, name=n, currency="BRL", amount=Decimal(a))
            for e, n, a in pockets
        ],
    )


@pytest.mark.asyncio
async def test_off_by_default_reserves_count_nowhere(client, auth_headers, session, mercado_pago):
    response = await client.get(f"/api/accounts/{mercado_pago.id}", headers=auth_headers)
    assert response.json()["reserves_as_investments"] is False
    assert await _mirrored(session) == []
    assert "BRL" not in await _assets_value(client, auth_headers)


@pytest.mark.asyncio
async def test_turning_on_mirrors_each_reserve_into_net_worth(
    client, auth_headers, session, mercado_pago
):
    account_id, connection_id = mercado_pago.id, mercado_pago.connection_id
    response = await _turn(client, auth_headers, account_id, True)
    assert response.status_code == 200, response.text
    assert response.json() == {"account_id": str(account_id), "reserves_as_investments": True}

    assets = await _mirrored(session)
    assert [(a.name, a.currency, a.connection_id) for a in assets] == [
        ("CDB 120", "BRL", connection_id),
        ("Cofrinho Mercado Livre", "BRL", connection_id),
    ]
    # One wallet for the account, named after it.
    wallet = await session.get(AssetGroup, assets[0].group_id)
    assert wallet.name == "Mercado Pago"
    assert {a.group_id for a in assets} == {wallet.id}

    assert (await _assets_value(client, auth_headers))["BRL"] == pytest.approx(11563.09)
    account = (await client.get(f"/api/accounts/{account_id}", headers=auth_headers)).json()
    assert account["reserves_as_investments"] is True
    # The account's own balance keeps its meaning (ADR 0022).
    assert account["current_balance"] == 0


@pytest.mark.asyncio
async def test_a_sync_moves_the_values_and_archives_a_reserve_gone(
    client, auth_headers, session, mercado_pago
):
    account_id = mercado_pago.id
    await _turn(client, auth_headers, account_id, True)
    account = await _fresh(session, account_id)

    # The CDB grew, the Mercado Livre pocket was emptied out, a new one opened.
    await _sync_reserved_balances(
        session,
        account,
        _pluggy_read(("cdb-120", "CDB 120", "10200.00"), ("virada", "Cofrinho da virada", "5047.33")),
    )
    await session.commit()

    live = [a for a in await _mirrored(session) if not a.is_archived]
    assert sorted(a.name for a in live) == ["CDB 120", "Cofrinho da virada"]
    gone = [a for a in await _mirrored(session) if a.is_archived]
    assert [a.name for a in gone] == ["Cofrinho Mercado Livre"]
    assert gone[0].sell_date is not None
    assert (await _assets_value(client, auth_headers))["BRL"] == pytest.approx(15247.33)


@pytest.mark.asyncio
async def test_a_read_without_reserves_keeps_the_assets(client, auth_headers, session, mercado_pago):
    account_id = mercado_pago.id
    await _turn(client, auth_headers, account_id, True)
    account = await _fresh(session, account_id)

    unreported = _pluggy_read()
    unreported.reserved_balances = None  # incomplete: stored rows stay (ADR 0022)
    await _sync_reserved_balances(session, account, unreported)
    await session.commit()

    assert all(not a.is_archived for a in await _mirrored(session))
    assert (await _assets_value(client, auth_headers))["BRL"] == pytest.approx(11563.09)


@pytest.mark.asyncio
async def test_a_sync_leaves_an_account_that_does_not_count_them_alone(
    session, mercado_pago
):
    account = await _fresh(session, mercado_pago.id)
    await _sync_reserved_balances(session, account, _pluggy_read(("cdb-120", "CDB 120", "1.00")))
    await session.commit()
    assert await _mirrored(session) == []


@pytest.mark.asyncio
async def test_turning_off_removes_the_assets_and_their_wallet(
    client, auth_headers, session, mercado_pago
):
    account_id = mercado_pago.id
    await _turn(client, auth_headers, account_id, True)
    response = await _turn(client, auth_headers, account_id, False)
    assert response.status_code == 200
    assert response.json()["reserves_as_investments"] is False

    assert await _mirrored(session) == []
    wallets = (
        await session.execute(select(AssetGroup).where(AssetGroup.source == RESERVED_SOURCE))
    ).scalars().all()
    assert wallets == []
    assert "BRL" not in await _assets_value(client, auth_headers)
    # The reserves themselves are still shown on the account.
    account = (await client.get(f"/api/accounts/{account_id}", headers=auth_headers)).json()
    assert len(account["reserved_balances"]) == 2


@pytest.mark.asyncio
async def test_an_empty_reserve_gets_no_asset(client, auth_headers, session, mercado_pago, test_workspace):
    session.add(
        AccountReservedBalance(
            workspace_id=test_workspace.id,
            account_id=mercado_pago.id,
            external_id="empty",
            name="Emergency fund",
            currency="BRL",
            amount=Decimal("0"),
        )
    )
    await session.commit()
    await _turn(client, auth_headers, mercado_pago.id, True)
    assert "Emergency fund" not in {a.name for a in await _mirrored(session)}


@pytest.mark.asyncio
async def test_a_manual_account_cannot_turn_it_on(client, auth_headers):
    created = await client.post(
        "/api/accounts",
        json={"name": "Wallet", "type": "checking", "balance": "100.00", "currency": "BRL"},
        headers=auth_headers,
    )
    assert created.status_code == 201, created.text
    response = await _turn(client, auth_headers, created.json()["id"], True)
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_unknown_account_is_not_found(client, auth_headers):
    response = await _turn(client, auth_headers, uuid.uuid4(), True)
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_a_viewer_cannot_change_it(client, viewer_auth_headers, session, mercado_pago):
    response = await _turn(client, viewer_auth_headers, mercado_pago.id, True)
    assert response.status_code == 403
    assert await _mirrored(session) == []


@pytest.mark.asyncio
async def test_mirrored_reserves_do_not_ask_for_trade_import(
    client, auth_headers, session, mercado_pago, test_workspace
):
    await _turn(client, auth_headers, mercado_pago.id, True)
    enabled, has_issues, issues = await holding_trade_import_status(session, test_workspace.id)
    # No connection holds a holding with trades, so there is nothing to turn on.
    assert (enabled, has_issues, issues) == (False, False, [])


async def _switch_connection(session, account: Account, on: bool) -> None:
    """The connection's own reserves switch (ADR 0093)."""
    assert account.connection_id is not None
    await update_connection_settings(
        session, account.connection_id, account.workspace_id, {"reserves_as_assets": on}
    )


async def _connection_reserve_assets(session: AsyncSession) -> list[Asset]:
    """The active assets the connection's switch made."""
    session.expire_all()
    return list(
        (
            await session.execute(
                select(Asset).where(
                    Asset.external_id.startswith("reserved:"), Asset.is_archived.is_(False)
                )
            )
        ).scalars().all()
    )


@pytest.mark.asyncio
async def test_both_switches_on_count_each_reserve_once(
    client, auth_headers, session, mercado_pago
):
    """The connection's switch first: this account's setting takes over at once."""
    account_id = mercado_pago.id
    await _switch_connection(session, mercado_pago, True)
    assert len(await _connection_reserve_assets(session)) == 2

    assert (await _turn(client, auth_headers, account_id, True)).status_code == 200
    assert await _connection_reserve_assets(session) == []
    assert (await _assets_value(client, auth_headers))["BRL"] == pytest.approx(11563.09)

    # Off again, the connection's switch decides for this account.
    assert (await _turn(client, auth_headers, account_id, False)).status_code == 200
    assert len(await _connection_reserve_assets(session)) == 2
    assert await _mirrored(session) == []
    assert (await _assets_value(client, auth_headers))["BRL"] == pytest.approx(11563.09)


@pytest.mark.asyncio
async def test_the_connection_switch_and_its_syncs_leave_an_opted_in_account_out(
    client, auth_headers, session, mercado_pago
):
    account_id = mercado_pago.id
    await _turn(client, auth_headers, account_id, True)
    account = await _fresh(session, account_id)
    await _switch_connection(session, account, True)
    assert await _connection_reserve_assets(session) == []

    account = await _fresh(session, account_id)
    connection = await session.get(BankConnection, account.connection_id)
    assert connection is not None
    read = _pluggy_read(*POCKETS)
    await _sync_reserved_balances(session, account, read)
    await _sync_reserve_assets(
        session, account.user_id, connection, [(account, read.reserved_balances)]
    )
    await session.commit()
    assert await _connection_reserve_assets(session) == []
    assert (await _assets_value(client, auth_headers))["BRL"] == pytest.approx(11563.09)

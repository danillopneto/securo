"""A net worth goal can follow a Collection (ADR F0005)."""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.asset import Asset
from app.models.asset_group import AssetGroup
from app.models.asset_value import AssetValue
from app.models.collection import Collection
from app.models.user import User
from app.models.workspace import Workspace


async def _account(session, user, workspace, name, balance, acc_type="checking") -> Account:
    # Balances come from the stored balance on a connected account; a manual
    # account sums its transactions. One credit transaction sets it here.
    from app.models.transaction import Transaction

    acc = Account(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id,
        name=name, type=acc_type, balance=Decimal("0"), currency="BRL",
    )
    session.add(acc)
    await session.flush()
    session.add(Transaction(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, account_id=acc.id,
        description="Opening", amount=Decimal(str(abs(balance))),
        type="credit" if balance >= 0 else "debit", date=date.today(), currency="BRL",
        source="manual",
    ))
    return acc


async def _wallet_with_asset(session, user, workspace, name, value) -> AssetGroup:
    group = AssetGroup(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id,
        name=name, icon="wallet", color="#0EA5E9",
    )
    session.add(group)
    await session.flush()
    asset = Asset(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id,
        name=f"{name} asset", type="investment", currency="BRL",
        purchase_price=Decimal(str(value)), group_id=group.id,
    )
    session.add(asset)
    await session.flush()
    session.add(AssetValue(
        id=uuid.uuid4(), asset_id=asset.id, workspace_id=workspace.id,
        amount=Decimal(str(value)), date=date.today(), source="manual",
    ))
    return group


async def _setup(session, user, workspace):
    """Mine: 1000 cash + 5000 wallet, a 300 card. Theirs: 2000 cash + 7000 wallet."""
    mine = await _account(session, user, workspace, "Mine", 1000)
    card = await _account(session, user, workspace, "My card", -300, acc_type="credit_card")
    theirs = await _account(session, user, workspace, "Theirs", 2000)
    my_wallet = await _wallet_with_asset(session, user, workspace, "My wallet", 5000)
    await _wallet_with_asset(session, user, workspace, "Their wallet", 7000)
    await session.commit()
    return mine, card, theirs, my_wallet


async def _collection(client, headers, name, account_ids, wallet_ids) -> dict:
    response = await client.post(
        "/api/collections",
        json={
            "name": name,
            "account_ids": [str(i) for i in account_ids],
            "wallet_ids": [str(i) for i in wallet_ids],
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _goal(client, headers, **fields) -> dict:
    payload = {"name": "Goal", "currency": "BRL", "target_amount": "100000", **fields}
    response = await client.post("/api/goals", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.asyncio
async def test_net_worth_goal_sums_only_its_collection(
    client: AsyncClient, session: AsyncSession, auth_headers: dict,
    test_user: User, test_workspace: Workspace,
):
    mine, card, _theirs, my_wallet = await _setup(session, test_user, test_workspace)
    mine_only = await _collection(client, auth_headers, "Mine", [mine.id, card.id], [my_wallet.id])

    family = await _goal(client, auth_headers, tracking_type="net_worth")
    personal = await _goal(
        client, auth_headers, tracking_type="net_worth", collection_id=mine_only["id"],
    )
    personal_gross = await _goal(
        client, auth_headers, tracking_type="net_worth_gross", collection_id=mine_only["id"],
    )

    # Everything: 1000 - 300 + 2000 + 5000 + 7000.
    assert Decimal(family["current_amount"]) == Decimal("14700.00")
    assert family["collection_id"] is None
    # The collection: 1000 - 300 + 5000.
    assert Decimal(personal["current_amount"]) == Decimal("5700.00")
    # Before debts, the card stays out too: 1000 + 5000.
    assert Decimal(personal_gross["current_amount"]) == Decimal("6000.00")

    # The client draws the chart from the collection's members.
    assert personal["collection_name"] == "Mine"
    assert set(personal["collection_account_ids"]) == {str(mine.id), str(card.id)}
    assert personal["collection_asset_group_ids"] == [str(my_wallet.id)]


@pytest.mark.asyncio
async def test_an_empty_collection_sums_nothing(
    client: AsyncClient, session: AsyncSession, auth_headers: dict,
    test_user: User, test_workspace: Workspace,
):
    await _setup(session, test_user, test_workspace)
    empty = await _collection(client, auth_headers, "Empty", [], [])

    goal = await _goal(client, auth_headers, tracking_type="net_worth", collection_id=empty["id"])

    # Like the dashboard with that collection active: nothing, not everything.
    assert Decimal(goal["current_amount"]) == Decimal("0")


@pytest.mark.asyncio
async def test_other_tracking_types_drop_the_collection(
    client: AsyncClient, session: AsyncSession, auth_headers: dict,
    test_user: User, test_workspace: Workspace,
):
    mine, card, _theirs, my_wallet = await _setup(session, test_user, test_workspace)
    mine_only = await _collection(client, auth_headers, "Mine", [mine.id, card.id], [my_wallet.id])

    manual = await _goal(
        client, auth_headers, tracking_type="manual", collection_id=mine_only["id"],
    )
    assert manual["collection_id"] is None

    goal = await _goal(
        client, auth_headers, tracking_type="net_worth", collection_id=mine_only["id"],
    )
    switched = await client.patch(
        f"/api/goals/{goal['id']}", json={"tracking_type": "manual"}, headers=auth_headers,
    )
    assert switched.status_code == 200, switched.text
    assert switched.json()["collection_id"] is None

    # And clearing the collection goes back to the whole workspace.
    cleared = await client.patch(
        f"/api/goals/{goal['id']}",
        json={"tracking_type": "net_worth", "collection_id": None},
        headers=auth_headers,
    )
    assert cleared.status_code == 200, cleared.text
    assert Decimal(cleared.json()["current_amount"]) == Decimal("14700.00")


@pytest.mark.asyncio
async def test_a_collection_of_another_workspace_is_refused(
    client: AsyncClient, session: AsyncSession, auth_headers: dict, test_user: User,
):
    other = Workspace(id=uuid.uuid4(), name="Other", kind="personal", created_by_user_id=test_user.id)
    session.add(other)
    await session.flush()
    foreign = Collection(id=uuid.uuid4(), user_id=test_user.id, workspace_id=other.id, name="Foreign")
    session.add(foreign)
    await session.commit()

    response = await client.post(
        "/api/goals",
        json={
            "name": "Goal", "currency": "BRL", "target_amount": "1000",
            "tracking_type": "net_worth", "collection_id": str(foreign.id),
        },
        headers=auth_headers,
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "Linked collection not found"


async def _summary(client, headers, **params) -> list[str]:
    response = await client.get("/api/goals/summary", params=params, headers=headers)
    assert response.status_code == 200, response.text
    return [goal["name"] for goal in response.json()]


@pytest.mark.asyncio
async def test_the_summary_keeps_only_the_goals_of_the_collection(
    client: AsyncClient, session: AsyncSession, auth_headers: dict,
    test_user: User, test_workspace: Workspace,
):
    """ADR F0042."""
    mine, card, theirs, my_wallet = await _setup(session, test_user, test_workspace)
    assets = {a.name: a for a in (await session.execute(select(Asset))).scalars()}
    my_asset, their_asset = assets["My wallet asset"], assets["Their wallet asset"]
    loose = Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        name="Loose", type="investment", currency="BRL", purchase_price=Decimal("10"),
    )
    session.add(loose)
    await session.commit()
    mine_only = await _collection(client, auth_headers, "Mine", [mine.id, card.id], [my_wallet.id])
    other = await _collection(client, auth_headers, "Other", [mine.id], [])
    empty = await _collection(client, auth_headers, "Empty", [], [])

    async def goal(name, tracking_type, **links):
        await _goal(
            client, auth_headers, name=name, tracking_type=tracking_type,
            **{key: str(value) for key, value in links.items()},
        )

    # The ones left out come first: the limit must not count them.
    await goal("manual", "manual")
    await goal("family", "net_worth")
    await goal("their account", "account", account_id=theirs.id)
    await goal("their wallet", "asset_group", asset_group_id=their_asset.group_id)
    await goal("their asset", "asset", asset_id=their_asset.id)
    await goal("loose asset", "asset", asset_id=loose.id)
    await goal("other collection", "net_worth", collection_id=other["id"])
    await goal("my account", "account", account_id=mine.id)
    await goal("my wallet", "asset_group", asset_group_id=my_wallet.id)
    await goal("my asset", "asset", asset_id=my_asset.id)
    await goal("my net worth", "net_worth", collection_id=mine_only["id"])
    await goal("my gross", "net_worth_gross", collection_id=mine_only["id"])

    assert set(await _summary(client, auth_headers, limit=10, collection_id=mine_only["id"])) == {
        "my account", "my wallet", "my asset", "my net worth", "my gross",
    }
    assert len(await _summary(client, auth_headers, collection_id=mine_only["id"])) == 3
    assert await _summary(client, auth_headers, collection_id=empty["id"]) == []
    # With no collection, nothing is filtered.
    assert len(await _summary(client, auth_headers, limit=10)) == 10


@pytest.mark.asyncio
async def test_the_summary_refuses_a_collection_of_another_workspace(
    client: AsyncClient, session: AsyncSession, auth_headers: dict, test_user: User,
):
    other = Workspace(id=uuid.uuid4(), name="Other", kind="personal", created_by_user_id=test_user.id)
    session.add(other)
    await session.flush()
    foreign = Collection(id=uuid.uuid4(), user_id=test_user.id, workspace_id=other.id, name="Foreign")
    session.add(foreign)
    await session.commit()

    for collection_id in (foreign.id, uuid.uuid4()):
        response = await client.get(
            "/api/goals/summary", params={"collection_id": str(collection_id)}, headers=auth_headers,
        )
        assert response.status_code == 404

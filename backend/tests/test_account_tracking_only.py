"""An account a member only tracks (ADR F0001).

Two members of one workspace, two manual checking accounts. The owner marks
the second account as one they only track. For the owner it stays listed with
its balance, but leaves the available balance, net worth, income, expenses,
transaction list, search and forecast. For the other member nothing changes.
"""
import uuid
from decimal import Decimal

import bcrypt
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.viewer_scope import counts_for_viewer, viewing_as
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember

pytestmark = pytest.mark.asyncio


async def _member_headers(
    session: AsyncSession, client: AsyncClient, workspace: Workspace, role: str
) -> dict:
    email = f"{role}-{uuid.uuid4().hex[:8]}@example.com"
    user = User(
        id=uuid.uuid4(),
        email=email,
        hashed_password=bcrypt.hashpw(b"memberpass123", bcrypt.gensalt()).decode(),
        is_active=True,
        is_superuser=False,
        is_verified=True,
        preferences={"currency_display": "BRL"},
    )
    session.add(user)
    await session.flush()
    session.add(
        WorkspaceMember(id=uuid.uuid4(), workspace_id=workspace.id, user_id=user.id, role=role)
    )
    await session.commit()
    response = await client.post(
        "/api/auth/login",
        data={"username": email, "password": "memberpass123"},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert response.status_code == 200, response.text
    return {
        "Authorization": f"Bearer {response.json()['access_token']}",
        "X-Workspace-Id": str(workspace.id),
    }


async def _account(client: AsyncClient, headers: dict, name: str, balance: str) -> str:
    response = await client.post(
        "/api/accounts",
        json={"name": name, "type": "checking", "balance": balance, "currency": "BRL"},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _transaction(
    client: AsyncClient, headers: dict, account_id: str, description: str, amount: str, kind: str
) -> None:
    response = await client.post(
        "/api/transactions",
        json={
            "account_id": account_id,
            "description": description,
            "amount": amount,
            "date": app_today().isoformat(),
            "type": kind,
            "currency": "BRL",
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text


async def _track_only(client: AsyncClient, headers: dict, account_id: str, on: bool = True):
    return await client.put(
        f"/api/accounts/{account_id}/view-preference",
        json={"mode": "tracking_only" if on else None},
        headers=headers,
    )


@pytest.fixture
async def world(session: AsyncSession, client: AsyncClient, test_user: User, test_workspace, auth_headers):
    """Mine with 1000 (spent 100), hers with 500 (spent 50, received 200)."""
    owner = {**auth_headers, "X-Workspace-Id": str(test_workspace.id)}
    mine = await _account(client, owner, "Mine", "1000.00")
    hers = await _account(client, owner, "Hers", "500.00")
    await _transaction(client, owner, mine, "Groceries", "100.00", "debit")
    await _transaction(client, owner, hers, "Pharmacy", "50.00", "debit")
    await _transaction(client, owner, hers, "Salary", "200.00", "credit")
    partner = await _member_headers(session, client, test_workspace, "editor")
    return {"owner": owner, "partner": partner, "mine": mine, "hers": hers, "workspace": test_workspace}


async def _summary(client: AsyncClient, headers: dict) -> dict:
    response = await client.get("/api/dashboard/summary", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def _descriptions(client: AsyncClient, headers: dict, **params) -> set[str]:
    response = await client.get("/api/transactions", params=params, headers=headers)
    assert response.status_code == 200, response.text
    return {row["description"] for row in response.json()["items"]}


async def test_tracked_account_leaves_only_that_members_totals(client, world):
    before = await _summary(client, world["owner"])
    assert before["cash_balance"]["BRL"] == pytest.approx(1550.0)
    assert before["monthly_expenses"] == pytest.approx(150.0)

    response = await _track_only(client, world["owner"], world["hers"])
    assert response.status_code == 200, response.text
    assert response.json() == {"account_id": world["hers"], "mode": "tracking_only", "tracking_only": True}

    mine = await _summary(client, world["owner"])
    assert mine["cash_balance"]["BRL"] == pytest.approx(900.0)
    assert mine["total_balance"]["BRL"] == pytest.approx(900.0)
    assert mine["monthly_expenses"] == pytest.approx(100.0)
    assert mine["monthly_income"] == pytest.approx(0.0)

    # The other member of the same workspace still counts it.
    theirs = await _summary(client, world["partner"])
    assert theirs["cash_balance"]["BRL"] == pytest.approx(1550.0)
    assert theirs["monthly_expenses"] == pytest.approx(150.0)
    assert theirs["monthly_income"] == pytest.approx(200.0)


async def test_tracked_account_stays_listed_with_its_balance(client, world):
    await _track_only(client, world["owner"], world["hers"])

    listed = {a["id"]: a for a in (await client.get("/api/accounts", headers=world["owner"])).json()}
    assert listed[world["hers"]]["tracking_only"] is True
    assert listed[world["hers"]]["current_balance"] == pytest.approx(650.0)
    assert listed[world["mine"]]["tracking_only"] is False

    one = (await client.get(f"/api/accounts/{world['hers']}", headers=world["owner"])).json()
    assert one["tracking_only"] is True

    partner = {a["id"]: a for a in (await client.get("/api/accounts", headers=world["partner"])).json()}
    assert partner[world["hers"]]["tracking_only"] is False


async def test_transaction_list_and_search_leave_it_out_unless_named(client, world):
    await _track_only(client, world["owner"], world["hers"])

    assert await _descriptions(client, world["owner"]) == {"Groceries"}
    # Its own page names it, and still shows its rows.
    assert await _descriptions(client, world["owner"], account_id=world["hers"]) == {"Pharmacy", "Salary"}
    assert await _descriptions(client, world["partner"]) == {"Groceries", "Pharmacy", "Salary"}

    search = await client.get("/api/search", params={"q": "Pharmacy"}, headers=world["owner"])
    assert search.status_code == 200, search.text
    assert not [hit for hit in search.json()["results"] if hit["type"] == "transaction"]


async def test_putting_it_back_counts_it_again(client, world):
    await _track_only(client, world["owner"], world["hers"])
    response = await _track_only(client, world["owner"], world["hers"], on=False)
    assert response.status_code == 200, response.text
    assert response.json()["tracking_only"] is False

    summary = await _summary(client, world["owner"])
    assert summary["cash_balance"]["BRL"] == pytest.approx(1550.0)
    # Clearing it twice is harmless.
    assert (await _track_only(client, world["owner"], world["hers"], on=False)).status_code == 200


async def test_assets_still_count_in_net_worth(client, world):
    response = await client.post(
        "/api/assets",
        json={"name": "CDB", "type": "investment", "currency": "BRL", "current_value": "3000.00"},
        headers=world["owner"],
    )
    assert response.status_code == 201, response.text
    before = await _summary(client, world["owner"])
    await _track_only(client, world["owner"], world["hers"])
    after = await _summary(client, world["owner"])
    assert after["assets_value"]["BRL"] == pytest.approx(3000.0)
    assert after["assets_value"] == before["assets_value"]
    assert after["cash_balance"]["BRL"] == pytest.approx(900.0)


async def test_a_viewer_may_set_their_own_view(client, session, world, viewer_auth_headers):
    response = await _track_only(client, viewer_auth_headers, world["hers"])
    assert response.status_code == 200, response.text
    # The owner's totals are not the viewer's.
    assert (await _summary(client, world["owner"]))["cash_balance"]["BRL"] == pytest.approx(1550.0)


async def test_unknown_account_or_mode_is_refused(client, world):
    assert (await _track_only(client, world["owner"], str(uuid.uuid4()))).status_code == 404
    bad = await client.put(
        f"/api/accounts/{world['hers']}/view-preference",
        json={"mode": "hidden"},
        headers=world["owner"],
    )
    assert bad.status_code == 422


async def test_account_of_another_workspace_is_not_found(client, session, world):
    other = Workspace(
        id=uuid.uuid4(),
        name="Other",
        kind="personal",
        created_by_user_id=world["workspace"].created_by_user_id,
        default_currency="BRL",
    )
    session.add(other)
    await session.flush()
    session.add(
        WorkspaceMember(
            id=uuid.uuid4(),
            workspace_id=other.id,
            user_id=world["workspace"].created_by_user_id,
            role="owner",
        )
    )
    await session.commit()
    elsewhere = {**world["owner"], "X-Workspace-Id": str(other.id)}
    assert (await _track_only(client, elsewhere, world["hers"])).status_code == 404


async def test_nobody_viewing_counts_every_account():
    """Background work computes the workspace's numbers, never a member's."""
    from sqlalchemy import column

    assert str(counts_for_viewer(column("account_id"))) == "true"
    with viewing_as(uuid.uuid4(), uuid.uuid4()):
        assert "account_view_preferences" in str(counts_for_viewer(column("account_id")))
    assert str(counts_for_viewer(column("account_id"))) == "true"


async def test_forecast_starts_without_it(client, world):
    before = await client.get("/api/forecast/cashflow", headers=world["owner"])
    assert before.status_code == 200, before.text
    await _track_only(client, world["owner"], world["hers"])
    after = await client.get("/api/forecast/cashflow", headers=world["owner"])
    start_before = Decimal(str(before.json()["summary"]["starting_liquid_balance"]))
    start_after = Decimal(str(after.json()["summary"]["starting_liquid_balance"]))
    assert start_before - start_after == Decimal("650.00")


async def _recurring(client: AsyncClient, headers: dict, account_id: str, description: str) -> None:
    from datetime import timedelta

    response = await client.post(
        "/api/recurring-transactions",
        json={
            "description": description,
            "amount": "80.00",
            "currency": "BRL",
            "type": "debit",
            "frequency": "monthly",
            "start_date": (app_today() + timedelta(days=3)).isoformat(),
            "account_id": account_id,
            "auto_generate": False,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text


async def test_upcoming_transactions_leave_it_out_unless_named(client, world):
    """The dashboard's upcoming list and the month drill-down read projected
    rows; a recurring bill on a tracked account is not one of the viewer's."""
    from datetime import timedelta

    await _recurring(client, world["owner"], world["mine"], "Internet")
    await _recurring(client, world["owner"], world["hers"], "Gym")
    await _track_only(client, world["owner"], world["hers"])
    window = {
        "from": (app_today() + timedelta(days=1)).isoformat(),
        "to": (app_today() + timedelta(days=40)).isoformat(),
    }

    async def upcoming(headers: dict, **extra) -> set[str]:
        response = await client.get(
            "/api/dashboard/projected-transactions", params={**window, **extra}, headers=headers
        )
        assert response.status_code == 200, response.text
        return {row["description"] for row in response.json()}

    assert await upcoming(world["owner"]) == {"Internet"}
    # Its own page names it, and still shows what is coming.
    assert await upcoming(world["owner"], account_id=world["hers"]) == {"Gym"}
    assert await upcoming(world["partner"]) == {"Internet", "Gym"}


async def test_calendar_leaves_out_its_upcoming_bills(client, world):
    from datetime import timedelta

    await _recurring(client, world["owner"], world["hers"], "Gym")
    await _track_only(client, world["owner"], world["hers"])
    month = (app_today() + timedelta(days=3)).replace(day=1).isoformat()

    async def projected(headers: dict) -> set[str]:
        response = await client.get("/api/transactions/calendar", params={"month": month}, headers=headers)
        assert response.status_code == 200, response.text
        return {
            item["description"]
            for day in response.json()["days"]
            for item in day["items"]
            if item["kind"] == "projected"
        }

    assert "Gym" not in await projected(world["owner"])
    assert "Gym" in await projected(world["partner"])

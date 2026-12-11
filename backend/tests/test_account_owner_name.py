"""The first name of whoever created an account, sent with it so a shared
workspace can tell "Nubank (Ana)" from "Nubank (Bruno)".

Only sent when the workspace has more than one member: a workspace one
person uses reads as before.
"""
import uuid

import bcrypt
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember
from app.services.account_owner_service import first_name



async def _add_member(
    session: AsyncSession,
    client: AsyncClient,
    workspace: Workspace,
    *,
    email: str,
    display_name: str | None,
    role: str = "editor",
) -> dict:
    preferences: dict = {"currency_display": "BRL"}
    if display_name is not None:
        preferences["display_name"] = display_name
    user = User(
        id=uuid.uuid4(),
        email=email,
        hashed_password=bcrypt.hashpw(b"memberpass123", bcrypt.gensalt()).decode(),
        is_active=True,
        is_superuser=False,
        is_verified=True,
        preferences=preferences,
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


async def _create(client: AsyncClient, headers: dict, name: str) -> dict:
    response = await client.post(
        "/api/accounts",
        json={"name": name, "type": "checking", "balance": "0", "currency": "BRL"},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_first_name_takes_the_first_word_of_the_chosen_name():
    assert first_name("  Ana Maria Souza ", "ana@example.com") == "Ana"


def test_first_name_falls_back_to_the_email_local_part():
    assert first_name(None, "bruno.silva@example.com") == "bruno.silva"
    assert first_name("   ", "bruno@example.com") == "bruno"


def test_first_name_is_none_without_a_name_or_email():
    assert first_name(None, None) is None
    assert first_name(None, "@example.com") is None


async def test_single_member_workspace_sends_no_owner_name(
    client: AsyncClient, auth_headers: dict
):
    created = await _create(client, auth_headers, "Nubank")
    assert created["owner_name"] is None

    listed = (await client.get("/api/accounts", headers=auth_headers)).json()
    assert [a["owner_name"] for a in listed] == [None]

    one = (await client.get(f"/api/accounts/{created['id']}", headers=auth_headers)).json()
    assert one["owner_name"] is None


async def test_shared_workspace_names_each_accounts_creator(
    session: AsyncSession,
    client: AsyncClient,
    auth_headers: dict,
    test_workspace: Workspace,
):
    ana_headers = await _add_member(
        session, client, test_workspace, email="ana@example.com", display_name="Ana Souza"
    )
    mine = await _create(client, auth_headers, "Nubank")
    hers = await _create(client, ana_headers, "Nubank")

    # The create response already carries it.
    assert hers["owner_name"] == "Ana"

    listed = {
        a["id"]: a["owner_name"]
        for a in (await client.get("/api/accounts", headers=auth_headers)).json()
    }
    assert listed[hers["id"]] == "Ana"
    # The fixture user chose no name, so theirs comes from test@example.com.
    assert listed[mine["id"]] == "test"

    # Every member sees the same names.
    one = (await client.get(f"/api/accounts/{hers['id']}", headers=ana_headers)).json()
    assert one["owner_name"] == "Ana"


async def test_creator_without_a_chosen_name_is_named_by_email(
    session: AsyncSession,
    client: AsyncClient,
    test_workspace: Workspace,
    auth_headers: dict,
):
    bruno_headers = await _add_member(
        session, client, test_workspace, email="bruno@example.com", display_name=None
    )
    account = await _create(client, bruno_headers, "Itaú")
    one = (await client.get(f"/api/accounts/{account['id']}", headers=auth_headers)).json()
    assert one["owner_name"] == "bruno"

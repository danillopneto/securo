"""A person's own Pluggy client, used for their connections in every workspace (ADR F0003).

Two people share one workspace. Pluggy's free plan only lets a client hold its
owner's own banks, so each connection has to live under the client of the
person who made it, not the workspace's.
"""

import secrets
import uuid
from unittest.mock import patch

import httpx
import pytest
import pytest_asyncio
from pydantic import SecretStr
from sqlalchemy import select, update

from app.agents.services.crypto import _fernet
from app.core.config import get_settings
from app.models.bank_connection import BankConnection
from app.models.user import User
from app.models.user_provider_credential import UserProviderCredential
from app.models.workspace import WorkspaceMember
from app.providers import get_provider as real_get_provider
from app.providers.pluggy import PluggyProvider
from app.services import connection_service, pluggy_webhook_service, provider_settings
from app.services.provider_settings import (
    ProviderAccountChangeError,
    remove_user_credentials,
    resolve_settings,
    set_user_credentials,
    set_workspace_credentials,
)

URL = "/api/users/me/provider-credentials"
MINE = {"pluggy_client_id": "partner-client", "pluggy_client_secret": "partner-secret"}
WORKSPACE = {"pluggy_client_id": "workspace-client", "pluggy_client_secret": "workspace-secret"}


class Reached(Exception):
    """Stops a provider before it calls Pluggy."""


REAL_VERIFY = provider_settings.verify_account


@pytest.fixture(autouse=True)
def verified(monkeypatch):
    """Pluggy accepts every pair unless a test says otherwise: no test calls it."""
    checked: list[tuple[str, dict]] = []

    async def accept(provider, values):
        checked.append((provider, dict(values)))

    monkeypatch.setattr(provider_settings, "verify_account", accept)
    return checked


def pluggy_answers(monkeypatch, answer):
    """Pluggy's `/auth` answers with `answer`: a status code, or an exception to raise."""
    monkeypatch.setattr(provider_settings, "verify_account", REAL_VERIFY)

    async def auth(self):
        if isinstance(answer, Exception):
            raise answer
        request = httpx.Request("POST", "https://api.pluggy.ai/auth")
        response = httpx.Response(answer, request=request, json={"message": "echo partner-secret"})
        response.raise_for_status()
        return "api-key"

    monkeypatch.setattr(PluggyProvider, "_ensure_api_key", auth)


@pytest.fixture(autouse=True)
def instance_client(monkeypatch):
    monkeypatch.setattr(get_settings(), "secret_key", SecretStr(secrets.token_hex(32)))
    monkeypatch.setattr(get_settings(), "pluggy_client_id", "instance-client")
    monkeypatch.setattr(get_settings(), "pluggy_client_secret", SecretStr("instance-secret"))
    _fernet.cache_clear()
    yield
    _fernet.cache_clear()


@pytest.fixture
def built():
    """Client id of every Pluggy provider built, in order."""
    clients: list[str] = []

    def recording(name, settings=None):
        provider = real_get_provider(name, settings=settings)
        if isinstance(provider, PluggyProvider):
            clients.append(provider.settings.pluggy_client_id)
        return provider

    async def no_network(self):
        raise Reached

    with (
        patch.object(connection_service, "get_provider", recording),
        patch.object(pluggy_webhook_service, "get_provider", recording),
        patch.object(PluggyProvider, "_ensure_api_key", no_network),
    ):
        yield clients


@pytest_asyncio.fixture
async def partner(session, client, test_workspace):
    """A second person, an editor of the test workspace, signed in."""
    import bcrypt

    user = User(
        id=uuid.uuid4(),
        email="partner@example.com",
        hashed_password=bcrypt.hashpw(b"partnerpass123", bcrypt.gensalt()).decode(),
        is_active=True,
        is_verified=True,
    )
    session.add(user)
    await session.flush()
    session.add(
        WorkspaceMember(id=uuid.uuid4(), workspace_id=test_workspace.id, user_id=user.id, role="editor")
    )
    await session.commit()
    response = await client.post(
        "/api/auth/login",
        data={"username": "partner@example.com", "password": "partnerpass123"},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert response.status_code == 200
    headers = {
        "Authorization": f"Bearer {response.json()['access_token']}",
        "X-Workspace-Id": str(test_workspace.id),
    }
    return user.id, headers


def _connection(user_id, workspace_id, item: str) -> BankConnection:
    return BankConnection(
        user_id=user_id,
        workspace_id=workspace_id,
        provider="pluggy",
        external_id=item,
        institution_name="MeuPluggy",
        credentials={"item_id": item},
    )


@pytest_asyncio.fixture
async def shared_workspace(session, test_user, test_workspace, partner):
    """The workspace has a client; each person has one connection in it,
    the partner under their own client."""
    partner_id, _ = partner
    await set_workspace_credentials(session, "pluggy", test_workspace.id, dict(WORKSPACE))
    await set_user_credentials(session, "pluggy", partner_id, dict(MINE))
    owner_connection = _connection(test_user.id, test_workspace.id, "item-owner")
    partner_connection = _connection(partner_id, test_workspace.id, "item-partner")
    session.add_all([owner_connection, partner_connection])
    await session.commit()
    return owner_connection.id, partner_connection.id


# --- Resolution ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_person_client_wins_over_the_workspace_one_only_for_them(
    session, test_user, test_workspace, partner, shared_workspace
):
    partner_id, _ = partner
    assert (await resolve_settings(session, test_workspace.id)).pluggy_client_id == "workspace-client"
    assert (
        await resolve_settings(session, test_workspace.id, test_user.id)
    ).pluggy_client_id == "workspace-client"
    partner_settings = await resolve_settings(session, test_workspace.id, partner_id)
    assert partner_settings.pluggy_client_id == "partner-client"
    assert partner_settings.pluggy_client_secret.get_secret_value() == "partner-secret"


@pytest.mark.asyncio
async def test_an_unreadable_person_client_does_not_fall_back(
    session, test_workspace, partner, shared_workspace
):
    partner_id, _ = partner
    await session.execute(update(UserProviderCredential).values(value="not-a-token"))
    await session.commit()
    # Neither the workspace's nor the instance's client: their items aren't there.
    assert (await resolve_settings(session, test_workspace.id, partner_id)).pluggy_client_id == ""


# --- Every path builds the provider under the right person's client ------------


@pytest.mark.asyncio
async def test_a_new_connection_uses_the_client_of_whoever_connects(
    client, auth_headers, test_workspace, partner, shared_workspace, built
):
    _, partner_headers = partner
    owner_headers = {**auth_headers, "X-Workspace-Id": str(test_workspace.id)}

    await client.post("/api/connections/connect-token", headers=partner_headers, json={"provider": "pluggy"})
    await client.get("/api/connections/pluggy/institutions", headers=partner_headers)
    await client.post(
        "/api/connections/oauth/callback", headers=partner_headers, json={"code": "item-3", "provider": "pluggy"}
    )
    assert built and set(built) == {"partner-client"}

    built.clear()
    await client.post("/api/connections/connect-token", headers=owner_headers, json={"provider": "pluggy"})
    assert built == ["workspace-client"]


@pytest.mark.asyncio
async def test_an_existing_connection_uses_its_creator_client_whoever_acts(
    client, auth_headers, test_workspace, shared_workspace, built
):
    _, partner_connection = shared_workspace
    owner_headers = {**auth_headers, "X-Workspace-Id": str(test_workspace.id)}

    # The owner reconnects and syncs the partner's connection: still the partner's client.
    await client.post(f"/api/connections/{partner_connection}/reconnect-token", headers=owner_headers)
    await client.post(f"/api/connections/{partner_connection}/sync", headers=owner_headers)
    await client.post(
        "/api/connections/oauth/callback",
        headers=owner_headers,
        json={"code": "item-partner", "provider": "pluggy", "reconnect_connection_id": str(partner_connection)},
    )
    assert len(built) >= 3
    assert set(built) == {"partner-client"}


@pytest.mark.asyncio
async def test_sync_and_reauth_keep_each_connection_on_its_creator_client(
    session, test_user, test_workspace, shared_workspace, built
):
    owner_connection, partner_connection = shared_workspace
    user_id, workspace_id = test_user.id, test_workspace.id
    for connection_id in (owner_connection, partner_connection):
        with pytest.raises(Exception):
            await connection_service.sync_connection(session, connection_id, workspace_id, user_id)
        await session.rollback()
        with pytest.raises(Exception):
            await connection_service.get_reauth_url(session, connection_id, workspace_id, user_id)
        await session.rollback()
    assert built == ["workspace-client", "workspace-client", "partner-client", "partner-client"]


@pytest.mark.asyncio
async def test_webhook_status_refresh_uses_the_creator_client(session, shared_workspace, built):
    _, partner_connection = shared_workspace
    with pytest.raises(Reached):
        await pluggy_webhook_service.refresh_item_status(session, partner_connection, "item/deleted")
    assert built == ["partner-client"]


@pytest.mark.asyncio
async def test_picker_shows_pluggy_to_a_person_with_their_own_client(
    client, session, partner, monkeypatch
):
    monkeypatch.setattr(get_settings(), "pluggy_client_id", "")
    monkeypatch.setattr(get_settings(), "pluggy_client_secret", SecretStr(""))
    partner_id, partner_headers = partner

    async def pluggy_configured():
        response = await client.get("/api/connections/providers", headers=partner_headers)
        assert response.status_code == 200
        return next(p for p in response.json()["providers"] if p["name"] == "pluggy")["configured"]

    assert await pluggy_configured() is False
    await set_user_credentials(session, "pluggy", partner_id, dict(MINE))
    assert await pluggy_configured() is True


# --- Account changes that would strand connections -----------------------------


@pytest.mark.asyncio
async def test_a_person_with_connections_cannot_move_them_to_another_client(
    session, test_user, test_workspace
):
    # Connected under the workspace's client before having one of their own.
    await set_workspace_credentials(session, "pluggy", test_workspace.id, dict(WORKSPACE))
    session.add(_connection(test_user.id, test_workspace.id, "item-1"))
    await session.commit()
    user_id = test_user.id

    with pytest.raises(ProviderAccountChangeError):
        await set_user_credentials(session, "pluggy", user_id, dict(MINE))
    await session.rollback()

    # The same client as their own is no move: allowed, then it can be rotated.
    await set_user_credentials(session, "pluggy", user_id, dict(WORKSPACE))
    await set_user_credentials(
        session, "pluggy", user_id, {**WORKSPACE, "pluggy_client_secret": "rotated"}
    )
    # Removing it falls back to the same client, so that is allowed too.
    await remove_user_credentials(session, "pluggy", user_id)


@pytest.mark.asyncio
async def test_removing_a_person_client_with_connections_is_refused(
    session, test_workspace, partner, shared_workspace
):
    partner_id, workspace_id = partner[0], test_workspace.id
    with pytest.raises(ProviderAccountChangeError):
        await remove_user_credentials(session, "pluggy", partner_id)
    await session.rollback()
    assert (await resolve_settings(session, workspace_id, partner_id)).pluggy_client_id == "partner-client"


@pytest.mark.asyncio
async def test_an_unreadable_person_client_with_connections_stays_replaceable(
    session, partner, shared_workspace
):
    partner_id, _ = partner
    await session.execute(update(UserProviderCredential).values(value="not-a-token"))
    await session.commit()
    await set_user_credentials(session, "pluggy", partner_id, dict(MINE))


@pytest.mark.asyncio
async def test_connections_on_a_person_client_do_not_hold_the_workspace_or_instance_client(
    client, admin_auth_headers, session, test_workspace, partner
):
    partner_id, _ = partner
    await set_user_credentials(session, "pluggy", partner_id, dict(MINE))
    session.add(_connection(partner_id, test_workspace.id, "item-partner"))
    await session.commit()

    # Only the partner's connection is in the workspace, and it doesn't move.
    response = await client.patch(
        "/api/admin/provider-settings/pluggy",
        headers=admin_auth_headers,
        json={"values": {"pluggy_client_id": "other-instance-client", "pluggy_client_secret": "x"}},
    )
    assert response.status_code == 200
    response = await client.put(
        f"/api/admin/provider-settings/pluggy/workspaces/{test_workspace.id}",
        headers=admin_auth_headers,
        json={"values": dict(WORKSPACE)},
    )
    assert response.status_code == 204
    assert (await resolve_settings(session, test_workspace.id, partner_id)).pluggy_client_id == "partner-client"


@pytest.mark.asyncio
async def test_a_workspace_client_change_is_still_refused_for_connections_on_it(
    client, admin_auth_headers, session, test_workspace, shared_workspace
):
    # The owner's connection lives under the workspace client.
    response = await client.put(
        f"/api/admin/provider-settings/pluggy/workspaces/{test_workspace.id}",
        headers=admin_auth_headers,
        json={"values": {"pluggy_client_id": "another-client", "pluggy_client_secret": "x"}},
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "provider_account_change"


# --- Routes ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_routes_set_list_and_remove_without_ever_returning_a_secret(
    client, session, partner
):
    partner_id, headers = partner
    response = await client.get(URL, headers=headers)
    assert response.status_code == 200
    assert response.json() == [
        {
            "name": "pluggy",
            "fields": ["pluggy_client_id", "pluggy_client_secret"],
            "has_credentials": False,
            "invalid": False,
            "connections": 0,
            "can_store_secrets": True,
        }
    ]

    response = await client.put(f"{URL}/pluggy", headers=headers, json={"values": dict(MINE)})
    assert response.status_code == 204
    response = await client.get(URL, headers=headers)
    assert response.json()[0]["has_credentials"] is True
    assert "partner-secret" not in response.text
    assert "partner-client" not in response.text
    stored = (
        await session.scalars(
            select(UserProviderCredential.value).where(UserProviderCredential.user_id == partner_id)
        )
    ).all()
    assert len(stored) == 2
    assert all("partner" not in value for value in stored)  # encrypted

    assert (await client.delete(f"{URL}/pluggy", headers=headers)).status_code == 204
    assert (await client.get(URL, headers=headers)).json()[0]["has_credentials"] is False


@pytest.mark.asyncio
async def test_a_person_only_sees_their_own(client, session, auth_headers, partner):
    partner_id, _ = partner
    await set_user_credentials(session, "pluggy", partner_id, dict(MINE))
    response = await client.get(URL, headers=auth_headers)
    assert response.json()[0]["has_credentials"] is False


@pytest.mark.asyncio
async def test_invalid_values_are_refused_without_echoing_them(client, partner):
    _, headers = partner
    for body in (
        {"values": {"pluggy_client_id": "only-the-id"}},
        {"values": {"pluggy_client_id": "id", "pluggy_client_secret": "   "}},
        {"values": {**MINE, "extra": "leaked-secret"}},
        {"pluggy_client_secret": "leaked-secret"},
    ):
        response = await client.put(f"{URL}/pluggy", headers=headers, json=body)
        assert response.status_code == 400
        assert "leaked-secret" not in response.text
    response = await client.put(f"{URL}/enable_banking", headers=headers, json={"values": dict(MINE)})
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_a_person_client_with_connections_answers_409(client, partner, shared_workspace):
    _, headers = partner
    response = await client.put(
        f"{URL}/pluggy",
        headers=headers,
        json={"values": {"pluggy_client_id": "yet-another", "pluggy_client_secret": "x"}},
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "provider_account_change"


@pytest.mark.asyncio
async def test_a_weak_master_key_cannot_store_a_person_client(client, partner, monkeypatch):
    from app.services import provider_settings

    _, headers = partner
    # A weaker SECRET_KEY would also sign the session out; only storage is at stake here.
    monkeypatch.setattr(provider_settings, "can_store_secrets", lambda: False)
    response = await client.put(f"{URL}/pluggy", headers=headers, json={"values": dict(MINE)})
    assert response.status_code == 409
    assert "SECRET_KEY" in response.json()["detail"]
    assert "partner-secret" not in response.text


@pytest.mark.asyncio
async def test_managed_instance_refuses_person_client_writes(client, partner, monkeypatch):
    _, headers = partner
    monkeypatch.setattr(get_settings(), "managed_instance", True)
    response = await client.put(f"{URL}/pluggy", headers=headers, json={"values": dict(MINE)})
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "instance_managed"
    assert (await client.delete(f"{URL}/pluggy", headers=headers)).status_code == 403


@pytest.mark.asyncio
async def test_routes_need_a_signed_in_person(client):
    assert (await client.get(URL)).status_code == 401
    assert (await client.put(f"{URL}/pluggy", json={"values": dict(MINE)})).status_code == 401
    assert (await client.delete(f"{URL}/pluggy")).status_code == 401


# --- Checked with Pluggy before saving ------------------------------------------


@pytest.mark.asyncio
async def test_a_pair_is_checked_with_pluggy_before_it_is_saved(client, partner, verified):
    _, headers = partner
    padded = {key: f"  {value} " for key, value in MINE.items()}
    response = await client.put(f"{URL}/pluggy", headers=headers, json={"values": padded})
    assert response.status_code == 204
    # Checked as it will be stored: trimmed.
    assert verified == [("pluggy", dict(MINE))]


@pytest.mark.asyncio
async def test_a_pair_pluggy_refuses_is_not_saved(client, session, partner, monkeypatch):
    partner_id, headers = partner
    pluggy_answers(monkeypatch, 401)
    response = await client.put(f"{URL}/pluggy", headers=headers, json={"values": dict(MINE)})
    assert response.status_code == 400
    assert response.json()["detail"] == "provider_credentials_rejected"
    assert "partner-secret" not in response.text
    stored = await session.scalars(
        select(UserProviderCredential).where(UserProviderCredential.user_id == partner_id)
    )
    assert stored.all() == []


@pytest.mark.asyncio
async def test_a_replacement_pluggy_refuses_keeps_the_working_pair(
    client, session, test_workspace, partner, shared_workspace, monkeypatch
):
    partner_id, headers = partner
    workspace_id = test_workspace.id
    pluggy_answers(monkeypatch, 401)
    response = await client.put(
        f"{URL}/pluggy",
        headers=headers,
        json={"values": {**MINE, "pluggy_client_secret": "mistyped-secret"}},
    )
    assert response.status_code == 400
    settings = await resolve_settings(session, workspace_id, partner_id)
    assert settings.pluggy_client_secret.get_secret_value() == "partner-secret"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "answer", [503, httpx.ConnectError("no route to host")], ids=["pluggy-error", "network"]
)
async def test_nothing_is_saved_when_pluggy_cannot_be_asked(
    client, session, partner, monkeypatch, answer
):
    partner_id, headers = partner
    pluggy_answers(monkeypatch, answer)
    response = await client.put(f"{URL}/pluggy", headers=headers, json={"values": dict(MINE)})
    assert response.status_code == 502
    assert response.json()["detail"] == "provider_unreachable"
    assert "partner-secret" not in response.text
    stored = await session.scalars(
        select(UserProviderCredential).where(UserProviderCredential.user_id == partner_id)
    )
    assert stored.all() == []


@pytest.mark.asyncio
async def test_a_pair_pluggy_accepts_is_saved(client, session, test_workspace, partner, monkeypatch):
    partner_id, headers = partner
    workspace_id = test_workspace.id
    pluggy_answers(monkeypatch, 200)
    response = await client.put(f"{URL}/pluggy", headers=headers, json={"values": dict(MINE)})
    assert response.status_code == 204
    assert (await resolve_settings(session, workspace_id, partner_id)).pluggy_client_id == "partner-client"


@pytest.mark.asyncio
async def test_pluggy_tells_refused_credentials_from_a_failure(monkeypatch):
    settings = get_settings().model_copy(deep=True)
    provider = PluggyProvider(settings=settings)
    pluggy_answers(monkeypatch, 401)
    assert await provider.verify_credentials() is False
    pluggy_answers(monkeypatch, 200)
    assert await provider.verify_credentials() is True
    pluggy_answers(monkeypatch, 500)
    with pytest.raises(httpx.HTTPStatusError):
        await provider.verify_credentials()

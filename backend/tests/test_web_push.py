"""Web Push to installed apps (ADR F0018).

The suite runs with WEB_PUSH_ENABLED (conftest), so the routes are mounted and
the channel registered. Nothing leaves the process: the one blocking call to
the push service, `_post`, is replaced in every test that would send.
"""
import base64
import json
import os
import uuid
from datetime import datetime, timezone

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.bank_connection import BankConnection
from app.models.notification import Notification, NotificationDelivery
from app.models.push_subscription import PushSubscription
from app.models.user import User
from app.models.workspace import Workspace
from app.services import notification_channels as channels
from app.services import notification_service, web_push_service
from app.services.push_text import language, render

APPLE = "https://web.push.apple.com/QGuQyavXut"


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _keys() -> dict[str, str]:
    point = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    return {"p256dh": _b64(point), "auth": _b64(os.urandom(16))}


def _device(endpoint: str = APPLE, locale: str | None = "pt-BR") -> dict:
    return {"endpoint": endpoint, "keys": _keys(), "locale": locale}


class Service:
    """Stands in for the push services: records each payload by endpoint."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, dict]] = []
        self.answers: dict[str, Exception] = {}

    def __call__(self, row: PushSubscription, payload: str) -> None:
        if row.endpoint in self.answers:
            raise self.answers[row.endpoint]
        self.sent.append((row.endpoint, json.loads(payload)))


@pytest.fixture
def service(monkeypatch) -> Service:
    fake = Service()
    monkeypatch.setattr(web_push_service, "_post", fake)
    return fake


# --- What a push says ---------------------------------------------------------


def test_any_portuguese_reads_brazilian_and_the_rest_english():
    assert [language(x) for x in ("pt-BR", "pt-PT", "pt", "en", "es", None)] == [
        "pt-BR", "pt-BR", "pt-BR", "en", "en", "en",
    ]


def test_a_connection_that_stopped_syncing_names_it_and_opens_accounts():
    text = render("connection_error", {"name": "Itaú", "code": "consent_expired"}, "pt-BR", "Meu Bolso")
    assert (text.title, text.url) == ("Itaú parou de sincronizar", "/accounts")
    plugin = render("connection_error", {"name": "X", "code": "rate_limited", "plugin_id": "demo"}, "en", "S")
    assert (plugin.body, plugin.url) == ("The bank keeps reaching its daily limit.", "/plugins/demo")


def test_money_and_dates_follow_the_language():
    data = {"name": "Mercado", "threshold": 80, "actual": "1234.5", "budget": "1500", "currency": "BRL"}
    pt = render("budget_threshold", data, "pt-BR", "Meu Bolso")
    assert (pt.title, pt.body) == ("Mercado: 82% do orçamento usado", "R$ 1.234,50 de R$ 1.500,00")
    en = render("budget_threshold", {**data, "currency": "USD", "threshold": 100}, "en", "Securo")
    assert (en.title, en.body) == ("Mercado: budget used up", "$1,234.50 of $1,500.00")
    recurring = render("recurring_failed", {"name": "Aluguel", "date": "2027-01-05"}, "pt-BR", "Meu Bolso")
    assert recurring.body == "Vencia em 05/01/2027. Confira a conta e as configurações."
    assert render("recurring_failed", {"name": "Rent", "date": "2027-01-05"}, "en", "S").body.startswith(
        "It was due on Jan 5, 2027."
    )


def test_the_instance_name_is_said_where_the_app_names_itself():
    text = render("reconciliation_pending", {"count": 3}, "pt-BR", "Meu Bolso")
    assert text.title == "Correspondências para revisar: 3"
    assert "Meu Bolso" in text.body and "Securo" not in text.body


def test_a_kind_without_words_or_with_odd_facts_still_says_something():
    assert render("from_the_future", {}, "pt-BR", "S").title == "Você tem uma nova notificação"
    assert render("budget_threshold", {"name": "X"}, "en", "S").url == "/notifications"


# --- Which devices are accepted -----------------------------------------------


@pytest.mark.parametrize(
    "endpoint",
    [
        APPLE,
        "https://fcm.googleapis.com/fcm/send/abc",
        "https://updates.push.services.mozilla.com/wpush/v2/abc",
        "https://wns2-par02p.notify.windows.com/w/?token=abc",
    ],
)
def test_the_browsers_push_services_are_accepted(endpoint: str):
    keys = _keys()
    web_push_service.check_subscription(endpoint, keys["p256dh"], keys["auth"])


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://web.push.apple.com/x",
        "https://evil.example/web.push.apple.com",
        "https://push.apple.com.evil.example/x",
        "https://user@web.push.apple.com/x",
        "https://web.push.apple.com:8443/x",
        "https://169.254.169.254/latest",
        "https://localhost/x",
    ],
)
def test_any_other_address_is_refused_so_the_server_posts_nowhere_else(endpoint: str):
    keys = _keys()
    with pytest.raises(web_push_service.InvalidSubscription):
        web_push_service.check_subscription(endpoint, keys["p256dh"], keys["auth"])


def test_keys_that_are_not_a_devices_are_refused():
    with pytest.raises(web_push_service.InvalidSubscription):
        web_push_service.check_subscription(APPLE, _b64(b"short"), _keys()["auth"])
    with pytest.raises(web_push_service.InvalidSubscription):
        web_push_service.check_subscription(APPLE, _keys()["p256dh"], _b64(os.urandom(8)))


# --- The routes ---------------------------------------------------------------


async def test_the_key_is_the_instances_public_point(client: AsyncClient, auth_headers: dict):
    response = await client.get("/api/push/key", headers=auth_headers)
    assert response.status_code == 200
    raw = base64.urlsafe_b64decode(response.json()["public_key"] + "==")
    assert len(raw) == 65 and raw[0] == 4


async def test_a_device_is_added_listed_and_removed(
    client: AsyncClient, auth_headers: dict, session: AsyncSession, test_user: User
):
    added = await client.post("/api/push/devices", json=_device(), headers=auth_headers)
    assert added.status_code == 201, added.text
    [listed] = (await client.get("/api/push/devices", headers=auth_headers)).json()
    assert listed["id"] == added.json()["id"] and listed["endpoint"] == APPLE
    row = await session.scalar(select(PushSubscription))
    assert row is not None and (row.user_id, row.locale) == (test_user.id, "pt-BR")
    assert (await client.delete(f"/api/push/devices/{listed['id']}", headers=auth_headers)).status_code == 204
    assert (await client.get("/api/push/devices", headers=auth_headers)).json() == []


async def test_the_same_device_again_is_one_row_and_follows_who_turned_it_on(
    client: AsyncClient, auth_headers: dict, viewer_auth_headers: dict, session: AsyncSession
):
    await client.post("/api/push/devices", json=_device(), headers=auth_headers)
    again = await client.post("/api/push/devices", json=_device(locale="en"), headers=viewer_auth_headers)
    assert again.status_code == 201
    rows = list(await session.scalars(select(PushSubscription).execution_options(populate_existing=True)))
    assert len(rows) == 1 and rows[0].locale == "en"
    assert (await client.get("/api/push/devices", headers=auth_headers)).json() == []


async def test_nobody_removes_another_persons_device(
    client: AsyncClient, auth_headers: dict, viewer_auth_headers: dict
):
    added = (await client.post("/api/push/devices", json=_device(), headers=auth_headers)).json()
    response = await client.delete(f"/api/push/devices/{added['id']}", headers=viewer_auth_headers)
    assert response.status_code == 404
    assert len((await client.get("/api/push/devices", headers=auth_headers)).json()) == 1


async def test_an_address_outside_the_push_services_is_refused(client: AsyncClient, auth_headers: dict):
    response = await client.post(
        "/api/push/devices", json=_device("https://attacker.example/x"), headers=auth_headers
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "push_endpoint"


async def test_one_person_has_a_bounded_number_of_devices(client: AsyncClient, auth_headers: dict):
    for n in range(web_push_service.MAX_DEVICES):
        await client.post("/api/push/devices", json=_device(f"{APPLE}{n}"), headers=auth_headers)
    response = await client.post("/api/push/devices", json=_device(f"{APPLE}x"), headers=auth_headers)
    assert response.status_code == 422 and response.json()["detail"]["code"] == "push_too_many"


async def test_a_test_push_reaches_each_device_in_its_language(
    client: AsyncClient, auth_headers: dict, service: Service
):
    await client.post("/api/push/devices", json=_device(f"{APPLE}1", "pt-BR"), headers=auth_headers)
    await client.post("/api/push/devices", json=_device(f"{APPLE}2", "en"), headers=auth_headers)
    response = await client.post("/api/push/test", headers=auth_headers)
    assert response.json() == {"sent": 2}
    titles = {endpoint: payload["title"] for endpoint, payload in service.sent}
    assert titles == {f"{APPLE}1": "Notificações ativadas", f"{APPLE}2": "Notifications are on"}


async def test_a_push_carries_the_instances_logo_when_one_is_set(
    client: AsyncClient, auth_headers: dict, service: Service, monkeypatch
):
    from app.services import branding_service

    await client.post("/api/push/devices", json=_device(), headers=auth_headers)
    await client.post("/api/push/test", headers=auth_headers)
    monkeypatch.setattr(branding_service, "icon_url", lambda size: f"/api/branding/icon/{size}?v=abc")
    await client.post("/api/push/test", headers=auth_headers)
    # No logo leaves the service worker's default; a logo is sent at 192 px.
    assert [payload["icon"] for _, payload in service.sent] == [None, "/api/branding/icon/192?v=abc"]


async def test_a_test_push_the_service_refused_says_so(
    client: AsyncClient, auth_headers: dict, service: Service
):
    await client.post("/api/push/devices", json=_device(), headers=auth_headers)
    service.answers[APPLE] = RuntimeError("push service answered 500")
    response = await client.post("/api/push/test", headers=auth_headers)
    assert response.status_code == 502 and "500" not in response.text


# --- The channel --------------------------------------------------------------


async def _break(session: AsyncSession, workspace: Workspace, connection: BankConnection) -> Notification:
    connection.settings = {
        "last_sync_failure": {
            "code": "consent_expired", "at": datetime.now(timezone.utc).isoformat(), "detail": None,
        }
    }
    await session.commit()
    await notification_service.evaluate_workspace(session, workspace.id)
    row = await session.scalar(select(Notification).where(Notification.kind == "connection_error"))
    assert row is not None
    return row


async def test_the_phone_switch_shows_once_a_device_is_on(
    client: AsyncClient, auth_headers: dict
):
    before = (await client.get("/api/notifications/preferences", headers=auth_headers)).json()
    assert all(set(row["channels"]) == {"in_app"} for row in before)
    await client.post("/api/push/devices", json=_device(), headers=auth_headers)
    after = (await client.get("/api/notifications/preferences", headers=auth_headers)).json()
    # Off until asked for, as every channel outside the app (ADR 0041).
    assert all(row["channels"] == {"in_app": True, "web_push": False} for row in after)


async def test_a_notification_asked_for_on_the_phone_is_pushed(
    client: AsyncClient,
    auth_headers: dict,
    session: AsyncSession,
    test_workspace: Workspace,
    test_connection: BankConnection,
    service: Service,
):
    await client.post("/api/push/devices", json=_device(), headers=auth_headers)
    put = await client.put(
        "/api/notifications/preferences/connection_error/web_push", json={"enabled": True}, headers=auth_headers
    )
    assert put.status_code == 204
    await _break(session, test_workspace, test_connection)
    assert await channels.deliver(session) == 1
    [(endpoint, payload)] = service.sent
    assert endpoint == APPLE and payload["url"] == "/accounts"
    assert payload["title"].endswith("parou de sincronizar") and payload["tag"].startswith("connection_error:")


async def test_a_device_the_service_forgot_is_removed(
    client: AsyncClient,
    auth_headers: dict,
    session: AsyncSession,
    test_user: User,
    test_workspace: Workspace,
    test_connection: BankConnection,
    service: Service,
):
    await client.post("/api/push/devices", json=_device(f"{APPLE}1"), headers=auth_headers)
    await client.post("/api/push/devices", json=_device(f"{APPLE}2"), headers=auth_headers)
    await channels.set_preference(session, test_workspace.id, test_user.id, "connection_error", "web_push", enabled=True)
    service.answers[f"{APPLE}1"] = web_push_service.Gone()
    await _break(session, test_workspace, test_connection)
    assert await channels.deliver(session) == 1
    endpoints = list(await session.scalars(select(PushSubscription.endpoint)))
    assert endpoints == [f"{APPLE}2"]


async def test_no_device_left_gives_the_delivery_up(
    client: AsyncClient,
    auth_headers: dict,
    session: AsyncSession,
    test_user: User,
    test_workspace: Workspace,
    test_connection: BankConnection,
    service: Service,
):
    await client.post("/api/push/devices", json=_device(), headers=auth_headers)
    await channels.set_preference(session, test_workspace.id, test_user.id, "connection_error", "web_push", enabled=True)
    service.answers[APPLE] = web_push_service.Gone()
    await _break(session, test_workspace, test_connection)
    assert await channels.deliver(session) == 0
    delivery = await session.scalar(
        select(NotificationDelivery).execution_options(populate_existing=True)
    )
    assert delivery is not None and (delivery.status, delivery.error) == ("failed", "no_device")


async def test_a_passing_failure_is_tried_again(
    client: AsyncClient,
    auth_headers: dict,
    session: AsyncSession,
    test_user: User,
    test_workspace: Workspace,
    test_connection: BankConnection,
    service: Service,
):
    await client.post("/api/push/devices", json=_device(), headers=auth_headers)
    await channels.set_preference(session, test_workspace.id, test_user.id, "connection_error", "web_push", enabled=True)
    service.answers[APPLE] = RuntimeError("push service answered 503")
    await _break(session, test_workspace, test_connection)
    assert await channels.deliver(session) == 0
    delivery = await session.scalar(
        select(NotificationDelivery).execution_options(populate_existing=True)
    )
    assert delivery is not None and (delivery.status, delivery.attempts) == ("pending", 1)
    assert len(list(await session.scalars(select(PushSubscription)))) == 1


async def test_someone_with_no_device_gets_nothing_queued(
    session: AsyncSession, test_user: User, test_workspace: Workspace, test_connection: BankConnection
):
    await channels.set_preference(session, test_workspace.id, test_user.id, "connection_error", "web_push", enabled=True)
    await _break(session, test_workspace, test_connection)
    assert list(await session.scalars(select(NotificationDelivery))) == []


async def test_the_routes_are_about_the_caller_alone(client: AsyncClient):
    for method, path in (("get", "/api/push/key"), ("get", "/api/push/devices"), ("post", "/api/push/test")):
        assert (await getattr(client, method)(path)).status_code == 401
    response = await client.delete(f"/api/push/devices/{uuid.uuid4()}")
    assert response.status_code == 401


def test_a_made_key_is_one_the_service_loads():
    from py_vapid import Vapid02

    from app.services.web_push_key import new_key

    key = new_key()
    assert len(base64.urlsafe_b64decode(key + "=")) == 32
    assert Vapid02.from_string(key).public_key is not None

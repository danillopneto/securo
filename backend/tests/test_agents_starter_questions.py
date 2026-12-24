"""The questions an agent offers in an empty chat (ADR F0041)."""
import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


async def _create(client: AsyncClient, headers: dict, extra: dict):
    return await client.post("/api/agents", json={"name": "Investments", "extra": extra}, headers=headers)


async def test_questions_are_kept_and_changed(client: AsyncClient, auth_headers: dict):
    r = await _create(client, auth_headers, {"starter_questions": ["quanto tenho investido?"], "other": 1})
    assert r.status_code == 201, r.text
    url = f"/api/agents/{r.json()['id']}"
    assert r.json()["extra"] == {"starter_questions": ["quanto tenho investido?"], "other": 1}

    r = await client.patch(url, json={"extra": {"starter_questions": ["a?", "b?"]}}, headers=auth_headers)
    assert r.status_code == 200, r.text
    # A change that says nothing about them leaves them alone.
    r = await client.patch(url, json={"name": "Renamed"}, headers=auth_headers)
    assert r.json()["extra"] == {"starter_questions": ["a?", "b?"]}

    r = await client.patch(url, json={"extra": {}}, headers=auth_headers)
    assert r.json()["extra"] == {}


@pytest.mark.parametrize("questions", [
    "not a list", ["q?"] * 6, [""], ["   "], [1], [None], ["x" * 201],
])
async def test_what_the_chat_cannot_show_is_refused(client: AsyncClient, auth_headers: dict, questions):
    r = await _create(client, auth_headers, {"starter_questions": questions})
    assert r.status_code == 422, r.text

    created = await _create(client, auth_headers, {"starter_questions": ["kept?"]})
    url = f"/api/agents/{created.json()['id']}"
    r = await client.patch(url, json={"extra": {"starter_questions": questions}}, headers=auth_headers)
    assert r.status_code == 422, r.text
    assert (await client.get(url, headers=auth_headers)).json()["extra"] == {"starter_questions": ["kept?"]}


async def test_a_viewer_cannot_change_them(client: AsyncClient, auth_headers: dict, viewer_auth_headers: dict):
    created = await _create(client, auth_headers, {"starter_questions": ["kept?"]})
    r = await client.patch(
        f"/api/agents/{created.json()['id']}", json={"extra": {}}, headers=viewer_auth_headers,
    )
    assert r.status_code in (403, 404)

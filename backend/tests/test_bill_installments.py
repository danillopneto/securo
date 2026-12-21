"""A recurring bill's installments: which one is due, of how many (ADR F0019)."""

from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.recurring_transaction import RecurringTransaction
from app.models.user import User
from app.models.workspace import Workspace
from app.services import bill_service

TODAY = date(2026, 3, 15)


@pytest.fixture(autouse=True)
def _today(monkeypatch):
    async def today(session, workspace_id):
        return TODAY

    monkeypatch.setattr(bill_service, "workspace_today", today)


async def _recurring(
    session: AsyncSession, workspace: Workspace, user: User, account: Account
) -> RecurringTransaction:
    rec = RecurringTransaction(
        user_id=user.id,
        workspace_id=workspace.id,
        account_id=account.id,
        description="Lava e seca",
        amount=Decimal("348.25"),
        currency="BRL",
        type="credit",
        frequency="monthly",
        day_of_month=10,
        start_date=date(2026, 1, 10),
        next_occurrence=date(2026, 4, 10),
        auto_generate=False,
    )
    session.add(rec)
    await session.commit()
    await session.refresh(rec)
    return rec


async def _numbers(client: AsyncClient, headers: dict, month: str) -> dict[str, tuple]:
    response = await client.get("/api/bills", params={"month": f"{month}-01"}, headers=headers)
    assert response.status_code == 200, response.text
    return {
        item["due_date"]: (item["installment_number"], item["installment_total"])
        for item in response.json()["items"]
    }


async def _set(client: AsyncClient, headers: dict, rec: RecurringTransaction, installment) -> None:
    response = await client.put(
        f"/api/bills/recurring/{rec.id}", json={"installment": installment}, headers=headers
    )
    assert response.status_code == 204, response.text


async def _end(session: AsyncSession, rec: RecurringTransaction):
    await session.refresh(rec)
    return rec.end_date


async def test_one_named_installment_numbers_every_month_and_ends_the_series(
    client, auth_headers, session, test_workspace, test_user, test_account
):
    rec = await _recurring(session, test_workspace, test_user, test_account)
    await _set(client, auth_headers, rec, {"due_date": "2026-03-10", "number": 3, "total": 12})

    march = await _numbers(client, auth_headers, "2026-03")
    # The current month also lists the two before it, still owed.
    assert march == {"2026-01-10": (1, 12), "2026-02-10": (2, 12), "2026-03-10": (3, 12)}
    assert await _numbers(client, auth_headers, "2026-04") == {"2026-04-10": (4, 12)}
    assert await _end(session, rec) == date(2026, 12, 10)
    assert await _numbers(client, auth_headers, "2026-12") == {"2026-12-10": (12, 12)}
    assert await _numbers(client, auth_headers, "2027-01") == {}


async def test_a_series_already_under_way_counts_back_from_the_named_one(
    client, auth_headers, session, test_workspace, test_user, test_account
):
    rec = await _recurring(session, test_workspace, test_user, test_account)
    await _set(client, auth_headers, rec, {"due_date": "2026-03-10", "number": 37, "total": 350})
    assert (await _numbers(client, auth_headers, "2026-03"))["2026-01-10"] == (35, 350)
    assert await _end(session, rec) == date(2052, 4, 10)


async def test_a_skipped_month_takes_no_number_and_moves_the_end(
    client, auth_headers, session, test_workspace, test_user, test_account
):
    rec = await _recurring(session, test_workspace, test_user, test_account)
    await _set(client, auth_headers, rec, {"due_date": "2026-03-10", "number": 3, "total": 12})
    skip = {"recurring_id": str(rec.id), "due_date": "2026-04-10"}
    assert (await client.post("/api/bills/skips", json=skip, headers=auth_headers)).status_code == 204

    assert await _numbers(client, auth_headers, "2026-04") == {"2026-04-10": (None, None)}
    assert await _numbers(client, auth_headers, "2026-05") == {"2026-05-10": (4, 12)}
    assert await _end(session, rec) == date(2027, 1, 10)

    response = await client.delete(f"/api/bills/skips/{rec.id}/2026-04-10", headers=auth_headers)
    assert response.status_code == 204
    assert await _numbers(client, auth_headers, "2026-04") == {"2026-04-10": (4, 12)}
    assert await _end(session, rec) == date(2026, 12, 10)


async def test_without_a_total_the_numbers_go_on_and_the_end_is_left_alone(
    client, auth_headers, session, test_workspace, test_user, test_account
):
    rec = await _recurring(session, test_workspace, test_user, test_account)
    await _set(client, auth_headers, rec, {"due_date": "2026-01-10", "number": 1})
    assert await _numbers(client, auth_headers, "2027-01") == {"2027-01-10": (13, None)}
    assert await _end(session, rec) is None


async def test_clearing_the_numbers_keeps_the_end_date(
    client, auth_headers, session, test_workspace, test_user, test_account
):
    rec = await _recurring(session, test_workspace, test_user, test_account)
    await _set(client, auth_headers, rec, {"due_date": "2026-03-10", "number": 3, "total": 12})
    await _set(client, auth_headers, rec, None)
    assert await _numbers(client, auth_headers, "2026-04") == {"2026-04-10": (None, None)}
    assert await _end(session, rec) == date(2026, 12, 10)


async def test_a_number_past_its_end_is_not_shown(
    client, auth_headers, session, test_workspace, test_user, test_account
):
    rec = await _recurring(session, test_workspace, test_user, test_account)
    await _set(client, auth_headers, rec, {"due_date": "2026-02-10", "number": 12, "total": 12})
    # The definition's end moved later on the recurring screen.
    await session.refresh(rec)
    assert rec.end_date == date(2026, 2, 10)
    rec.end_date = None
    await session.commit()
    assert await _numbers(client, auth_headers, "2026-03") == {
        "2026-01-10": (11, 12), "2026-02-10": (12, 12), "2026-03-10": (None, None),
    }


async def test_what_cannot_be_numbered_is_refused(
    client, auth_headers, session, test_workspace, test_user, test_account
):
    rec = await _recurring(session, test_workspace, test_user, test_account)
    path = f"/api/bills/recurring/{rec.id}"
    response = await client.put(
        path, json={"installment": {"due_date": "2026-03-10", "number": 13, "total": 12}}, headers=auth_headers
    )
    assert response.status_code == 422
    response = await client.put(
        path, json={"installment": {"due_date": "2026-03-11", "number": 1}}, headers=auth_headers
    )
    assert response.status_code == 422 and response.json()["detail"] == "bill_not_an_occurrence"
    skip = {"recurring_id": str(rec.id), "due_date": "2026-03-10"}
    assert (await client.post("/api/bills/skips", json=skip, headers=auth_headers)).status_code == 204
    response = await client.put(
        path, json={"installment": {"due_date": "2026-03-10", "number": 1}}, headers=auth_headers
    )
    assert response.status_code == 422 and response.json()["detail"] == "bill_installment_skipped"


async def test_a_viewer_cannot_number_a_series(
    client, viewer_auth_headers, session, test_workspace, test_user, test_account
):
    rec = await _recurring(session, test_workspace, test_user, test_account)
    response = await client.put(
        f"/api/bills/recurring/{rec.id}",
        json={"installment": {"due_date": "2026-03-10", "number": 1}},
        headers=viewer_auth_headers,
    )
    assert response.status_code == 403

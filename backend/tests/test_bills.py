"""Bills to pay and to receive (ADR F0019)."""

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.notification import Notification
from app.models.payee import Payee
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.models.user import User
from app.models.workspace import Workspace
from app.services import bill_service, low_balance_service, notification_service
from app.services.push_text import render

TODAY = date(2026, 3, 15)


@pytest.fixture(autouse=True)
def _today(monkeypatch):
    async def today(session, workspace_id):
        return TODAY

    monkeypatch.setattr(bill_service, "workspace_today", today)


async def _recurring(
    session: AsyncSession, workspace: Workspace, user: User, account: Account, **values
) -> RecurringTransaction:
    rec = RecurringTransaction(
        user_id=user.id,
        workspace_id=workspace.id,
        account_id=account.id,
        description=values.pop("description", "Aluguel"),
        amount=values.pop("amount", Decimal("100.00")),
        currency="BRL",
        type=values.pop("type", "debit"),
        frequency="monthly",
        day_of_month=10,
        start_date=date(2026, 1, 10),
        next_occurrence=date(2026, 4, 10),
        auto_generate=False,
        **values,
    )
    session.add(rec)
    await session.commit()
    await session.refresh(rec)
    return rec


async def _payee(session: AsyncSession, workspace: Workspace, name: str) -> Payee:
    payee = Payee(workspace_id=workspace.id, name=name)
    session.add(payee)
    await session.commit()
    return payee


async def _transaction(
    session: AsyncSession, workspace: Workspace, user: User, account: Account, **values
) -> Transaction:
    row = Transaction(
        user_id=user.id,
        workspace_id=workspace.id,
        account_id=account.id,
        description=values.pop("description", "PIX ENVIADO"),
        amount=values.pop("amount", Decimal("150.00")),
        date=values.pop("date", date(2026, 3, 12)),
        type=values.pop("type", "debit"),
        source=values.pop("source", "sync"),
        currency="BRL",
        created_at=values.pop("created_at", datetime.now(timezone.utc)),
        **values,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


async def _one_off(client: AsyncClient, headers: dict, **values) -> str:
    body = {
        "description": "Conserto do carro",
        "direction": "pay",
        "amount": "50.00",
        "currency": "BRL",
        "due_date": "2026-03-20",
        **values,
    }
    response = await client.post("/api/bills", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _bills(client: AsyncClient, headers: dict, **params) -> dict:
    response = await client.get("/api/bills", params={"month": "2026-03-01", **params}, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _item(listing: dict, key: str) -> dict:
    return next(item for item in listing["items"] if item["key"] == key)


async def test_the_month_lists_occurrences_one_offs_and_what_is_still_owed(
    client, auth_headers, session, test_workspace, test_user, test_account
):
    rec = await _recurring(session, test_workspace, test_user, test_account)
    shop = await _payee(session, test_workspace, "Oficina")
    bill_id = await _one_off(client, auth_headers, payee_id=str(shop.id))
    listing = await _bills(client, auth_headers)
    keys = [item["key"] for item in listing["items"]]
    # Overdue first, oldest first; then the month by due date.
    assert keys == [
        f"r:{rec.id}:2026-01-10", f"r:{rec.id}:2026-02-10", f"r:{rec.id}:2026-03-10", f"b:{bill_id}",
    ]
    march = _item(listing, f"r:{rec.id}:2026-03-10")
    assert (march["status"], march["overdue"], march["direction"]) == ("open", True, "pay")
    one_off = _item(listing, f"b:{bill_id}")
    assert (one_off["overdue"], one_off["payee_id"], one_off["payee_name"]) == (False, str(shop.id), "Oficina")
    assert listing["overdue_count"] == 3
    # Totals are the month's own: overdue ones from before are left out.
    assert listing["totals"] == [
        {"currency": "BRL", "to_pay": "150.00", "paid": "0", "to_receive": "0", "received": "0"}
    ]


async def test_a_past_month_shows_only_its_own_bills(
    client, auth_headers, session, test_workspace, test_user, test_account
):
    rec = await _recurring(session, test_workspace, test_user, test_account)
    listing = await _bills(client, auth_headers, month="2026-02-01")
    assert [item["key"] for item in listing["items"]] == [f"r:{rec.id}:2026-02-10"]


async def test_a_paid_charge_the_recurring_matching_linked_pays_the_occurrence_whatever_its_amount(
    client, auth_headers, session, test_workspace, test_user, test_account
):
    rec = await _recurring(session, test_workspace, test_user, test_account)
    charge = await _transaction(
        session, test_workspace, test_user, test_account,
        amount=Decimal("97.40"), date=date(2026, 3, 11), recurring_transaction_id=rec.id,
    )
    # A placeholder the definition generated is not money that moved.
    await _transaction(
        session, test_workspace, test_user, test_account,
        amount=Decimal("100.00"), date=date(2026, 2, 10), source="recurring",
        recurring_transaction_id=rec.id,
    )
    listing = await _bills(client, auth_headers)
    march = _item(listing, f"r:{rec.id}:2026-03-10")
    assert (march["status"], march["remaining"], march["paid_amount"]) == ("paid", "0", "97.40")
    assert march["payments"] == [
        {
            "id": None, "amount": "97.40", "paid_on": "2026-03-11", "transaction_id": str(charge.id),
            "transaction_description": "PIX ENVIADO", "automatic": True, "scheduled": False,
        }
    ]
    assert _item(listing, f"r:{rec.id}:2026-02-10")["status"] == "open"


async def test_a_debit_the_bank_scheduled_for_later_leaves_the_occurrence_scheduled_not_paid(
    client, auth_headers, session, test_workspace, test_user, test_account, monkeypatch
):
    async def before_the_due_date(session, workspace_id):
        return date(2026, 3, 8)

    monkeypatch.setattr(bill_service, "workspace_today", before_the_due_date)
    rec = await _recurring(session, test_workspace, test_user, test_account)
    # The bank reports a debit it will carry out on the 11th as pending.
    charge = await _transaction(
        session, test_workspace, test_user, test_account,
        amount=Decimal("100.00"), date=date(2026, 3, 11), status="pending",
        recurring_transaction_id=rec.id, is_paid=True,
    )
    listing = await _bills(client, auth_headers)
    march = _item(listing, f"r:{rec.id}:2026-03-10")
    assert (march["status"], march["overdue"], march["remaining"], march["paid_amount"]) == (
        "scheduled", False, "0", "0"
    )
    assert march["payments"][0]["scheduled"] is True
    # Still to pay in the month's totals, and nothing to offer paying again.
    assert listing["totals"][0]["to_pay"] == "100.00" and listing["totals"][0]["paid"] == "0"

    # Once the bank posts it, the occurrence is paid.
    charge.status = "posted"
    await session.commit()
    march = _item(await _bills(client, auth_headers), f"r:{rec.id}:2026-03-10")
    assert march["status"] == "paid" and march["payments"][0]["scheduled"] is False


async def test_a_pending_debit_that_arrived_after_its_day_counts_as_paid(
    client, auth_headers, session, test_workspace, test_user, test_account
):
    rec = await _recurring(session, test_workspace, test_user, test_account)
    await _transaction(
        session, test_workspace, test_user, test_account,
        amount=Decimal("100.00"), date=date(2026, 3, 11), status="pending",
        recurring_transaction_id=rec.id, is_paid=True,
    )
    march = _item(await _bills(client, auth_headers), f"r:{rec.id}:2026-03-10")
    assert march["status"] == "paid"


@pytest.mark.parametrize("day", [TODAY, date(2026, 3, 11)], ids=["on its day", "days late"])
async def test_a_debit_announced_before_its_day_stays_scheduled_until_the_bank_posts_it(
    client, auth_headers, session, test_workspace, test_user, test_account, day
):
    rec = await _recurring(session, test_workspace, test_user, test_account)
    charge = await _transaction(
        session, test_workspace, test_user, test_account,
        amount=Decimal("100.00"), date=day, status="pending", recurring_transaction_id=rec.id,
        is_paid=True, created_at=datetime(2026, 3, 5, 12, tzinfo=timezone.utc),
    )
    listing = await _bills(client, auth_headers)
    march = _item(listing, f"r:{rec.id}:2026-03-10")
    assert (march["status"], march["overdue"], march["paid_amount"]) == ("scheduled", False, "0")
    assert listing["totals"][0]["paid"] == "0"

    charge.status = "posted"
    await session.commit()
    assert _item(await _bills(client, auth_headers), f"r:{rec.id}:2026-03-10")["status"] == "paid"


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ({}, True),
        ({"day": date(2026, 3, 16), "account_type": "credit_card", "created_at": None}, True),
        ({"account_type": "credit_card"}, False),
        ({"source": "manual"}, False),
        ({"status": "posted"}, False),
        ({"day": None}, False),
        # 01:00 UTC on the 15th is still the 14th in Sao Paulo; 04:00 is not.
        ({"created_at": datetime(2026, 3, 15, 1, tzinfo=timezone.utc)}, True),
        ({"created_at": datetime(2026, 3, 15, 1)}, True),
        ({"created_at": datetime(2026, 3, 15, 4, tzinfo=timezone.utc)}, False),
    ],
)
def test_what_counts_as_scheduled(values, expected):
    row = {
        "status": "pending", "day": TODAY, "source": "sync", "account_type": "checking",
        "created_at": datetime(2026, 3, 8, 12, tzinfo=timezone.utc), **values,
    }
    assert bill_service.is_scheduled(**row, today=TODAY, zone=ZoneInfo("America/Sao_Paulo")) is expected


async def test_a_one_off_whose_scheduled_debit_reached_its_day_is_still_scheduled(
    client, auth_headers, session, test_workspace, test_user, test_account
):
    bill_id = await _one_off(client, auth_headers)
    debit = await _transaction(
        session, test_workspace, test_user, test_account,
        amount=Decimal("50.00"), date=TODAY, status="pending",
        created_at=datetime(2026, 3, 5, 12, tzinfo=timezone.utc),
    )
    response = await client.post(
        "/api/bills/payments",
        json={"transaction_id": str(debit.id), "allocations": [{"bill_id": bill_id}]},
        headers=auth_headers,
    )
    assert response.status_code == 201, response.text
    assert response.json()[0]["scheduled"] is True
    assert _item(await _bills(client, auth_headers), f"b:{bill_id}")["status"] == "scheduled"


async def test_a_one_off_paid_by_a_scheduled_transaction_is_scheduled(
    client, auth_headers, session, test_workspace, test_user, test_account
):
    bill_id = await _one_off(client, auth_headers)
    scheduled = await _transaction(
        session, test_workspace, test_user, test_account,
        amount=Decimal("50.00"), date=date(2026, 3, 20), status="pending",
    )
    response = await client.post(
        "/api/bills/payments",
        json={"transaction_id": str(scheduled.id), "allocations": [{"bill_id": bill_id}]},
        headers=auth_headers,
    )
    assert response.status_code == 201, response.text
    assert response.json()[0]["scheduled"] is True
    one_off = _item(await _bills(client, auth_headers), f"b:{bill_id}")
    assert (one_off["status"], one_off["remaining"]) == ("scheduled", "0")


async def test_marking_paid_by_hand_can_be_partial_and_undone(
    client, auth_headers, session, test_workspace, test_user, test_account
):
    rec = await _recurring(session, test_workspace, test_user, test_account)
    target = {"recurring_id": str(rec.id), "due_date": "2026-03-10"}
    response = await client.post(
        "/api/bills/payments",
        json={"paid_on": "2026-03-09", "allocations": [{**target, "amount": "40.00"}]},
        headers=auth_headers,
    )
    assert response.status_code == 201, response.text
    first = response.json()[0]
    assert (first["transaction_id"], first["paid_on"]) == (None, "2026-03-09")
    march = _item(await _bills(client, auth_headers), f"r:{rec.id}:2026-03-10")
    assert (march["status"], march["remaining"]) == ("partial", "60.00")

    # No amount means what is still owed.
    await client.post("/api/bills/payments", json={"allocations": [target]}, headers=auth_headers)
    march = _item(await _bills(client, auth_headers), f"r:{rec.id}:2026-03-10")
    assert (march["status"], march["paid_amount"], march["overdue"]) == ("paid", "100.00", False)
    again = await client.post("/api/bills/payments", json={"allocations": [target]}, headers=auth_headers)
    assert again.status_code == 422 and again.json()["detail"] == "bill_already_paid"

    assert (await client.delete(f"/api/bills/payments/{first['id']}", headers=auth_headers)).status_code == 204
    march = _item(await _bills(client, auth_headers), f"r:{rec.id}:2026-03-10")
    assert (march["status"], march["remaining"]) == ("partial", "40.00")
    # Nothing was written as a transaction.
    assert (await session.execute(select(Transaction))).scalars().all() == []


async def test_one_transaction_pays_several_bills(
    client, auth_headers, session, test_workspace, test_user, test_account
):
    rec = await _recurring(session, test_workspace, test_user, test_account)
    bill_id = await _one_off(client, auth_headers)
    charge = await _transaction(session, test_workspace, test_user, test_account, amount=Decimal("150.00"))

    candidates = await client.get(
        "/api/bills/candidates", params={"direction": "pay", "around": "2026-03-10"}, headers=auth_headers
    )
    assert [c["id"] for c in candidates.json()] == [str(charge.id)]

    over = await client.post(
        "/api/bills/payments",
        json={
            "transaction_id": str(charge.id),
            "allocations": [
                {"recurring_id": str(rec.id), "due_date": "2026-03-10"},
                {"bill_id": bill_id, "amount": "50.01"},
            ],
        },
        headers=auth_headers,
    )
    assert over.status_code == 422 and over.json()["detail"] == "bill_over_allocated"

    response = await client.post(
        "/api/bills/payments",
        json={
            "transaction_id": str(charge.id),
            "allocations": [{"recurring_id": str(rec.id), "due_date": "2026-03-10"}, {"bill_id": bill_id}],
        },
        headers=auth_headers,
    )
    assert response.status_code == 201, response.text
    listing = await _bills(client, auth_headers)
    for key in (f"r:{rec.id}:2026-03-10", f"b:{bill_id}"):
        item = _item(listing, key)
        assert item["status"] == "paid"
        assert item["payments"][0]["paid_on"] == "2026-03-12"
        assert item["payments"][0]["transaction_description"] == "PIX ENVIADO"
    # Fully shared out, it is offered no more.
    candidates = await client.get(
        "/api/bills/candidates", params={"direction": "pay", "around": "2026-03-10"}, headers=auth_headers
    )
    assert candidates.json() == []


async def test_a_transaction_shared_here_counts_once_even_if_the_matching_linked_it(
    client, auth_headers, session, test_workspace, test_user, test_account
):
    rec = await _recurring(session, test_workspace, test_user, test_account)
    charge = await _transaction(
        session, test_workspace, test_user, test_account, recurring_transaction_id=rec.id
    )
    await client.post(
        "/api/bills/payments",
        json={
            "transaction_id": str(charge.id),
            "allocations": [{"recurring_id": str(rec.id), "due_date": "2026-03-10", "amount": "30.00"}],
        },
        headers=auth_headers,
    )
    march = _item(await _bills(client, auth_headers), f"r:{rec.id}:2026-03-10")
    assert (march["status"], march["paid_amount"]) == ("partial", "30.00")


async def test_an_occurrence_can_be_skipped_and_brought_back(
    client, auth_headers, session, test_workspace, test_user, test_account
):
    rec = await _recurring(session, test_workspace, test_user, test_account)
    body = {"recurring_id": str(rec.id), "due_date": "2026-03-10"}
    assert (await client.post("/api/bills/skips", json=body, headers=auth_headers)).status_code == 204
    assert (await client.post("/api/bills/skips", json=body, headers=auth_headers)).status_code == 204
    march = _item(await _bills(client, auth_headers), f"r:{rec.id}:2026-03-10")
    assert (march["status"], march["overdue"], march["remaining"]) == ("skipped", False, "0")
    response = await client.delete(f"/api/bills/skips/{rec.id}/2026-03-10", headers=auth_headers)
    assert response.status_code == 204
    assert _item(await _bills(client, auth_headers), f"r:{rec.id}:2026-03-10")["status"] == "open"


async def test_a_date_that_is_not_an_occurrence_is_refused(
    client, auth_headers, session, test_workspace, test_user, test_account
):
    rec = await _recurring(session, test_workspace, test_user, test_account)
    for path, body in (
        ("/api/bills/skips", {"recurring_id": str(rec.id), "due_date": "2026-03-11"}),
        ("/api/bills/payments", {"allocations": [{"recurring_id": str(rec.id), "due_date": "2026-03-11"}]}),
    ):
        response = await client.post(path, json=body, headers=auth_headers)
        assert response.status_code == 422 and response.json()["detail"] == "bill_not_an_occurrence"


async def test_whoever_looks_after_a_bill_finds_it_under_mine(
    client, auth_headers, session, test_workspace, test_user, test_account
):
    rec = await _recurring(session, test_workspace, test_user, test_account)
    agency = await _payee(session, test_workspace, "Imobiliária")
    await _one_off(client, auth_headers)
    response = await client.put(
        f"/api/bills/recurring/{rec.id}",
        json={"responsible_user_id": str(test_user.id), "payee_id": str(agency.id)},
        headers=auth_headers,
    )
    assert response.status_code == 204
    mine = await _bills(client, auth_headers, mine="true")
    assert {item["recurring_id"] for item in mine["items"]} == {str(rec.id)}
    assert mine["items"][-1]["payee_name"] == "Imobiliária"
    assert [person["user_id"] for person in mine["people"]] == [str(test_user.id)]

    stranger = await client.put(
        f"/api/bills/recurring/{rec.id}", json={"responsible_user_id": str(uuid.uuid4())}, headers=auth_headers
    )
    assert stranger.status_code == 422 and stranger.json()["detail"] == "bill_responsible_not_member"
    unknown = await client.put(
        f"/api/bills/recurring/{rec.id}", json={"payee_id": str(uuid.uuid4())}, headers=auth_headers
    )
    assert unknown.status_code == 422 and unknown.json()["detail"] == "bill_payee_not_found"


async def test_a_bill_follows_its_payee_through_a_merge(client, auth_headers, session, test_workspace, test_user):
    from app.services import payee_service

    typed = await _payee(session, test_workspace, "Joao")
    kept = await _payee(session, test_workspace, "João")
    bill_id = await _one_off(client, auth_headers, payee_id=str(typed.id))
    await payee_service.merge_payees(session, test_workspace.id, kept.id, [typed.id])
    item = _item(await _bills(client, auth_headers), f"b:{bill_id}")
    assert (item["payee_id"], item["payee_name"]) == (str(kept.id), "João")


async def test_a_one_off_bill_is_edited_and_deleted(client, auth_headers, test_account):
    bill_id = await _one_off(client, auth_headers, account_id=str(test_account.id))
    body = {
        "description": "Venda da bicicleta", "direction": "receive", "amount": "800.00",
        "currency": "brl", "due_date": "2026-03-25",
    }
    assert (await client.put(f"/api/bills/{bill_id}", json=body, headers=auth_headers)).status_code == 204
    item = _item(await _bills(client, auth_headers), f"b:{bill_id}")
    assert (item["direction"], item["amount"], item["currency"], item["account_id"]) == (
        "receive", "800.00", "BRL", None,
    )
    assert (await client.delete(f"/api/bills/{bill_id}", headers=auth_headers)).status_code == 204
    assert (await client.delete(f"/api/bills/{bill_id}", headers=auth_headers)).status_code == 404


async def test_a_viewer_reads_but_cannot_pay(client, auth_headers, viewer_auth_headers):
    bill_id = await _one_off(client, auth_headers)
    assert (await client.get("/api/bills", headers=viewer_auth_headers)).status_code == 200
    response = await client.post(
        "/api/bills/payments", json={"allocations": [{"bill_id": bill_id}]}, headers=viewer_auth_headers
    )
    assert response.status_code == 403


@pytest.fixture
def clock(monkeypatch):
    now = {"today": TODAY, "hour": 8}

    async def today(session, workspace_id):
        return now["today"]

    async def hour(session, workspace_id):
        return now["hour"]

    monkeypatch.setattr(bill_service, "workspace_today", today)
    monkeypatch.setattr(low_balance_service, "local_hour", hour)
    return now


async def test_a_bill_due_today_waits_for_the_morning(client, auth_headers, session, test_workspace, clock):
    await _one_off(client, auth_headers, due_date=TODAY.isoformat())
    await _one_off(client, auth_headers, due_date=date(2026, 3, 16).isoformat())

    async def told(day: date, hour: int) -> list[tuple[str, bool]]:
        clock.update(today=day, hour=hour)
        await notification_service.evaluate_workspace(session, test_workspace.id)
        rows = await session.scalars(
            select(Notification).where(Notification.kind == "bill_due").execution_options(populate_existing=True)
        )
        return sorted((row.data["date"], row.resolved_at is None) for row in rows)

    assert await told(TODAY, 0) == []
    assert await told(TODAY, 7) == []
    assert await told(TODAY, 8) == [("2026-03-15", True)]
    # Past midnight the day before's is over, and the new one waits again.
    assert await told(date(2026, 3, 16), 0) == [("2026-03-15", False)]
    assert await told(date(2026, 3, 16), 8) == [("2026-03-15", False), ("2026-03-16", True)]


async def test_a_bill_due_today_is_told_until_it_is_paid(
    client, auth_headers, session, test_workspace, test_user, clock
):
    bill_id = await _one_off(client, auth_headers, due_date=TODAY.isoformat(), counterparty="Oficina")

    async def told() -> list[Notification]:
        rows = await session.execute(
            select(Notification).where(Notification.kind == "bill_due").execution_options(populate_existing=True)
        )
        return list(rows.scalars())

    await notification_service.evaluate_workspace(session, test_workspace.id)
    [row] = await told()
    assert row.user_id == test_user.id and row.resolved_at is None
    assert row.data == {
        "key": f"b:{bill_id}", "name": "Conserto do carro", "direction": "pay",
        "amount": "50.00", "currency": "BRL", "date": TODAY.isoformat(),
    }

    await client.post("/api/bills/payments", json={"allocations": [{"bill_id": bill_id}]}, headers=auth_headers)
    await notification_service.evaluate_workspace(session, test_workspace.id)
    [row] = await told()
    assert row.resolved_at is not None


def test_the_phone_says_which_bill_is_due():
    data = {"name": "Aluguel", "direction": "pay", "amount": "100.00", "currency": "BRL", "date": "2026-03-15"}
    text = render("bill_due", data, "pt-BR", "Meu Bolso")
    assert (text.title, text.url) == ("Vence hoje: Aluguel", "/bills")
    assert text.body.startswith("R$")
    text = render("bill_due", {**data, "direction": "receive"}, "en", "Securo")
    assert text.title == "To receive today: Aluguel"


async def test_a_backup_brings_the_bills_and_what_was_paid_back(
    client, auth_headers, session, test_workspace, test_user, test_account
):
    from app.models.bill import Bill, BillDetail, BillPayment, BillSkip

    rec = await _recurring(session, test_workspace, test_user, test_account)
    bill_id = await _one_off(client, auth_headers)
    charge = await _transaction(session, test_workspace, test_user, test_account)
    agency = await _payee(session, test_workspace, "Imobiliária")
    await client.put(
        f"/api/bills/recurring/{rec.id}",
        json={"responsible_user_id": str(test_user.id), "payee_id": str(agency.id)},
        headers=auth_headers,
    )
    await client.post(
        "/api/bills/skips", json={"recurring_id": str(rec.id), "due_date": "2026-02-10"}, headers=auth_headers
    )
    await client.post(
        "/api/bills/payments",
        json={
            "transaction_id": str(charge.id),
            "allocations": [{"recurring_id": str(rec.id), "due_date": "2026-03-10"}, {"bill_id": bill_id}],
        },
        headers=auth_headers,
    )

    archive = await client.get("/api/export/backup", headers=auth_headers)
    assert archive.status_code == 200
    restored = await client.post(
        "/api/backups/restore-upload",
        files={"file": ("backup.zip", archive.content, "application/zip")},
        data={"content": "both", "mode": "new_workspace"},
        headers=auth_headers,
    )
    assert restored.status_code == 200, restored.text
    copy = uuid.UUID(restored.json()["workspace_id"])

    [bill] = (await session.execute(select(Bill).where(Bill.workspace_id == copy))).scalars()
    [detail] = (await session.execute(select(BillDetail).where(BillDetail.workspace_id == copy))).scalars()
    [skipped] = (await session.execute(select(BillSkip).where(BillSkip.workspace_id == copy))).scalars()
    payments = (await session.execute(select(BillPayment).where(BillPayment.workspace_id == copy))).scalars().all()
    copied_rec = await session.get(RecurringTransaction, detail.recurring_transaction_id)
    assert copied_rec is not None and copied_rec.workspace_id == copy and copied_rec.id != rec.id
    copied_payee = await session.get(Payee, detail.payee_id)
    assert copied_payee is not None and (copied_payee.workspace_id, copied_payee.name) == (copy, "Imobiliária")
    assert (skipped.recurring_transaction_id, skipped.due_date) == (copied_rec.id, date(2026, 2, 10))
    assert sorted((p.amount, p.bill_id == bill.id, p.recurring_transaction_id == copied_rec.id) for p in payments) == [
        (Decimal("50.00"), True, False), (Decimal("100.00"), False, True),
    ]
    copied_charge = await session.get(Transaction, payments[0].transaction_id)
    assert copied_charge is not None and copied_charge.workspace_id == copy

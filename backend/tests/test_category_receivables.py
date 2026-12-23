"""A category's spending owed back, as one bill to receive a month (ADR F0030).

The card closes on the 3rd and falls due on the 12th; today is December 10.
A purchase on November 25 is paid with the bill due December 12; one on
December 5, with the bill due January 12.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.models.account import Account
from app.models.bill import BillPayment, CategoryReceivable
from app.models.category import Category
from app.models.payee import Payee
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import CARD_PAYMENT, Transaction
from app.services import bill_service, card_bill_status_service
from app.services.category_receivable_service import installment_of
from app.services.credit_card_service import compute_effective_date

TODAY = date(2026, 12, 10)


@pytest.fixture(autouse=True)
def _today(monkeypatch):
    async def today(session, workspace_id):
        return TODAY

    monkeypatch.setattr(bill_service, "workspace_today", today)
    monkeypatch.setattr(card_bill_status_service, "app_today", lambda: TODAY)


def _account(user, workspace, *, card: bool) -> Account:
    return Account(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id,
        name="Ultravioleta" if card else "Conta", type="credit_card" if card else "checking",
        balance=Decimal("0"), currency="BRL",
        statement_close_day=3 if card else None, payment_due_day=12 if card else None,
    )


@pytest_asyncio.fixture
async def setup(session, test_user, test_workspace):
    card = _account(test_user, test_workspace, card=True)
    checking = _account(test_user, test_workspace, card=False)
    category = Category(id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Papai")
    other = Category(id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Mercado")
    payee = Payee(id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Pai")
    session.add_all([card, checking, category, other, payee])
    await session.commit()
    return {"card": card, "checking": checking, "category": category, "other": other, "payee": payee}


async def _row(session, account: Account, amount: str, on: date, *, category, type: str = "debit", **fields) -> Transaction:
    row = Transaction(
        id=uuid.uuid4(), user_id=account.user_id, workspace_id=account.workspace_id, account_id=account.id,
        description=fields.pop("description", "IFOOD"), amount=Decimal(amount), currency="BRL", date=on,
        type=type, source="manual", status=fields.pop("status", "posted"), category_id=category.id,
        effective_date=compute_effective_date(on, account.statement_close_day, account.payment_due_day)
        if account.type == "credit_card" else on,
        **fields,
    )
    session.add(row)
    await session.commit()
    return row


async def _owe(client, headers, setup, **fields) -> dict:
    body = {"payee_id": str(setup["payee"].id), **fields}
    response = await client.put(
        f"/api/bills/category-receivables/{setup['category'].id}", json=body, headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()


async def _lines(client, headers, month: str = "2026-12") -> list[dict]:
    response = await client.get("/api/bills", params={"month": f"{month}-01"}, headers=headers)
    assert response.status_code == 200, response.text
    return [item for item in response.json()["items"] if item["source"] == "category"]


async def _receivable_id(client, headers) -> dict:
    response = await client.get("/api/bills/category-receivables", headers=headers)
    [setting] = response.json()
    return setting


async def test_a_card_purchase_is_owed_with_the_bill_it_falls_in(client, auth_headers, session, setup):
    await _owe(client, auth_headers, setup)
    await _row(session, setup["card"], "40.00", date(2026, 11, 25), category=setup["category"])
    await _row(session, setup["card"], "25.00", date(2026, 12, 5), category=setup["category"], status="pending")
    await _row(session, setup["card"], "99.00", date(2026, 11, 26), category=setup["other"])

    [december] = await _lines(client, auth_headers)
    assert (december["due_date"], december["amount"], december["direction"]) == ("2026-12-12", "40.00", "receive")
    assert (december["description"], december["payee_name"], december["account_id"]) == (
        "Papai", "Pai", str(setup["card"].id),
    )
    assert (december["period_open"], december["card_name"]) == (False, "Ultravioleta")
    assert [part["description"] for part in december["parts"]] == ["IFOOD"]

    [january] = await _lines(client, auth_headers, "2027-01")
    assert (january["due_date"], january["amount"], january["period_open"]) == ("2027-01-12", "25.00", True)


async def test_installments_count_with_their_number_and_recurring_ones_are_listed_apart(
    client, auth_headers, session, setup, test_user, test_workspace
):
    await _owe(client, auth_headers, setup)
    rec = RecurringTransaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=setup["card"].id,
        description="Amazon (Pai)", amount=Decimal("39.45"), currency="BRL", type="debit",
        frequency="monthly", start_date=date(2026, 11, 24), next_occurrence=date(2026, 12, 24),
    )
    session.add(rec)
    await session.commit()
    await _row(session, setup["card"], "100.00", date(2026, 11, 21), category=setup["category"],
               description="Jim.Com* Pauliana Ara 2/10")
    await _row(session, setup["card"], "39.45", date(2026, 11, 24), category=setup["category"],
               description="Amazon Br *Amazon 1/2", recurring_transaction_id=rec.id)

    [line] = await _lines(client, auth_headers)
    assert line["amount"] == "100.00"
    counted, left_out = line["parts"]
    assert (counted["installment_number"], counted["installment_total"], counted["left_out"]) == (2, 10, None)
    assert (left_out["left_out"], left_out["left_out_name"], left_out["amount"]) == (
        "recurring", "Amazon (Pai)", "39.45",
    )


async def test_a_card_refund_lowers_it_and_money_coming_in_does_not(client, auth_headers, session, setup):
    await _owe(client, auth_headers, setup)
    await _row(session, setup["card"], "80.00", date(2026, 11, 20), category=setup["category"])
    await _row(session, setup["card"], "30.00", date(2026, 11, 22), category=setup["category"], type="credit",
               description="Estorno")
    await _row(session, setup["card"], "500.00", date(2026, 11, 23), category=setup["category"], type="credit",
               card_credit_kind=CARD_PAYMENT)
    await _row(session, setup["checking"], "50.00", date(2026, 12, 1), category=setup["category"], type="credit",
               description="Pix do Pai")

    lines = await _lines(client, auth_headers)
    assert [(line["due_date"], line["amount"]) for line in lines] == [("2026-12-12", "50.00")]


async def test_other_accounts_are_owed_on_the_month_s_last_day_or_the_month_after(
    client, auth_headers, session, setup
):
    await _owe(client, auth_headers, setup)
    await _row(session, setup["checking"], "60.00", date(2026, 12, 4), category=setup["category"], description="Pix farmácia")
    await _row(session, setup["checking"], "15.00", date(2026, 12, 9), category=setup["category"], description="Débito padaria")
    [line] = await _lines(client, auth_headers)
    assert (line["due_date"], line["amount"], line["account_id"], line["period_open"]) == ("2026-12-31", "75.00", None, True)

    await _owe(client, auth_headers, setup, next_month=True)
    assert await _lines(client, auth_headers) == []
    [line] = await _lines(client, auth_headers, "2027-01")
    assert (line["due_date"], line["amount"]) == ("2027-01-31", "75.00")


async def test_a_fixed_day_makes_one_line_for_every_account(client, auth_headers, session, setup):
    await _owe(client, auth_headers, setup, due_day=31, next_month=True)
    await _row(session, setup["card"], "40.00", date(2026, 11, 25), category=setup["category"])
    await _row(session, setup["checking"], "60.00", date(2026, 12, 4), category=setup["category"])
    # Paid in December (the card's bill due on the 12th, the pix on the 4th): owed on January 31.
    [line] = await _lines(client, auth_headers, "2027-01")
    assert (line["due_date"], line["amount"], line["account_id"]) == ("2027-01-31", "100.00", None)
    assert len(line["parts"]) == 2


async def test_the_line_is_paid_with_the_payee_s_transfer(client, auth_headers, session, setup):
    await _owe(client, auth_headers, setup)
    await _row(session, setup["card"], "40.00", date(2026, 11, 25), category=setup["category"])
    back = await _row(session, setup["checking"], "25.00", date(2026, 12, 13), category=setup["other"],
                      type="credit", description="Pix do Pai")
    [line] = await _lines(client, auth_headers)
    target = {"receivable_id": line["receivable_id"], "due_date": line["due_date"], "account_id": line["account_id"]}

    response = await client.post(
        "/api/bills/payments",
        json={"transaction_id": str(back.id), "allocations": [{**target, "amount": "25.00"}]},
        headers=auth_headers,
    )
    assert response.status_code == 201, response.text
    [line] = await _lines(client, auth_headers)
    assert (line["status"], line["paid_amount"], line["remaining"]) == ("partial", "25.00", "15.00")

    response = await client.post(
        "/api/bills/payments", json={"paid_on": "2026-12-14", "allocations": [target]}, headers=auth_headers
    )
    assert response.status_code == 201, response.text
    [line] = await _lines(client, auth_headers)
    assert line["status"] == "paid"

    # The transfer that paid it is not one of the month's purchases, whatever its category.
    back.category_id = setup["category"].id
    await session.commit()
    [line] = await _lines(client, auth_headers)
    assert line["amount"] == "40.00"


async def test_paying_a_line_that_is_not_due_is_refused(client, auth_headers, session, setup):
    await _owe(client, auth_headers, setup)
    await _row(session, setup["card"], "40.00", date(2026, 11, 25), category=setup["category"])
    [line] = await _lines(client, auth_headers)
    wrong = {"receivable_id": line["receivable_id"], "due_date": line["due_date"], "account_id": None}
    response = await client.post(
        "/api/bills/payments", json={"paid_on": "2026-12-14", "allocations": [wrong]}, headers=auth_headers
    )
    assert response.status_code == 404
    assert response.json()["detail"] == "bill_not_found"


async def test_the_month_counts_in_the_totals_to_receive(client, auth_headers, session, setup):
    await _owe(client, auth_headers, setup)
    await _row(session, setup["card"], "40.00", date(2026, 11, 25), category=setup["category"])
    response = await client.get("/api/bills", params={"month": "2026-12-01"}, headers=auth_headers)
    [totals] = response.json()["totals"]
    assert totals["to_receive"] == "40.00"


async def test_turning_it_off_takes_the_lines_away(client, auth_headers, session, setup):
    await _owe(client, auth_headers, setup)
    await _row(session, setup["card"], "40.00", date(2026, 11, 25), category=setup["category"])
    setting = await _owe(client, auth_headers, setup, is_active=False)
    assert setting["is_active"] is False
    assert await _lines(client, auth_headers) == []
    assert (await _receivable_id(client, auth_headers))["category_id"] == str(setup["category"].id)


async def test_the_member_who_charges_it_looks_after_the_line(client, auth_headers, session, setup, test_user):
    setting = await _owe(client, auth_headers, setup, responsible_user_id=str(test_user.id))
    assert setting["responsible_user_id"] == str(test_user.id)
    await _row(session, setup["card"], "40.00", date(2026, 11, 25), category=setup["category"])
    [line] = await _lines(client, auth_headers)
    assert line["responsible_user_id"] == str(test_user.id)
    response = await client.get("/api/bills", params={"month": "2026-12-01", "mine": "true"}, headers=auth_headers)
    assert "category" in [item["source"] for item in response.json()["items"]]

    response = await client.put(
        f"/api/bills/category-receivables/{setup['category'].id}",
        json={"payee_id": str(setup["payee"].id), "responsible_user_id": str(uuid.uuid4())},
        headers=auth_headers,
    )
    assert (response.status_code, response.json()["detail"]) == (422, "bill_responsible_not_member")


async def test_the_setting_is_checked(client, auth_headers, viewer_auth_headers, session, setup):
    url = f"/api/bills/category-receivables/{setup['category'].id}"
    response = await client.put(url, json={"payee_id": None}, headers=auth_headers)
    assert (response.status_code, response.json()["detail"]) == (422, "bill_receivable_needs_payee")
    response = await client.put(url, json={"payee_id": str(uuid.uuid4())}, headers=auth_headers)
    assert (response.status_code, response.json()["detail"]) == (422, "bill_payee_not_found")
    response = await client.put(url, json={"payee_id": str(setup["payee"].id), "due_day": 32}, headers=auth_headers)
    assert response.status_code == 422
    response = await client.put(
        f"/api/bills/category-receivables/{uuid.uuid4()}", json={"payee_id": str(setup["payee"].id)},
        headers=auth_headers,
    )
    assert (response.status_code, response.json()["detail"]) == (404, "bill_category_not_found")
    response = await client.put(url, json={"payee_id": str(setup["payee"].id)}, headers=viewer_auth_headers)
    assert response.status_code == 403


async def test_a_row_used_to_pay_a_bill_is_not_summed(client, auth_headers, session, setup, test_workspace):
    await _owe(client, auth_headers, setup)
    await _row(session, setup["card"], "40.00", date(2026, 11, 25), category=setup["category"])
    used = await _row(session, setup["card"], "70.00", date(2026, 11, 26), category=setup["category"])
    response = await client.post(
        "/api/bills",
        json={"description": "Conta", "direction": "pay", "amount": "70.00", "currency": "BRL", "due_date": "2026-12-20"},
        headers=auth_headers,
    )
    bill_id = response.json()["id"]
    session.add(BillPayment(
        workspace_id=test_workspace.id, bill_id=uuid.UUID(bill_id), transaction_id=used.id,
        amount=Decimal("70.00"), paid_on=used.date,
    ))
    await session.commit()
    [line] = await _lines(client, auth_headers)
    assert line["amount"] == "40.00"


async def test_a_backup_brings_the_setting_and_what_was_received(client, auth_headers, session, setup):
    await _owe(client, auth_headers, setup, due_day=10)
    await _row(session, setup["card"], "40.00", date(2026, 11, 25), category=setup["category"])
    [line] = await _lines(client, auth_headers)
    target = {"receivable_id": line["receivable_id"], "due_date": line["due_date"]}
    response = await client.post(
        "/api/bills/payments", json={"paid_on": "2026-12-10", "allocations": [target]}, headers=auth_headers
    )
    assert response.status_code == 201, response.text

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
    [setting] = (await session.execute(select(CategoryReceivable).where(CategoryReceivable.workspace_id == copy))).scalars()
    copied = await session.get(Category, setting.category_id)
    assert copied is not None and (copied.workspace_id, copied.name, setting.due_day) == (copy, "Papai", 10)
    payee = await session.get(Payee, setting.payee_id)
    assert payee is not None and payee.workspace_id == copy
    [payment] = (await session.execute(select(BillPayment).where(BillPayment.workspace_id == copy))).scalars()
    assert (payment.category_receivable_id, payment.amount) == (setting.id, Decimal("40.00"))


@pytest.mark.parametrize(
    ("description", "number", "total", "expected"),
    [
        ("Jim.Com* Pauliana Ara 3/10", None, None, (3, 10)),
        ("Loja 03/06", None, None, (3, 6)),
        ("Mercado", None, None, (None, None)),
        ("Fatura 12/10", None, None, (None, None)),
        ("Qualquer", 4, 7, (4, 7)),
    ],
)
def test_the_installment_comes_from_the_bank_or_the_description(description, number, total, expected):
    row = Transaction(description=description, installment_number=number, total_installments=total)
    assert installment_of(row) == expected

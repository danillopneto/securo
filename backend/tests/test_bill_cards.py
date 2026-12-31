"""Credit-card bills on the bills page (ADR F0024).

The card closes on the 3rd and falls due on the 12th. Today is December 10,
so the newest closed bill closed on December 3 and falls due on the 12th;
what is charged from December 3 on falls due on January 12.
"""

import uuid
from collections.abc import Sequence
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio

from app.models.account import Account
from app.models.category import Category
from app.models.credit_card_bill import CreditCardBill
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import CARD_PAYMENT, Transaction
from app.models.user import User
from app.services import account_service, bill_service, card_bill_status_service
from app.services.credit_card_service import compute_effective_date

TODAY = date(2026, 12, 10)
DUE = date(2026, 12, 12)


@pytest.fixture(autouse=True)
def _today(monkeypatch):
    async def today(session, workspace_id):
        return TODAY

    monkeypatch.setattr(bill_service, "workspace_today", today)
    monkeypatch.setattr(card_bill_status_service, "app_today", lambda: TODAY)


@pytest_asyncio.fixture
async def card(session, test_user, test_workspace) -> Account:
    account = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="NU PAGAMENTOS",
        display_name="Nubank", type="credit_card", balance=Decimal("0"), currency="BRL",
        statement_close_day=3, payment_due_day=12,
    )
    session.add(account)
    await session.commit()
    return account


async def _bill(session, card: Account, total: str, due: date = DUE, paid: Sequence[tuple[str, str]] = ()) -> None:
    session.add(CreditCardBill(
        user_id=card.user_id, workspace_id=card.workspace_id, account_id=card.id,
        external_id=f"bill-{due}", due_date=due, total_amount=Decimal(total), currency="BRL",
        payments=[
            {"external_id": f"p-{on}", "amount": amount, "date": on, "currency": "BRL"} for amount, on in paid
        ],
    ))
    await session.commit()


async def _row(session, card: Account, amount: str, on: date, type: str = "debit", **fields) -> None:
    session.add(Transaction(
        id=uuid.uuid4(), user_id=card.user_id, workspace_id=card.workspace_id, account_id=card.id,
        description=fields.pop("description", "ENTRY"), amount=Decimal(amount), currency="BRL", date=on,
        type=type, source="manual", status=fields.pop("status", "posted"),
        effective_date=compute_effective_date(on, card.statement_close_day, card.payment_due_day),
        **fields,
    ))
    await session.commit()


async def _listing(client, headers, month: str = "2026-12") -> dict:
    response = await client.get("/api/bills", params={"month": f"{month}-01"}, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _cards(listing: dict) -> list[dict]:
    return [item for item in listing["items"] if item["source"] == "card"]


def _state(item: dict) -> tuple:
    return (item["due_date"], item["amount"], item["status"], item["paid_amount"], item["remaining"], item["card_open"])


async def test_a_published_bill_is_listed_with_the_card_own_settlement(
    client, auth_headers, session, card, test_user
):
    await _bill(session, card, "1000.00")
    await _row(session, card, "400", date(2026, 12, 8), type="credit", card_credit_kind=CARD_PAYMENT)
    listing = await _listing(client, auth_headers)
    [item] = _cards(listing)
    assert _state(item) == ("2026-12-12", "1000.00", "partial", "400.00", "600.00", False)
    assert (item["key"], item["description"], item["direction"]) == (f"c:{card.id}:2026-12-12", "Nubank", "pay")
    # The card's owner looks after it.
    assert item["responsible_user_id"] == str(test_user.id)
    assert listing["totals"] == [
        {"currency": "BRL", "to_pay": "1000.00", "paid": "400.00", "to_receive": "0", "received": "0"}
    ]

    await _row(session, card, "600", date(2026, 12, 9), type="credit", card_credit_kind=CARD_PAYMENT)
    [item] = _cards(await _listing(client, auth_headers))
    assert item["status"] == "paid"
    assert item["payments"][0]["paid_on"] == "2026-12-09"


async def test_a_card_without_published_bills_is_read_from_its_cycle(client, auth_headers, session, card):
    await _row(session, card, "300", date(2026, 11, 20))
    await _row(session, card, "50", date(2026, 11, 25), type="credit")  # a refund
    [item] = _cards(await _listing(client, auth_headers))
    assert _state(item) == ("2026-12-12", "250.00", "open", "0", "250.00", False)

    await _row(session, card, "250", date(2026, 12, 5), type="credit", card_credit_kind=CARD_PAYMENT)
    [item] = _cards(await _listing(client, auth_headers))
    assert item["status"] == "paid"


async def test_a_cycle_still_open_shows_what_it_holds_so_far(client, auth_headers, session, card):
    await _bill(session, card, "1000.00")
    await _row(session, card, "200", date(2026, 12, 5))
    await _row(session, card, "80", date(2027, 1, 2))
    listing = await _listing(client, auth_headers, "2027-01")
    [item] = _cards(listing)
    assert _state(item) == ("2027-01-12", "280.00", "open", "0", "280.00", True)
    assert item["overdue"] is False
    assert listing["totals"][0]["to_pay"] == "280.00"


async def test_a_past_bill_the_card_cannot_settle_is_left_out(client, auth_headers, session, card):
    card.statement_close_day = None
    await session.commit()
    await _bill(session, card, "500.00", due=date(2026, 12, 2))
    assert _cards(await _listing(client, auth_headers)) == []


async def test_nobody_looks_after_a_card_whose_owner_left(client, auth_headers, session, card):
    gone = User(id=uuid.uuid4(), email="gone@example.com", hashed_password="x", is_active=True, is_verified=True)
    session.add(gone)
    await session.commit()
    card.user_id = gone.id
    await session.commit()
    await _bill(session, card, "100.00")
    [item] = _cards(await _listing(client, auth_headers))
    assert item["responsible_user_id"] is None


async def test_a_closed_card_has_no_bills(client, auth_headers, session, card):
    await _bill(session, card, "100.00")
    card.is_closed = True
    await session.commit()
    assert _cards(await _listing(client, auth_headers)) == []


async def test_a_recurring_bill_on_the_card_stays_out_of_the_totals(
    client, auth_headers, session, card, test_user, test_workspace
):
    session.add(RecurringTransaction(
        user_id=test_user.id, workspace_id=test_workspace.id, account_id=card.id, description="YouTube",
        amount=Decimal("26.95"), currency="BRL", type="debit", frequency="monthly", day_of_month=5,
        start_date=date(2026, 10, 5), next_occurrence=date(2027, 1, 5), auto_generate=False,
    ))
    await session.commit()
    listing = await _listing(client, auth_headers)
    youtube = [item for item in listing["items"] if item["description"] == "YouTube"]
    # Never late on its own, so the months before are not carried over.
    assert [(item["due_date"], item["on_card"], item["overdue"]) for item in youtube] == [
        ("2026-12-05", "Nubank", False)
    ]
    assert listing["totals"] == []
    assert listing["overdue_count"] == 0


async def test_a_card_bill_due_today_is_not_told_yet(session, card, test_workspace, monkeypatch):
    async def today(session, workspace_id):
        return DUE

    monkeypatch.setattr(bill_service, "workspace_today", today)
    await _bill(session, card, "100.00")
    assert await bill_service.due_today(session, test_workspace.id) == []


async def test_a_card_bill_cannot_be_paid_here(client, auth_headers, session, card):
    await _bill(session, card, "100.00")
    response = await client.post(
        "/api/bills/payments",
        json={"allocations": [{"recurring_id": str(card.id), "due_date": "2026-12-12"}]},
        headers=auth_headers,
    )
    assert response.status_code == 404


async def test_a_bill_paid_on_its_close_day_is_paid_as_the_bank_lists_it(client, auth_headers, session, card):
    # Closes on the 3rd and is paid that same day: the card's own settlement
    # gives that payment to the bill before, the bank lists it on this one.
    await _bill(session, card, "1107.29", due=date(2026, 11, 12), paid=[("1107.29", "2026-11-03")])
    await _bill(session, card, "2245.07", due=DUE, paid=[("2245.07", "2026-12-03")])
    await _row(session, card, "1107.29", date(2026, 11, 3), type="credit", card_credit_kind=CARD_PAYMENT)
    await _row(session, card, "2245.07", date(2026, 12, 3), type="credit", card_credit_kind=CARD_PAYMENT)
    listing = await _listing(client, auth_headers)
    assert [(item["due_date"], item["status"], item["overdue"]) for item in _cards(listing)] == [
        ("2026-12-12", "paid", False)
    ]
    [item] = _cards(listing)
    assert item["payments"] == [{
        "id": None, "amount": "2245.07", "paid_on": "2026-12-03", "transaction_id": None,
        "transaction_description": None, "automatic": False, "scheduled": False,
    }]
    assert listing["overdue_count"] == 0


async def test_a_bill_whose_close_is_unknown_is_paid_by_what_it_lists(client, auth_headers, session, card):
    card.statement_close_day = None
    await session.commit()
    await _bill(session, card, "3838.90", due=date(2026, 12, 8), paid=[("3838.90", "2026-12-05")])
    [item] = _cards(await _listing(client, auth_headers))
    assert (item["due_date"], item["status"], item["overdue"]) == ("2026-12-08", "paid", False)


async def test_a_bill_with_nothing_to_pay_is_left_out(client, auth_headers, session, card):
    await _bill(session, card, "0.00")
    assert _cards(await _listing(client, auth_headers)) == []


async def test_a_tie_keeps_the_date_the_bank_lists(client, auth_headers, session, card):
    # Both readings find it paid; the card's would date it by the next
    # bill's payment, the bank lists the one made on its own close day.
    await _bill(session, card, "1032.20", due=date(2026, 11, 12), paid=[("1032.20", "2026-11-03")])
    await _bill(session, card, "2245.07", due=DUE, paid=[("2245.07", "2026-12-03")])
    await _row(session, card, "1032.20", date(2026, 11, 3), type="credit", card_credit_kind=CARD_PAYMENT)
    await _row(session, card, "2245.07", date(2026, 12, 3), type="credit", card_credit_kind=CARD_PAYMENT)
    [item] = _cards(await _listing(client, auth_headers, "2026-11"))
    assert (item["status"], [p["paid_on"] for p in item["payments"]]) == ("paid", ["2026-11-03"])


async def test_an_open_cycle_counts_charges_in_an_ignored_category(client, auth_headers, session, card, test_user):
    ignored = Category(id=uuid.uuid4(), user_id=test_user.id, workspace_id=card.workspace_id, name="Lent", is_ignored=True)
    session.add(ignored)
    await session.commit()
    await _bill(session, card, "1000.00")
    await _row(session, card, "200", date(2026, 12, 5))
    # The bank bills it, whatever the category says.
    await _row(session, card, "321.10", date(2026, 12, 6), category_id=ignored.id)
    # A row ignored on its own stays out.
    await _row(session, card, "437.99", date(2026, 12, 7), is_ignored=True)
    [item] = _cards(await _listing(client, auth_headers, "2027-01"))
    assert item["amount"] == "521.10"


async def _installment(session, card, amount: str, on: date, number: int, of: int, bought: date, **fields) -> None:
    await _row(
        session, card, amount, on, installment_number=number, total_installments=of,
        installment_purchase_date=bought, **fields,
    )


async def test_an_open_cycle_adds_the_installments_the_bank_has_not_reported(client, auth_headers, session, card):
    await _bill(session, card, "1000.00")
    # On the closed bill (due December 12).
    await _installment(session, card, "100.00", date(2026, 11, 20), 2, 6, date(2026, 10, 20), description="store a")
    await _installment(session, card, "40.00", date(2026, 11, 21), 6, 6, date(2026, 6, 21), description="store b")
    await _installment(session, card, "70.00", date(2026, 11, 22), 1, 3, date(2026, 11, 22), description="store c")
    await _installment(session, card, "55.00", date(2026, 11, 23), 2, 4, date(2026, 10, 23), description="store d")
    # Store c's next one is already in, written otherwise and a cent apart.
    await _installment(
        session, card, "70.01", date(2026, 12, 22), 2, 3, date(2026, 11, 22),
        description="STORE  C  2/3", status="pending",
    )
    # Store d's next ones were ignored.
    await _installment(
        session, card, "55.00", date(2026, 12, 23), 3, 4, date(2026, 10, 23), description="store d",
        status="pending", is_ignored=True,
    )
    # A purchase that stopped on an older bill (paid off early) adds nothing.
    await _installment(session, card, "900.00", date(2026, 10, 20), 2, 10, date(2026, 9, 20), description="store e")
    await _row(session, card, "30", date(2026, 12, 5))

    [january] = _cards(await _listing(client, auth_headers, "2027-01"))
    # 30 charged + 70.01 for store c + 100 for store a's 3/6.
    assert january["amount"] == "200.01"
    [february] = _cards(await _listing(client, auth_headers, "2027-02"))
    # Store a's 4/6 and store c's 3/3, priced as its newest row.
    assert february["amount"] == "170.01"


async def test_a_closed_cycle_read_from_rows_adds_no_estimate(client, auth_headers, session, card):
    # No published bills: the closed cycle due December 12 is read from rows.
    await _installment(session, card, "100.00", date(2026, 10, 20), 1, 6, date(2026, 10, 20))
    await _row(session, card, "50", date(2026, 11, 25))
    [item] = [item for item in _cards(await _listing(client, auth_headers)) if item["due_date"] == "2026-12-12"]
    assert item["amount"] == "50.00"


async def test_the_card_and_the_bills_page_give_an_open_bill_one_total(
    client, auth_headers, session, card, test_user, monkeypatch
):
    """ADR F0063: upstream's total goes by the rows' dates and leaves out ignored categories."""
    monkeypatch.setattr(account_service, "app_today", lambda: TODAY)
    await _bill(session, card, "1000.00", paid=[("1000.00", "2026-12-08")])
    ignored = Category(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=card.workspace_id, name="Lent", is_ignored=True
    )
    session.add(ignored)
    await session.commit()
    january = date(2027, 1, 12)
    await _row(session, card, "300.00", date(2026, 12, 5))
    await _row(session, card, "50.00", date(2026, 12, 6), category_id=ignored.id)
    # Its last installment, dated on the due day, after the cycle closes.
    session.add(Transaction(
        id=uuid.uuid4(), user_id=card.user_id, workspace_id=card.workspace_id, account_id=card.id,
        description="PLAN", amount=Decimal("290.00"), currency="BRL", date=january, type="debit",
        source="sync", status="pending", effective_date=january,
    ))
    await session.commit()

    [listed] = _cards(await _listing(client, auth_headers, "2027-01"))
    one = (await client.get(f"/api/accounts/{card.id}", headers=auth_headers)).json()
    [row] = [a for a in (await client.get("/api/accounts", headers=auth_headers)).json() if a["id"] == str(card.id)]

    assert Decimal(listed["amount"]) == Decimal("640.00")
    assert one["open_bill_total"] == row["open_bill_total"] == 640.0

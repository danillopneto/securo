"""Payouts read from the bank's credits (ADR F0052). Every name and amount is made up."""

import uuid
from contextlib import asynccontextmanager
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.core.app_clock import app_today
from app.models.account import Account
from app.models.asset import Asset
from app.models.asset_income import AssetIncome
from app.models.payout import Payout
from app.models.transaction import Transaction
from app.services import backup_service, payout_income_service, recurring_detection_service
from app.services.payout_bank_service import read_description
from app.tasks import payout_income_tasks

PAID = date(2025, 6, 13)
CODES = {"ABCD11", "EFGH4"}

pytestmark = pytest.mark.asyncio


@pytest.fixture
async def account(session, test_user, test_workspace) -> Account:
    row = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        name="Banco X", type="checking", balance=Decimal("0"), currency="BRL",
    )
    session.add(row)
    session.add(Asset(
        id=uuid.uuid4(), workspace_id=test_workspace.id, user_id=test_user.id, name="ABCD11",
        ticker="ABCD11", type="reit", currency="BRL", units=Decimal("10"), valuation_method="market_price",
    ))
    await session.commit()
    return row


@pytest.fixture
def credit(session, account):
    async def make(amount="10.00", day=PAID, description="ENTRADA COR RENDIMENTO ABCD11", **fields) -> Transaction:
        row = Transaction(**{
            "id": uuid.uuid4(), "user_id": account.user_id, "workspace_id": account.workspace_id,
            "account_id": account.id, "description": description, "amount": Decimal(amount), "date": day,
            "effective_date": day, "type": "credit", "source": "sync", "currency": "BRL", **fields,
        })
        session.add(row)
        await session.commit()
        return row

    return make


@pytest.fixture
def statement(session, test_user, test_workspace):
    """A payout as B3's statement brings it; all of one import unless told."""
    upload = uuid.uuid4()

    async def make(amount="10.00", day=PAID, code="ABCD11", kind="yield", **fields) -> Payout:
        row = Payout(**{
            "id": uuid.uuid4(), "workspace_id": test_workspace.id, "user_id": test_user.id,
            "date": day, "kind": kind, "code": code, "name": f"{code} - FUNDO FICTICIO FII",
            "amount": Decimal(amount), "tax": Decimal("0"), "currency": "BRL", "source": "b3",
            "import_id": upload, **fields,
        })
        session.add(row)
        await session.commit()
        return row

    return make


@pytest.fixture
def read(session, client, auth_headers, test_workspace):
    """Refresh, then what the page shows: (payouts, those to review), as (source, amount)."""

    async def run() -> tuple[list, list]:
        await payout_income_service.refresh(session, test_workspace.id)
        await session.commit()
        assert await payout_income_service.refresh(session, test_workspace.id) == 0
        body = (await client.get("/api/payouts", headers=auth_headers)).json()
        items, doubts = (
            [(row["source"], row["amount"]) for row in body[key]] for key in ("items", "to_review")
        )
        return items, doubts

    return run


@pytest.mark.parametrize("description, expected", [
    ("Crédito Evento B3 - * Prov * Rendimento 90                 Abcd11", ("ABCD11", "yield")),
    ("CRÉDITO EVENTO B3 - * PROV * JUROS S/CAPITAL 120   EFGH4", ("EFGH4", "interest_on_equity")),
    ("CRÉDITO EVENTO B3 - * PROV * DIVIDENDOS 10    EFGH4", ("EFGH4", "dividend")),
    ("Entrada COR JSCP EFGH4", ("EFGH4", "interest_on_equity")),
    ("RENDIMENTOS DE CLIENTES ABCD11 S/ 90", ("ABCD11", "yield")),
    ("JUROS S/ CAPITAL DE CLIENTES EFGH4 S/ 90", ("EFGH4", "interest_on_equity")),
    # Not a payout, or not known to be one of an asset here.
    ("RENDIMENTOS REND PAGO APLIC AUT MAIS", None),
    ("Entrada COR JUROS TD.", None),
    ("CRÉDITO B3 - NOTA BOV ABCD11", None),
    ("AMORTIZACAO ABCD11", None),
    ("ENTRADA COR RENDIMENTO WXYZ11", None),
    ("RENDIMENTO ABCD11 E DIVIDENDO EFGH4", None),
])
async def test_what_a_description_says(description, expected):
    assert read_description(description, CODES) == expected


async def test_a_credit_is_a_payout_and_counts_in_returns(session, credit, read):
    paid = await credit()

    assert await read() == ([("bank", "10.00")], [])
    row = await session.scalar(select(Payout))
    assert (row.transaction_id, row.date, row.kind, row.institution) == (paid.id, PAID, "yield", "Banco X")
    assert await session.scalar(select(AssetIncome.amount)) == Decimal("10.00")


async def test_what_the_bank_wrote_counts_not_the_name_a_rule_gave(credit, read):
    await credit(description="Meu fundo", original_description="RENDIMENTO ABCD11")

    assert await read() == ([("bank", "10.00")], [])


@pytest.mark.parametrize("fields", [
    {"type": "debit"},
    {"status": "pending"},
    {"source": "recurring"},
    {"is_ignored": True},
    {"day": app_today() + timedelta(days=3)},
])
async def test_credits_left_out(credit, read, fields):
    await credit(**fields)

    assert await read() == ([], [])


@pytest.mark.parametrize("fields", [{}, {"source": "manual", "import_id": None}, {"day": PAID - timedelta(days=4)}])
async def test_the_statement_takes_the_place_of_the_credit(session, credit, statement, read, fields):
    await credit()
    await read()
    recorded = await statement(**fields)

    assert await read() == ([(recorded.source, "10.00")], [])
    assert await session.scalar(select(func.count()).select_from(AssetIncome)) == 1


async def test_a_deleted_statement_row_does_not_come_back_from_the_bank(credit, statement, read):
    await credit()
    await statement(is_dismissed=True)

    assert await read() == ([], [])


async def test_each_statement_row_stands_for_one_credit(credit, statement, read):
    """The second credit is a day later, with another amount, and the statement has only the first."""
    await credit("105.30", PAID)
    await credit("104.04", PAID + timedelta(days=1))
    await statement("105.30", PAID)

    assert await read() == ([("b3", "105.30")], [("bank", "104.04")])


async def test_a_day_the_statement_covers_without_it_is_a_doubt_and_a_later_one_is_not(credit, statement, read):
    await credit("3.00", PAID)
    await credit("4.00", PAID + timedelta(days=30))
    await statement("50.00", PAID - timedelta(days=20), code="EFGH4", kind="dividend")
    await statement("60.00", PAID + timedelta(days=9), code="EFGH4", kind="dividend")

    assert await read() == (
        [("bank", "4.00"), ("b3", "60.00"), ("b3", "50.00")], [("bank", "3.00")],
    )


async def test_two_credits_are_two_payouts_unless_of_one_amount(credit, read):
    await credit("9.39", PAID)
    await credit("147.18", PAID + timedelta(days=1))
    await credit("147.18", PAID + timedelta(days=2))

    assert await read() == ([("bank", "147.18"), ("bank", "9.39")], [("bank", "147.18")])


async def test_two_kinds_on_one_day_are_two_payouts(session, credit, read, account):
    session.add(Asset(
        id=uuid.uuid4(), workspace_id=account.workspace_id, user_id=account.user_id, name="EFGH4",
        ticker="EFGH4", type="stock", currency="BRL", units=Decimal("1"), valuation_method="market_price",
    ))
    await credit("1.00", description="DIVIDENDOS EFGH4")
    await credit("2.00", description="JUROS S/CAPITAL EFGH4")

    items, doubts = await read()
    assert sorted(items) == [("bank", "1.00"), ("bank", "2.00")]
    assert doubts == []


async def test_a_doubt_counts_only_once_confirmed(session, client, auth_headers, viewer_auth_headers, credit, statement, read):
    await credit("104.04", PAID + timedelta(days=1))
    await statement("105.30")
    await read()
    incomes = select(func.sum(AssetIncome.amount))
    assert await session.scalar(incomes) == Decimal("105.30")
    [doubt] = (await client.get("/api/payouts", headers=auth_headers)).json()["to_review"]

    path = f"/api/payouts/{doubt['id']}/confirm"
    assert (await client.post(path, headers=viewer_auth_headers)).status_code in (403, 404)
    assert (await client.post(path, headers=auth_headers)).status_code == 200
    assert (await client.post(path, headers=auth_headers)).status_code == 200

    assert await read() == ([("bank", "104.04"), ("b3", "105.30")], [])
    assert await session.scalar(incomes) == Decimal("209.34")


async def test_a_deleted_one_stays_deleted_until_a_statement_has_it(client, auth_headers, credit, statement, read):
    await credit()
    await read()
    [row] = (await client.get("/api/payouts", headers=auth_headers)).json()["items"]

    assert (await client.put(f"/api/payouts/{row['id']}", headers=auth_headers, json={
        "code": "ABCD11", "date": str(PAID), "amount": "1.00",
    })).status_code == 409
    assert (await client.delete(f"/api/payouts/{row['id']}", headers=auth_headers)).status_code == 204
    assert await read() == ([], [])

    await statement()
    assert await read() == ([("b3", "10.00")], [])


async def test_undoing_an_import_brings_the_bank_back(client, auth_headers, credit, statement, read):
    await credit()
    recorded = await statement()
    await read()

    path = f"/api/payouts/imports/{recorded.import_id}"
    assert (await client.delete(path, headers=auth_headers)).status_code == 204

    assert await read() == ([("bank", "10.00")], [])


async def test_a_deleted_or_changed_credit_is_followed(session, credit, read):
    kept = await credit()
    gone = await credit("7.00", PAID + timedelta(days=30))
    await read()

    kept.amount = Decimal("12.00")
    await session.delete(gone)
    await session.commit()

    assert await read() == ([("bank", "12.00")], [])


async def test_new_transactions_queue_a_refresh(test_workspace, payout_refresh_queue):
    recurring_detection_service.queue_detection(test_workspace.id, [], "sync")

    payout_refresh_queue.assert_called_once_with(str(test_workspace.id))


async def test_the_hourly_run_reaches_a_workspace_with_no_payout_yet(session, credit, monkeypatch):
    await credit()

    @asynccontextmanager
    async def maker():
        yield session

    async def makers(_):
        return [maker]

    monkeypatch.setattr(payout_income_tasks, "workspace_makers", makers)

    assert await payout_income_tasks.refresh_all(maker) == 2  # the payout and its income
    assert await payout_income_tasks.refresh_all(maker) == 0


@pytest.mark.parametrize("mode", ["new_workspace", "current_workspace"])
async def test_a_backup_brings_them_back_with_their_credit_and_answer(
    session, client, auth_headers, test_user, test_workspace, credit, statement, read, mode
):
    """The payout points at its credit, so the credit has to be restored first."""
    await credit("104.04", PAID + timedelta(days=1))
    await credit("10.00", PAID + timedelta(days=30))
    await statement("105.30")
    await read()

    async def rows(workspace_id) -> list:
        found = await session.execute(
            select(Payout.source, Payout.amount, Payout.review, Transaction.amount)
            .outerjoin(Transaction, Transaction.id == Payout.transaction_id)
            .where(Payout.workspace_id == workspace_id).order_by(Payout.amount)
        )
        return [tuple(row) for row in found]

    before = await rows(test_workspace.id)
    assert [row[2] for row in before] == [None, "pending", None]
    archive = await client.get("/api/export/backup", headers=auth_headers)
    if mode == "new_workspace":
        answer = await client.post(
            "/api/backups/restore-upload", headers=auth_headers, data={"content": "both", "mode": mode},
            files={"file": ("backup.zip", archive.content, "application/zip")},
        )
        assert answer.status_code == 200, answer.text
        workspace_id = uuid.UUID(answer.json()["workspace_id"])
    else:
        workspace_id, user_id = test_workspace.id, test_user.id
        await session.refresh(test_workspace)
        await backup_service.restore_backup_bytes(
            session, data=archive.content, target_user_id=user_id, current_workspace=test_workspace,
            content=backup_service.BackupContent.both, mode=backup_service.BackupRestoreMode.current_workspace,
            confirmation="RESTORE",
        )

    assert await rows(workspace_id) == before

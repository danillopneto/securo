"""Pluggy's moments are read by Brazil's day: upstream's rule for a
transaction, the fork's for purchase and value dates (ADR F0068).

The parser once kept the UTC day, so anything after 21:00 in Brazil was stored
a day late. Rows stored then keep that date until
``scripts/correct_pluggy_days.py`` moves them; meanwhile, a new reading of the
same operation must still find them.
"""

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from app.models.account import Account
from app.models.bank_connection import BankConnection
from app.models.transaction import Transaction
from app.providers.base import AccountData
from app.providers.pluggy import PluggyProvider, _build_holding_data, transaction_day
from app.services.bill_service import is_scheduled
from app.services.connection_service import ADOPTED_MANUAL_KEY, sync_connection
from scripts.correct_pluggy_days import correct, undo

LATE = "2026-12-29T02:59:59.999Z"  # 23:59:59 of the 28th in Brazil


@pytest.mark.parametrize(
    ("sent", "day"),
    [
        ("2026-12-29T03:00:00.000Z", date(2026, 12, 29)),
        (LATE, date(2026, 12, 28)),
        ("2026-12-29T00:35:50.000Z", date(2026, 12, 28)),
        ("2026-12-29T14:08:48.238Z", date(2026, 12, 29)),
        ("2027-01-01T01:00:00Z", date(2026, 12, 31)),
        # Midnight UTC names the day, with Nubank's millisecond too.
        ("2026-12-29T00:00:00.000Z", date(2026, 12, 29)),
        ("2026-12-29T00:00:00.001Z", date(2026, 12, 29)),
        ("2026-12-29T00:00:01.000Z", date(2026, 12, 28)),
        ("2026-12-29", date(2026, 12, 29)),
        ("2026-12-29T01:00:00", date(2026, 12, 29)),
        ("2026-12-29T00:00:00-03:00", date(2026, 12, 29)),
        # Summer time, until 2019: midnight in Brazil was 02:00 UTC.
        ("2019-01-10T02:00:00.000Z", date(2019, 1, 10)),
        ("2026-12-29Tnonsense", date(2026, 12, 29)),
    ],
)
def test_the_day_is_brazils(sent, day):
    assert transaction_day(sent) == day


def test_a_day_that_cannot_be_read_is_refused():
    with pytest.raises(ValueError):
        transaction_day("not a date")


def _raw(external_id: str, sent: str, status: str = "POSTED", *, amount: float = -132.2, **card) -> dict:
    raw = {
        "id": external_id, "description": "Débito automático ENERGIA", "amount": amount,
        "date": sent, "type": "DEBIT", "status": status, "currencyCode": "BRL",
    }
    return {**raw, "creditCardMetadata": card} if card else raw


def _read(raw: dict):
    return PluggyProvider._parse_transaction(raw, "auto")


def test_an_installments_purchase_date_is_brazils_too():
    purchase = "2026-01-20T02:55:45.000Z"
    read = _read(_raw("t", "2026-02-03T03:00:00.000Z", installmentNumber=2, totalInstallments=10, purchaseDate=purchase))
    assert read.date == date(2026, 2, 3)
    assert read.installment_purchase_date == date(2026, 1, 19)
    assert read.previous_installment_purchase_date == date(2026, 1, 20)


def test_a_purchase_by_day_has_one_reading():
    read = _read(_raw("t", "2026-02-03T03:00:00.000Z", purchaseDate="2026-01-20T15:00:00.000Z"))
    assert read.installment_purchase_date == date(2026, 1, 20)
    assert read.previous_installment_purchase_date is None


def test_a_future_installment_moves_from_the_purchases_day_in_brazil():
    """Mercado Pago's rule compares the two moments as sent, so it still holds."""
    purchase = "2026-06-01T01:26:40.000Z"
    read = _read(_raw("t", purchase, "PENDING", installmentNumber=3, totalInstallments=10, purchaseDate=purchase))
    assert read.date == date(2026, 7, 31)


def test_a_holdings_value_date_is_brazils():
    holding = _build_holding_data({
        "id": "h", "name": "Tesouro", "balance": 10, "date": "2026-12-28T01:39:18.000Z",
        "dueDate": "2031-03-01T03:00:00.000Z",
    })
    assert holding is not None
    assert holding.value_date == date(2026, 12, 27)
    assert holding.maturity_date == date(2031, 3, 1)


def test_a_value_date_of_the_year_one_does_not_break_the_sync():
    holding = _build_holding_data({"id": "h", "name": "CDB", "balance": 10, "date": "0001-01-01T01:00:00Z"})
    assert holding is not None
    assert holding.value_date == date(1, 1, 1)


@pytest.mark.parametrize(("arrived_on", "scheduled"), [(27, True), (28, False)])
def test_a_pending_row_is_scheduled_by_brazils_day(arrived_on, scheduled):
    """One that arrives on its own day already happened (ADR F0019)."""
    assert is_scheduled(
        status="pending", day=_read(_raw("p", LATE, "PENDING")).date, source="sync",
        created_at=datetime(2026, 12, arrived_on, 15, tzinfo=timezone.utc), account_type="checking",
        today=date(2026, 12, 28), zone=ZoneInfo("America/Sao_Paulo"),
    ) is scheduled


# --- Syncing again over rows the older parser stored --------------------------


async def _account(session, user, workspace, type_="checking"):
    conn = BankConnection(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, provider="pluggy",
        external_id=f"item-{uuid.uuid4().hex[:8]}", institution_name="Itaú",
        credentials={"item_id": "i"}, status="active", settings={},
        last_sync_at=datetime.now(timezone.utc), created_at=datetime.now(timezone.utc),
    )
    session.add(conn)
    await session.flush()
    account = Account(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, connection_id=conn.id,
        external_id="acc-1", name="Conta", type=type_, balance=Decimal("0"), currency="BRL",
        statement_close_day=3 if type_ == "credit_card" else None,
        payment_due_day=10 if type_ == "credit_card" else None,
    )
    session.add(account)
    await session.commit()
    return conn, account


def _stored(conn, account, raw: dict, on: date, **fields) -> Transaction:
    values = {
        "id": uuid.uuid4(), "user_id": account.user_id, "workspace_id": account.workspace_id,
        "account_id": account.id, "external_id": raw["id"], "source_connection_id": conn.id,
        "description": raw["description"], "original_description": raw["description"],
        "amount": Decimal(str(abs(raw["amount"]))), "date": on, "effective_date": on,
        "type": "debit", "currency": "BRL", "source": "sync",
        "status": "pending" if raw["status"] == "PENDING" else "posted", "raw_data": raw,
    }
    return Transaction(**{**values, **fields})


async def _sync(session, conn, account, listed: list[dict]) -> list[Transaction]:
    """Sync the connection over Pluggy's real parser; returns the synced rows."""
    provider = PluggyProvider()
    acc = AccountData(
        external_id="acc-1", name="Conta", type=account.type, balance=Decimal("0"), currency="BRL",
        statement_close_day=account.statement_close_day, payment_due_day=account.payment_due_day,
    )
    rows = [_read(raw) for raw in listed]
    account_id = account.id
    with patch.multiple(
        provider,
        refresh_credentials=AsyncMock(return_value=conn.credentials),
        get_accounts=AsyncMock(return_value=[acc]),
        get_bills=AsyncMock(return_value=[]),
        get_holdings=AsyncMock(return_value=[]),
        get_institution_logo=AsyncMock(return_value=None),
        trigger_refresh=AsyncMock(return_value=None),
        get_transactions=AsyncMock(return_value=rows),
        get_transactions_by_date=AsyncMock(return_value=rows),
    ), patch("app.services.connection_service.get_provider", return_value=provider):
        await sync_connection(session, conn.id, account.workspace_id, account.user_id)
    session.expire_all()
    return list(await session.scalars(
        select(Transaction).where(Transaction.account_id == account_id, Transaction.source == "sync")
        .order_by(Transaction.date, Transaction.external_id)
    ))


async def test_a_new_row_is_stored_on_brazils_day(session, test_user, test_workspace):
    conn, account = await _account(session, test_user, test_workspace)
    [row] = await _sync(session, conn, account, [_raw("a", LATE)])
    assert (row.date, row.effective_date) == (date(2026, 12, 28), date(2026, 12, 28))


async def test_a_stored_row_listed_again_is_one_row_with_its_date(session, test_user, test_workspace):
    """The sync matches it by id and never rewrites a date."""
    conn, account = await _account(session, test_user, test_workspace)
    session.add(_stored(conn, account, _raw("a", LATE), date(2026, 12, 29)))
    await session.commit()
    [row] = await _sync(session, conn, account, [_raw("a", LATE)])
    assert row.date == date(2026, 12, 29)


@pytest.mark.parametrize(
    ("pending_sent", "stored_on", "posted_sent"),
    [
        # Stored by the older parser, one day late.
        (LATE, date(2026, 12, 29), LATE),
        ("2026-12-29T03:00:00.000Z", date(2026, 12, 29), LATE),
        # Stored by this one, then posted at another hour of the same UTC day.
        (LATE, date(2026, 12, 28), "2026-12-29T03:00:00.000Z"),
        # The pending row on Brazil's day, posted late that evening.
        ("2026-12-28T03:00:00.000Z", date(2026, 12, 28), LATE),
    ],
)
async def test_a_pending_row_posted_under_a_new_id_is_still_one(
    session, test_user, test_workspace, pending_sent, stored_on, posted_sent,
):
    conn, account = await _account(session, test_user, test_workspace)
    session.add(_stored(conn, account, _raw("p", pending_sent, "PENDING"), stored_on))
    await session.commit()
    [row] = await _sync(session, conn, account, [_raw("q", posted_sent)])
    assert (row.external_id, row.status) == ("q", "posted")


async def test_an_equal_charge_of_another_day_stays_apart(session, test_user, test_workspace):
    conn, account = await _account(session, test_user, test_workspace)
    session.add(_stored(conn, account, _raw("p", "2026-12-27T15:00:00.000Z", "PENDING"), date(2026, 12, 27)))
    await session.commit()
    rows = await _sync(session, conn, account, [
        _raw("p", "2026-12-27T15:00:00.000Z", "PENDING"), _raw("q", LATE),
    ])
    assert [row.external_id for row in rows] == ["p", "q"]


async def test_an_installment_finds_the_purchase_stored_a_day_late(session, test_user, test_workspace):
    """The older purchase date still names the purchase: a reissued installment
    is one row, and the next one takes the category of the last."""
    from app.models.category import Category

    conn, account = await _account(session, test_user, test_workspace, "credit_card")
    category = Category(id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Viagem")
    session.add(category)
    await session.flush()
    category_id = category.id

    def parcel(external_id: str, number: int, sent: str) -> dict:
        return _raw(external_id, sent, amount=132.2, installmentNumber=number, totalInstallments=3,
                    totalAmount=396.6, purchaseDate="2026-10-24T01:16:55.000Z")

    session.add(_stored(
        conn, account, parcel("a-1", 1, "2026-10-24T01:16:55.000Z"), date(2026, 10, 24),
        category_id=category_id, installment_number=1, total_installments=3,
        installment_total_amount=Decimal("396.60"), installment_purchase_date=date(2026, 10, 24),
    ))
    await session.commit()
    rows = await _sync(session, conn, account, [
        parcel("b-1", 1, "2026-10-24T01:16:55.000Z"), parcel("b-2", 2, "2026-11-03T03:00:00.000Z"),
    ])
    assert [row.installment_number for row in rows] == [1, 2]
    assert rows[1].category_id == category_id


# --- Correcting the stored rows -----------------------------------------------


async def test_the_correction_moves_only_what_the_older_parser_dated(session, test_user, test_workspace):
    conn, account = await _account(session, test_user, test_workspace)
    late = _stored(conn, account, _raw("late", "2027-01-01T02:59:59.999Z"), date(2027, 1, 1))
    right = _stored(conn, account, _raw("right", "2026-12-29T03:00:00.000Z"), date(2026, 12, 29))
    edited = _stored(conn, account, _raw("edited", LATE), date(2026, 12, 20))
    adopted = _stored(
        conn, account, {**_raw("adopted", LATE), ADOPTED_MANUAL_KEY: True}, date(2026, 12, 29),
    )
    session.add_all([late, right, edited, adopted])
    await session.commit()

    journal, counts = await correct(session)
    await session.commit()

    assert (late.date, late.effective_date) == (date(2026, 12, 31), date(2026, 12, 31))
    assert (right.date, edited.date, adopted.date) == (
        date(2026, 12, 29), date(2026, 12, 20), date(2026, 12, 29),
    )
    [count] = counts.values()
    assert count["date"] == 1 and count["date, another month"] == 1
    assert count["kept, another date"] == 2

    assert (await correct(session))[0] == []  # a second run finds nothing
    late.effective_date = date(2027, 2, 1)
    assert await undo(session, journal) == {"put back": 1, "changed since, kept": 1}
    assert (late.date, late.effective_date) == (date(2027, 1, 1), date(2027, 2, 1))


async def test_the_correction_moves_a_card_row_to_its_cycle(session, test_user, test_workspace):
    """Closing on the 3rd, a purchase late on the 2nd is of the bill before."""
    conn, account = await _account(session, test_user, test_workspace, "credit_card")
    sent = "2026-12-03T01:00:00.000Z"
    raw = _raw("c", sent, installmentNumber=1, totalInstallments=2, purchaseDate=sent)
    fields = {"installment_number": 1, "total_installments": 2, "installment_purchase_date": date(2026, 12, 3)}
    cycle = _stored(conn, account, raw, date(2026, 12, 3), **fields)
    cycle.effective_date = date(2027, 1, 10)
    by_hand = _stored(
        conn, account, {**raw, "id": "h"}, date(2026, 12, 3), **fields,
        effective_bill_date=date(2027, 3, 10),
    )
    by_hand.effective_date = date(2027, 3, 10)
    session.add_all([cycle, by_hand])
    await session.commit()

    await correct(session)

    assert (cycle.date, cycle.effective_date) == (date(2026, 12, 2), date(2026, 12, 10))
    assert cycle.installment_purchase_date == date(2026, 12, 2)
    assert (by_hand.date, by_hand.effective_date) == (date(2026, 12, 2), date(2027, 3, 10))


async def test_a_corrected_row_synced_again_stays_corrected(session, test_user, test_workspace):
    conn, account = await _account(session, test_user, test_workspace)
    session.add(_stored(conn, account, _raw("a", LATE), date(2026, 12, 29)))
    await session.commit()
    await correct(session)
    await session.commit()
    [row] = await _sync(session, conn, account, [_raw("a", LATE)])
    assert row.date == date(2026, 12, 28)

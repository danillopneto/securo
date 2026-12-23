"""A pending card row takes the bill the bank forecasts for it (ADR F0025).

Itaú lists the next installment of a purchase before it posts, dated on the
bill's due day and with `billForecastDate` naming the month that bill is due.
Cycle math from that date files it one bill late.
"""

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from app.models.account import Account
from app.models.bank_connection import BankConnection
from app.models.transaction import Transaction
from app.providers.base import AccountData, TransactionData
from app.services.account_service import _recompute_effective_dates
from app.services.card_bill_forecast import forecast_due_date
from app.services.connection_service import sync_connection
from app.services.credit_card_service import apply_effective_date

CARD = SimpleNamespace(type="credit_card", statement_close_day=3, payment_due_day=9)


def _row(month="2027-01", *, status="pending", bill_id=None, on=date(2027, 1, 9), override=None):
    return SimpleNamespace(
        status=status, bill_id=bill_id, date=on, effective_bill_date=override, effective_date=None,
        raw_data={"creditCardMetadata": {"billForecastDate": month}} if month is not None else {},
    )


def test_a_pending_installment_dated_on_the_due_day_lands_in_the_forecast_bill():
    row = _row()
    apply_effective_date(row, CARD)
    assert row.effective_date == date(2027, 1, 9)


def test_without_a_forecast_the_cycle_decides():
    row = _row(month=None)
    apply_effective_date(row, CARD)
    assert row.effective_date == date(2027, 2, 9)


@pytest.mark.parametrize(
    "row",
    [
        _row(status="posted"),
        _row(bill_id=uuid.uuid4()),
        _row(month="2027-13"),
        _row(month="janeiro"),
        _row(month=202701),
    ],
    ids=["posted", "linked to a bill", "no such month", "not a month", "not text"],
)
def test_only_a_pending_unlinked_row_with_a_month_takes_the_forecast(row):
    assert forecast_due_date(row, CARD) is None


def test_a_forecast_due_before_the_charge_is_ignored():
    # C6 sent an annual fee pending on 29 Sep with the forecast "2026-09".
    row = _row(month="2026-09", on=date(2026, 9, 29))
    assert forecast_due_date(row, CARD) is None
    apply_effective_date(row, CARD)
    assert row.effective_date == date(2026, 10, 9)


def test_a_forecast_due_on_the_charge_day_is_taken():
    assert forecast_due_date(_row(month="2027-01", on=date(2027, 1, 9)), CARD) == date(2027, 1, 9)


def test_a_card_without_a_due_day_takes_no_forecast():
    assert forecast_due_date(_row(), SimpleNamespace(payment_due_day=None)) is None


def test_the_due_day_is_clamped_to_the_month():
    card = SimpleNamespace(type="credit_card", statement_close_day=25, payment_due_day=31)
    assert forecast_due_date(_row(month="2027-02"), card) == date(2027, 2, 28)


def test_the_bank_bill_and_the_manual_override_still_win():
    linked = _row()
    apply_effective_date(linked, CARD, bill_due_date=date(2027, 2, 9))
    assert linked.effective_date == date(2027, 2, 9)
    moved = _row(override=date(2027, 3, 9))
    apply_effective_date(moved, CARD)
    assert moved.effective_date == date(2027, 3, 9)


def test_a_row_off_a_card_keeps_its_date():
    row = _row()
    apply_effective_date(row, SimpleNamespace(type="checking"))
    assert row.effective_date == date(2027, 1, 9)


async def _card(session, user_id, workspace_id) -> tuple[BankConnection, Account]:
    conn = BankConnection(
        id=uuid.uuid4(), user_id=user_id, workspace_id=workspace_id, provider="test",
        external_id=f"ext-{uuid.uuid4().hex[:8]}", institution_name="Itaú",
        credentials={"token": "fake"}, status="active", settings={},
        last_sync_at=datetime.now(timezone.utc), created_at=datetime.now(timezone.utc),
    )
    session.add(conn)
    await session.flush()
    account = Account(
        id=uuid.uuid4(), user_id=user_id, workspace_id=workspace_id, connection_id=conn.id,
        external_id="card-1", name="Card", type="credit_card", balance=Decimal("0"),
        currency="BRL", statement_close_day=3, payment_due_day=9,
    )
    session.add(account)
    await session.commit()
    return conn, account


async def test_recomputing_a_card_keeps_the_forecast(session, test_user, test_workspace):
    _, account = await _card(session, test_user.id, test_workspace.id)
    row = Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=account.id,
        description="MAIS GENE 10/10", amount=Decimal("290"), date=date(2027, 1, 9), type="debit",
        currency="BRL", source="sync", status="pending", effective_date=date(2027, 2, 9),
        raw_data={"creditCardMetadata": {"billForecastDate": "2027-01"}},
    )
    session.add(row)
    await session.commit()
    await _recompute_effective_dates(session, account)
    assert row.effective_date == date(2027, 1, 9)


async def test_a_synced_pending_installment_lands_in_the_forecast_bill(session, test_user, test_workspace):
    conn, _ = await _card(session, test_user.id, test_workspace.id)
    provider = AsyncMock()
    provider.rereads_by_date = False
    provider.refresh_credentials = AsyncMock(return_value={"token": "t"})
    provider.get_accounts = AsyncMock(return_value=[
        AccountData(external_id="card-1", name="Card", type="credit_card", balance=Decimal("0"),
                    currency="BRL", statement_close_day=3, payment_due_day=9),
    ])
    provider.get_bills = AsyncMock(return_value=[])
    provider.get_holdings = AsyncMock(return_value=[])
    provider.get_transactions = AsyncMock(return_value=[
        TransactionData(
            external_id="gene-10", description="MAIS GENE 10/10", amount=Decimal("290"),
            date=date(2027, 1, 9), type="debit", currency="BRL", status="pending",
            raw_data={"creditCardMetadata": {"billForecastDate": "2027-01"}},
        ),
    ])
    provider.get_transactions_by_date = AsyncMock(return_value=[])
    with patch("app.services.connection_service.get_provider", return_value=provider), \
         patch("app.services.connection_service.detect_transfer_pairs", new_callable=AsyncMock), \
         patch("app.services.connection_service.stamp_primary_amount", new_callable=AsyncMock), \
         patch("app.services.connection_service.apply_rules_to_transaction", new_callable=AsyncMock):
        await sync_connection(session, conn.id, test_workspace.id, test_user.id)
    row = (await session.execute(
        select(Transaction).where(Transaction.external_id == "gene-10")
    )).scalar_one()
    assert row.effective_date == date(2027, 1, 9)

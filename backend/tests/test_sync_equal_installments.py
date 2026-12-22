"""Two equal installment purchases on one card (ADR F0027).

Two flights bought the same day for the same price, in six installments: the
bank lists each installment twice, under two ids, with one status. Both are
kept. An installment the bank lists posted on one bill and pending on the
next is still one (``test_sync_dedupes_advanced_installment_payment``).
"""

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, patch

from sqlalchemy import select

from app.models.account import Account
from app.models.bank_connection import BankConnection
from app.models.transaction import Transaction
from app.providers.base import AccountData, TransactionData
from app.services.connection_service import sync_connection


async def _card(session, user_id, workspace_id, *, synced: bool):
    conn = BankConnection(
        id=uuid.uuid4(), user_id=user_id, workspace_id=workspace_id, provider="test",
        external_id=f"ext-{uuid.uuid4().hex[:8]}", institution_name="Nubank",
        credentials={"token": "fake"}, status="active", settings={},
        last_sync_at=datetime.now(timezone.utc) if synced else None, created_at=datetime.now(timezone.utc),
    )
    session.add(conn)
    await session.flush()
    account = Account(
        id=uuid.uuid4(), user_id=user_id, workspace_id=workspace_id, connection_id=conn.id,
        external_id="card-1", name="Card", type="credit_card", balance=Decimal("0"),
        currency="BRL", statement_close_day=3, payment_due_day=10,
    )
    session.add(account)
    await session.commit()
    return conn, account


def _flight(external_id: str, number: int, on: date, status: str) -> TransactionData:
    return TransactionData(
        external_id=external_id, description="AZUL LINHAS AEREAS", amount=Decimal("88.02"),
        date=on, type="debit", currency="BRL", status=status,
        installment_number=number, total_installments=6,
        installment_total_amount=Decimal("528.12"), installment_purchase_date=date(2026, 9, 8),
    )


async def _sync(session, conn, workspace_id, user_id, rows: list[TransactionData]) -> None:
    provider = AsyncMock()
    provider.rereads_by_date = False
    provider.refresh_credentials = AsyncMock(return_value={"token": "t"})
    provider.get_accounts = AsyncMock(return_value=[
        AccountData(external_id="card-1", name="Card", type="credit_card", balance=Decimal("0"),
                    currency="BRL", statement_close_day=3, payment_due_day=10),
    ])
    provider.get_bills = AsyncMock(return_value=[])
    provider.get_holdings = AsyncMock(return_value=[])
    provider.get_transactions = AsyncMock(return_value=rows)
    provider.get_transactions_by_date = AsyncMock(return_value=[])
    with patch("app.services.connection_service.get_provider", return_value=provider), \
         patch("app.services.connection_service.detect_transfer_pairs", new_callable=AsyncMock), \
         patch("app.services.connection_service.stamp_primary_amount", new_callable=AsyncMock), \
         patch("app.services.connection_service.apply_rules_to_transaction", new_callable=AsyncMock):
        await sync_connection(session, conn.id, workspace_id, user_id)


async def _ids(session, account) -> list[str]:
    rows = await session.scalars(select(Transaction.external_id).where(Transaction.account_id == account.id, Transaction.source == "sync"))
    return sorted(rows)


async def test_two_equal_purchases_are_both_kept(session, test_user, test_workspace):
    conn, account = await _card(session, test_user.id, test_workspace.id, synced=False)
    await _sync(session, conn, test_workspace.id, test_user.id, [
        _flight("a-1", 1, date(2026, 9, 8), "posted"),
        _flight("b-1", 1, date(2026, 9, 8), "posted"),
        _flight("a-4", 4, date(2026, 12, 8), "pending"),
        _flight("b-4", 4, date(2026, 12, 8), "pending"),
    ])
    assert await _ids(session, account) == ["a-1", "a-4", "b-1", "b-4"]


async def test_a_wider_read_brings_back_the_twin_an_earlier_sync_dropped(session, test_user, test_workspace):
    conn, account = await _card(session, test_user.id, test_workspace.id, synced=True)
    session.add(Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=account.id,
        external_id="a-1", description="AZUL LINHAS AEREAS", amount=Decimal("88.02"), date=date(2026, 9, 8),
        type="debit", currency="BRL", source="sync", status="posted", effective_date=date(2026, 10, 10),
        installment_number=1, total_installments=6, installment_purchase_date=date(2026, 9, 8),
        source_connection_id=conn.id,
    ))
    await session.commit()
    await _sync(session, conn, test_workspace.id, test_user.id, [
        _flight("a-1", 1, date(2026, 9, 8), "posted"),
        _flight("b-1", 1, date(2026, 9, 8), "posted"),
    ])
    assert await _ids(session, account) == ["a-1", "b-1"]


async def test_a_reissued_installment_is_still_one(session, test_user, test_workspace):
    """The bank lists the installment again under a new id, the old one gone."""
    conn, account = await _card(session, test_user.id, test_workspace.id, synced=False)
    await _sync(session, conn, test_workspace.id, test_user.id, [_flight("a-4", 4, date(2026, 12, 8), "pending")])
    await _sync(session, conn, test_workspace.id, test_user.id, [_flight("c-4", 4, date(2026, 12, 8), "pending")])
    assert len(await _ids(session, account)) == 1

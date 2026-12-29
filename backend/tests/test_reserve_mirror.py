"""The bare second line of a savings box movement is set aside (ADR F0033)."""
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from app.core.app_clock import app_today
from app.models.account import Account
from app.models.bank_connection import BankConnection
from app.models.transaction import Transaction
from app.providers.base import AccountData, TransactionData
from app.services.connection_service import sync_connection
from app.services.reserve_mirror_service import ignore_mirrored_reserve_lines
from app.services.transfer_detection_service import detect_transfer_pairs

pytestmark = pytest.mark.asyncio

NOON = datetime.combine(
    app_today() - timedelta(days=3), datetime.min.time(), tzinfo=timezone.utc
) + timedelta(hours=12)


def _stamp(moment):
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


@pytest.fixture
async def bank(session, test_user, test_workspace):
    conn = BankConnection(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        provider="pluggy", external_id="item-mp", institution_name="Mercado Pago",
        credentials={"item_id": "item-mp"}, status="active", settings={},
        created_at=datetime.now(timezone.utc),
    )
    session.add(conn)
    await session.flush()
    account = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        connection_id=conn.id, external_id="mp-checking", name="Mercado Pago",
        type="checking", balance=Decimal("0"), currency="BRL",
    )
    session.add(account)
    await session.commit()
    return conn, account


async def _line(session, account, words, kind, *, amount="100.00", ms=0, moment=NOON, **extra):
    when = moment + timedelta(milliseconds=ms)
    tx = Transaction(
        id=uuid.uuid4(), user_id=account.user_id, workspace_id=account.workspace_id,
        account_id=account.id, external_id=uuid.uuid4().hex,
        description=extra.pop("description", words), amount=Decimal(amount), currency="BRL",
        date=when.date(), effective_date=when.date(), type=kind, source="sync", status="posted",
        raw_data={"description": words, "date": _stamp(when)}, **extra,
    )
    session.add(tx)
    await session.commit()
    return tx


async def test_the_bare_line_of_a_deposit_and_of_a_withdrawal_is_ignored(session, bank):
    conn, account = bank
    left = await _line(session, account, "Dinheiro reservado Cofrinho 120", "debit")
    box = await _line(session, account, "Dinheiro reservado", "credit", ms=57)
    back = await _line(session, account, "Dinheiro retirado CDB 120", "credit", amount="40.00", ms=106)
    box_out = await _line(session, account, "Dinheiro retirado", "debit", amount="40.00")

    touched = await ignore_mirrored_reserve_lines(
        session, conn, [left.id, box.id, back.id, box_out.id]
    )

    assert touched == {account.id}
    assert box.is_ignored and box_out.is_ignored
    assert not left.is_ignored and not back.is_ignored


async def test_the_banks_words_are_read_not_the_renamed_ones(session, bank):
    conn, account = bank
    left = await _line(
        session, account, "Dinheiro reservado Cofrinho 120", "debit", description="Reserva",
    )
    box = await _line(session, account, "Dinheiro reservado", "credit", ms=57, description="Reserva")

    await ignore_mirrored_reserve_lines(session, conn, [left.id, box.id])

    assert box.is_ignored and not left.is_ignored


@pytest.mark.parametrize("changes", [
    {"ms": 1500},
    {"amount": "100.01"},
    {"words": "Dinheiro retirado", "kind": "debit"},
    {"words": "Pix recebido"},
    {"kind": "debit"},
])
async def test_a_line_that_is_not_the_other_side_counts(session, bank, changes):
    conn, account = bank
    left = await _line(session, account, "Dinheiro reservado Cofrinho 120", "debit")
    fields = {"words": "Dinheiro reservado", "kind": "credit", "ms": 57, **changes}
    other = await _line(session, account, fields.pop("words"), fields.pop("kind"), **fields)

    assert await ignore_mirrored_reserve_lines(session, conn, [left.id, other.id]) == set()
    assert not other.is_ignored and not left.is_ignored


@pytest.mark.parametrize("released, received", [("2.16", "2.14"), ("152.35", "149.41"), ("5.00", "5.00")])
async def test_the_release_that_pays_a_purchase_is_ignored(session, bank, released, received):
    """Its amount is a little above what reaches the account (ADR F0057)."""
    conn, account = bank
    release = await _line(session, account, "Liberação de dinheiro", "debit", amount=released)
    back = await _line(
        session, account, "Dinheiro retirado Cofrinho Mercado Livre", "credit", amount=received, ms=209,
    )

    assert await ignore_mirrored_reserve_lines(session, conn, [release.id, back.id]) == {account.id}
    assert release.is_ignored and not back.is_ignored


async def test_a_release_may_come_in_a_later_sync(session, bank):
    conn, account = bank
    back = await _line(
        session, account, "Dinheiro retirado Cofrinho Mercado Livre", "credit", amount="149.41", ms=209,
    )
    release = await _line(session, account, "Liberação de dinheiro", "debit", amount="152.35")

    assert await ignore_mirrored_reserve_lines(session, conn, [release.id]) == {account.id}
    assert release.is_ignored and not back.is_ignored


@pytest.mark.parametrize("release, back", [
    # Less than what came back, or far more: another movement.
    ({"amount": "99.00"}, {}),
    ({"amount": "106.00"}, {}),
    ({"amount": "102.00", "ms": -1500}, {}),
    # Money a sale releases comes in, and it is money of its own.
    ({"amount": "102.00", "kind": "credit"}, {}),
    ({"amount": "102.00"}, {"words": "Pix recebido"}),
    # Only a release may differ in amount.
    ({"amount": "102.00", "words": "Dinheiro retirado"}, {}),
])
async def test_a_release_without_its_withdrawal_counts(session, bank, release, back):
    conn, account = bank
    out = {"words": "Liberação de dinheiro", "kind": "debit", **release}
    into = {"words": "Dinheiro retirado Cofrinho Mercado Livre", "kind": "credit", "ms": 100, **back}
    one = await _line(session, account, out.pop("words"), out.pop("kind"), **out)
    two = await _line(session, account, into.pop("words"), into.pop("kind"), **into)

    assert await ignore_mirrored_reserve_lines(session, conn, [one.id, two.id]) == set()
    assert not one.is_ignored and not two.is_ignored


async def test_two_releases_seconds_apart_keep_their_own_withdrawals(session, bank):
    conn, account = bank
    rows = []
    for ms, released, received in ((0, "152.35", "149.41"), (14650, "5.00", "4.90")):
        rows.append(await _line(session, account, "Liberação de dinheiro", "debit", amount=released, ms=ms))
        rows.append(await _line(
            session, account, "Dinheiro retirado Cofrinho Mercado Livre", "credit", amount=received, ms=ms + 209,
        ))

    await ignore_mirrored_reserve_lines(session, conn, [row.id for row in rows])

    assert [row.is_ignored for row in rows] == [True, False, True, False]


async def test_each_line_is_in_one_pair_at_most(session, bank):
    conn, account = bank
    left = await _line(session, account, "Dinheiro reservado Cofrinho 120", "debit")
    near = await _line(session, account, "Dinheiro reservado", "credit", ms=57)
    far = await _line(session, account, "Dinheiro reservado", "credit", ms=600)

    await ignore_mirrored_reserve_lines(session, conn, [left.id, near.id, far.id])

    assert near.is_ignored and not far.is_ignored


async def test_a_date_without_a_time_says_nothing(session, bank):
    conn, account = bank
    midnight = NOON.replace(hour=0)
    left = await _line(session, account, "Dinheiro reservado Cofrinho 120", "debit", moment=midnight)
    box = await _line(session, account, "Dinheiro reservado", "credit", moment=midnight)

    assert await ignore_mirrored_reserve_lines(session, conn, [left.id, box.id]) == set()


async def test_history_and_a_line_brought_back_stay(session, bank):
    conn, account = bank
    await _line(session, account, "Dinheiro reservado Cofrinho 120", "debit")
    box = await _line(session, account, "Dinheiro reservado", "credit", ms=57)
    later = await _line(
        session, account, "Dinheiro reservado Cofrinho 120", "debit",
        moment=NOON + timedelta(hours=1),
    )

    assert await ignore_mirrored_reserve_lines(session, conn, []) == set()
    assert await ignore_mirrored_reserve_lines(session, conn, [later.id]) == set()
    assert not box.is_ignored


async def test_the_partner_may_come_in_a_later_sync(session, bank):
    conn, account = bank
    box = await _line(session, account, "Dinheiro reservado", "credit", ms=57)
    left = await _line(session, account, "Dinheiro reservado Cofrinho 120", "debit")

    assert await ignore_mirrored_reserve_lines(session, conn, [left.id]) == {account.id}
    assert box.is_ignored


async def test_linked_lines_and_other_providers_are_left_alone(session, bank):
    conn, account = bank
    left = await _line(session, account, "Dinheiro reservado Cofrinho 120", "debit")
    box = await _line(
        session, account, "Dinheiro reservado", "credit", ms=57, transfer_pair_id=uuid.uuid4(),
    )
    assert await ignore_mirrored_reserve_lines(session, conn, [left.id, box.id]) == set()

    box.transfer_pair_id = None
    conn.provider = "test"
    await session.commit()
    assert await ignore_mirrored_reserve_lines(session, conn, [left.id, box.id]) == set()


async def test_the_pix_that_funded_the_box_pairs_with_the_pix_received(
    session, bank, test_user, test_workspace
):
    conn, account = bank
    other = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        name="Inter", type="checking", balance=Decimal("0"), currency="BRL",
    )
    session.add(other)
    await session.commit()
    received = await _line(session, account, "Pix recebido", "credit", ms=-30000)
    left = await _line(session, account, "Dinheiro reservado Cofrinho 120", "debit")
    box = await _line(session, account, "Dinheiro reservado", "credit", ms=57)
    await ignore_mirrored_reserve_lines(session, conn, [received.id, left.id, box.id])
    await session.commit()

    # The bank the Pix left is another connection, read later.
    sent = await _line(session, other, "Pix enviado", "debit", ms=-31000)
    await detect_transfer_pairs(session, test_workspace.id, candidate_ids=[sent.id])

    for tx in (received, box, sent):
        await session.refresh(tx)
    assert box.transfer_pair_id is None
    assert sent.transfer_pair_id is not None
    assert sent.transfer_pair_id == received.transfer_pair_id


async def test_a_sync_sets_it_aside_and_squares_the_opening_balance(
    session, bank, test_user, test_workspace
):
    conn, account = bank

    def data(words, kind, ms):
        when = NOON + timedelta(milliseconds=ms)
        return TransactionData(
            external_id=f"{words}-{kind}", description=words, amount=Decimal("5000.00"),
            date=when.date(), type=kind, currency="BRL", status="posted",
            raw_data={"description": words, "date": _stamp(when)},
        )

    provider = AsyncMock()
    provider.name = "pluggy"
    provider.refresh_credentials.return_value = conn.credentials
    provider.get_accounts.return_value = [AccountData(
        external_id="mp-checking", name="Mercado Pago", type="checking",
        balance=Decimal("0"), currency="BRL",
    )]
    provider.get_transactions.return_value = [
        data("Pix recebido", "credit", -30000),
        data("Dinheiro reservado Cofrinho da virada", "debit", 0),
        data("Dinheiro reservado", "credit", 200),
    ]
    provider.get_holdings.return_value = []
    provider.get_bills.return_value = []
    with patch("app.services.connection_service.get_provider", return_value=provider):
        await sync_connection(session, conn.id, test_workspace.id, test_user.id)

    rows = {tx.description: tx for tx in (await session.execute(
        select(Transaction).where(Transaction.account_id == account.id)
    )).scalars()}
    assert rows["Dinheiro reservado"].is_ignored
    assert not rows["Dinheiro reservado Cofrinho da virada"].is_ignored
    # Pix in, reserve out: nothing left for an opening balance to explain.
    assert "Saldo inicial" not in rows

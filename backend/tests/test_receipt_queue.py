"""Receipts sent before their transaction arrives (ADR F0039).

Every shop, product and price here is made up."""

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch

import pytest
import pytest_asyncio
from sqlalchemy import func, select, update

from app.agents.providers.base import LLMAuthError, LLMUnavailableError
from app.core.app_clock import app_today
from app.models.notification import Notification
from app.models.purchase_item import PurchaseItem, PurchaseItemRead, PurchaseReceipt
from app.models.queued_receipt import QueuedReceipt
from app.models.transaction import Transaction
from app.models.transaction_attachment import TransactionAttachment
from app.models.workspace import Workspace
from app.schemas.purchase_items import PurchaseItemsWrite
from app.services import document_ai_settings_service as ai_settings
from app.services import purchase_item_service
from app.services import receipt_queue_service as service
from app.services.account_closing_service import stored_files
from app.services.document_reader import ReaderError
from app.services.push_text import render as push_text
from app.services.receipt_queue_matching import names_agree
from app.services.receipt_queue_reader import PROMPT, clean_receipt
from app.services.receipt_queue_service import ReceiptQueueError
from tests.test_document_ai import FakeProvider, MemoryStorage, png_bytes, turn_on

SHOP = "Supermercado Girassol Ltda"
DAY = app_today() - timedelta(days=2)


def answer(**changes):
    return {
        "merchant": SHOP, "date": DAY.isoformat(), "kind": "purchase", "card_last4": None,
        "currency": "BRL", "total": "38.88", "discount": None, "extra": None,
        "photos": [{"photo": 1, "lines": [
            {"n": 1, "description": "ARROZ BRANCO 5KG", "quantity": 1, "unit": "UN", "unit_price": "27.90", "amount": "27.90"},
            {"n": 2, "description": "LEITE INTEGRAL 1L", "quantity": 2, "unit": "UN", "unit_price": "5.49", "amount": "10.98"},
        ]}],
    } | changes


@pytest.fixture
def storage():
    memory = MemoryStorage()
    with (
        patch("app.services.receipt_queue_service.get_storage_provider", return_value=memory),
        patch("app.services.attachment_service.get_storage_provider", return_value=memory),
    ):
        yield memory


@pytest.fixture(autouse=True)
def read_queue():
    with patch("app.tasks.receipt_queue_tasks.read_receipt.delay") as delay:
        yield delay


@pytest_asyncio.fixture
async def ready(session, test_workspace, test_user, storage):
    # The model reads images: qwen2.5vl.
    return await turn_on(session, test_workspace, test_user)


@pytest_asyncio.fixture
async def purchase(session, test_workspace, test_user, test_account):
    async def make(**changes):
        values = {
            "description": "GIRASSOL SUPERM*LOJA 12", "amount": Decimal("38.88"), "currency": "BRL",
            "date": DAY, "effective_date": DAY, "type": "debit", "source": "sync", "status": "posted",
        } | changes
        row = Transaction(
            id=uuid.uuid4(), workspace_id=test_workspace.id, user_id=test_user.id, account_id=test_account.id, **values
        )
        session.add(row)
        await session.commit()
        return row

    return make


@pytest_asyncio.fixture
async def send(session, test_workspace, test_user, ready):
    """Send one receipt and have it read, as the worker does."""
    count = 0

    async def go(reply=None, *, photos=1, error=None):
        nonlocal count
        uploads = []
        for _ in range(photos):
            count += 1
            # Bytes after the image's end: another file, the same picture.
            uploads.append((f"cupom {count}.png", png_bytes() + bytes([count])))
        receipt = await service.add_receipt(session, test_workspace.id, test_user.id, uploads)
        provider = FakeProvider([] if error else [reply or answer()], error=error)
        with (
            patch.object(ai_settings, "build_provider", return_value=provider),
            patch("app.services.purchase_items_reader.RETRY_DELAYS", ()),
        ):
            await service.run_read(session, test_workspace.id, receipt.id)
        return await fetch(session, receipt.id)

    return go


async def fetch(session, receipt_id):
    return await session.scalar(
        select(QueuedReceipt).where(QueuedReceipt.id == receipt_id).execution_options(populate_existing=True)
    )


async def count_of(session, model, transaction_id):
    return await session.scalar(select(func.count()).where(model.transaction_id == transaction_id))


async def told(session, kind):
    rows = await session.scalars(
        select(Notification).where(Notification.kind == kind).execution_options(populate_existing=True)
    )
    return rows.all()


# --- What the reader keeps ------------------------------------------------------------


def test_the_prompt_asks_for_the_shop_and_for_the_items():
    for word in ('"merchant"', '"date"', '"card_last4"', '"currency"', '"photos"'):
        assert PROMPT.count(f"{word}:") == 1


def test_a_receipt_without_products_is_still_read():
    read = clean_receipt(answer(photos=[], merchant="Maria Exemplo"))
    assert read["items"] is None
    assert (read["merchant"], read["total"], read["purchased_on"]) == ("Maria Exemplo", Decimal("38.88"), DAY)


@pytest.mark.parametrize("day", ["2019-01-01", "not a day", None, (app_today() + timedelta(days=40)).isoformat()])
def test_a_day_that_cannot_be_is_dropped(day):
    assert clean_receipt(answer(date=day))["purchased_on"] is None


@pytest.mark.parametrize("card,kept", [("**** 1234", "1234"), ("123", None), (None, None), ("5555 6666 7777 8888", "8888")])
def test_the_card_is_its_last_four_digits(card, kept):
    assert clean_receipt(answer(card_last4=card))["card_digits"] == kept


def test_a_photo_of_something_else_is_refused():
    with pytest.raises(ReaderError) as refused:
        clean_receipt({"photos": []})
    assert refused.value.code == "not_a_receipt"


# --- The shop's name ------------------------------------------------------------------


@pytest.mark.parametrize("merchant,description,agree", [
    (SHOP, "GIRASSOL SUPERM*LOJA 12", True),
    (SHOP, "SUPERMERCADOGIRASSOL SAO PAULO", True),
    (SHOP, "SUPERMERCADO GIRASS", True),  # cut short by the statement
    ("Padaria São João", "PADARIA SAO JOAO", True),
    ("Pão & Cia", "PAO & CIA", True),  # nothing distinctive, but the same text
    (SHOP, "SUPERMERCADO MARGARIDA", False),
    (SHOP, "MP VENDA", False),
    ("Drogaria São Paulo", "RESTAURANTE SAO PAULO", False),
    (None, "GIRASSOL", False),
    (SHOP, None, False),
])
def test_names_agree_on_a_distinctive_word(merchant, description, agree):
    assert names_agree(merchant, description) is agree


# --- Linking by itself ------------------------------------------------------------------


async def test_the_only_match_with_the_name_is_linked(session, send, purchase, storage, test_user):
    bought = await purchase()
    receipt = await send(photos=2)
    assert (receipt.status, receipt.linked_by, receipt.transaction_id) == ("linked", "auto", bought.id)
    files = (await session.scalars(
        select(TransactionAttachment).where(TransactionAttachment.transaction_id == bought.id)
    )).all()
    assert len(files) == 2 and {f.user_id for f in files} == {test_user.id}
    assert all(f.storage_key in storage.files for f in files)
    kept = await session.scalar(select(PurchaseReceipt).where(PurchaseReceipt.transaction_id == bought.id))
    assert kept.total == Decimal("38.88")
    assert await count_of(session, PurchaseItem, bought.id) == 2
    [notice] = await told(session, "receipt_linked")
    assert notice.data == {"count": 1, "name": SHOP, "amount": "38.88", "currency": "BRL"}
    assert not await told(session, "receipt_review")


async def test_a_receipt_sent_first_waits_and_is_linked_when_the_purchase_lands(
    session, send, purchase, test_workspace
):
    receipt = await send()
    assert (receipt.status, receipt.attention_at) == ("waiting", None)
    bought = await purchase(date=DAY + timedelta(days=9))
    # No model is asked again.
    with patch.object(ai_settings, "build_provider", side_effect=AssertionError):
        assert await service.search(session, test_workspace.id) == []
    assert (await fetch(session, receipt.id)).transaction_id == bought.id


async def test_the_card_confirms_what_the_name_does_not(session, send, purchase):
    await purchase(description="MP VENDA", card_masked_number="4321")
    assert (await send(answer(card_last4="4321"))).status == "linked"


async def test_another_card_number_does_not_refuse_the_name(send, purchase):
    # A phone pays with a number of its own.
    await purchase(card_masked_number="4321")
    assert (await send(answer(card_last4="9999"))).status == "linked"


async def test_a_refund_looks_among_the_credits(send, purchase):
    await purchase()
    back = await purchase(type="credit")
    receipt = await send(answer(kind="refund"))
    assert receipt.transaction_id == back.id


async def test_two_equal_purchases_take_a_receipt_each(session, send, purchase, test_workspace):
    first, second = await send(), await send()
    # SQLite's clock counts whole seconds, so the two would tie.
    first.created_at -= timedelta(minutes=1)
    await session.commit()
    await purchase()
    await service.search(session, test_workspace.id)
    assert [(await fetch(session, r.id)).status for r in (first, second)] == ["linked", "waiting"]
    await purchase()
    await service.search(session, test_workspace.id)
    linked = {(await fetch(session, r.id)).transaction_id for r in (first, second)}
    assert len(linked) == 2 and None not in linked


def installments(amount, count, number=1, **changes):
    return {"amount": Decimal(amount), "installment_number": number, "total_installments": count} | changes


@pytest.mark.parametrize("total,amount,count", [
    ("207.93", "51.98", 4),  # the odd cent is on the last one
    ("207.93", "51.99", 4),  # on the first
    ("38.88", "9.72", 4),
    ("687.37", "62.57", 11),  # nine cents, all on the first
    ("10.01", "5.01", 2),
])
async def test_the_first_installment_takes_the_receipt(session, send, purchase, total, amount, count):
    first = await purchase(**installments(amount, count))
    await purchase(**installments(amount, count, 2))
    receipt = await send(answer(total=total))
    assert (receipt.status, receipt.transaction_id) == ("linked", first.id)


@pytest.mark.parametrize("row", [
    installments("9.72", 4, 2),  # a later month's
    installments("10.20", 4),  # with interest
    installments("9.72", 5),
    installments("9.72", None),
    installments("9.72", 4, date=DAY - timedelta(days=20)),
    installments("9.72", 4, type="credit"),
])
async def test_what_is_not_its_first_installment(send, purchase, row):
    await purchase(**row)
    assert (await send()).status == "waiting"


async def test_an_installment_without_the_shops_name_is_asked(session, send, purchase, test_workspace):
    row = await purchase(**installments("9.72", 4, description="MP VENDA"))
    receipt = await send()
    assert (receipt.status, receipt.reason) == ("review", "unconfirmed")
    [found] = (await service.read_one(session, test_workspace.id, receipt.id)).candidates
    assert (found.transaction_id, found.installments, found.amount) == (row.id, 4, Decimal("9.72"))


async def test_the_whole_total_wins_over_an_installment_by_chance(session, send, purchase):
    await purchase(**installments("9.72", 4, description="OUTRA LOJA"))
    whole = await purchase()
    assert (await send()).transaction_id == whole.id


async def test_the_whole_total_and_an_installment_of_the_same_shop_are_asked(send, purchase):
    await purchase(**installments("9.72", 4))
    await purchase()
    assert (await send()).reason == "several"


# --- Leaving it to a person ----------------------------------------------------------------


@pytest.mark.parametrize("rows,reply,reason", [
    ([{}, {}], {}, "several"),
    ([{"description": "MP VENDA"}], {}, "unconfirmed"),
    ([{"transfer_pair_id": uuid.uuid4()}], {}, "unconfirmed"),
    ([{}], {"date": None}, "unread"),
    ([{}], {"total": None}, "unread"),
])
async def test_what_is_not_certain_is_asked(session, send, purchase, rows, reply, reason):
    for row in rows:
        await purchase(**row)
    receipt = await send(answer(**reply))
    assert (receipt.status, receipt.reason) == ("review", reason)
    assert await session.scalar(select(func.count(TransactionAttachment.id))) == 0
    [notice] = await told(session, "receipt_review")
    assert notice.data["count"] == 1 and notice.resolved_at is None


@pytest.mark.parametrize("row", [
    {"amount": Decimal("38.89")},
    {"date": DAY - timedelta(days=4)},
    {"date": DAY + timedelta(days=11)},
    {"type": "credit"},
    {"is_ignored": True},
    {"currency": "USD"},
    {"source": "recurring", "status": "pending"},
    {"source": "opening_balance"},
])
async def test_what_cannot_be_the_purchase_is_not_a_match(send, purchase, row):
    await purchase(**row)
    assert (await send()).status == "waiting"


async def test_a_purchase_that_already_has_a_file_or_items_is_asked(
    session, send, purchase, test_workspace
):
    bought = await purchase()
    await purchase_item_service.save_items(
        session, test_workspace.id, bought.id, PurchaseItemsWrite.model_validate({"items": [{"description": "Typed"}]})
    )
    receipt = await send()
    assert (receipt.status, receipt.reason) == ("review", "has_receipt")
    # Linked by hand, the items the person typed stay.
    await service.link(session, test_workspace.id, receipt.id, bought.id)
    items = (await session.scalars(select(PurchaseItem).where(PurchaseItem.transaction_id == bought.id))).all()
    assert [item.description for item in items] == ["Typed"]
    assert (await fetch(session, receipt.id)).placed.keys() == {"attachments"}


async def test_after_ten_days_without_a_purchase_the_person_is_told(session, send, test_workspace):
    receipt = await send()
    await session.execute(update(QueuedReceipt).values(created_at=datetime.now(timezone.utc) - timedelta(days=11)))
    await session.commit()
    await service.search(session, test_workspace.id)
    receipt = await fetch(session, receipt.id)
    assert (receipt.status, receipt.reason) == ("review", "not_found")
    assert len(await told(session, "receipt_review")) == 1


async def test_a_late_purchase_still_links_and_ends_the_notice(session, send, purchase, test_workspace):
    receipt = await send()
    await session.execute(update(QueuedReceipt).values(created_at=datetime.now(timezone.utc) - timedelta(days=11)))
    await session.commit()
    await service.search(session, test_workspace.id)
    await purchase()
    await service.search(session, test_workspace.id)
    assert (await fetch(session, receipt.id)).status == "linked"
    [notice] = await told(session, "receipt_review")
    assert notice.resolved_at is not None


async def test_items_that_do_not_add_up_are_left_as_a_proposal(session, send, purchase, test_workspace):
    bought = await purchase(amount=Decimal("50.00"))
    receipt = await send(answer(total="50.00"))
    assert receipt.status == "linked"
    assert await count_of(session, PurchaseItem, bought.id) == 0
    shown = await purchase_item_service.get_items(session, test_workspace.id, bought.id)
    assert shown.saved is None and shown.proposal is not None and len(shown.proposal.items) == 2


# --- By hand, and back ---------------------------------------------------------------------


async def test_the_person_picks_any_transaction(session, send, purchase, test_workspace):
    # Paid with two cards: no transaction has the receipt's amount.
    half = await purchase(amount=Decimal("20.00"), description="GIRASSOL")
    receipt = await send()
    found = await service.candidates_for(session, test_workspace.id, receipt.id, "girassol")
    assert [c.transaction_id for c in found] == [half.id]
    assert [c.transaction_id for c in await service.candidates_for(session, test_workspace.id, receipt.id, "20,00")] == [half.id]
    assert await service.candidates_for(session, test_workspace.id, receipt.id, "%") == []
    linked = await service.link(session, test_workspace.id, receipt.id, half.id)
    assert (linked.status, linked.linked_by) == ("linked", "person")
    with pytest.raises(ReceiptQueueError) as refused:
        await service.link(session, test_workspace.id, receipt.id, half.id)
    assert refused.value.code == "already_linked"


# --- Correcting what was read ---------------------------------------------------------------


def corrected(**changes):
    return PurchaseItemsWrite.model_validate({
        "items": [{"description": "Arroz", "amount": "27.90"}], "currency": "BRL", "total": "38.88",
    } | changes)


async def test_items_a_person_saved_are_kept_as_they_are(session, send, purchase, test_workspace):
    receipt_id = (await send()).id
    shown = await service.save_items(session, test_workspace.id, receipt_id, corrected())
    assert shown.status == "waiting" and shown.items is not None
    assert [line.description for line in shown.items.items] == ["Arroz"]
    row_id = (await purchase()).id
    await service.search(session, test_workspace.id)
    # 27.90 is not 38.88, and the person said so.
    assert (await service.read_one(session, test_workspace.id, receipt_id)).items_state == "saved"
    assert await count_of(session, PurchaseItem, row_id) == 1


async def test_a_corrected_total_is_looked_for_at_once(session, send, purchase, test_workspace):
    receipt_id = (await send(answer(total="33.88"))).id
    row_id = (await purchase()).id
    await service.search(session, test_workspace.id)
    assert (await fetch(session, receipt_id)).status == "waiting"
    shown = await service.save_items(session, test_workspace.id, receipt_id, corrected())
    assert shown.status == "linked" and shown.transaction is not None
    assert shown.transaction.transaction_id == row_id
    assert len(await told(session, "receipt_linked")) == 1


async def test_all_items_can_be_taken_out(session, send, purchase, test_workspace):
    receipt_id = (await send()).id
    shown = await service.save_items(session, test_workspace.id, receipt_id, corrected(items=[], total=None))
    # A total left blank is the one that was read: without it nothing is found.
    assert (shown.items, shown.total) == (None, Decimal("38.88"))
    row_id = (await purchase()).id
    await service.search(session, test_workspace.id)
    assert (await fetch(session, receipt_id)).status == "linked"
    assert await count_of(session, PurchaseItem, row_id) == 0


async def test_an_attached_receipts_items_are_the_transactions(session, send, purchase, test_workspace):
    await purchase()
    receipt_id = (await send()).id
    with pytest.raises(ReceiptQueueError) as refused:
        await service.save_items(session, test_workspace.id, receipt_id, corrected())
    assert refused.value.code == "changed_meanwhile"


async def test_items_are_saved_through_the_route(client, auth_headers, viewer_auth_headers, send):
    receipt_id = (await send()).id
    url, body = f"/api/receipt-queue/{receipt_id}/items", corrected().model_dump(mode="json")
    assert (await client.put(url, json=body, headers=viewer_auth_headers)).status_code == 403
    assert (await client.put(url, json={"items": [{"description": " "}]}, headers=auth_headers)).status_code == 422
    saved = await client.put(url, json=body, headers=auth_headers)
    assert saved.status_code == 200
    assert saved.json()["items"]["items"][0]["amount"] == "27.90"


async def test_undo_takes_back_only_what_linking_left(session, send, purchase, storage, test_workspace, test_user):
    bought = await purchase()
    receipt = await send()
    session.add(TransactionAttachment(
        workspace_id=test_workspace.id, user_id=test_user.id, transaction_id=bought.id,
        filename="mine.pdf", storage_key="mine", content_type="application/pdf", size=1,
    ))
    await session.commit()
    undone = await service.undo(session, test_workspace.id, receipt.id)
    # The same match is not made again by itself.
    assert (undone.status, undone.reason, undone.transaction) == ("review", "undone", None)
    names = (await session.scalars(select(TransactionAttachment.filename))).all()
    assert names == ["mine.pdf"]
    assert await count_of(session, PurchaseItem, bought.id) == 0
    assert await count_of(session, PurchaseReceipt, bought.id) == 0
    # The queue's own copy is still there to link again.
    assert set(storage.files) == {file["key"] for file in receipt.files}
    await service.search(session, test_workspace.id)
    assert (await fetch(session, receipt.id)).status == "review"


async def test_undo_keeps_items_someone_corrected(session, send, purchase, test_workspace):
    bought = await purchase()
    receipt = await send()
    await purchase_item_service.save_items(
        session, test_workspace.id, bought.id, PurchaseItemsWrite.model_validate({"items": [{"description": "Fixed"}]})
    )
    await service.undo(session, test_workspace.id, receipt.id)
    assert await count_of(session, PurchaseItem, bought.id) == 1


async def test_undo_of_a_proposal_removes_it(session, send, purchase, test_workspace):
    bought = await purchase(amount=Decimal("50.00"))
    receipt = await send(answer(total="50.00"))
    await service.undo(session, test_workspace.id, receipt.id)
    assert await count_of(session, PurchaseItemRead, bought.id) == 0


async def test_items_waiting_to_be_checked_are_said_until_saved(session, send, purchase, test_workspace):
    """Told from the purchase as it is now, not as linking left it (ADR F0071)."""
    bought = await purchase(amount=Decimal("50.00"))
    receipt = await send(answer(total="50.00"))

    async def states():
        [listed] = (await service.list_queue(session, test_workspace.id)).receipts
        return (await service.read_one(session, test_workspace.id, receipt.id)).items_state, listed.items_state

    assert await states() == ("proposed", "proposed")
    keep = PurchaseItemsWrite.model_validate({"items": [{"description": "Arroz"}]})
    await purchase_item_service.save_items(session, test_workspace.id, bought.id, keep)
    assert await states() == ("saved", "saved")
    await purchase_item_service.save_items(
        session, test_workspace.id, bought.id, PurchaseItemsWrite.model_validate({"items": []})
    )
    assert await states() == (None, None)


async def test_a_deleted_transaction_puts_its_receipt_back(session, send, purchase, test_workspace):
    await purchase()
    receipt = await send()
    await session.execute(update(QueuedReceipt).values(transaction_id=None))  # what the foreign key does
    await session.execute(update(Transaction).values(is_ignored=True))
    await session.commit()
    await service.search(session, test_workspace.id)
    receipt = await fetch(session, receipt.id)
    assert (receipt.status, receipt.linked_by, receipt.placed) == ("waiting", None, None)


async def test_a_storage_failure_links_nothing(session, send, purchase, storage, test_workspace):
    receipt_id, transaction_id, workspace_id = (await send()).id, (await purchase()).id, test_workspace.id
    with patch.object(storage, "upload", side_effect=OSError("down")):
        await service.search(session, workspace_id)
    assert (await fetch(session, receipt_id)).status == "waiting"
    assert await count_of(session, TransactionAttachment, transaction_id) == 0
    await service.search(session, workspace_id)
    assert (await fetch(session, receipt_id)).status == "linked"


# --- The read ----------------------------------------------------------------------------------


async def test_a_busy_model_is_tried_again_before_anyone_is_told(session, send, test_workspace):
    receipt = await send(error=LLMUnavailableError("busy", status=503))
    assert (receipt.status, receipt.error_code, receipt.attention_at) == ("failed", "provider_error", None)
    assert not await told(session, "receipt_review")
    for _ in range(2):
        assert await service.search(session, test_workspace.id) == [receipt.id]
        with (
            patch.object(ai_settings, "build_provider", return_value=FakeProvider([], error=LLMUnavailableError("x", status=503))),
            patch("app.services.purchase_items_reader.RETRY_DELAYS", ()),
        ):
            await service.run_read(session, test_workspace.id, receipt.id)
    assert await service.search(session, test_workspace.id) == []
    assert (await fetch(session, receipt.id)).attention_at is not None
    assert len(await told(session, "receipt_review")) == 1
    # Asked for by the person, it starts over.
    again = await service.retry(session, test_workspace.id, receipt.id)
    assert (again.status, again.attempts, again.attention_at) == ("pending", 0, None)


async def test_a_refused_key_is_told_at_once(session, send):
    receipt = await send(error=LLMAuthError("bad key"))
    assert receipt.error_code == "provider_auth" and receipt.attention_at is not None


async def test_a_lost_worker_is_given_up_on(session, test_workspace, test_user, ready):
    receipt = await service.add_receipt(session, test_workspace.id, test_user.id, [("a.png", png_bytes())])
    await session.execute(update(QueuedReceipt).values(
        status="processing", attempts=service.MAX_ATTEMPTS, updated_at=datetime.now(timezone.utc) - timedelta(hours=1)
    ))
    await session.commit()
    await service.search(session, test_workspace.id)
    receipt = await fetch(session, receipt.id)
    assert (receipt.status, receipt.error_code) == ("failed", "timeout")


async def test_old_links_leave_the_queue_and_keep_the_attachments(session, send, purchase, storage, test_workspace):
    bought = await purchase()
    receipt = await send()
    await session.execute(update(QueuedReceipt).values(linked_at=datetime.now(timezone.utc) - timedelta(days=31)))
    await session.commit()
    await service.search(session, test_workspace.id)
    assert await fetch(session, receipt.id) is None
    assert await count_of(session, TransactionAttachment, bought.id) == 1
    assert len(storage.files) == 1


async def test_what_is_refused_when_sending(session, test_workspace, test_user, ready, storage):
    async def refused(*uploads):
        with pytest.raises(ReceiptQueueError) as error:
            await service.add_receipt(session, test_workspace.id, test_user.id, list(uploads))
        return error.value.code

    assert await refused() == "empty_document"
    assert await refused(("a.png", b"")) == "empty_document"
    assert await refused(("a.html", b"<html></html>")) == "unsupported_file"
    assert await refused(*[("a.png", png_bytes())] * (service.max_photos() + 1)) == "too_many_photos"
    await service.add_receipt(session, test_workspace.id, test_user.id, [("a.png", png_bytes())])
    assert await refused(("other name.png", png_bytes())) == "already_queued"
    assert len(storage.files) == 1
    with patch.object(service, "MAX_OPEN", 1):
        assert await refused(("b.png", png_bytes() + b"1")) == "queue_full"


# --- The routes ----------------------------------------------------------------------------------


async def test_the_whole_way_through_the_routes(
    client, session, auth_headers, ready, read_queue, purchase, test_account, test_workspace
):
    sent = await client.post(
        "/api/receipt-queue", headers=auth_headers,
        files=[("files", ("../cupom.png", png_bytes(), "text/html")), ("files", ("2.png", png_bytes() + b"2", "image/png"))],
    )
    assert sent.status_code == 201, sent.text
    receipt_id = sent.json()["id"]
    read_queue.assert_called_once_with(str(test_workspace.id), receipt_id)
    assert [file["name"] for file in sent.json()["files"]] == ["cupom.png", "2.png"]

    with patch.object(ai_settings, "build_provider", return_value=FakeProvider([answer(card_last4=None, merchant="Outro")])):
        await service.run_read(session, test_workspace.id, uuid.UUID(receipt_id))
    first, second = await purchase(), await purchase(description="OUTRO")
    await service.search(session, test_workspace.id)
    body = (await client.get("/api/receipt-queue", headers=auth_headers)).json()
    [shown] = body["receipts"]
    assert (shown["reason"], shown["item_count"], shown["total"]) == ("several", 2, "38.88")
    # The likeliest first.
    assert [c["transaction_id"] for c in shown["candidates"]] == [str(second.id), str(first.id)]
    assert body["max_photos"] == service.max_photos()

    photo = await client.get(f"/api/receipt-queue/{receipt_id}/files/0", headers=auth_headers)
    assert photo.content == png_bytes() and photo.headers["content-type"] == "image/png"
    assert (await client.get(f"/api/receipt-queue/{receipt_id}/files/9", headers=auth_headers)).status_code == 404

    linked = await client.post(
        f"/api/receipt-queue/{receipt_id}/link", headers=auth_headers, json={"transaction_id": str(first.id)}
    )
    assert linked.json()["transaction"]["transaction_id"] == str(first.id)
    assert linked.json()["items_state"] == "saved"
    refused = await client.delete(f"/api/receipt-queue/{receipt_id}", headers=auth_headers)
    assert (refused.status_code, refused.json()["detail"]["code"]) == (409, "already_linked")
    assert (await client.post(f"/api/receipt-queue/{receipt_id}/undo", headers=auth_headers)).json()["status"] == "review"
    assert (await client.delete(f"/api/receipt-queue/{receipt_id}", headers=auth_headers)).status_code == 204
    assert (await client.get("/api/receipt-queue", headers=auth_headers)).json()["receipts"] == []


async def test_a_transaction_can_be_created_from_the_receipt(
    client, session, auth_headers, send, test_account, test_categories
):
    receipt = await send()
    body = {
        "account_id": str(test_account.id), "description": "Girassol", "amount": "38.88",
        "date": DAY.isoformat(), "type": "debit", "currency": "BRL", "category_id": str(test_categories[0].id),
    }
    url = f"/api/receipt-queue/{receipt.id}/transaction"
    wrong = await client.post(url, headers=auth_headers, json={**body, "account_id": str(uuid.uuid4())})
    assert wrong.status_code == 400
    assert (await fetch(session, receipt.id)).status == "waiting"
    made = await client.post(url, headers=auth_headers, json=body)
    assert made.status_code == 201, made.text
    assert (made.json()["status"], made.json()["transaction"]["description"]) == ("linked", "Girassol")
    assert (await client.post(url, headers=auth_headers, json=body)).status_code == 409
    assert await session.scalar(select(func.count(Transaction.id)).where(Transaction.description == "Girassol")) == 1


async def test_another_workspace_sees_and_links_nothing(session, send, purchase, test_user):
    bought = await purchase()
    receipt = await send(answer(merchant="Outro"))
    other = Workspace(id=uuid.uuid4(), name="Other", kind="personal", created_by_user_id=test_user.id)
    session.add(other)
    await session.commit()
    for call in (
        service.read_one(session, other.id, receipt.id),
        service.read_file(session, other.id, receipt.id, 0),
        service.link(session, other.id, receipt.id, bought.id),
        service.undo(session, other.id, receipt.id),
        service.discard(session, other.id, receipt.id),
        service.retry(session, other.id, receipt.id),
        service.candidates_for(session, other.id, receipt.id, "a"),
    ):
        with pytest.raises(ReceiptQueueError) as refused:
            await call
        assert refused.value.status == 404
    assert (await service.list_queue(session, other.id)).receipts == []


async def test_a_transaction_of_another_workspace_is_refused(session, send, purchase, test_workspace, test_user):
    receipt = await send(answer(merchant="Outro"))
    other = Workspace(id=uuid.uuid4(), name="Other", kind="personal", created_by_user_id=test_user.id)
    session.add(other)
    await session.commit()
    foreign = await purchase()
    await session.execute(update(Transaction).where(Transaction.id == foreign.id).values(workspace_id=other.id))
    await session.commit()
    with pytest.raises(ReceiptQueueError) as refused:
        await service.link(session, test_workspace.id, receipt.id, foreign.id)
    assert refused.value.code == "transaction_not_found"


async def test_the_routes_are_gone_with_document_reading_off(client, auth_headers):
    with patch("app.api.receipt_queue.document_ai_available", return_value=False):
        assert (await client.get("/api/receipt-queue", headers=auth_headers)).status_code == 404


async def test_a_viewer_reads_and_changes_nothing(client, viewer_auth_headers, ready):
    refused = await client.post(
        "/api/receipt-queue", headers=viewer_auth_headers, files=[("files", ("a.png", png_bytes(), "image/png"))]
    )
    assert refused.status_code == 403


# --- Around it ------------------------------------------------------------------------------------


def test_new_rows_have_the_receipts_looked_at(receipt_search_queue):
    from app.services import recurring_detection_service

    workspace_id = uuid.uuid4()
    recurring_detection_service.queue_detection(workspace_id, [], "sync")
    receipt_search_queue.assert_called_once_with(str(workspace_id))
    receipt_search_queue.reset_mock()
    with patch("app.services.document_ai_settings_service.document_ai_available", return_value=False):
        recurring_detection_service.queue_detection(workspace_id, [], "sync")
    receipt_search_queue.assert_not_called()
    receipt_search_queue.side_effect = OSError("broker down")
    recurring_detection_service.queue_detection(workspace_id, [], "sync")


async def test_a_closed_account_takes_the_queues_files(session, test_workspace, test_user, ready):
    receipt = await service.add_receipt(session, test_workspace.id, test_user.id, [("a.png", png_bytes())])
    assert receipt.files[0]["key"] in await stored_files(session, [test_workspace.id])


def test_what_the_phone_shows():
    one = push_text("receipt_linked", {"count": 1, "name": SHOP}, "pt-BR", "Securo")
    assert (one.title, one.url) == (f"Comprovante anexado: {SHOP}", "/receipts?tab=linked")
    assert push_text("receipt_linked", {"count": 1, "name": ""}, "en", "Securo").title.endswith("transactions: 1")
    assert "3" in push_text("receipt_review", {"count": 3}, "en", "Securo").title

"""The items of a purchase (ADR F0035): reading photos, keeping, finding.

Every product and price here is made up."""

import json
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch

import pytest
import pytest_asyncio
from sqlalchemy import select, update

from app.agents.providers.base import LLMAuthError, LLMUnavailableError
from app.models.document_extraction import DocumentExtraction
from app.models.purchase_item import PurchaseItem, PurchaseItemRead, PurchaseReceipt
from app.models.transaction import Transaction
from app.models.transaction_attachment import TransactionAttachment
from app.models.workspace import Workspace, WorkspaceMember
from app.services import document_ai_settings_service as ai_settings
from app.services import purchase_item_service as service
from app.services import purchase_items_reader as reader
from app.services.document_reader import ReaderError
from app.services.purchase_item_search import find_items, normalize_text
import mcp_server.tools  # noqa: F401  (registers the tools)
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.test_document_ai import FakeProvider, MemoryStorage, png_bytes, text_pdf, turn_on

GARLIC = ("ALHO KG", "0.250", "KG", "39.90", "9.98")
MILK = ("LEITE INTEGRAL 1L", 1, "UN", "5.49", "5.49")
RICE = ("ARROZ BRANCO 5KG", 1, "UN", "27.90", "27.90")
SOAP = ("DETERGENTE NEUTRO", 2, "UN", "2.50", "5.00")
BREAD = ("PAO DE FORMA", 1, "UN", "8.00", "8.00")


def line(product, n=None):
    description, quantity, unit, unit_price, amount = product
    return {"n": n, "description": description, "quantity": quantity, "unit": unit,
            "unit_price": unit_price, "amount": amount}


def answer(*photos, total=None, discount=None, extra=None, currency="BRL"):
    return {
        "currency": currency, "total": total, "discount": discount, "extra": extra,
        "photos": [{"photo": i, "lines": lines} for i, lines in enumerate(photos, 1)],
    }


def names(result):
    return [item["description"] for item in result["items"]]


# --- One list from several photos ------------------------------------------------


def test_overlap_between_photos_is_kept_once():
    result = reader.clean_answer(answer(
        [line(RICE), line(GARLIC), line(MILK)],
        [line(GARLIC), line(MILK), line(SOAP)],
        total="48.37",
    ))
    assert names(result) == [RICE[0], GARLIC[0], MILK[0], SOAP[0]]


def test_photos_without_overlap_are_joined():
    result = reader.clean_answer(answer([line(RICE), line(GARLIC)], [line(MILK), line(SOAP)]))
    assert len(result["items"]) == 4


def test_equal_products_inside_a_photo_stay():
    result = reader.clean_answer(answer([line(MILK), line(MILK), line(RICE)], total="38.88"))
    assert names(result) == [MILK[0], MILK[0], RICE[0]]


@pytest.mark.parametrize("total,milks", [("38.88", 2), ("44.37", 3), ("49.86", 4)])
def test_the_total_says_how_many_equal_lines_two_photos_share(total, milks):
    # Two milks end the first photo and two start the second: both the same,
    # one shared, or none. Only the total can tell.
    result = reader.clean_answer(answer(
        [line(RICE), line(MILK), line(MILK)], [line(MILK), line(MILK)], total=total,
    ))
    assert names(result).count(MILK[0]) == milks


def test_the_total_counts_discounts_and_extras():
    # 27.90 + 2 x 5.49 = 38.88, less 3 off, plus 2 of delivery.
    result = reader.clean_answer(answer(
        [line(RICE), line(MILK)], [line(MILK)], total="37.88", discount="-3.00", extra="2.00",
    ))
    assert names(result).count(MILK[0]) == 2
    assert (result["discount"], result["extra"]) == ("3.00", "2.00")


def test_a_discount_already_in_the_prices_is_dropped():
    result = reader.clean_answer(answer([line(RICE), line(MILK)], total="33.39", discount="4.00"))
    assert result["discount"] == "0"


def test_printed_numbers_decide_over_likeness():
    # Line 3 repeats the product of line 2 and only the second photo has it.
    result = reader.clean_answer(answer(
        [line(RICE, 1), line(MILK, 2)], [line(MILK, 2), line(MILK, 3), line(SOAP, 4)],
    ))
    assert names(result) == [RICE[0], MILK[0], MILK[0], SOAP[0]]


def test_numbers_that_disagree_are_not_trusted():
    result = reader.clean_answer(answer(
        [line(RICE, 1), line(MILK, 2)], [line(MILK, 1), line(SOAP, 2)],
    ))
    assert names(result) == [RICE[0], MILK[0], SOAP[0]]


def test_a_line_cut_by_the_edge_gives_way_to_the_whole_one():
    cut = {**line(SOAP), "description": "DETERG", "amount": None, "quantity": None, "unit_price": None}
    result = reader.clean_answer(answer(
        [line(RICE), line(GARLIC), line(MILK), cut],
        [line(GARLIC), line(MILK), line(SOAP), line(BREAD)],
    ))
    assert names(result) == [RICE[0], GARLIC[0], MILK[0], SOAP[0], BREAD[0]]


def test_a_name_read_a_little_differently_is_the_same_line():
    other = {**line(MILK), "description": "LEITE INTEGRAI 1L"}
    result = reader.clean_answer(answer([line(RICE), line(MILK)], [other, line(SOAP)]))
    assert len(result["items"]) == 3


def test_many_photos_of_equal_lines_stay_bounded():
    photos = [[line(MILK)] * 20 for _ in range(12)]
    result = reader.clean_answer(answer(*photos, total="1.00"))
    assert len(result["items"]) == 20


def test_lines_without_price_stay_and_values_are_filled_in():
    result = reader.clean_answer(answer([
        {"description": "MENU GRANDE", "amount": 12.99},
        {"description": "Batata"},
        {"description": "Queijo", "quantity": "0,300", "unit": "kg", "amount": "15,00"},
        {"description": "Uva", "quantity": 0.5, "unit_price": 9.99},
        {"description": "  "},
        "nonsense",
        {"description": "Nada", "quantity": -1, "amount": "NaN"},
    ]))
    items = {item["description"]: item for item in result["items"]}
    assert list(items) == ["MENU GRANDE", "Batata", "Queijo", "Uva", "Nada"]
    assert items["Batata"]["amount"] is None
    assert (items["Queijo"]["unit_price"], items["Queijo"]["unit"]) == ("50.0000", "KG")
    assert items["Uva"]["amount"] == "5.00"
    assert items["Nada"]["quantity"] is None and items["Nada"]["amount"] is None


@pytest.mark.parametrize("raw", [{}, {"photos": None}, {"photos": [{"lines": "x"}, 3]}, answer([])])
def test_nothing_read_is_an_error(raw):
    with pytest.raises(ReaderError) as err:
        reader.clean_answer(raw)
    assert err.value.code == "no_items"


def test_normalize_text():
    assert normalize_text("  PÃO   de Açúcar ") == "pao de acucar"


# --- Asking the model ------------------------------------------------------------


@pytest.fixture
def no_wait(monkeypatch):
    monkeypatch.setattr(reader, "RETRY_DELAYS", (0, 0))


@pytest.mark.asyncio
async def test_all_photos_go_in_one_request():
    provider = FakeProvider([answer([line(RICE)], [line(MILK)])])
    await reader.read_items(provider, "m", [png_bytes(), png_bytes()])
    assert len(provider.calls) == 1
    assert len(provider.calls[0][1].images) == 2


class BusyProvider(FakeProvider):
    """Refuses `times` times, then answers."""

    def __init__(self, error, times):
        super().__init__([answer([line(RICE)])])
        self.refusal, self.left, self.asked = error, times, 0

    async def chat_stream(self, messages, **kwargs):
        self.asked += 1
        if self.left:
            self.left -= 1
            raise self.refusal
        async for chunk in super().chat_stream(messages, **kwargs):
            yield chunk


@pytest.mark.asyncio
@pytest.mark.parametrize("error,times,asked,code", [
    (LLMUnavailableError("busy", status=503), 2, 3, None),
    (LLMUnavailableError("busy", status=503), 9, 3, "provider_error"),
    (LLMUnavailableError("bad request", status=400), 9, 1, "provider_error"),
    (LLMAuthError("no", status=401), 9, 1, "provider_auth"),
])
async def test_only_a_busy_model_is_asked_again(no_wait, error, times, asked, code):
    provider = BusyProvider(error, times)
    if code is None:
        assert names(await reader.read_items(provider, "m", [png_bytes()])) == [RICE[0]]
    else:
        with pytest.raises(ReaderError) as err:
            await reader.read_items(provider, "m", [png_bytes()])
        assert err.value.code == code
    assert provider.asked == asked


@pytest.mark.asyncio
@pytest.mark.parametrize("files,code", [
    ([b"plain text"], "unsupported_file"),
    ([png_bytes()] * 13, "too_many_photos"),
    ([text_pdf(["x"], pages=13)], "too_many_photos"),
])
async def test_files_that_cannot_be_read(files, code):
    with pytest.raises(ReaderError) as err:
        await reader.read_items(FakeProvider([]), "m", files)
    assert err.value.code == code


# --- The routes ------------------------------------------------------------------


@pytest.fixture
def storage():
    store = MemoryStorage()
    with patch.object(service, "get_storage_provider", return_value=store), \
         patch("app.services.attachment_service.get_storage_provider", return_value=store):
        yield store


@pytest.fixture
def dispatch():
    with patch("app.tasks.purchase_item_tasks.read_purchase_items.delay") as delay:
        yield delay


@pytest.fixture
def tx(test_transactions):
    return test_transactions[0]


@pytest_asyncio.fixture
async def configured(session, test_workspace, test_user):
    return await turn_on(session, test_workspace, test_user)


async def attach(session, tx, storage, content=None, content_type="image/png"):
    key = f"{tx.workspace_id}/{uuid.uuid4()}"
    storage.files[key] = content or png_bytes()
    file = TransactionAttachment(
        workspace_id=tx.workspace_id, transaction_id=tx.id, user_id=tx.user_id,
        filename="cupom.png", storage_key=key, content_type=content_type, size=10,
    )
    session.add(file)
    await session.commit()
    return file


def body(*products, **values):
    items = [
        {"description": d, "quantity": None if q is None else str(q), "unit": u, "unit_price": p, "amount": a}
        for d, q, u, p, a in products
    ]
    return {"items": items, **values}


@pytest.mark.asyncio
async def test_items_are_kept_replaced_and_cleared(client, auth_headers, tx, session):
    url = f"/api/purchase-items/{tx.id}"
    before = (tx.amount, tx.currency, tx.category_id)

    empty = (await client.get(url, headers=auth_headers)).json()
    assert empty["saved"] is None and empty["proposal"] is None and empty["read"] is None

    saved = await client.put(url, headers=auth_headers, json=body(GARLIC, RICE, total="35.00", discount="2.88"))
    assert saved.status_code == 200, saved.text
    content = saved.json()["saved"]
    assert [i["description"] for i in content["items"]] == [GARLIC[0], RICE[0]]
    assert content["items"][0]["unit_price"] == "39.9000"
    assert content["total"] == "35.00" and content["currency"] == tx.currency
    listed = (await client.get("/api/purchase-items", headers=auth_headers)).json()
    assert listed["transaction_ids"] == [str(tx.id)]

    replaced = await client.put(url, headers=auth_headers, json=body(MILK, currency="EUR"))
    assert [i["description"] for i in replaced.json()["saved"]["items"]] == [MILK[0]]
    assert replaced.json()["saved"]["currency"] == "EUR"

    cleared = await client.put(url, headers=auth_headers, json=body())
    assert cleared.json()["saved"] is None
    assert (await client.get("/api/purchase-items", headers=auth_headers)).json()["transaction_ids"] == []
    await session.refresh(tx)
    assert (tx.amount, tx.currency, tx.category_id) == before


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [
    {"items": [{"description": "   "}]},
    {"items": [{"description": "x", "quantity": 0}]},
    {"items": [{"description": "x", "amount": "1.234"}]},
    {"items": [{"description": "x"}], "currency": "reais"},
    {"items": [{"description": "x"}], "discount": -1},
    {"items": [{"description": "x"}] * 401},
])
async def test_bad_items_are_refused(client, auth_headers, tx, bad):
    response = await client.put(f"/api/purchase-items/{tx.id}", headers=auth_headers, json=bad)
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_photos_are_read_into_a_proposal(client, auth_headers, tx, session, storage, dispatch, configured):
    url = f"/api/purchase-items/{tx.id}"
    first, second = await attach(session, tx, storage), await attach(session, tx, storage)

    response = await client.post(
        f"{url}/read", headers=auth_headers, json={"attachment_ids": [str(second.id), str(first.id)]},
    )
    assert response.status_code == 202, response.text
    assert response.json()["read"] == {
        "status": "pending", "attachment_ids": [str(second.id), str(first.id)], "error_code": None,
    }
    again = await client.post(f"{url}/read", headers=auth_headers, json={"attachment_ids": [str(first.id)]})
    assert again.status_code == 409 and again.json()["detail"]["code"] == "already_reading"

    ws_id, read_id = (uuid.UUID(arg) for arg in dispatch.call_args.args)
    provider = FakeProvider([answer([line(RICE), line(GARLIC)], [line(GARLIC), line(MILK)], total="43.37")])
    with patch.object(ai_settings, "build_provider", return_value=provider):
        await service.run_read(session, ws_id, read_id)

    done = (await client.get(url, headers=auth_headers)).json()
    assert done["read"]["status"] == "done" and done["saved"] is None
    assert [i["description"] for i in done["proposal"]["items"]] == [RICE[0], GARLIC[0], MILK[0]]
    # A proposal is not kept, and finds nothing yet.
    assert (await client.get("/api/purchase-items", headers=auth_headers)).json()["transaction_ids"] == []

    saved = await client.put(url, headers=auth_headers, json=done["proposal"])
    assert saved.json()["read"] is None and len(saved.json()["saved"]["items"]) == 3
    assert (await session.scalars(select(PurchaseItemRead))).all() == []


@pytest.mark.asyncio
async def test_a_failed_read_says_why_and_can_be_tried_again(
    client, auth_headers, tx, session, storage, dispatch, configured
):
    url = f"/api/purchase-items/{tx.id}"
    photo = await attach(session, tx, storage)
    ask = {"attachment_ids": [str(photo.id)]}
    await client.post(f"{url}/read", headers=auth_headers, json=ask)
    provider = FakeProvider([], error=LLMAuthError("bad key", status=401))
    with patch.object(ai_settings, "build_provider", return_value=provider):
        await service.run_read(session, *(uuid.UUID(arg) for arg in dispatch.call_args.args))
    failed = (await client.get(url, headers=auth_headers)).json()
    assert failed["read"]["status"] == "failed" and failed["read"]["error_code"] == "provider_auth"
    assert (await client.post(f"{url}/read", headers=auth_headers, json=ask)).status_code == 202


@pytest.mark.asyncio
async def test_a_read_whose_worker_was_lost_does_not_block(
    client, auth_headers, tx, session, storage, dispatch, configured
):
    url = f"/api/purchase-items/{tx.id}"
    photo = await attach(session, tx, storage)
    ask = {"attachment_ids": [str(photo.id)]}
    await client.post(f"{url}/read", headers=auth_headers, json=ask)
    await session.execute(
        update(PurchaseItemRead).values(updated_at=datetime.now(timezone.utc) - timedelta(hours=1))
    )
    await session.commit()
    stuck = (await client.get(url, headers=auth_headers)).json()["read"]
    assert (stuck["status"], stuck["error_code"]) == ("failed", "timeout")
    assert (await client.post(f"{url}/read", headers=auth_headers, json=ask)).status_code == 202


@pytest.mark.asyncio
async def test_a_discarded_read_writes_nothing(client, auth_headers, tx, session, storage, dispatch, configured):
    url = f"/api/purchase-items/{tx.id}"
    photo = await attach(session, tx, storage)
    await client.post(f"{url}/read", headers=auth_headers, json={"attachment_ids": [str(photo.id)]})
    assert (await client.delete(f"{url}/read", headers=auth_headers)).status_code == 204
    await service.run_read(session, *(uuid.UUID(arg) for arg in dispatch.call_args.args))
    assert (await client.get(url, headers=auth_headers)).json()["read"] is None


@pytest.mark.asyncio
async def test_what_cannot_be_read_is_refused(client, auth_headers, tx, test_transactions, session, storage, dispatch,
                                              configured):
    url = f"/api/purchase-items/{tx.id}/read"
    elsewhere = await attach(session, test_transactions[1], storage)
    sheet = await attach(session, tx, storage, content_type="text/csv")
    for photo, status, code in ((elsewhere, 404, "not_found"), (sheet, 400, "unsupported_file")):
        response = await client.post(url, headers=auth_headers, json={"attachment_ids": [str(photo.id)]})
        assert (response.status_code, response.json()["detail"]["code"]) == (status, code)
    dispatch.assert_not_called()


@pytest.mark.asyncio
async def test_reading_needs_a_model_but_typing_does_not(client, auth_headers, tx, session, storage, dispatch):
    photo = await attach(session, tx, storage)
    ask = {"attachment_ids": [str(photo.id)]}
    url = f"/api/purchase-items/{tx.id}"
    response = await client.post(f"{url}/read", headers=auth_headers, json=ask)
    assert (response.status_code, response.json()["detail"]["code"]) == (409, "not_configured")
    with patch("app.api.purchase_items.document_ai_available", return_value=False):
        assert (await client.post(f"{url}/read", headers=auth_headers, json=ask)).status_code == 404
        assert (await client.put(url, headers=auth_headers, json=body(MILK))).status_code == 200


@pytest.mark.asyncio
async def test_a_viewer_reads_and_does_not_write(client, viewer_auth_headers, tx):
    url = f"/api/purchase-items/{tx.id}"
    assert (await client.get(url, headers=viewer_auth_headers)).status_code == 200
    assert (await client.put(url, headers=viewer_auth_headers, json=body(MILK))).status_code == 403
    assert (await client.delete(f"{url}/read", headers=viewer_auth_headers)).status_code == 403


@pytest.mark.asyncio
async def test_items_the_receipt_reader_found_are_offered(client, auth_headers, tx, session):
    session.add(DocumentExtraction(
        workspace_id=tx.workspace_id, user_id=tx.user_id, transaction_id=tx.id, kind="receipt",
        filename="r.jpg", storage_key="k", content_type="image/jpeg", size=1, sha256="0" * 64, status="done",
        result={"currency": "EUR", "total": "22.45", "items": [{"description": "MENU", "amount": "12.99"}]},
    ))
    await session.commit()
    url = f"/api/purchase-items/{tx.id}"
    proposal = (await client.get(url, headers=auth_headers)).json()["proposal"]
    assert proposal["currency"] == "EUR" and proposal["items"][0]["amount"] == "12.99"
    await client.put(url, headers=auth_headers, json=body(MILK))
    assert (await client.get(url, headers=auth_headers)).json()["proposal"] is None


# --- Finding ---------------------------------------------------------------------


@pytest_asyncio.fixture
async def other_workspace(session, test_user, tx):
    """A purchase with garlic in another workspace of the same person."""
    workspace = Workspace(name="Other", default_currency="BRL", created_by_user_id=test_user.id)
    session.add(workspace)
    await session.flush()
    session.add(WorkspaceMember(workspace_id=workspace.id, user_id=test_user.id, role="owner"))
    there = Transaction(
        workspace_id=workspace.id, user_id=test_user.id, account_id=tx.account_id, description="FEIRA",
        amount=Decimal("5"), date=tx.date, type="debit", currency="BRL", source="manual",
    )
    session.add(there)
    await session.flush()
    session.add(PurchaseItem(
        workspace_id=workspace.id, transaction_id=there.id, position=0, description="ALHO", search_key="alho",
    ))
    session.add(PurchaseReceipt(workspace_id=workspace.id, transaction_id=there.id, currency="BRL"))
    await session.commit()
    return there


@pytest.mark.asyncio
async def test_the_app_finds_a_purchase_by_item(client, auth_headers, tx, other_workspace):
    pao = ("PÃO DE QUEIJO 100%", 1, "UN", "9.00", "9.00")
    await client.put(f"/api/purchase-items/{tx.id}", headers=auth_headers, json=body(GARLIC, pao))
    for term, found in (("alho", True), ("pao de q", True), ("PÃO", True), ("100%", True), ("1%0", False)):
        listed = (await client.get("/api/transactions", params={"q": term}, headers=auth_headers)).json()
        assert [row["id"] for row in listed["items"]] == ([str(tx.id)] if found else []), term
        hits = (await client.get("/api/search", params={"q": term}, headers=auth_headers)).json()
        assert (str(tx.id) in json.dumps(hits)) is found, term
        assert str(other_workspace.id) not in json.dumps(hits)


@pytest.mark.asyncio
async def test_the_list_says_which_items_a_search_found(client, auth_headers, tx, test_transactions, other_workspace):
    priceless = ("MOLHO DE ALHO", None, None, None, None)
    await client.put(
        f"/api/purchase-items/{tx.id}", headers=auth_headers,
        json=body(MILK, GARLIC, priceless, ("ALHO PORO", 1, "UN", "4.00", "4.00"), ("PAO DE ALHO", 1, "UN", "9.00", "9.00"),
                  currency="EUR"),
    )

    async def listed(**params):
        rows = (await client.get("/api/transactions", params=params, headers=auth_headers)).json()["items"]
        return {row["id"]: (row["matched_items"], row["matched_item_count"]) for row in rows}

    items, count = (await listed(q="álho"))[str(tx.id)]
    assert count == 4
    assert [(item["description"], item["amount"], item["currency"]) for item in items] == [
        ("ALHO KG", "9.98", "EUR"), ("MOLHO DE ALHO", None, "EUR"), ("ALHO PORO", "4.00", "EUR"),
    ]
    # Found by its own name, not by an item; and no search at all.
    assert (await listed(q=tx.description))[str(tx.id)] == ([], 0)
    assert all(found == ([], 0) for found in (await listed()).values())


@pytest.mark.asyncio
async def test_the_agent_answers_what_a_product_cost(client, auth_headers, tx, session, test_user, other_workspace):
    await client.put(f"/api/purchase-items/{tx.id}", headers=auth_headers, json=body(GARLIC, MILK, currency="EUR"))
    ctx = CallContext(user_id=test_user.id, conversation_id=uuid.uuid4())
    handler = REGISTRY["search_purchase_items"].handler
    found = await handler(session=session, ctx=ctx, query="Alho kg")
    assert found["total"] == 1
    item = found["items"][0]
    assert (item["unit_price"], item["unit"], item["currency"]) == (39.9, "KG", "EUR")
    assert item["transaction_id"] == str(tx.id) and item["date"] == tx.date.isoformat()
    json.dumps(found)
    after = (tx.date + timedelta(days=1)).isoformat()
    assert (await handler(session=session, ctx=ctx, query="alho", from_date=after))["items"] == []


@pytest.mark.asyncio
async def test_a_unit_price_is_worked_out_when_missing(session, tx):
    session.add(PurchaseItem(
        workspace_id=tx.workspace_id, transaction_id=tx.id, position=0, description="ALHO", search_key="alho",
        quantity=Decimal("0.25"), amount=Decimal("10"),
    ))
    await session.commit()
    found, _ = await find_items(session, tx.workspace_id, "alho")
    assert found[0]["unit_price"] == Decimal("40") and found[0]["currency"] == tx.currency
    assert await find_items(session, tx.workspace_id, "  ") == ([], 0)


@pytest.mark.asyncio
async def test_the_agent_finds_items_nobody_checked_yet(
    client, auth_headers, tx, session, test_user, other_workspace,
):
    """Read from a receipt and waiting to be saved: found, and said to be so (ADR F0071)."""
    def read_of(transaction, *products, status="done"):
        return PurchaseItemRead(
            workspace_id=transaction.workspace_id, transaction_id=transaction.id, attachment_ids=[], status=status,
            result={"currency": "EUR", "items": [{k: v for k, v in line(p).items() if k != "n"} for p in products]},
        )

    session.add_all([
        read_of(tx, GARLIC, MILK, ("PÃO DE ALHO", "2", "UN", None, "9.00")),
        read_of(other_workspace, ("ALHO DE LA", "1", "UN", "1.00", "1.00")),
    ])
    await session.commit()
    ctx = CallContext(user_id=test_user.id, conversation_id=uuid.uuid4())
    handler = REGISTRY["search_purchase_items"].handler

    found = await handler(session=session, ctx=ctx, query="alho")
    assert found["total"] == 2
    assert [(i["description"], i["unit_price"], i["currency"], i["checked"]) for i in found["items"]] == [
        ("ALHO KG", 39.9, "EUR", False), ("PÃO DE ALHO", 4.5, "EUR", False),
    ]
    json.dumps(found)
    limited = await handler(session=session, ctx=ctx, query="alho", limit=1)
    assert (len(limited["items"]), limited["total"]) == (1, 2)
    after = (tx.date + timedelta(days=1)).isoformat()
    assert (await handler(session=session, ctx=ctx, query="alho", from_date=after))["total"] == 0
    elsewhere = CallContext(user_id=test_user.id, conversation_id=uuid.uuid4())
    with patch("mcp_server.tools.purchase_items.account_filter", return_value=[uuid.uuid4()]):
        assert (await handler(session=session, ctx=elsewhere, query="alho"))["total"] == 0

    # Once saved, only what the person kept, even while a new read waits.
    await client.put(f"/api/purchase-items/{tx.id}", headers=auth_headers, json=body(GARLIC))
    session.add(read_of(tx, GARLIC, ("ALHO PORO", "1", "UN", "4.00", "4.00")))
    await session.commit()
    found = await handler(session=session, ctx=ctx, query="alho")
    assert [(i["description"], i["checked"]) for i in found["items"]] == [("ALHO KG", True)]

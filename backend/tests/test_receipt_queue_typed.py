"""Receipts another AI app read and sent without photos (ADR F0045).

Every shop, product and price here is made up."""
import uuid
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
import pytest_asyncio
from sqlalchemy import func, select

import mcp_server.tools  # noqa: F401  (registers the tools)
from app.core.app_clock import app_today
from app.models.purchase_item import PurchaseItem, PurchaseItemRead
from app.models.queued_receipt import QueuedReceipt
from app.models.transaction import Transaction
from app.models.workspace import WorkspaceMember
from app.services import receipt_queue_service as service
from mcp_server.auth import CallContext, ToolAccessDenied
from mcp_server.registry import call_tool, list_tools

TOOL = "propose_add_receipt"
DAY = app_today() - timedelta(days=2)


def paper(**changes):
    return {
        "merchant": "Supermercado Girassol Ltda", "date": DAY.isoformat(), "total": "38.88", "currency": "BRL",
        "items": [
            {"description": "ARROZ BRANCO 5KG", "quantity": 1, "unit": "un", "unit_price": 27.9, "amount": 27.9},
            {"description": "ALHO", "quantity": 0.342, "unit": "KG", "unit_price": "32.10", "amount": "10.98"},
        ],
    } | changes


@pytest.fixture(autouse=True)
def search_queue():
    with patch("app.tasks.receipt_queue_tasks.search_receipts.delay") as delay:
        yield delay


@pytest.fixture
def ctx(test_user, test_workspace):
    return CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True)


@pytest_asyncio.fixture
async def purchase(session, test_workspace, test_user, test_account):
    row = Transaction(
        id=uuid.uuid4(), workspace_id=test_workspace.id, user_id=test_user.id, account_id=test_account.id,
        description="GIRASSOL SUPERM*LOJA 12", amount=Decimal("38.88"), currency="BRL", date=DAY,
        effective_date=DAY, type="debit", source="sync", status="posted",
    )
    session.add(row)
    await session.commit()
    return row


async def queued(session):
    return list(await session.scalars(select(QueuedReceipt).execution_options(populate_existing=True)))


async def test_the_first_call_saves_nothing(session, ctx, search_queue):
    result = await call_tool(session, ctx, TOOL, paper())
    assert result["kind"] == "add_receipt" and result["adds_up"] is True and "applied" not in result
    assert result["proposed"]["items"][1]["quantity"] == "0.342"
    assert await queued(session) == []
    search_queue.assert_not_called()


async def test_an_applied_receipt_finds_its_purchase_and_leaves_the_items(
    session, ctx, purchase, search_queue, test_workspace
):
    result = await call_tool(session, ctx, TOOL, paper(apply=True))
    assert result["applied"] is True
    search_queue.assert_called_once_with(str(test_workspace.id))
    [receipt] = await queued(session)
    assert (receipt.status, receipt.files, receipt.total) == ("waiting", [], Decimal("38.88"))

    await service.search(session, test_workspace.id)
    [receipt] = await queued(session)
    assert (receipt.status, receipt.transaction_id) == ("linked", purchase.id)
    rows = list(await session.scalars(select(PurchaseItem).where(PurchaseItem.transaction_id == purchase.id)))
    assert {row.description: row.amount for row in rows} == {"ARROZ BRANCO 5KG": Decimal("27.90"), "ALHO": Decimal("10.98")}

    # And it can be taken back, as one sent with photos.
    shown = await service.undo(session, test_workspace.id, receipt.id)
    assert shown.files == [] and shown.reason == "undone"
    assert await session.scalar(select(func.count()).select_from(PurchaseItem)) == 0


async def test_one_sent_before_its_purchase_waits(session, ctx, test_workspace):
    await call_tool(session, ctx, TOOL, paper(apply=True))
    await service.search(session, test_workspace.id)
    [shown] = (await service.list_queue(session, test_workspace.id)).receipts
    assert (shown.status, shown.item_count, shown.files) == ("waiting", 2, [])


async def test_items_that_do_not_add_up_are_left_to_check(session, ctx, purchase, test_workspace):
    items = [paper()["items"][0]]
    result = await call_tool(session, ctx, TOOL, paper(items=items, apply=True))
    assert result["adds_up"] is False
    await service.search(session, test_workspace.id)
    assert await session.scalar(select(func.count()).select_from(PurchaseItem)) == 0
    read = await session.scalar(select(PurchaseItemRead).where(PurchaseItemRead.transaction_id == purchase.id))
    assert read is not None and read.status == "done"


async def test_a_discount_already_in_the_prices_is_dropped(session, ctx):
    result = await call_tool(session, ctx, TOOL, paper(discount="5.00"))
    assert result["adds_up"] is True and result["proposed"]["discount"] == "0"
    result = await call_tool(session, ctx, TOOL, paper(discount=5, total=33.88))
    assert result["adds_up"] is True and result["proposed"]["discount"] == "5"


async def test_the_same_receipt_is_refused_twice(session, ctx):
    await call_tool(session, ctx, TOOL, paper(apply=True))
    # The app wrote the shop and a product another way the second time.
    again = paper(merchant="GIRASSOL", total=38.88)
    again["items"][0]["description"] = "ARROZ 5 KG"
    for apply in (False, True):
        result = await call_tool(session, ctx, TOOL, again | {"apply": apply})
        assert "already sent" in result["error"] and "applied" not in result
    assert len(await queued(session)) == 1
    # Another one of the same day and total is said, for the person to tell.
    other = paper(items=[{"description": "CAFE", "amount": "38.88"}])
    result = await call_tool(session, ctx, TOOL, other)
    assert result["same_day_and_total"] == 1 and "error" not in result


@pytest.mark.parametrize("changes", [
    {"items": []}, {"items": [{"description": " "}]}, {"total": "0"}, {"total": "-3"}, {"total": "38,88"},
    {"total": "38.888"}, {"date": "28/12/2026"}, {"date": "2019-01-01"},
    {"date": (app_today() + timedelta(days=5)).isoformat()}, {"currency": "real"}, {"card_last4": "12"},
    {"kind": "gift"}, {"merchant": "  "},
])
async def test_what_is_refused(session, ctx, changes):
    result = await call_tool(session, ctx, TOOL, paper(apply=True) | changes)
    assert result["error"] and "applied" not in result
    assert await queued(session) == []


async def test_a_full_queue_and_reading_switched_off_refuse(session, ctx):
    with patch.object(service, "MAX_OPEN", 0):
        assert "at most" in (await call_tool(session, ctx, TOOL, paper(apply=True)))["error"]
    with patch.object(service.ai_settings, "document_ai_available", return_value=False):
        assert "no receipts queue" in (await call_tool(session, ctx, TOOL, paper(apply=True)))["error"]
    assert await queued(session) == []


async def test_only_outside_apps_with_the_right_to_change_have_it(session, ctx, test_user, test_workspace):
    inside = CallContext(user_id=test_user.id, workspace_id=test_workspace.id)
    assert TOOL not in {t["name"] for t in list_tools(ctx=inside)}
    assert TOOL in {t["name"] for t in list_tools(ctx=ctx)}
    with pytest.raises(ToolAccessDenied, match="outside Securo"):
        await call_tool(session, inside, TOOL, paper())
    member = await session.scalar(select(WorkspaceMember).where(WorkspaceMember.user_id == test_user.id))
    member.role = "viewer"
    await session.commit()
    with pytest.raises(ToolAccessDenied, match="role"):
        await call_tool(session, ctx, TOOL, paper(apply=True))
    assert await queued(session) == []

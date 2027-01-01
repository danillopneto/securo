"""A receipt read by an AI app outside Securo, put in the receipts queue (ADR F0045)."""
from __future__ import annotations

from typing import Any

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.workspace import Workspace
from app.schemas.receipt_queue import TypedReceipt
from app.services import receipt_queue_service
from app.services.receipt_queue_matching import items_add_up
from app.services.receipt_queue_service import ReceiptQueueError
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import resolve_workspace_id
from mcp_server.tools.proposals import _APPLY_FIELD, _can_apply

_MONEY = {"type": ["string", "number"]}


@tool(
    name="propose_add_receipt",
    description=(
        "Add a purchase receipt the user showed you (a photo or PDF you read) to Securo's receipts queue: "
        "shop, day, total and every item. Securo finds the bank transaction it paid for by itself, now or "
        "when the bank sends it days later, and keeps the items with it. Use THIS for a receipt, never "
        "propose_create_transaction: the bank's own transaction would then be there twice. "
        "The photo itself is not sent. Copy what is printed: never guess, complete or round a value, leave "
        "out an optional field you can't read, and ask the user for a shop, date, total or item you can't. "
        "Several photos of one receipt are ONE call, without repeating the lines two photos both show. "
        "The first call returns a preview and saves nothing. Show it; if `adds_up` is false, check the "
        "lines, discounts and total against the photo again; if `same_day_and_total` is above 0, ask "
        "whether it was already sent. Only after the user says yes, call again with the same values and "
        "apply=true. Say it was added only when the response has applied=true, and never say it is already "
        "attached to a transaction."
    ),
    parameters={
        "type": "object",
        "properties": {
            "merchant": {
                "type": "string", "minLength": 1, "maxLength": 200,
                "description": "The shop's name customers know it by, else the company's",
            },
            "date": {
                "type": "string", "format": "date",
                "description": "Day of the purchase, YYYY-MM-DD. Brazilian receipts print day/month/year",
            },
            "total": {**_MONEY, "description": "What was paid, after discounts. Always positive, e.g. '38.88'"},
            "currency": {"type": "string", "description": "ISO code; the workspace's currency when left out"},
            "kind": {
                "type": "string", "enum": ["purchase", "refund"], "default": "purchase",
                "description": "refund only when the paper says money came back to the customer",
            },
            "card_last4": {"type": "string", "description": "Last four digits of the card, only if printed"},
            "items": {
                "type": "array", "minItems": 1, "maxItems": 400,
                "description": "Every line, in the paper's order. The same product on two lines is two items",
                "items": {
                    "type": "object",
                    "properties": {
                        "description": {"type": "string", "minLength": 1, "maxLength": 200, "description": "As printed"},
                        "quantity": {**_MONEY, "description": "Up to 3 decimals, e.g. '0.342' for a weighed item"},
                        "unit": {"type": "string", "maxLength": 12, "description": "As printed, e.g. UN, KG"},
                        "unit_price": {**_MONEY, "description": "Price of one unit, or of a kilo for KG"},
                        "amount": {**_MONEY, "description": "The line's total; negative for something returned"},
                    },
                    "required": ["description"],
                    "additionalProperties": False,
                },
            },
            "discount": {**_MONEY, "description": "Discount on the whole purchase, positive, if not in the items' amounts"},
            "extra": {**_MONEY, "description": "Service, delivery or other charge on top of the items, positive"},
            "summary": {
                "type": "string", "maxLength": 200,
                "description": "What was bought, in at most 80 characters and the user's language, e.g. 'Hygiene products: "
                "shampoo and soap'. Becomes the transaction's note when it has none. No shop, date or prices",
            },
            "apply": _APPLY_FIELD,
        },
        "required": ["merchant", "date", "total", "items"],
        "additionalProperties": False,
    },
    is_proposal=True,
    external_only=True,
    tags=["propose", "transactions"],
)
async def propose_add_receipt(
    *,
    session: AsyncSession,
    ctx: CallContext,
    merchant: str,
    date: str,
    total: str | float,
    items: list[dict[str, Any]],
    currency: str | None = None,
    kind: str = "purchase",
    card_last4: str | None = None,
    discount: str | float | None = None,
    extra: str | float | None = None,
    summary: str | None = None,
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    if not currency:
        workspace = await session.get(Workspace, ws_id)
        currency = workspace.default_currency if workspace is not None else ""
    try:
        data = TypedReceipt.model_validate({
            "merchant": merchant, "purchased_on": date, "total": _exact(total),
            "currency": str(currency).strip().upper(), "kind": kind, "card_digits": card_last4 or None,
            "items": [
                {key: _exact(value) if key in ("quantity", "unit_price", "amount") else value for key, value in item.items()}
                for item in items
            ],
            "discount": _exact(discount) or "0", "extra": _exact(extra) or "0",
            "summary": summary,
        })
    except ValidationError as exc:
        problems = [f"{'.'.join(str(part) for part in e['loc'])}: {e['msg']}" for e in exc.errors()[:10]]
        return {"error": "; ".join(problems)}

    content = receipt_queue_service.typed_items(data)
    preview: dict[str, Any] = {
        "kind": "add_receipt",
        "proposed": {
            "merchant": data.merchant, "date": data.purchased_on.isoformat(), "kind": data.kind,
            "card_last4": data.card_digits, "summary": data.summary, **content,
        },
        "adds_up": items_add_up(content, data.total),
        "same_day_and_total": await receipt_queue_service.look_alikes(session, ws_id, data),
    }
    try:
        if not _can_apply(ctx, apply):
            await receipt_queue_service.check_typed(session, ws_id, data)
            return preview
        receipt = await receipt_queue_service.add_typed(session, ws_id, ctx.user_id, data)
    except ReceiptQueueError as exc:
        return {**preview, "error": exc.message}
    # In the worker, which also tells the person how it ended.
    receipt_queue_service.queue_search(ws_id)
    return {
        **preview, "applied": True, "id": str(receipt.id),
        "note": "In the receipts queue. Securo is looking for its transaction; the Receipts page shows how it went.",
    }


def _exact(value: Any) -> Any:
    """A number as the text it was written with, so no float reaches the money."""
    return str(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else value

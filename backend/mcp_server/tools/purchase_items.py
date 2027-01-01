"""What was bought, line by line, from the receipts people kept (ADR F0035),
and from those read but not checked yet (ADR F0071)."""
from __future__ import annotations

from typing import Any, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.services import purchase_item_search
from mcp_server.auth import CallContext
from mcp_server.tools._collection import account_filter
from mcp_server.registry import tool
from mcp_server.tools._helpers import num, parse_date, resolve_workspace_id


@tool(
    name="search_purchase_items",
    description=(
        "Search the items inside purchases (products on receipts) and what was paid for each: "
        "quantity, unit, unit price, amount, date and shop. Use it for questions about a product's "
        "price, such as 'how much did I pay for a kilo of garlic?' or 'where was milk cheapest?'; "
        "transaction amounts are for the whole purchase. Latest purchase first. `unit_price` is per "
        "`unit` (KG: per kilo; UN: each). `checked` false: read from the receipt, but nobody has "
        "confirmed it yet; answer with it and say the purchase's items still have to be checked and "
        "saved. Only purchases whose receipt was read or typed have items: with no "
        "results, say so, never that it was not bought. Receipts abbreviate names, so search one short "
        "word of the product in the receipt's language ('alho', 'deterg') and try another spelling "
        "if nothing comes back."
    ),
    parameters={
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "minLength": 1,
                "description": "Words the item's name must hold; case and accents don't matter",
            },
            "from_date": {"type": "string", "format": "date"},
            "to_date": {"type": "string", "format": "date"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 30},
        },
        "required": ["query"],
        "additionalProperties": False,
    },
    tags=["read", "transactions"],
)
async def search_purchase_items(
    *,
    session: AsyncSession,
    ctx: CallContext,
    query: str,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    limit: int = 30,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    limit = max(1, min(int(limit), 100))
    start, end, account_ids = parse_date(from_date), parse_date(to_date), account_filter(ctx)
    saved, total = await purchase_item_search.find_items(
        session, ws_id, query, from_date=start, to_date=end, limit=limit, account_ids=account_ids,
    )
    unchecked = await purchase_item_search.find_unchecked_items(
        session, ws_id, query, from_date=start, to_date=end, account_ids=account_ids,
    )
    found: list[dict[str, Any]] = sorted(
        [{**item, "checked": True} for item in saved] + [{**item, "checked": False} for item in unchecked],
        key=lambda item: item["date"], reverse=True,
    )[:limit]
    items = [
        {
            **item,
            "quantity": num(item["quantity"]),
            "unit_price": num(item["unit_price"]),
            "amount": num(item["amount"]),
            "date": item["date"].isoformat(),
            "transaction_id": str(item["transaction_id"]),
        }
        for item in found
    ]
    return {"items": items, "total": total + len(unchecked)}

"""What supermarkets charge, from the instance's own price history (ADR F0072).

Registered only with SUPERMARKET_PRICES_ENABLED. Both tools read the base: they
ask no supermarket anything and spend nobody's AI or search quota.
"""
from __future__ import annotations

import uuid
from datetime import date
from typing import Any, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.supermarket_price import SupermarketPrice
from app.providers.supermarkets.base import shared_barcode
from app.services import supermarket_price_service as service
from app.services.supermarket_compare_service import flyer_links
from mcp_server.auth import CallContext
from mcp_server.registry import ToolInputError, tool
from mcp_server.tools._helpers import num, parse_date, parse_uuid


def _day(value: Optional[date]) -> Optional[str]:
    return value.isoformat() if value else None


def _price(found: service.MarketPrice, links: dict[uuid.UUID, str]) -> dict[str, Any]:
    return {
        "supermarket": found.market,
        "name_there": found.listing.name,
        "price": num(found.row.price),
        "normal_price": num(found.row.normal_price),
        "per": "kilo" if found.listing.unit == "KG" else "unit",
        "currency": found.row.currency,
        "club_members_only": found.row.club,
        "on_offer_today": found.current,
        "valid_until": _day(found.row.valid_until),
        "last_seen_on": _day(found.row.last_seen_on),
        "flyer_url": links.get(found.row.id),
    }


def _product(found: service.FoundProduct, links: dict[uuid.UUID, str]) -> dict[str, Any]:
    cheapest = found.cheapest_today
    return {
        "product_id": str(found.product.id),
        "name": found.product.name,
        "barcode": found.product.barcode,
        "cheapest_today": {"supermarket": cheapest.market, "price": num(cheapest.row.price),
            "club_members_only": cheapest.row.club} if cheapest else None,
        "prices": [_price(price, links) for price in found.prices],
    }


async def _coverage(session: AsyncSession) -> list[dict[str, Any]]:
    return [
        {**{key: value for key, value in row.items() if key != "key"}, **{key: _day(row[key]) for key in ("collected_since", "prices_since", "last_collected_on")}}
        for row in await service.coverage(session)
    ]


@tool(
    name="search_supermarket_prices",
    description=(
        "Search the prices supermarkets near the user advertise, collected once a day from their own sites. "
        "Use it for 'how much is rice today?', 'which supermarket has the cheapest coffee?' or 'is R$ 29.99 "
        "good for this?'. It is not what the user paid: search_purchase_items has that. Each product comes "
        "with its last price in each supermarket. Only `on_offer_today` true is a price for today; otherwise "
        "say it is the last price seen and the day, and never call it today's cheapest. Where a supermarket has "
        "no offer today, still give the last price it had for the same kind of product, with its day, "
        "unasked when comparing supermarkets: it is what the user expects to hear. `per` says whether "
        "the price is of a kilo or a unit. `flyer_url`, when there is one, is the flyer's image on the "
        "supermarket's own site, for when the user wants to see it; an old one may no longer open. `supermarkets` lists which ones are covered and when each was "
        "last read; with `flyers_not_read_yet` above 0, some of today's offers there are still to come, and with "
        "`still_collected` false it was turned off and its prices only get older. Say so "
        "when `club_members_only` is true: that price needs the shop's loyalty club. Only advertised offers are collected, so with no result say there is no offer on record, "
        "never that a shop does not sell it. Names are as the shop writes them, often abbreviated and in "
        "Portuguese, and some were read from images, so a letter may be off: search one or two short words ('cafe', 'leite integral') and try another if nothing "
        "comes back. Compare only products of the same brand and size. Only prices seen in the last 30 days come: when nothing does, or "
        "the user asks about an older one, search again with `include_older`."
    ),
    parameters={
        "type": "object",
        "properties": {
            "query": {
                "type": "string", "maxLength": 200,
                "description": "Words the name must all hold, in any order; case and accents don't matter",
            },
            "barcode": {"type": "string", "maxLength": 20, "description": "The product's barcode, instead of words"},
            "include_older": {
                "type": "boolean", "default": False, "description": "Also prices not seen for over 30 days",
            },
            "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20},
        },
        "additionalProperties": False,
    },
    tags=["read", "prices"],
)
async def search_supermarket_prices(
    *,
    session: AsyncSession,
    ctx: CallContext,
    query: str = "",
    barcode: Optional[str] = None,
    include_older: bool = False,
    limit: int = 20,
) -> dict[str, Any]:
    text = str(query or "").strip()
    code = shared_barcode(str(barcode)) if barcode else None
    if barcode and code is None:
        raise ToolInputError("That is not a valid product barcode. Search by words of the name instead.")
    if not text and code is None:
        raise ToolInputError("Give words of the product's name, or its barcode.")
    found, total = await service.search(
        session, text=text, barcode=code, limit=max(1, min(int(limit), 50)), older=bool(include_older)
    )
    links = await flyer_links(session, [(price.listing, price.row) for item in found for price in item.prices])
    return {
        "products": [_product(item, links) for item in found],
        "total": total,
        "supermarkets": await _coverage(session),
    }


def _period(row: SupermarketPrice) -> dict[str, Any]:
    return {
        "price": num(row.price),
        "normal_price": num(row.normal_price),
        "club_members_only": row.club,
        "from": _day(row.first_seen_on),
        "to": _day(row.last_seen_on),
        "valid_until": _day(row.valid_until),
    }


@tool(
    name="get_supermarket_price_history",
    description=(
        "How one product's advertised price changed over time in each supermarket. Take `product_id` from "
        "search_supermarket_prices. Each of `periods` is a price and the days it was seen, oldest first; "
        "between two periods there was no offer, and the last price seen still stands as a reference. "
        "`lowest` and `highest` are of the period asked for. The history begins on each supermarket's "
        "`prices_since`: say so when it is short, and never guess a price before it. Before `collected_since` it "
        "comes from old flyers, which do not hold every offer of the time."
    ),
    parameters={
        "type": "object",
        "properties": {
            "product_id": {"type": "string", "format": "uuid"},
            "from_date": {"type": "string", "format": "date"},
            "to_date": {"type": "string", "format": "date"},
        },
        "required": ["product_id"],
        "additionalProperties": False,
    },
    tags=["read", "prices"],
)
async def get_supermarket_price_history(
    *,
    session: AsyncSession,
    ctx: CallContext,
    product_id: str,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
) -> dict[str, Any]:
    try:
        wanted, start, end = parse_uuid(product_id), parse_date(from_date), parse_date(to_date)
    except ValueError:
        raise ToolInputError("Give product_id as search_supermarket_prices returned it, and dates as YYYY-MM-DD.") from None
    answer = await service.history(session, wanted, from_date=start, to_date=end) if wanted else None
    if answer is None:
        raise ToolInputError("No such product. Search again with search_supermarket_prices.")
    found, periods = answer
    links = await flyer_links(session, [(price.listing, price.row) for price in found.prices])
    history = []
    for price in found.prices:
        rows = periods[price.listing.id]
        history.append({
            **_price(price, links),
            "lowest": num(min((row.price for row in rows), default=None)),
            "highest": num(max((row.price for row in rows), default=None)),
            "periods": [_period(row) for row in rows],
        })
    return {
        "product_id": str(found.product.id),
        "name": found.product.name,
        "barcode": found.product.barcode,
        "history": history,
        "supermarkets": await _coverage(session),
    }

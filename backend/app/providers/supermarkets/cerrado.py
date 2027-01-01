"""Cerrado, in Goiânia: the offers its own site loads for any visitor (ADR F0072).

One call brings every offer. The site refuses a program that asks about each
product in turn, so nothing else of it is used. It is not documented, so every
offer is checked and an answer that no longer looks like this one is an error.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Optional
from zoneinfo import ZoneInfo

from app.providers.supermarkets.base import Offer, Supermarket, SupermarketError, get_json, shared_barcode

URL = "https://www.cerradosupermercado.com.br/api/auth/anonymous"
# Its only store, in Jardim Presidente. Another one could have other prices.
_STORE = 1


async def read() -> list[Offer]:
    return parse(await get_json(URL))


def parse(answer: Any) -> list[Offer]:
    data = answer.get("data") if isinstance(answer, dict) else None
    first = data[0] if isinstance(data, list) and data else None
    rows = first.get("offers") if isinstance(first, dict) else None
    if not isinstance(rows, list) or not rows:
        raise SupermarketError("unexpected_answer", "No offers in the answer")
    offers = [offer for row in rows if (offer := _offer(row))]
    # A few odd rows are dropped; most of them odd means the site changed.
    if len(offers) * 2 < len(rows):
        raise SupermarketError("unexpected_answer", f"Only {len(offers)} of {len(rows)} offers could be read")
    return list({offer.external_id: offer for offer in offers}.values())


def _offer(row: Any) -> Optional[Offer]:
    if not isinstance(row, dict) or row.get("store_id") != _STORE:
        return None
    name = " ".join(row["description"].split())[:200] if isinstance(row.get("description"), str) else ""
    name = name.replace("\x00", "")
    price, unit = _money(row.get("price")), row.get("sell_unity")
    printed = row.get("main_barcode")
    barcode = printed.strip() if isinstance(printed, str) and printed.strip().isdigit() else ""
    own_id = row.get("id")
    if not name or price is None or unit not in ("UN", "KG") or not (barcode or isinstance(own_id, int)):
        return None
    normal = _money(row.get("normal_price"))
    return Offer(
        external_id=(barcode or f"id-{own_id}")[:64],
        name=name,
        price=price,
        unit=unit,
        barcode=shared_barcode(barcode),
        normal_price=normal if normal is not None and normal > price else None,
        valid_until=_day(row.get("expires")),
    )


def _money(value: Any) -> Optional[Decimal]:
    if not isinstance(value, (str, int, Decimal)) or isinstance(value, bool):
        return None
    try:
        amount = Decimal(value).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None
    return amount if amount.is_finite() and 0 < amount < 100_000 else None


def _day(value: Any) -> Optional[date]:
    """The day of "2027-01-03 23:59:59". No end is written "0000-00-00 00:00:00"."""
    try:
        return date.fromisoformat(value[:10]) if isinstance(value, str) else None
    except ValueError:
        return None


CERRADO = Supermarket(
    key="cerrado",
    name="Cerrado",
    city="Goiânia",
    timezone=ZoneInfo("America/Sao_Paulo"),
    currency="BRL",
    read=read,
)

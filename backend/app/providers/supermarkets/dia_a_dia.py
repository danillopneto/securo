"""Dia a Dia Atacadista, in Goiânia: the flyers its offers site lists (ADR F0072).

The site is a WordPress whose public API says, for each campaign, the images,
the shops it is for and the day it leaves the site.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Iterable, Optional
from zoneinfo import ZoneInfo

from app.providers.supermarkets.base import Flyer, Supermarket, SupermarketError, get_json, image_of
from app.providers.supermarkets.flyer_page import Layout

SITE = "ofertas.diaadiaatacadista.com.br"
URL = f"https://{SITE}/wp-json/wp/v2/ofertas?per_page=100&_fields=id,acf,publishpress_future_action"


async def flyers() -> list[Flyer]:
    return parse(await get_json(URL))


def parse(answer: Any) -> list[Flyer]:
    if not isinstance(answer, list) or (answer and not any(_fields(row) for row in answer)):
        raise SupermarketError("unexpected_answer", "No campaigns in the answer")
    found: dict[str, Flyer] = {}
    for row in answer:
        fields = _fields(row)
        shops = fields.get("segmentacao_go")
        if not isinstance(shops, list) or not any(isinstance(shop, str) and shop.startswith("Goiânia") for shop in shops):
            continue
        for url in _images(fields):
            found.setdefault(url, Flyer(url, group=str(row.get("id")), valid_until=_leaves_on(row)))
    return list(found.values())


def _fields(row: Any) -> dict[str, Any]:
    fields = row.get("acf") if isinstance(row, dict) else None
    return fields if isinstance(fields, dict) else {}


def _images(value: Any) -> Iterable[str]:
    """Every image inside the campaign's fields, whose names depend on its type."""
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        for inner in value:
            yield from _images(inner)
    elif url := image_of(SITE, value):
        yield url


def _leaves_on(row: dict[str, Any]) -> Optional[date]:
    action = row.get("publishpress_future_action")
    try:
        return date.fromisoformat(str(action["date"])[:10]) if isinstance(action, dict) and action.get("enabled") else None
    except (KeyError, ValueError):
        return None


DIA_A_DIA = Supermarket(
    key="dia_a_dia",
    name="Dia a Dia Atacadista",
    city="Goiânia",
    timezone=ZoneInfo("America/Sao_Paulo"),
    currency="BRL",
    flyers=flyers,
    layout=Layout(name="above", reach=0.27, aside=0.06),
)

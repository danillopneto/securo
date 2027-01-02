"""What "Comparar preços" asks of the supermarket prices (ADR F0072): the
product someone named or photographed, the flyer a price came from, what this
workspace paid for it before, and its shopping list.

The prices are the instance's. Purchases and the list are the workspace's.
"""
from __future__ import annotations

import math
import re
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable, Optional

from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.models.purchase_item import PurchaseItem, PurchaseReceipt
from app.models.shopping_list import ShoppingListItem
from app.models.supermarket_price import (
    SupermarketFlyer,
    SupermarketFlyerItem,
    SupermarketListing,
    SupermarketPrice,
    SupermarketProduct,
)
from app.models.transaction import Transaction
from app.services import supermarket_flyer_service as flyers
from app.services import supermarket_price_service as prices
from app.services.purchase_item_search import normalize_text
from app.services.supermarket_names import Name, compare, parse

_SIMILAR_AT_MOST = 8
# How much of what was asked a name has to say.
_SAYS = 0.6
_PAID_SINCE = timedelta(days=3 * 366)
_PAID_SCANNED = 2000
_HABIT_SINCE = timedelta(days=180)
_HABITS = 40
_SUGGESTED_AT_MOST = 8


def _words(text: str) -> list[str]:
    """The words that name something: not the numbers, nor the short ones."""
    return [word for word in dict.fromkeys(re.findall(r"[a-z]+", normalize_text(text))) if len(word) > 2]


# --- The product asked about ---------------------------------------------------


@dataclass(frozen=True)
class Similar:
    product: prices.FoundProduct
    # Its name says everything that was asked.
    exact: bool


async def similar(session: AsyncSession, text: str) -> list[Similar]:
    """Products a name from elsewhere (typed, or read from a photo) may mean,
    the closest first. `search` wants every word; here a name may miss some,
    never the size."""
    asked = parse(text)
    words = [word for word in _words(" ".join(sorted(asked.words))) if word not in ("sem", "com")]
    if not words:
        return []
    rows = (await session.execute(
        select(SupermarketListing.product_id, SupermarketListing.name, SupermarketListing.search_key).where(
            or_(*(SupermarketListing.search_key.contains(word[:5], autoescape=True) for word in words))
        )
    )).all()
    needed = max(min(2, len(words)), math.ceil(len(words) * _SAYS))
    best: dict[uuid.UUID, tuple[int, int]] = {}
    for product_id, name, key in rows:
        there = parse(name)
        if asked.sizes and there.sizes and not asked.sizes & there.sizes:
            continue
        # One that leaves out the size asked says one thing less.
        said = sum(_says(key, there, word) for word in words) - bool(asked.sizes and not there.sizes)
        if said >= needed:
            rank = (-said, len(there.words))
            best[product_id] = min(best.get(product_id, rank), rank)
    found = await prices.by_ids(session, list(best), since=prices.recent())
    ranked: dict[uuid.UUID, tuple[tuple[int, int], prices.FoundProduct]] = {}
    for product_id, rank in sorted(best.items(), key=lambda pair: pair[1]):
        if (product := found.get(product_id)) is not None:
            ranked.setdefault(product.product.id, (rank, product))
    ordered = sorted(
        ranked.values(), key=lambda pair: (pair[0][0], not any(p.current for p in pair[1].prices), pair[0][1])
    )
    return [Similar(product, -said == len(words)) for (said, _), product in ordered[:_SIMILAR_AT_MOST]]


def _says(key: str, name: Name, word: str) -> bool:
    # In `key` too, where a flyer's words may be stuck together. A receipt or
    # a shop may cut a word short.
    return word in key or any(len(there) > 3 and word.startswith(there) for there in name.words)


# --- The flyer behind a price --------------------------------------------------


async def flyer_links(
    session: AsyncSession, asked: Iterable[tuple[SupermarketListing, SupermarketPrice]]
) -> dict[uuid.UUID, str]:
    """The flyer each price was read from, by the price's id. A price keeps no
    link of its own: the flyer is the one that says that name, for that price,
    on those days."""
    rows = [pair for pair in asked if pair[0].external_id.startswith("n-")]
    if not rows:
        return {}
    price = func.coalesce(SupermarketFlyerItem.answer_price, SupermarketFlyerItem.price)
    said: dict[tuple[str, str, Decimal], list[SupermarketFlyer]] = {}
    found = (await session.execute(
        select(SupermarketFlyerItem, SupermarketFlyer)
        .join(SupermarketFlyer, SupermarketFlyer.id == SupermarketFlyerItem.flyer_id)
        .where(
            SupermarketFlyer.supermarket.in_({listing.supermarket for listing, _ in rows}),
            price.in_({row.price for _, row in rows}),
            or_(SupermarketFlyerItem.sure, SupermarketFlyerItem.answer == "use"),
        )
    )).all()
    keys = await flyers.keys_of(session, [item for item, _ in found])
    for item, flyer in found:
        for key in keys[item.id]:
            said.setdefault((flyer.supermarket, key, flyers.said(item)[1]), []).append(flyer)
    links = {}
    for listing, row in rows:
        near = [
            (distance, flyer.url)
            for flyer in said.get((listing.supermarket, listing.external_id, row.price), [])
            if (distance := _days_apart(flyer, row)) <= 1
        ]
        if near:
            links[row.id] = min(near)[1]
    return links


def _days_apart(flyer: SupermarketFlyer, row: SupermarketPrice) -> int:
    """Between the days the price was seen and the ones the flyer counted for."""
    start = flyer.valid_from or flyer.site_valid_from or flyer.listed_on
    end = flyer.valid_until or flyer.site_valid_until or flyer.listed_on
    return max((start - row.last_seen_on).days, (row.first_seen_on - max(end, start)).days, 0)


# --- What was paid -------------------------------------------------------------


@dataclass(frozen=True)
class Paid:
    date: date
    price: Decimal
    currency: str
    description: str
    shop: str


def _price_of(item: PurchaseItem) -> Optional[Decimal]:
    price = item.unit_price or (item.amount / item.quantity if item.amount and item.quantity else item.amount)
    return Decimal(price).quantize(Decimal("0.01"), ROUND_HALF_UP) if price else None


def _by_kilo(item: PurchaseItem) -> bool:
    return (item.unit or "").upper().startswith("K")


async def paid(session: AsyncSession, workspace_id: uuid.UUID, product: prices.FoundProduct) -> list[Paid]:
    """What this workspace paid for the product, oldest first, from the receipts
    whose line says the same, by the rules that tell supermarkets' names."""
    names = {(listing.name, listing.unit) for listing in (price.listing for price in product.prices)}
    starts = {word[:3] for name, _ in names for word in _words(name)}
    if not starts:
        return []
    parsed = [(parse(name), unit) for name, unit in names]
    currencies = {price.row.currency for price in product.prices}
    rows = await session.execute(
        select(PurchaseItem, Transaction, PurchaseReceipt.currency)
        .join(Transaction, Transaction.id == PurchaseItem.transaction_id)
        .outerjoin(PurchaseReceipt, PurchaseReceipt.transaction_id == PurchaseItem.transaction_id)
        .where(
            PurchaseItem.workspace_id == workspace_id,
            Transaction.workspace_id == workspace_id,
            Transaction.type == "debit",
            Transaction.date >= app_today() - _PAID_SINCE,
            PurchaseItem.amount > 0,
            or_(*(PurchaseItem.search_key.contains(start, autoescape=True) for start in starts)),
        )
        .order_by(Transaction.date.desc(), PurchaseItem.position)
        .limit(_PAID_SCANNED)
    )
    found = []
    for item, transaction, receipt_currency in rows:
        line, currency = parse(item.description), receipt_currency or transaction.currency
        price = _price_of(item)
        if price is None or currency not in currencies:
            continue
        if any(_by_kilo(item) == (unit == "KG") and compare(line, name, unit) != "other" for name, unit in parsed):
            found.append(Paid(
                transaction.date, price, currency, item.description,
                (transaction.payee or transaction.description or "")[:200],
            ))
    return found[::-1]


# --- The shopping list ---------------------------------------------------------


async def read_list(session: AsyncSession, workspace_id: uuid.UUID) -> list[prices.FoundProduct]:
    """What the workspace wants to buy, in the order it was added."""
    ids = list(await session.scalars(
        select(ShoppingListItem.product_id).where(ShoppingListItem.workspace_id == workspace_id)
        .order_by(ShoppingListItem.created_at, ShoppingListItem.id)
    ))
    found = await prices.by_ids(session, ids)
    # Two that were found to be one product are shown once.
    return list({found[key].product.id: found[key] for key in ids if key in found}.values())


async def _same_product(session: AsyncSession, product_id: uuid.UUID) -> list[uuid.UUID]:
    """Every row that is this product, the one that stands for it first."""
    product = await session.get(SupermarketProduct, product_id)
    if product is None:
        return []
    stands = product.same_as_id or product.id
    others = await session.scalars(select(SupermarketProduct.id).where(SupermarketProduct.same_as_id == stands))
    return [stands, *others]


async def is_listed(session: AsyncSession, workspace_id: uuid.UUID, product_id: uuid.UUID) -> bool:
    return bool(await session.scalar(
        select(func.count()).select_from(ShoppingListItem).where(
            ShoppingListItem.workspace_id == workspace_id,
            ShoppingListItem.product_id.in_(await _same_product(session, product_id)),
        )
    ))


async def add_to_list(session: AsyncSession, workspace_id: uuid.UUID, product_id: uuid.UUID) -> bool:
    """False when there is no such product. Adding it again changes nothing."""
    same = await _same_product(session, product_id)
    if not same:
        return False
    if not await is_listed(session, workspace_id, product_id):
        session.add(ShoppingListItem(workspace_id=workspace_id, product_id=same[0]))
        try:
            await session.commit()
        except IntegrityError:  # added at the same moment from another screen
            await session.rollback()
    return True


async def remove_from_list(session: AsyncSession, workspace_id: uuid.UUID, product_id: uuid.UUID) -> None:
    await session.execute(
        delete(ShoppingListItem).where(
            ShoppingListItem.workspace_id == workspace_id,
            ShoppingListItem.product_id.in_(await _same_product(session, product_id)),
        )
    )
    await session.commit()


async def suggestions(session: AsyncSession, workspace_id: uuid.UUID) -> list[prices.FoundProduct]:
    """Products on offer today that the receipts say this workspace buys often."""
    lines = await session.execute(
        select(PurchaseItem.description, PurchaseItem.unit)
        .join(Transaction, Transaction.id == PurchaseItem.transaction_id)
        .where(
            PurchaseItem.workspace_id == workspace_id,
            Transaction.workspace_id == workspace_id,
            Transaction.type == "debit",
            Transaction.date >= app_today() - _HABIT_SINCE,
            PurchaseItem.amount > 0,
        )
        .order_by(Transaction.date.desc())
        .limit(_PAID_SCANNED)
    )
    habits = Counter((normalize_text(name), (unit or "").upper().startswith("K")) for name, unit in lines)
    if not habits:
        return []
    offers = [
        (parse(price.listing.name), price.listing.unit, product)
        for product in await prices.on_offer(session) for price in product.prices if price.current
    ]
    found = {product.product.id for product in await read_list(session, workspace_id)}
    chosen: list[prices.FoundProduct] = []
    for (name, by_kilo), _ in habits.most_common(_HABITS):
        line = parse(name)
        starts = {word[:4] for word in line.words}
        doubt = None
        for there, unit, product in offers:
            if by_kilo != (unit == "KG") or not starts & {word[:4] for word in there.words}:
                continue
            verdict = compare(line, there, unit)
            if verdict == "same":
                doubt = product
                break
            if verdict == "doubt" and doubt is None:
                doubt = product
        if doubt is not None and doubt.product.id not in found:
            found.add(doubt.product.id)
            chosen.append(doubt)
            if len(chosen) == _SUGGESTED_AT_MOST:
                break
    return chosen

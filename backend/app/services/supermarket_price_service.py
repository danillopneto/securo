"""Supermarket prices: the daily collection and what it is asked (ADR F0072).

Reading the base calls no supermarket. Every date is the supermarket's own day,
wherever the person asking is.
"""
from __future__ import annotations

import logging
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Optional

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.app_clock import today_in
from app.models.supermarket_price import (
    SupermarketCollection,
    SupermarketFlyer,
    SupermarketFlyerItem,
    SupermarketListing,
    SupermarketPrice,
    SupermarketProduct,
)
from app.providers.supermarkets import SUPERMARKETS, Offer, Supermarket, SupermarketError, collected
from app.services import supermarket_flyer_service, supermarket_settings_service
from app.services import supermarket_tidy_service as tidy
from app.services.price_check_math import parse_size, sells_several
from app.services.purchase_item_search import normalize_text
from app.services.supermarket_names import parse

logger = logging.getLogger(__name__)

# A site may keep listing an offer that ended. One that ended just before the
# first collection is still the last price seen; an old one is not.
_ENDED_AT_MOST = timedelta(days=7)
_MAX_WORDS = 8
# A search shows what was seen in these days. The history has the rest.
_RECENT = timedelta(days=30)
# How long one run reads flyers, in seconds. What is left goes to another run,
# so the worker's other jobs get their turn in between.
_READS_FOR = 10 * 60


# --- Collecting --------------------------------------------------------------


async def collect(session: AsyncSession) -> dict[str, str]:
    """Read every supermarket not read yet today. One that fails leaves the others
    alone. "reading" is one with flyers left for the next run."""
    done: dict[str, str] = {}
    deadline = time.monotonic() + _READS_FOR
    chosen = await supermarket_settings_service.choices(session)
    for market in collected():
        if not chosen.reads(market.key):
            continue
        today = today_in(market.timezone)
        was_read = await _read_on(session, market, today)
        if was_read and not await supermarket_flyer_service.waiting(session, market.key, today):
            done[market.key] = "already_read"
            continue
        try:
            waiting = 0
            if market.read is not None:
                offers = await _tidied(session, await market.read())
            else:
                run = await supermarket_flyer_service.read(session, market, today, deadline)
                offers, waiting = run.offers, run.waiting
            if offers or not waiting:
                saved = await save_offers(session, market, offers, today)
                await _note(session, market, today, offers=saved)
                await session.commit()
            done[market.key] = "reading" if waiting and time.monotonic() >= deadline else "ok"
        except Exception as exc:
            await session.rollback()
            code = exc.code if isinstance(exc, SupermarketError) else "error"
            if code == "error":
                logger.exception("Supermarket %s: the collection failed", market.key)
            else:
                logger.warning("Supermarket %s was not read: %s (%s)", market.key, code, exc)
            if not was_read:
                await _note(session, market, today, error_code=code)
                await session.commit()
            done[market.key] = code
    return done


async def _tidied(session: AsyncSession, offers: list[Offer]) -> list[Offer]:
    """The names a supermarket types, written as the flyers' are. It numbers its
    products, so one of them never becomes two."""
    names = await tidy.learn(session, [offer.name for offer in offers])
    return [
        replace(offer, name=found[0].name, brand=found[0].brand)
        if len(found := tidy.told(names, offer.name)) == 1 else offer
        for offer in offers
    ]


async def _read_on(session: AsyncSession, market: Supermarket, day: date) -> bool:
    found = await session.scalar(
        select(SupermarketCollection.id).where(
            SupermarketCollection.supermarket == market.key,
            SupermarketCollection.day == day,
            SupermarketCollection.status == "ok",
        )
    )
    return found is not None


async def _note(
    session: AsyncSession, market: Supermarket, day: date, *, offers: int = 0, error_code: Optional[str] = None
) -> None:
    row = await session.scalar(
        select(SupermarketCollection).where(
            SupermarketCollection.supermarket == market.key, SupermarketCollection.day == day
        )
    )
    if row is None:
        row = SupermarketCollection(supermarket=market.key, day=day)
        session.add(row)
    row.status = "failed" if error_code else "ok"
    row.offers = offers
    row.error_code = error_code
    row.finished_at = datetime.now(timezone.utc)


async def _last_read(session: AsyncSession, *, before: Optional[tuple[str, date]] = None) -> dict[str, date]:
    """The last day each supermarket was read, or the last one before a day for a single one."""
    query = select(SupermarketCollection.supermarket, func.max(SupermarketCollection.day)).where(
        SupermarketCollection.status == "ok"
    )
    if before is not None:
        query = query.where(SupermarketCollection.supermarket == before[0], SupermarketCollection.day < before[1])
    rows = await session.execute(query.group_by(SupermarketCollection.supermarket))
    return {market: day for market, day in rows}


async def save_offers(session: AsyncSession, market: Supermarket, offers: list[Offer], today: date) -> int:
    """Keep what a supermarket shows today. Returns how many offers were kept."""
    offers = [o for o in offers if o.valid_until is None or o.valid_until >= today - _ENDED_AT_MOST]
    listings = await _listings(session, market, offers)
    latest = await _latest_prices(session, [listing.id for listing in listings.values()])
    previous_read = (await _last_read(session, before=(market.key, today))).get(market.key)
    for offer in offers:
        listing = listings[offer.external_id]
        row = latest.get(listing.id)
        ended = offer.valid_until is not None and offer.valid_until < today
        # An ended offer says what the price was on its last day, not today.
        day = offer.valid_until if ended and offer.valid_until is not None else today
        if row is not None and ended and row.last_seen_on >= day:
            continue
        same = row is not None and (row.price, row.normal_price, row.club) == (
            offer.price, offer.normal_price, offer.club
        )
        # In a row: seen at the last collection that worked, so a day the site
        # was down does not split a price in two.
        unbroken = row is not None and (previous_read is None or row.last_seen_on >= min(previous_read, day))
        if row is not None and (row.first_seen_on == day or (same and unbroken)):
            # A day has one price: a second reading of the same day corrects it.
            row.price, row.normal_price, row.club = offer.price, offer.normal_price, offer.club
            row.valid_until = offer.valid_until
            row.last_seen_on = max(row.last_seen_on, day)
            continue
        session.add(SupermarketPrice(
            listing_id=listing.id, price=offer.price, normal_price=offer.normal_price, currency=market.currency,
            club=offer.club, valid_until=offer.valid_until, first_seen_on=day, last_seen_on=day,
        ))
    await session.flush()
    return len(offers)


async def _listings(
    session: AsyncSession, market: Supermarket, offers: list[Offer]
) -> dict[str, SupermarketListing]:
    """Each offer's listing, made with its product when it is new. Two
    supermarkets share a product only by its barcode."""
    found = {
        listing.external_id: listing
        for listing in await session.scalars(
            select(SupermarketListing).where(
                SupermarketListing.supermarket == market.key,
                SupermarketListing.external_id.in_([offer.external_id for offer in offers]),
            )
        )
    }
    barcodes = [offer.barcode for offer in offers if offer.barcode and offer.external_id not in found]
    products = {
        product.barcode: product
        for product in await session.scalars(
            select(SupermarketProduct).where(SupermarketProduct.barcode.in_(barcodes))
        )
    }
    for offer in offers:
        listing = found.get(offer.external_id)
        if listing is None:
            product = products.get(offer.barcode) if offer.barcode else None
            if product is None:
                product = SupermarketProduct(id=uuid.uuid4(), name=offer.name, barcode=offer.barcode)
                session.add(product)
                # The listing points at it by id alone, so it has to be there first.
                await session.flush()
                if offer.barcode:
                    products[offer.barcode] = product
            listing = SupermarketListing(
                id=uuid.uuid4(), product_id=product.id, supermarket=market.key, external_id=offer.external_id,
                name=offer.name, brand=offer.brand, search_key=normalize_text(offer.name)[:400], unit=offer.unit,
            )
            session.add(listing)
            found[offer.external_id] = listing
        # A brand once known stays when the AI is not there to say it again.
        brand = offer.brand or (listing.brand if listing.name == offer.name else None)
        if (listing.name, listing.brand, listing.unit) != (offer.name, brand, offer.unit):
            listing.compared_at = None
        listing.name, listing.brand, listing.unit = offer.name, brand, offer.unit
        listing.search_key = normalize_text(offer.name)[:400]
    await session.flush()
    return found


async def _latest_prices(session: AsyncSession, listing_ids: list[uuid.UUID]) -> dict[uuid.UUID, SupermarketPrice]:
    last = (
        select(SupermarketPrice.listing_id, func.max(SupermarketPrice.first_seen_on).label("day"))
        .where(SupermarketPrice.listing_id.in_(listing_ids))
        .group_by(SupermarketPrice.listing_id)
        .subquery()
    )
    rows = await session.scalars(
        select(SupermarketPrice).join(
            last, (last.c.listing_id == SupermarketPrice.listing_id) & (last.c.day == SupermarketPrice.first_seen_on)
        )
    )
    return {row.listing_id: row for row in rows}


async def save_answered(session: AsyncSession) -> None:
    """Turn the flyer offers the admin confirmed into prices of the last day
    collected, without waiting for the next collection."""
    last_read = await _last_read(session)
    for market in collected():
        day = last_read.get(market.key)
        if market.flyers is None or day is None:
            continue
        offers = await supermarket_flyer_service.offers_on(session, market, day)
        if offers:
            await save_offers(session, market, offers, day)
            await session.commit()


async def answer_flyer_item(
    session: AsyncSession, item_id: uuid.UUID, *, use: bool, name: Optional[str] = None,
    price: Optional[Decimal] = None, unit: Optional[str] = None,
) -> bool:
    """The admin's answer about an offer in doubt. False when it is not waiting for one."""
    item = await session.get(SupermarketFlyerItem, item_id, with_for_update=True)
    if item is None or item.sure or item.answer:
        await session.rollback()
        return False
    item.answer = "use" if use else "leave_out"
    item.answered_at = datetime.now(timezone.utc)
    if use:
        item.answer_name, item.answer_price, item.answer_unit = name, price, unit
    await session.commit()
    return True


async def undo_flyer_item(session: AsyncSession, item_id: uuid.UUID) -> bool:
    """Ask about the offer again, and take back the price its answer made."""
    item = await session.get(SupermarketFlyerItem, item_id, with_for_update=True)
    if item is None or not item.answer or item.answered_at is None:
        await session.rollback()
        return False
    if item.answer == "use":
        flyer = await session.get(SupermarketFlyer, item.flyer_id)
        assert flyer is not None
        keys = (await supermarket_flyer_service.keys_of(session, [item]))[item.id]
        for listing in list(await session.scalars(
            select(SupermarketListing).where(
                SupermarketListing.supermarket == flyer.supermarket, SupermarketListing.external_id.in_(keys)
            )
        )):
            await _take_back(session, listing, supermarket_flyer_service.said(item)[1], flyer)
    item.answer = item.answered_at = item.answer_name = item.answer_price = item.answer_unit = None
    await session.commit()
    return True


async def _take_back(
    session: AsyncSession, listing: SupermarketListing, price: Decimal, flyer: SupermarketFlyer
) -> None:
    await session.execute(
        delete(SupermarketPrice).where(
            SupermarketPrice.listing_id == listing.id, SupermarketPrice.price == price,
            SupermarketPrice.first_seen_on >= flyer.created_at.date() - timedelta(days=1),
        )
    )
    if await session.scalar(select(func.count()).where(SupermarketPrice.listing_id == listing.id)):
        return
    # A name nobody sells by is not left behind to be compared with others.
    product_id = listing.product_id
    await session.execute(delete(SupermarketListing).where(SupermarketListing.id == listing.id))
    if not await session.scalar(select(func.count()).where(SupermarketListing.product_id == product_id)):
        await session.execute(delete(SupermarketProduct).where(SupermarketProduct.id == product_id))


# --- Asking ------------------------------------------------------------------


# The product a listing belongs to, and the one that stands for it once the two
# were found to be the same.
_Own = aliased(SupermarketProduct)
_STANDS = func.coalesce(_Own.same_as_id, _Own.id)


@dataclass(frozen=True)
class MarketPrice:
    listing: SupermarketListing
    row: SupermarketPrice
    # On offer today, as far as the last collection knows.
    current: bool

    @property
    def market(self) -> str:
        market = SUPERMARKETS.get(self.listing.supermarket)
        return market.name if market else self.listing.supermarket

    @property
    def per_measure(self) -> Optional[tuple[Decimal, str]]:
        """What a kilo or a litre costs, by the size in the name. None when it
        says none, or several."""
        if self.listing.unit == "KG":
            return self.row.price, "kg"
        name = self.listing.name
        size = parse_size(name) if len(parse(name).sizes) == 1 and not sells_several(name) else None
        return ((self.row.price / size.amount).quantize(Decimal("0.01"), ROUND_HALF_UP), size.unit) if size else None


@dataclass(frozen=True)
class FoundProduct:
    product: SupermarketProduct
    prices: list[MarketPrice]

    @property
    def cheapest_today(self) -> Optional[MarketPrice]:
        """The lowest of today's offers. Prices of a kilo and of a unit are never compared."""
        today = [price for price in self.prices if price.current]
        if not today or len({(p.listing.unit, p.row.currency) for p in today}) > 1:
            return None
        return min(today, key=lambda price: price.row.price)


def _is_current(listing: SupermarketListing, row: SupermarketPrice, last_read: dict[str, date]) -> bool:
    market = SUPERMARKETS.get(listing.supermarket)
    read_on = last_read.get(listing.supermarket)
    if market is None or read_on is None or row.last_seen_on < read_on:
        return False
    today = today_in(market.timezone)
    if row.valid_until is not None:
        return row.valid_until >= today
    # With no end said, it holds only as far as it was just seen: before the
    # morning's collection, that is yesterday.
    return row.last_seen_on >= today - timedelta(days=1)


def recent() -> date:
    """The oldest day a search goes back to."""
    return min(today_in(market.timezone) for market in SUPERMARKETS.values()) - _RECENT


def _holds_every_word(text: str) -> list[Any]:
    escaped = (word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") for word in normalize_text(text).split())
    return [SupermarketListing.search_key.like(f"%{word}%", escape="\\") for word in list(escaped)[:_MAX_WORDS]]


async def search(
    session: AsyncSession, *, text: str = "", barcode: Optional[str] = None, limit: int = 20, older: bool = False
) -> tuple[list[FoundProduct], int]:
    """Products whose name in any supermarket holds every word, each with its
    last price in every supermarket. Those on offer today come first, names that
    begin with what was asked before the others, by the kilo or litre; then the
    past ones, a supermarket at a time so that none fills the list alone. Prices
    not seen for 30 days are left out, unless the older ones are asked for."""
    matching = select(_STANDS).select_from(SupermarketListing).join(_Own, _Own.id == SupermarketListing.product_id)
    if barcode:
        matching = matching.where(_Own.barcode == barcode)
    else:
        words = _holds_every_word(text)
        if not words:
            return [], 0
        matching = matching.where(*words)
    found = await _products(session, _STANDS.in_(matching.correlate(None)), since=None if older else recent())
    found.sort(key=lambda item: item.product.name)
    today = [item for item in found if any(price.current for price in item.prices)]
    past = [item for item in found if not any(price.current for price in item.prices)]
    asked = normalize_text(text)
    today.sort(key=lambda item: (not normalize_text(item.product.name).startswith(asked), *_cost(item)))
    return [*today, *_in_turns(past, text)][:limit], len(found)


def _cost(item: FoundProduct) -> tuple[bool, Decimal]:
    """To sort today's offers: those whose kilo or litre is known first."""
    today = [price for price in item.prices if price.current]
    measured = [price.per_measure[0] for price in today if price.per_measure]
    return not measured, min(measured or [price.row.price for price in today])


def _in_turns(past: list[FoundProduct], text: str) -> list[FoundProduct]:
    """One product of each supermarket, then the second of each. In one
    supermarket, names that begin with what was asked go first ("alho" before
    "pão de alho"), then the last seen."""
    asked = normalize_text(text)
    by_market: dict[str, list[FoundProduct]] = defaultdict(list)
    for item in sorted(past, key=lambda item: max(price.row.last_seen_on for price in item.prices), reverse=True):
        latest = max(item.prices, key=lambda price: price.row.last_seen_on)
        by_market[latest.listing.supermarket].append(item)
    for items in by_market.values():
        items.sort(key=lambda item: not normalize_text(item.product.name).startswith(asked))
    turns = [(turn, item) for items in by_market.values() for turn, item in enumerate(items)]
    return [item for _, item in sorted(turns, key=lambda pair: pair[0])]


async def ending_today(session: AsyncSession) -> list[FoundProduct]:
    """Products with an offer whose last day is today, the biggest discount first."""
    days = {today_in(market.timezone) for market in collected()}
    last_day = (
        select(_STANDS).select_from(SupermarketListing).join(_Own, _Own.id == SupermarketListing.product_id)
        .join(SupermarketPrice, SupermarketPrice.listing_id == SupermarketListing.id)
        .where(SupermarketPrice.valid_until.in_(days))
    )
    found = []
    for item in await _products(session, _STANDS.in_(last_day.correlate(None))):
        ending = [p for p in item.prices if p.current and p.row.valid_until in days]
        if ending:
            off = max((1 - p.row.price / p.row.normal_price if p.row.normal_price else Decimal(0)) for p in ending)
            found.append((-off, *_cost(item), item.product.name, item))
    return [item for *_, item in sorted(found, key=lambda row: row[:-1])]


async def on_offer(session: AsyncSession) -> list[FoundProduct]:
    """Every product some supermarket has on offer today."""
    yesterday = min(today_in(market.timezone) for market in collected()) - timedelta(days=1)
    seen = (
        select(_STANDS).select_from(SupermarketListing).join(_Own, _Own.id == SupermarketListing.product_id)
        .join(SupermarketPrice, SupermarketPrice.listing_id == SupermarketListing.id)
        .where(or_(SupermarketPrice.valid_until > yesterday, SupermarketPrice.last_seen_on >= yesterday))
    )
    found = await _products(session, _STANDS.in_(seen.correlate(None)))
    return [item for item in found if any(price.current for price in item.prices)]


async def by_ids(
    session: AsyncSession, ids: list[uuid.UUID], *, since: Optional[date] = None
) -> dict[uuid.UUID, FoundProduct]:
    """Each of these products, by the id asked, as the one that stands for it today."""
    stands = {
        own: stand for own, stand in await session.execute(
            select(SupermarketProduct.id, func.coalesce(SupermarketProduct.same_as_id, SupermarketProduct.id))
            .where(SupermarketProduct.id.in_(ids))
        )
    }
    found = {item.product.id: item for item in await _products(session, _STANDS.in_(set(stands.values())), since=since)}
    return {own: found[stand] for own, stand in stands.items() if stand in found}


async def _products(session: AsyncSession, where: Any, *, since: Optional[date] = None) -> list[FoundProduct]:
    last = (
        select(SupermarketPrice.listing_id, func.max(SupermarketPrice.first_seen_on).label("day"))
        .group_by(SupermarketPrice.listing_id)
        .subquery()
    )
    rows = (await session.execute(
        select(SupermarketProduct, SupermarketListing, SupermarketPrice)
        .select_from(SupermarketListing)
        .join(_Own, _Own.id == SupermarketListing.product_id)
        .join(SupermarketProduct, SupermarketProduct.id == _STANDS)
        .join(SupermarketPrice, SupermarketPrice.listing_id == SupermarketListing.id)
        .join(last, (last.c.listing_id == SupermarketPrice.listing_id) & (last.c.day == SupermarketPrice.first_seen_on))
        .where(where, *([SupermarketPrice.last_seen_on >= since] if since else []))
        .order_by(SupermarketPrice.price, SupermarketListing.supermarket, SupermarketListing.external_id)
    )).all()
    last_read = await _last_read(session)
    found: dict[uuid.UUID, FoundProduct] = {}
    for product, listing, row in rows:
        item = found.setdefault(product.id, FoundProduct(product, []))
        item.prices.append(MarketPrice(listing, row, _is_current(listing, row, last_read)))
    for item in found.values():
        item.prices.sort(key=lambda price: not price.current)  # stable: the lowest of each half first
    return list(found.values())


async def history(
    session: AsyncSession, product_id: uuid.UUID, *, from_date: Optional[date] = None, to_date: Optional[date] = None
) -> Optional[tuple[FoundProduct, dict[uuid.UUID, list[SupermarketPrice]]]]:
    """A product's last prices, and every price of each of its listings in the
    period, oldest first. None when there is no such product."""
    asked = await session.get(SupermarketProduct, product_id)
    if asked is None:
        return None
    found = await _products(session, _STANDS == (asked.same_as_id or asked.id))
    if not found:
        return None
    query = select(SupermarketPrice).where(
        SupermarketPrice.listing_id.in_([price.listing.id for price in found[0].prices])
    )
    if from_date is not None:
        query = query.where(SupermarketPrice.last_seen_on >= from_date)
    if to_date is not None:
        query = query.where(SupermarketPrice.first_seen_on <= to_date)
    periods: dict[uuid.UUID, list[SupermarketPrice]] = {price.listing.id: [] for price in found[0].prices}
    for row in await session.scalars(query.order_by(SupermarketPrice.first_seen_on)):
        periods[row.listing_id].append(row)
    return found[0], periods


async def coverage(session: AsyncSession) -> list[dict[str, Any]]:
    """Each supermarket, the days its history goes from and to, and whether today was read."""
    rows = await session.execute(
        select(SupermarketCollection.supermarket, func.min(SupermarketCollection.day), func.max(SupermarketCollection.day))
        .where(SupermarketCollection.status == "ok")
        .group_by(SupermarketCollection.supermarket)
    )
    days = {key: (first, last) for key, first, last in rows}
    # Before the first collection, only what old flyers said.
    oldest = {
        key: first for key, first in await session.execute(
            select(SupermarketListing.supermarket, func.min(SupermarketPrice.first_seen_on))
            .join(SupermarketPrice, SupermarketPrice.listing_id == SupermarketListing.id)
            .group_by(SupermarketListing.supermarket)
        )
    }
    markets = collected()
    chosen = await supermarket_settings_service.choices(session)
    waiting = {
        market.key: await supermarket_flyer_service.waiting(session, market.key, today_in(market.timezone))
        for market in markets
    }
    return [
        {
            "key": market.key,
            "supermarket": market.name,
            "city": market.city,
            "collected_since": days[market.key][0] if market.key in days else None,
            "prices_since": oldest.get(market.key),
            "last_collected_on": days[market.key][1] if market.key in days else None,
            "collected_today": market.key in days and days[market.key][1] == today_in(market.timezone),
            "flyers_not_read_yet": waiting[market.key],
            "still_collected": chosen.reads(market.key),
        }
        for market in markets
    ]

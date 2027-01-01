"""Supermarket prices: the daily collection and what it is asked (ADR F0072).

Reading the base calls no supermarket. Every date is the supermarket's own day,
wherever the person asking is.
"""
from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import today_in
from app.models.supermarket_price import (
    SupermarketCollection,
    SupermarketListing,
    SupermarketPrice,
    SupermarketProduct,
)
from app.providers.supermarkets import SUPERMARKETS, Offer, Supermarket, SupermarketError, collected
from app.services import supermarket_flyer_service
from app.services.purchase_item_search import normalize_text

logger = logging.getLogger(__name__)

# A site may keep listing an offer that ended. One that ended just before the
# first collection is still the last price seen; an old one is not.
_ENDED_AT_MOST = timedelta(days=7)
_MAX_WORDS = 8
# How long one run reads flyers, in seconds. What is left goes to another run,
# so the worker's other jobs get their turn in between.
_READS_FOR = 10 * 60


# --- Collecting --------------------------------------------------------------


async def collect(session: AsyncSession) -> dict[str, str]:
    """Read every supermarket not read yet today. One that fails leaves the others
    alone. "reading" is one with flyers left for the next run."""
    done: dict[str, str] = {}
    deadline = time.monotonic() + _READS_FOR
    for market in collected():
        today = today_in(market.timezone)
        was_read = await _read_on(session, market, today)
        if was_read and not await supermarket_flyer_service.waiting(session, market.key, today):
            done[market.key] = "already_read"
            continue
        try:
            waiting = 0
            if market.read is not None:
                offers = await market.read()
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
                name=offer.name, search_key=normalize_text(offer.name)[:400], unit=offer.unit,
            )
            session.add(listing)
            found[offer.external_id] = listing
        listing.name, listing.unit = offer.name, offer.unit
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


# --- Asking ------------------------------------------------------------------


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


def _holds_every_word(text: str) -> list[Any]:
    escaped = (word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") for word in normalize_text(text).split())
    return [SupermarketListing.search_key.like(f"%{word}%", escape="\\") for word in list(escaped)[:_MAX_WORDS]]


async def search(
    session: AsyncSession, *, text: str = "", barcode: Optional[str] = None, limit: int = 20
) -> tuple[list[FoundProduct], int]:
    """Products whose name in any supermarket holds every word, each with its
    last price in every supermarket. Those on offer today come first."""
    matching = select(SupermarketListing.product_id)
    if barcode:
        matching = matching.join(SupermarketProduct).where(SupermarketProduct.barcode == barcode)
    else:
        words = _holds_every_word(text)
        if not words:
            return [], 0
        matching = matching.where(*words)
    found = await _products(session, SupermarketListing.product_id.in_(matching))
    found.sort(key=lambda item: (not any(price.current for price in item.prices), item.product.name))
    return found[:limit], len(found)


async def _products(session: AsyncSession, where: Any) -> list[FoundProduct]:
    last = (
        select(SupermarketPrice.listing_id, func.max(SupermarketPrice.first_seen_on).label("day"))
        .group_by(SupermarketPrice.listing_id)
        .subquery()
    )
    rows = (await session.execute(
        select(SupermarketProduct, SupermarketListing, SupermarketPrice)
        .join(SupermarketListing, SupermarketListing.product_id == SupermarketProduct.id)
        .join(SupermarketPrice, SupermarketPrice.listing_id == SupermarketListing.id)
        .join(last, (last.c.listing_id == SupermarketPrice.listing_id) & (last.c.day == SupermarketPrice.first_seen_on))
        .where(where)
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
    found = await _products(session, SupermarketListing.product_id == product_id)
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
    markets = collected()
    waiting = {
        market.key: await supermarket_flyer_service.waiting(session, market.key, today_in(market.timezone))
        for market in markets
    }
    return [
        {
            "supermarket": market.name,
            "city": market.city,
            "collected_since": days[market.key][0] if market.key in days else None,
            "last_collected_on": days[market.key][1] if market.key in days else None,
            "collected_today": market.key in days and days[market.key][1] == today_in(market.timezone),
            "flyers_not_read_yet": waiting[market.key],
        }
        for market in markets
    ]

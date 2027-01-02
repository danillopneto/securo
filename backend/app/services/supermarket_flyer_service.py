"""From a supermarket's flyers to its offers of the day (ADR F0072).

Each image is read once, whatever day it is listed on, and what it says is kept
with it. The offers of a day come from the flyers listed that day, by the dates
printed on them. An offer the two readings did not agree on is kept apart.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Iterable, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.supermarket_price import SupermarketFlyer, SupermarketFlyerItem
from app.providers.supermarkets import Flyer, Offer, Supermarket, SupermarketError, ocr
from app.providers.supermarkets.base import get_image
from app.providers.supermarkets.flyer_page import LONGEST, Page, read_page
from app.services import supermarket_tidy_service as tidy
from app.services.supermarket_names import parse

logger = logging.getLogger(__name__)

_TRIES = 3
# Between two images asked of a site.
_PAUSE = 1.0
# These are about the site or the reader, not the image: the run stops and the
# image loses no try.
_STOPS = ("refused", "ocr_down")
# These may work another time.
_PASSING = ("unavailable", "ocr_unavailable")


@dataclass(frozen=True)
class FlyerRun:
    offers: list[Offer]
    # Listed today and not read yet.
    waiting: int


async def read(session: AsyncSession, market: Supermarket, today: date, deadline: float) -> FlyerRun:
    """List the flyers, read the new ones until the deadline (of `time.monotonic`)
    and answer what all the read ones offer. Commits after each image."""
    assert market.flyers is not None and market.layout is not None
    await _list(session, market, await market.flyers(), today)
    await session.commit()
    error = await _read_new(session, market, today, deadline)
    flyers = await _listed(session, market.key, today)
    waiting = sum(flyer.status == "pending" for flyer in flyers)
    done = [flyer for flyer in flyers if flyer.status == "read"]
    if error is not None:
        logger.warning("Supermarket %s: %d flyers wait for another time: %s", market.key, waiting, error.code)
        if not done:
            raise error
    return FlyerRun(await _offers(session, done, today), waiting)


async def waiting(session: AsyncSession, market_key: str, day: date) -> int:
    return await session.scalar(
        select(func.count()).select_from(SupermarketFlyer).where(
            SupermarketFlyer.supermarket == market_key,
            SupermarketFlyer.listed_on == day,
            SupermarketFlyer.status == "pending",
        )
    ) or 0


async def _list(session: AsyncSession, market: Supermarket, listed: list[Flyer], today: date) -> None:
    known = {
        flyer.url: flyer
        for flyer in await session.scalars(
            select(SupermarketFlyer).where(
                SupermarketFlyer.supermarket == market.key, SupermarketFlyer.url.in_([flyer.url for flyer in listed])
            )
        )
    }
    for flyer in listed:
        row = known.get(flyer.url)
        if row is None:
            row = SupermarketFlyer(supermarket=market.key, url=flyer.url, status="pending", tries=0)
            session.add(row)
            known[flyer.url] = row
        row.group_key = flyer.group
        row.site_valid_from, row.site_valid_until = flyer.valid_from, flyer.valid_until
        row.listed_on = today
    await session.flush()


async def _listed(session: AsyncSession, market_key: str, day: date) -> list[SupermarketFlyer]:
    return list(await session.scalars(
        select(SupermarketFlyer)
        .where(SupermarketFlyer.supermarket == market_key, SupermarketFlyer.listed_on == day)
        .order_by(SupermarketFlyer.tries, SupermarketFlyer.url)
    ))


async def _read_new(
    session: AsyncSession, market: Supermarket, today: date, deadline: float
) -> Optional[SupermarketError]:
    """Returns what stopped it, if not the deadline."""
    for flyer in await _listed(session, market.key, today):
        if flyer.status != "pending":
            continue
        if time.monotonic() >= deadline:
            return None
        try:
            await _read_one(session, market, flyer)
        except SupermarketError as error:
            if error.code in _STOPS:
                return error
            flyer.tries += 1
            flyer.error_code = error.code
            if error.code not in _PASSING or flyer.tries >= _TRIES:
                flyer.status = "failed"
            logger.warning("Supermarket %s: a flyer was not read: %s", market.key, error.code)
        await session.commit()
        await asyncio.sleep(_PAUSE)
    return None


async def _read_one(session: AsyncSession, market: Supermarket, flyer: SupermarketFlyer) -> None:
    assert market.layout is not None
    image = await get_image(flyer.url)
    digest = hashlib.sha256(image).hexdigest()
    same = await session.scalar(
        select(SupermarketFlyer).where(
            SupermarketFlyer.supermarket == market.key,
            SupermarketFlyer.sha256 == digest,
            SupermarketFlyer.status == "read",
        ).limit(1)
    )
    if same is not None:
        # The same image under another address.
        flyer.valid_from, flyer.valid_until = same.valid_from, same.valid_until
        for item in await _items(session, [same]):
            session.add(SupermarketFlyerItem(
                flyer_id=flyer.id, position=item.position, name=item.name, price=item.price,
                normal_price=item.normal_price, unit=item.unit, club=item.club, sure=item.sure,
                other_price=item.other_price, answer=item.answer, answer_name=item.answer_name,
                answer_price=item.answer_price, answer_unit=item.answer_unit, answered_at=item.answered_at,
            ))
    else:
        readings = await ocr.read_image(image)
        # Off the event loop's way: a full page takes a while to sort out.
        _keep(session, flyer, await asyncio.to_thread(read_page, readings.width, readings.boxes, market.layout, flyer.listed_on))
    flyer.sha256 = digest
    flyer.status, flyer.error_code = "read", None
    flyer.read_at = datetime.now(timezone.utc)


def _keep(session: AsyncSession, flyer: SupermarketFlyer, page: Page) -> None:
    flyer.valid_from, flyer.valid_until = page.valid_from, page.valid_until
    for position, offer in enumerate(page.offers):
        session.add(SupermarketFlyerItem(
            flyer_id=flyer.id, position=position, name=offer.name, price=offer.price,
            normal_price=offer.normal_price, unit=offer.unit, club=offer.club, sure=offer.sure,
            other_price=offer.other_price,
        ))


async def _items(session: AsyncSession, flyers: Iterable[SupermarketFlyer]) -> list[SupermarketFlyerItem]:
    return list(await session.scalars(
        select(SupermarketFlyerItem)
        .where(SupermarketFlyerItem.flyer_id.in_([flyer.id for flyer in flyers]))
        .order_by(SupermarketFlyerItem.flyer_id, SupermarketFlyerItem.position)
    ))


async def _offers(session: AsyncSession, flyers: list[SupermarketFlyer], today: date) -> list[Offer]:
    """One offer for each product a name sells: today's lowest, or the last one that ended."""
    days = _days(flyers, today)
    undated = len(flyers) - len(days)
    if undated:
        logger.warning("Supermarket flyers: %d without a date to go by were left out", undated)
    items = [
        item for item in await _items(session, [flyer for flyer in flyers if flyer.id in days])
        if item.sure or item.answer == "use"
    ]
    names = await tidy.learn(session, [said(item)[0] for item in items])
    best: dict[str, Offer] = {}
    for item in items:
        start, end = days[item.flyer_id]
        if start is not None and start > today:
            continue
        name, price, printed_unit = said(item)
        for key, product, unit in tidy.listings_of(names, name, printed_unit):
            offer = Offer(
                external_id=key, name=product.name, price=price, unit=unit, brand=product.brand,
                normal_price=item.normal_price if item.normal_price != price else None, valid_until=end, club=item.club,
            )
            other = best.get(key)
            if other is None or _rank(offer, today) < _rank(other, today):
                best[key] = offer
    return _without_missed_kilos(list(best.values()))


def _without_missed_kilos(offers: list[Offer]) -> list[Offer]:
    """Leave out an offer read as of a unit when another flyer sells the same
    thing by the kilo at the same price: its "kg" was not read."""
    def about(offer: Offer) -> tuple[frozenset[str], Decimal]:
        return parse(offer.name).words, offer.price

    by_kilo = {about(offer) for offer in offers if offer.unit == "KG"}
    return [
        offer for offer in offers
        if offer.unit == "KG" or parse(offer.name).sizes or about(offer) not in by_kilo
    ]


def said(item: SupermarketFlyerItem) -> tuple[str, Decimal, str]:
    """The name, price and unit that count: the admin's, or else the ones read."""
    price = item.answer_price if item.answer_price is not None else item.price
    return item.answer_name or item.name, price, item.answer_unit or item.unit


async def keys_of(session: AsyncSession, items: Iterable[SupermarketFlyerItem]) -> dict[uuid.UUID, list[str]]:
    """How the supermarket's listings of each item are known, by the item's id."""
    items = list(items)
    names = await tidy.known(session, [said(item)[0] for item in items])
    return {
        item.id: [key for key, _, _ in tidy.listings_of(names, said(item)[0], said(item)[2])] for item in items
    }


async def last_listed(session: AsyncSession, market_key: str) -> Optional[date]:
    return await session.scalar(
        select(func.max(SupermarketFlyer.listed_on)).where(SupermarketFlyer.supermarket == market_key)
    )


async def offers_on(session: AsyncSession, market: Supermarket, day: date) -> list[Offer]:
    """What the flyers listed on a day offer, from what was already read."""
    flyers = [flyer for flyer in await _listed(session, market.key, day) if flyer.status == "read"]
    return await _offers(session, flyers, day)


async def doubts(
    session: AsyncSession, market: Supermarket, today: date
) -> list[tuple[SupermarketFlyerItem, SupermarketFlyer, date]]:
    """Offers still good that the two readings did not agree on and nobody
    answered, each with its last day. One known from elsewhere is left out."""
    day = await last_listed(session, market.key)
    if day is None:
        return []
    flyers = {flyer.id: flyer for flyer in await _listed(session, market.key, day) if flyer.status == "read"}
    days = {key: end for key, (_, end) in _days(list(flyers.values()), day).items() if end >= today}
    items = await _items(session, [flyers[key] for key in days])
    settled = {(tidy.name_key(said(item)[0], said(item)[2]), said(item)[1]) for item in items if item.sure or item.answer}
    settled |= {(tidy.name_key(item.name, item.unit), item.price) for item in items if item.answer}
    found = []
    for item in items:
        about = (tidy.name_key(item.name, item.unit), item.price)
        if item.sure or item.answer or about in settled:
            continue
        settled.add(about)
        found.append((item, flyers[item.flyer_id], days[item.flyer_id]))
    return found


def _rank(offer: Offer, today: date) -> tuple[int, int, Decimal, bool]:
    assert offer.valid_until is not None
    ended = (today - offer.valid_until).days
    # A price for everyone wins over the club's when they are equal.
    return (1, ended, offer.price, offer.club) if ended > 0 else (0, 0, offer.price, offer.club)


def _days(flyers: list[SupermarketFlyer], today: date) -> dict[uuid.UUID, tuple[Optional[date], date]]:
    """The days each flyer counts for: printed on it, on another page of its
    group, or said by the site. One with none of them has no entry."""
    def believable(start: Optional[date], end: Optional[date]) -> Optional[tuple[Optional[date], date]]:
        if end is None or end > today + LONGEST or (start is not None and start > end):
            return None
        return start, end

    groups: dict[str, list[tuple[Optional[date], date]]] = defaultdict(list)
    for flyer in flyers:
        if printed := believable(flyer.valid_from, flyer.valid_until):
            groups[flyer.group_key].append(printed)
    days = {}
    for flyer in flyers:
        found = believable(flyer.valid_from, flyer.valid_until)
        if found is None and groups[flyer.group_key]:
            found = min(groups[flyer.group_key], key=lambda said: said[1])
        found = found or believable(flyer.site_valid_from, flyer.site_valid_until)
        if found:
            days[flyer.id] = found
    return days

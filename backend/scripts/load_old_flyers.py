"""Preview or load supermarkets' old flyers into the price history (ADR F0072).

The flyers were downloaded and read by the OCR outside the server, with the
reader in ``flyer_ocr/``. The file given is a gzipped JSON list, one entry for
each image: ``supermarket`` (its key), ``url``, ``uploaded`` (when the site got
it), ``sha256``, and the reader's answer, ``width`` and ``readings``.

A price counts for the days printed on its flyer. A page with none takes them
from another page of its campaign, then from its file's name ("08-e-09"). With
neither it is left out, and so is a date far from the day of the upload. Each
day keeps the lowest sure price of a name. Offers the two readings did not
agree on are kept with their flyer and make no price, and so is a price far
from the others of its own name, which the script lists.

Nothing collected is touched: a product's old prices stop the day before its
first price, and no later than the supermarket's first day collected. Running
it again adds nothing.

The default is a dry run that prints counts.

Usage:
    cd backend
    uv run python scripts/load_old_flyers.py flyers.json.gz
    uv run python scripts/load_old_flyers.py flyers.json.gz --apply

Stop the Celery worker while it writes, so no collection runs beside it.
"""

import argparse
import asyncio
import gzip
import json
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from statistics import median
from pathlib import Path
from typing import Any, Iterable, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

# This script is called directly from ``backend/scripts``. Make the backend
# package importable without requiring callers to configure PYTHONPATH.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.database import async_session_maker
from app.models.supermarket_price import (
    SupermarketCollection,
    SupermarketFlyer,
    SupermarketFlyerItem,
    SupermarketListing,
    SupermarketPrice,
)
from app.providers.supermarkets import SUPERMARKETS, Offer, Supermarket
from app.providers.supermarkets.flyer_page import LONGEST, Box, Page, read_page
from app.services import supermarket_match_service, supermarket_price_service, supermarket_tidy_service
from app.services.supermarket_tidy_service import name_key as _name_key

Days = tuple[date, date]

# A flyer is put on the site a little before it starts, at times a little after.
_STARTS_WITHIN = (timedelta(days=-7), timedelta(days=15))
# Pages of one campaign are sent one after the other.
_SENT_TOGETHER = timedelta(minutes=30)
_NAMED_DAYS = re.compile(r"(?<!\d)(\d{2})-(?:a|e)-(\d{2})(?!\d)")
# What tells one page from another in a file's name, and not one campaign from another.
_PAGE_MARKS = re.compile(r"scaled|artboard|copy|final|easy-resize|com|png|jpe?g|pagina|e-entorno|[^a-z]+")


@dataclass
class OldFlyer:
    market: Supermarket
    url: str
    uploaded: datetime
    sha256: str
    page: Page
    group: str = ""
    days: Optional[Days] = None


@dataclass
class _Run:
    """A price over days in a row."""

    offer: Offer
    first: date
    last: date


@dataclass
class Report:
    counts: dict[str, Counter] = field(default_factory=lambda: defaultdict(Counter))
    undated: list[str] = field(default_factory=list)
    far: list[str] = field(default_factory=list)


def read_file(path: Path) -> list[OldFlyer]:
    """Each image once, oldest first. One sent twice counts from its first time."""
    with gzip.open(path, "rt", encoding="utf-8") as file:
        entries: list[dict[str, Any]] = json.load(file)
    found: dict[tuple[str, str], OldFlyer] = {}
    for entry in sorted(entries, key=lambda entry: (entry["uploaded"], entry["url"])):
        market = SUPERMARKETS[entry["supermarket"]]
        if (market.key, entry["sha256"]) in found:
            continue
        assert market.layout is not None
        boxes = [[Box(b["x"], b["y"], b["w"], b["h"], b["text"]) for b in reading] for reading in entry["readings"]]
        uploaded = datetime.fromisoformat(entry["uploaded"])
        found[market.key, entry["sha256"]] = OldFlyer(
            market, entry["url"], uploaded, entry["sha256"],
            read_page(entry["width"], boxes, market.layout, uploaded.date()),
        )
    flyers = list(found.values())
    _group(flyers)
    _date(flyers)
    return flyers


def leave_far_ones(flyers: list[OldFlyer]) -> list[str]:
    """Put in doubt the prices over twice, or under half, what the same name
    usually costs there: a misread digit, or 100 g taken for the kilo."""
    prices: dict[tuple[str, str], list[Decimal]] = defaultdict(list)
    for flyer in flyers:
        for item in flyer.page.offers:
            if item.sure:
                prices[flyer.market.key, _name_key(item.name, item.unit)].append(item.price)
    usual = {key: median(found) for key, found in prices.items() if len(found) >= 3}
    left = []
    for flyer in flyers:
        offers = []
        for item in flyer.page.offers:
            middle = usual.get((flyer.market.key, _name_key(item.name, item.unit)))
            if item.sure and middle and not middle / 2 <= item.price <= middle * 2:
                left.append(f"{item.name}: {item.price}, usually {middle}, in {flyer.url}")
                item = replace(item, sure=False)
            offers.append(item)
        flyer.page = replace(flyer.page, offers=offers)
    return left


def _group(flyers: list[OldFlyer]) -> None:
    last: dict[tuple[str, str], OldFlyer] = {}
    for flyer in flyers:
        name = flyer.url.rsplit("/", 1)[-1].lower()
        if campaign := re.match(r"campanha-\d+", name):
            flyer.group = campaign[0]
            continue
        family = (flyer.market.key, _PAGE_MARKS.sub("-", name).strip("-"))
        before = last.get(family)
        together = before is not None and flyer.uploaded - before.uploaded <= _SENT_TOGETHER
        flyer.group = before.group if together and before is not None else flyer.url
        last[family] = flyer


def _date(flyers: list[OldFlyer]) -> None:
    groups: dict[str, list[Days]] = defaultdict(list)
    for flyer in flyers:
        flyer.days = _believable(flyer, flyer.page.valid_from, flyer.page.valid_until)
        if flyer.days:
            groups[flyer.group].append(flyer.days)
    for flyer in flyers:
        if flyer.days is None and groups[flyer.group]:
            flyer.days = min(groups[flyer.group], key=lambda days: days[1])
        flyer.days = flyer.days or _named_days(flyer)


def _believable(flyer: OldFlyer, start: Optional[date], end: Optional[date]) -> Optional[Days]:
    sent = flyer.uploaded.date()
    if end is None:
        return None
    start = start or sent
    earliest, latest = _STARTS_WITHIN
    return (start, end) if sent + earliest <= start <= sent + latest and start <= end <= start + LONGEST else None


def _named_days(flyer: OldFlyer) -> Optional[Days]:
    """"27-a-29" in the file's name: days near the one it was sent on."""
    said = _NAMED_DAYS.search(flyer.url.rsplit("/", 1)[-1])
    if said is None:
        return None
    sent = flyer.uploaded.date()
    near = [sent + timedelta(days=step) for step in range(-3, 8)]
    start = next((day for day in near if day.day == int(said[1])), None)
    end = next((day for day in near if start and day >= start and day.day == int(said[2])), None)
    return (start, end) if start and end else None


def runs(flyers: Iterable[OldFlyer]) -> dict[str, list[_Run]]:
    """Each name's prices of one supermarket, a run for each price, oldest first."""
    by_day: dict[str, dict[date, Offer]] = defaultdict(dict)
    for flyer in flyers:
        if flyer.days is None:
            continue
        start, end = flyer.days
        for item in flyer.page.offers:
            if not item.sure:
                continue
            offer = Offer(
                external_id=_name_key(item.name, item.unit), name=item.name, price=item.price, unit=item.unit,
                normal_price=item.normal_price, valid_until=end, club=item.club,
            )
            for step in range((end - start).days + 1):
                day = start + timedelta(days=step)
                other = by_day[offer.external_id].get(day)
                if other is None or (offer.price, offer.club) < (other.price, other.club):
                    by_day[offer.external_id][day] = offer
    found: dict[str, list[_Run]] = {}
    for key, days in by_day.items():
        found[key] = []
        for day, offer in sorted(days.items()):
            run = found[key][-1] if found[key] else None
            if run and run.last == day - timedelta(days=1) and _terms(run.offer) == _terms(offer):
                run.last, run.offer = day, offer
            else:
                found[key].append(_Run(offer, day, day))
    return found


def _terms(offer: Offer) -> tuple[Decimal, Optional[Decimal], bool]:
    return offer.price, offer.normal_price, offer.club


async def load(session: AsyncSession, flyers: list[OldFlyer]) -> Report:
    """Add the flyers and their prices to the session, without committing."""
    report = Report(far=leave_far_ones(flyers))
    by_market: dict[str, list[OldFlyer]] = defaultdict(list)
    for flyer in flyers:
        by_market[flyer.market.key].append(flyer)
    for key, pages in by_market.items():
        count = report.counts[key]
        await _keep_flyers(session, key, pages, count)
        report.undated += [flyer.url for flyer in pages if flyer.days is None]
        await _keep_prices(session, SUPERMARKETS[key], runs(pages), count)
    return report


async def _keep_flyers(session: AsyncSession, key: str, flyers: list[OldFlyer], count: Counter) -> None:
    known = set(await session.scalars(select(SupermarketFlyer.url).where(SupermarketFlyer.supermarket == key)))
    for flyer in flyers:
        count["images"] += 1
        count["images without days"] += flyer.days is None
        if flyer.url in known:
            count["images already there"] += 1
            continue
        start, end = flyer.days or (None, None)
        row = SupermarketFlyer(
            supermarket=key, url=flyer.url, group_key=flyer.group, sha256=flyer.sha256, status="read", tries=0,
            valid_from=start, valid_until=end, listed_on=flyer.uploaded.date(), read_at=datetime.now(timezone.utc),
        )
        session.add(row)
        await session.flush()
        for position, item in enumerate(flyer.page.offers):
            count["offers sure" if item.sure else "offers in doubt"] += 1
            session.add(SupermarketFlyerItem(
                flyer_id=row.id, position=position, name=item.name, price=item.price, normal_price=item.normal_price,
                unit=item.unit, club=item.club, sure=item.sure, other_price=item.other_price,
            ))
    await session.flush()


async def _keep_prices(
    session: AsyncSession, market: Supermarket, found: dict[str, list[_Run]], count: Counter
) -> None:
    collected = await session.scalar(
        select(func.min(SupermarketCollection.day)).where(
            SupermarketCollection.supermarket == market.key, SupermarketCollection.status == "ok"
        )
    )
    if collected is None:
        raise SystemExit(f"{market.name} was never collected: nothing says where its old prices end.")
    rows = await session.execute(
        select(SupermarketListing.external_id, SupermarketListing.id, func.min(SupermarketPrice.first_seen_on))
        .outerjoin(SupermarketPrice, SupermarketPrice.listing_id == SupermarketListing.id)
        .where(SupermarketListing.supermarket == market.key)
        .group_by(SupermarketListing.external_id, SupermarketListing.id)
    )
    known = {key: (listing_id, min(first or collected, collected)) for key, listing_id, first in rows}
    wanted = {
        key: kept for key, prices in found.items()
        if (kept := [run for run in prices if run.first < known.get(key, (None, collected))[1]])
    }
    new = [kept[-1].offer for key, kept in wanted.items() if key not in known]
    listings = {
        key: listing.id for key, listing in (await supermarket_price_service._listings(session, market, new)).items()
    }
    count["names already there"] += len(wanted) - len(new)
    count["names new"] += len(new)
    for key, kept in wanted.items():
        listing_id, before = known.get(key) or (listings[key], collected)
        for run in kept:
            count["prices"] += 1
            session.add(SupermarketPrice(
                listing_id=listing_id, price=run.offer.price, normal_price=run.offer.normal_price,
                currency=market.currency, club=run.offer.club, valid_until=run.offer.valid_until,
                first_seen_on=run.first, last_seen_on=min(run.last, before - timedelta(days=1)),
            ))
    await session.flush()


async def _main(path: Path, apply: bool) -> None:
    flyers = read_file(path)
    async with async_session_maker() as session:
        report = await load(session, flyers)
        for key, count in report.counts.items():
            print(key, *(f"  {name}: {number}" for name, number in count.items()), sep="\n")
        if report.undated:
            print("Left out, no days to go by:", *(f"  {url}" for url in report.undated), sep="\n")
        if report.far:
            print("Left out, far from the usual price:", *(f"  {said}" for said in report.far), sep="\n")
        if not apply:
            await session.rollback()
            print("Dry run: nothing was written. Add --apply to write.")
            return
        await session.commit()
        await supermarket_tidy_service.settle(session)
        await supermarket_match_service.group(session)
        print(f"Written. Pairs waiting for an answer: {len(await supermarket_match_service.waiting(session))}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Load supermarkets' old flyers into the price history.")
    parser.add_argument("file", type=Path)
    parser.add_argument("--apply", action="store_true")
    options = parser.parse_args()
    asyncio.run(_main(options.file, options.apply))

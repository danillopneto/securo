"""Loading supermarkets' old flyers into the price history (ADR F0072)."""
import gzip
import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from app.models.supermarket_price import (
    SupermarketCollection,
    SupermarketFlyer,
    SupermarketFlyerItem,
    SupermarketListing,
    SupermarketPrice,
)
from app.providers.supermarkets import SUPERMARKETS, Offer
from app.providers.supermarkets.flyer_page import Page, PageOffer
from app.services import supermarket_price_service as service
from app.services.supermarket_tidy_service import name_key as _name_key
from scripts.load_old_flyers import OldFlyer, _date, _group, leave_far_ones, load, read_file, runs

COSTA = SUPERMARKETS["costa"]
COLLECTED = date(2027, 1, 1)
SITE = "https://costaatacadao.com.br/wp-content/uploads/2026/08/"


def _offer(price: str, name: str = "ARROZ CRISTAL 5KG", *, sure: bool = True, club: bool = False) -> PageOffer:
    return PageOffer(name, Decimal(price), "UN", sure, club=club)


def _flyer(
    name: str, *offers: PageOffer, days: tuple[date | None, date | None] = (None, None),
    sent: datetime = datetime(2026, 8, 5, 9, 0),
) -> OldFlyer:
    return OldFlyer(COSTA, SITE + name, sent, name, Page(list(offers), *days))


def _dated(*flyers: OldFlyer) -> list[OldFlyer]:
    _group(list(flyers))
    _date(list(flyers))
    return list(flyers)


def _august(first: int, last: int) -> tuple[date, date]:
    return date(2026, 8, first), date(2026, 8, last)


@pytest_asyncio.fixture
async def collected(session, clean_db) -> None:
    session.add(SupermarketCollection(supermarket="costa", day=COLLECTED, status="ok"))
    await session.flush()


async def _prices(session) -> list[tuple[str, str, str]]:
    rows = await session.scalars(select(SupermarketPrice).order_by(SupermarketPrice.first_seen_on))
    return [(str(row.price), row.first_seen_on.isoformat(), row.last_seen_on.isoformat()) for row in rows]


def test_a_page_with_no_days_takes_them_from_its_campaign():
    sent = datetime(2026, 8, 5, 9, 0)
    first, second, another = _dated(
        _flyer("tabloide-semanal-goias-01-scaled.jpg", days=_august(5, 9), sent=sent),
        _flyer("tabloide-semanal-goias-02-scaled.jpg", sent=sent + timedelta(minutes=1)),
        _flyer("tabloide-semanal-goias-02-1-scaled.jpg", sent=sent + timedelta(days=7)),
    )
    assert first.days == second.days == _august(5, 9)
    assert another.days is None  # the same name, a week later, is another campaign


def test_a_page_of_another_campaign_lends_no_days():
    _, food = _dated(
        _flyer("tabloide-semanal-goias-01-scaled.jpg", days=_august(5, 9)),
        _flyer("tabloide-food-go-01-scaled.png"),
    )
    assert food.days is None


@pytest.mark.parametrize("name, days", [
    ("tabloide-horti-diarios-go-05-e-06-scaled.png", _august(5, 6)),
    ("tabloide-food-go-04-a-07-2-scaled.png", _august(4, 7)),
    ("tabloide-food-go-25-a-27-scaled.png", None),  # not near the day it was sent
])
def test_a_file_name_says_the_days_when_no_page_does(name, days):
    [flyer] = _dated(_flyer(name))
    assert flyer.days == days


@pytest.mark.parametrize("days", [
    (None, date(2000, 2, 14)), (date(2025, 8, 5), date(2025, 8, 9)), (date(2026, 8, 5), date(2026, 12, 9)),
])
def test_a_date_far_from_the_upload_is_not_believed(days):
    [flyer] = _dated(_flyer("tabloide-semanal-goias-01.jpg", days=days))
    assert flyer.days is None


def test_each_day_keeps_the_lowest_sure_price():
    flyers = _dated(
        _flyer("a.jpg", _offer("20.00"), days=_august(5, 10)),
        _flyer("b.jpg", _offer("18.00"), days=_august(7, 8)),
        _flyer("c.jpg", _offer("2.00", sure=False), days=_august(5, 10)),
        _flyer("d.jpg", _offer("20.00"), days=_august(11, 12)),
    )
    [found] = runs(flyers).values()
    assert [(str(run.offer.price), run.first.day, run.last.day) for run in found] == [
        ("20.00", 5, 6), ("18.00", 7, 8), ("20.00", 9, 12),
    ]
    assert found[-1].offer.valid_until == date(2026, 8, 12)


def test_a_price_far_from_the_usual_one_of_its_name_is_left_out():
    flyers = [_flyer(f"{price}.jpg", _offer(price, "ALHO KG")) for price in ("16.40", "16.90", "1.64", "15.90")]
    [said] = leave_far_ones(flyers)
    assert said.startswith("ALHO KG: 1.64, usually 16.15")
    assert [flyer.page.offers[0].sure for flyer in flyers] == [True, True, False, True]


@pytest.mark.asyncio
async def test_old_prices_enter_the_history_once(session, collected):
    flyers = _dated(_flyer("a.jpg", _offer("20.00"), _offer("3.00", "SAL 1KG", sure=False), days=_august(5, 10)))
    await load(session, flyers)
    report = await load(session, flyers)
    assert await _prices(session) == [("20.00", "2026-08-05", "2026-08-10")]
    assert report.counts["costa"]["images already there"] == 1
    assert await session.scalar(select(func.count()).select_from(SupermarketFlyer)) == 1
    doubts = list(await session.scalars(select(SupermarketFlyerItem.name).where(~SupermarketFlyerItem.sure)))
    assert doubts == ["SAL 1KG"]  # kept, with no price


@pytest.mark.asyncio
async def test_what_was_collected_stays_as_it_is(session, collected):
    name = "ARROZ CRISTAL 5KG"
    live = Offer(external_id=_name_key(name, "UN"), name=name, price=Decimal("19.00"), unit="UN", valid_until=date(2027, 1, 3))
    await service.save_offers(session, COSTA, [live], COLLECTED)
    days = (date(2026, 12, 29), date(2027, 1, 5))
    sent = datetime(2026, 12, 28, 9, 0)
    report = await load(session, _dated(
        _flyer("a.jpg", _offer("20.00", "Arroz Cristal (5kg)"), _offer("7.00", "FEIJAO 1KG"), days=days, sent=sent),
    ))
    assert await _prices(session) == [
        ("20.00", "2026-12-29", "2026-12-31"), ("7.00", "2026-12-29", "2026-12-31"), ("19.00", "2027-01-01", "2027-01-01"),
    ]
    assert (report.counts["costa"]["names already there"], report.counts["costa"]["names new"]) == (1, 1)
    assert set(await session.scalars(select(SupermarketListing.name))) == {name, "FEIJAO 1KG"}


@pytest.mark.asyncio
async def test_an_image_without_days_makes_no_price_and_is_named(session, collected):
    report = await load(session, _dated(_flyer("a.jpg", _offer("20.00"))))
    assert report.undated == [SITE + "a.jpg"]
    assert await _prices(session) == []


@pytest.mark.asyncio
async def test_a_supermarket_never_collected_is_refused(session, clean_db):
    with pytest.raises(SystemExit):
        await load(session, _dated(_flyer("a.jpg", _offer("20.00"), days=_august(5, 10))))


def test_a_real_page_is_read_from_the_file_and_a_repeated_image_once(tmp_path):
    page = json.loads((Path(__file__).parent / "data" / "supermarket_flyers.json").read_text(encoding="utf-8"))["costa"]
    readings = [[dict(zip("xywh", box[:4])) | {"text": box[4]} for box in boxes] for boxes in page["readings"]]
    entry = {"supermarket": "costa", "url": SITE + "x.jpg", "uploaded": "2026-12-30T08:00:00", "sha256": "a",
             "width": page["width"], "readings": readings}
    path = tmp_path / "flyers.json.gz"
    with gzip.open(path, "wt", encoding="utf-8") as file:
        json.dump([entry, entry | {"url": SITE + "x-1.jpg", "uploaded": "2026-12-30T08:05:00"}], file)
    [flyer] = read_file(path)
    assert flyer.url == SITE + "x.jpg"
    assert flyer.days == (date(2026, 12, 30), date(2027, 1, 3))
    assert sum(offer.sure for offer in flyer.page.offers) == 22

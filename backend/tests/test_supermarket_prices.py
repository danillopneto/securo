"""Supermarket prices: the reader, the daily collection and the assistant's tools (ADR F0072)."""
import json
import os
import subprocess
import sys
import uuid
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import func, select

import mcp_server.tools  # noqa: F401
from app.core.config import get_settings
from app.models.supermarket_price import (
    SupermarketCollection,
    SupermarketListing,
    SupermarketPrice,
    SupermarketProduct,
)
from app.providers import supermarkets
from app.providers.supermarkets import Offer, SupermarketError, base, cerrado
from app.services import supermarket_price_service as service
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY, ToolInputError, call_tool, list_tools

DAY = date(2027, 1, 10)
COFFEE = Offer("7896005800027", "CAFÉ MOINHO FINO 500G", Decimal("29.99"), "UN", barcode="7896005800027")


def _row(**values):
    return {
        "id": 6682, "main_barcode": "7896215300058", "description": "SUCO CONCENTRADO PINDORAMA CAJU 500ML",
        "sell_unity": "UN", "price": "2.99", "normal_price": "4.79", "expires": "2027-01-03 23:59:59", "store_id": 1,
        **values,
    }


def _answer(*rows):
    return {"message": "OK", "data": [{"offers": list(rows)}]}


# --- Cerrado's reader --------------------------------------------------------


def test_an_offer_is_read_with_exact_money_and_its_last_day():
    assert cerrado.parse(_answer(_row())) == [Offer(
        external_id="7896215300058", name="SUCO CONCENTRADO PINDORAMA CAJU 500ML", price=Decimal("2.99"), unit="UN",
        barcode="7896215300058", normal_price=Decimal("4.79"), valid_until=date(2027, 1, 3),
    )]


def test_what_the_site_leaves_blank_is_nothing_not_a_value():
    [offer] = cerrado.parse(_answer(_row(expires="0000-00-00 00:00:00", normal_price="2.99", main_barcode=None)))
    assert (offer.valid_until, offer.normal_price, offer.barcode, offer.external_id) == (None, None, None, "id-6682")


@pytest.mark.parametrize("odd", [
    {"price": "0.00"}, {"price": None}, {"price": "NaN"}, {"price": "abc"}, {"price": True}, {"description": "  "},
    {"description": None}, {"sell_unity": "CX"}, {"store_id": 2}, {"main_barcode": None, "id": None},
])
def test_an_odd_offer_is_left_out_and_the_rest_stay(odd):
    assert len(cerrado.parse(_answer(_row(), _row(id=2, main_barcode="7896005800027"), _row(**odd)))) == 2


@pytest.mark.parametrize("answer", [
    None, [], {}, {"data": []}, {"data": [{}]}, _answer(), _answer("x", "y"), _answer(_row(), _row(price=None), _row(price=None)),
])
def test_an_answer_that_changed_shape_is_an_error_not_an_empty_day(answer):
    with pytest.raises(SupermarketError) as error:
        cerrado.parse(answer)
    assert error.value.code == "unexpected_answer"


@pytest.mark.parametrize("code, shared", [
    ("7896215300058", "7896215300058"),
    ("036000291452", "0036000291452"),  # 12 digits, as in the United States
    ("96385074", "0000096385074"),  # 8 digits
    ("7896215300059", None),  # wrong check digit
    ("2000000020990", None),  # the shop's own, for what it weighs
    ("0000000020992", None),  # the shop's own, filled with zeros
    ("0000000000000", None), ("", None), (None, None), ("78962153000x8", None),
])
def test_only_a_barcode_that_means_the_same_everywhere_joins_products(code, shared):
    assert base.shared_barcode(code) == shared


@pytest.mark.asyncio
@pytest.mark.parametrize("status, body, code", [
    (403, b"", "refused"), (429, b"", "refused"), (500, b"", "unavailable"), (302, b"", "unavailable"),
    (200, b"<html>", "unexpected_answer"), (200, b"1" * 200, "unexpected_answer"),
])
async def test_the_site_refusing_or_changing_is_a_code(monkeypatch, status, body, code):
    _serve(monkeypatch, lambda request: httpx.Response(status, content=body, headers={"location": "https://example.com"}))
    monkeypatch.setattr(base, "_MAX_BYTES", 100)
    with pytest.raises(SupermarketError) as error:
        await cerrado.read()
    assert error.value.code == code


@pytest.mark.asyncio
async def test_the_call_says_nothing_of_whose_it_is(monkeypatch):
    asked = []

    def answer(request):
        asked.append(request)
        return httpx.Response(200, json=_answer(_row()))

    _serve(monkeypatch, answer)
    assert len(await cerrado.read()) == 1
    assert [str(request.url) for request in asked] == [cerrado.URL]
    assert asked[0].headers["user-agent"] == "price-reader/1.0"
    assert not {"cookie", "authorization", "referer"} & set(asked[0].headers)


def _serve(monkeypatch, handler):
    client = httpx.AsyncClient
    monkeypatch.setattr(
        base.httpx, "AsyncClient", lambda **kwargs: client(transport=httpx.MockTransport(handler), **kwargs)
    )


# --- The daily collection ----------------------------------------------------


@pytest.fixture
def shop(monkeypatch):
    """One supermarket whose offers and day the test sets."""
    class Shop:
        day = DAY
        offers: list[Offer] = [COFFEE]
        error: Exception | None = None
        reads = 0

        async def read(self):
            self.reads += 1
            if self.error:
                raise self.error
            return self.offers

    state = Shop()
    monkeypatch.setattr(service, "today_in", lambda timezone: state.day)
    monkeypatch.setitem(supermarkets.SUPERMARKETS, "cerrado", replace(cerrado.CERRADO, read=state.read))
    return state


@pytest.fixture
def collect(session, clean_db, shop):
    async def _collect(day_offset=0, *offers, error=None):
        shop.day = DAY + timedelta(days=day_offset)
        shop.offers, shop.error = list(offers), error
        return await service.collect(session)
    return _collect


async def _prices(session):
    rows = await session.scalars(
        select(SupermarketPrice).order_by(SupermarketPrice.first_seen_on).execution_options(populate_existing=True)
    )
    return [(str(r.price), (r.first_seen_on - DAY).days, (r.last_seen_on - DAY).days) for r in rows]


@pytest.mark.asyncio
async def test_a_price_gets_another_row_only_when_it_changes(session, collect):
    await collect(0, COFFEE)
    await collect(1, COFFEE)
    await collect(2, replace(COFFEE, price=Decimal("23.99")))
    assert await _prices(session) == [("29.99", 0, 1), ("23.99", 2, 2)]


@pytest.mark.asyncio
async def test_the_same_price_back_after_being_gone_is_another_row(session, collect):
    other = Offer("2", "ARROZ 5KG", Decimal("20"), "UN")
    await collect(0, COFFEE, other)
    await collect(1, other)
    await collect(2, COFFEE, other)
    assert [p for p in await _prices(session) if p[0] == "29.99"] == [("29.99", 0, 0), ("29.99", 2, 2)]


@pytest.mark.asyncio
async def test_a_day_the_site_failed_ends_no_offer_and_splits_no_price(session, collect):
    await collect(0, COFFEE)
    assert await collect(1, error=SupermarketError("refused")) == {"cerrado": "refused"}
    [found], _ = await service.search(session, text="cafe")
    assert found.prices[0].current is True
    await collect(2, COFFEE)
    assert await _prices(session) == [("29.99", 0, 2)]
    failed = await session.scalar(select(SupermarketCollection).where(SupermarketCollection.status == "failed"))
    assert (failed.error_code, failed.offers) == ("refused", 0)


@pytest.mark.asyncio
async def test_a_second_try_reads_only_what_failed_and_a_read_day_is_not_read_again(session, collect, shop):
    await collect(0, error=RuntimeError("boom"))
    assert await collect(0, COFFEE) == {"cerrado": "ok"}
    assert await collect(0, COFFEE) == {"cerrado": "already_read"}
    assert shop.reads == 2
    [row] = (await session.scalars(select(SupermarketCollection))).all()
    assert (row.status, row.offers, row.error_code) == ("ok", 1, None)


@pytest.mark.asyncio
async def test_a_failure_while_saving_keeps_nothing_of_that_day(session, collect, monkeypatch):
    async def broken(*args, **kwargs):
        raise RuntimeError("boom")
    monkeypatch.setattr(service, "_latest_prices", broken)
    assert await collect(0, COFFEE) == {"cerrado": "error"}
    assert await session.scalar(select(func.count()).select_from(SupermarketListing)) == 0


@pytest.mark.asyncio
async def test_an_offer_still_listed_after_its_end_counts_until_its_last_day(session, collect):
    ended = replace(COFFEE, valid_until=DAY - timedelta(days=1))
    await collect(0, ended)
    await collect(1, ended)
    assert await _prices(session) == [("29.99", -1, -1)]
    [found], _ = await service.search(session, text="cafe")
    assert found.prices[0].current is False and found.cheapest_today is None


@pytest.mark.asyncio
async def test_an_offer_that_ended_long_ago_is_not_kept(session, collect):
    await collect(0, replace(COFFEE, valid_until=DAY - timedelta(days=30)))
    assert await _prices(session) == []


@pytest.mark.asyncio
async def test_a_renamed_product_keeps_its_history_and_is_found_by_the_new_name(session, collect):
    await collect(0, COFFEE)
    await collect(1, replace(COFFEE, name="CAFE MOINHO FINO TRADICIONAL 500G"))
    assert await _prices(session) == [("29.99", 0, 1)]
    assert (await service.search(session, text="tradicional"))[1] == 1


# --- Asking ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_an_offer_is_todays_until_its_end_or_until_it_leaves_the_site(session, collect, shop):
    other = Offer("2", "ARROZ 5KG", Decimal("20"), "UN")
    await collect(0, replace(COFFEE, valid_until=DAY + timedelta(days=2)), other)

    async def current(text):
        [found], _ = await service.search(session, text=text)
        return found.prices[0].current

    shop.day = DAY + timedelta(days=1)  # before the morning's collection
    assert (await current("cafe"), await current("arroz")) == (True, True)
    shop.day = DAY + timedelta(days=2)  # a whole day unread: only a printed end still holds
    assert (await current("cafe"), await current("arroz")) == (True, False)
    shop.day = DAY + timedelta(days=3)
    assert await current("cafe") is False
    await collect(1, other)
    assert await current("cafe") is False


@pytest.mark.asyncio
async def test_two_supermarkets_share_a_product_by_barcode_and_never_by_name(session, collect, monkeypatch):
    async def other_shop():
        return [replace(COFFEE, name="Cafe Moinho Fino pct 500g", price=Decimal("23.99")),
                Offer("x1", "PÃO FRANCÊS", Decimal("15"), "KG")]

    monkeypatch.setitem(
        supermarkets.SUPERMARKETS, "other", replace(cerrado.CERRADO, key="other", name="Other", read=other_shop)
    )
    await collect(0, COFFEE, Offer("x1", "PÃO FRANCÊS", Decimal("12"), "KG"))
    found, total = await service.search(session, text="MOINHO 500g")
    assert total == 1 and [p.market for p in found[0].prices] == ["Other", "Cerrado"]
    cheapest = found[0].cheapest_today
    assert cheapest is not None and cheapest.market == "Other"
    # Found by one shop's words, it still brings the other's price.
    assert len((await service.search(session, text="pct"))[0][0].prices) == 2
    assert (await service.search(session, text="pao frances"))[1] == 2


@pytest.mark.asyncio
async def test_a_price_of_a_kilo_is_never_the_cheapest_over_one_of_a_unit(session, collect):
    await collect(0, COFFEE)
    product = await session.scalar(select(SupermarketProduct))
    listing = SupermarketListing(
        product_id=product.id, supermarket="cerrado", external_id="k", name="CAFE KG", search_key="cafe kg", unit="KG")
    session.add(listing)
    await session.flush()
    session.add(SupermarketPrice(
        listing_id=listing.id, price=Decimal("1"), currency="BRL", first_seen_on=DAY, last_seen_on=DAY))
    await session.commit()
    [found], _ = await service.search(session, text="moinho")
    assert len(found.prices) == 2 and found.cheapest_today is None


@pytest.mark.asyncio
async def test_with_no_offer_today_each_supermarket_still_gives_its_last_price(session, clean_db, shop):
    async def sold(market, name, days_ago):
        offer = Offer(name, name, Decimal("16.90"), "KG")
        await service.save_offers(session, supermarkets.SUPERMARKETS[market], [offer], DAY - timedelta(days=days_ago))

    for days_ago, name in ((9, "ALHO ROXO KG"), (5, "PAO DE ALHO KG"), (4, "TEMPERO ALHO KG")):
        await sold("costa", name, days_ago)
    await sold("dia_a_dia", "ALHO GRANEL KG", 30)
    await session.commit()

    found, total = await service.search(session, text="alho", limit=3)
    assert total == 4
    assert [item.product.name for item in found] == ["ALHO ROXO KG", "ALHO GRANEL KG", "TEMPERO ALHO KG"]
    assert [item.cheapest_today for item in found] == [None] * 3


@pytest.mark.asyncio
async def test_what_is_searched_is_words_never_a_pattern(session, collect):
    await collect(0, COFFEE)
    assert (await service.search(session, text="%"))[1] == 0
    assert (await service.search(session, text="_afe"))[1] == 0
    assert (await service.search(session, text="  "))[1] == 0
    assert (await service.search(session, text="500g Café"))[1] == 1


# --- The assistant's tools ---------------------------------------------------


@pytest.fixture
def ctx(test_user, test_workspace):
    return CallContext(
        user_id=test_user.id, agent_id=None, conversation_id=None, workspace_id=test_workspace.id,
        external=True, read_only=True,
    )


@pytest.mark.asyncio
async def test_a_read_only_token_searches_and_follows_the_history(session, collect, ctx):
    await collect(0, COFFEE)
    await collect(1, replace(COFFEE, price=Decimal("23.99"), normal_price=Decimal("34.89"),
                             valid_until=DAY + timedelta(days=5)))
    assert {"search_supermarket_prices", "get_supermarket_price_history"} <= {t["name"] for t in list_tools(ctx=ctx)}

    answer = await call_tool(session, ctx, "search_supermarket_prices", {"query": "café"})
    [product] = answer["products"]
    assert product["cheapest_today"] == {"supermarket": "Cerrado", "price": 23.99, "club_members_only": False}
    assert product["prices"] == [{
        "supermarket": "Cerrado", "name_there": "CAFÉ MOINHO FINO 500G", "price": 23.99, "normal_price": 34.89,
        "per": "unit", "currency": "BRL", "club_members_only": False, "on_offer_today": True, "valid_until": "2027-01-15",
        "last_seen_on": "2027-01-11", "flyer_url": None,
    }]
    assert answer["supermarkets"] == [{
        "supermarket": "Cerrado", "city": "Goiânia", "collected_since": "2027-01-10",
        "prices_since": "2027-01-10", "last_collected_on": "2027-01-11", "collected_today": True,
        "flyers_not_read_yet": 0, "still_collected": True,
    }]
    assert (await call_tool(session, ctx, "search_supermarket_prices", {"barcode": "7896005800027"}))["total"] == 1

    told = await call_tool(session, ctx, "get_supermarket_price_history", {"product_id": product["product_id"]})
    [shop_history] = told["history"]
    assert [(p["price"], p["from"], p["to"]) for p in shop_history["periods"]] == [
        (29.99, "2027-01-10", "2027-01-10"), (23.99, "2027-01-11", "2027-01-11"),
    ]
    assert (shop_history["lowest"], shop_history["highest"]) == (23.99, 29.99)
    first_day = await call_tool(session, ctx, "get_supermarket_price_history", {
        "product_id": product["product_id"], "to_date": "2027-01-10"})
    assert [p["price"] for p in first_day["history"][0]["periods"]] == [29.99]
    json.dumps([answer, told])


@pytest.mark.asyncio
@pytest.mark.parametrize("name, arguments", [
    ("search_supermarket_prices", {}),
    ("search_supermarket_prices", {"query": " "}),
    ("search_supermarket_prices", {"barcode": "123"}),
    ("get_supermarket_price_history", {"product_id": "coffee"}),
    ("get_supermarket_price_history", {"product_id": str(uuid.uuid4())}),
    ("get_supermarket_price_history", {"product_id": str(uuid.uuid4()), "from_date": "yesterday"}),
])
async def test_a_call_that_cannot_be_answered_says_why(session, ctx, name, arguments):
    with pytest.raises(ToolInputError):
        await REGISTRY[name].handler(session=session, ctx=ctx, **arguments)


# --- The switch --------------------------------------------------------------


def test_off_there_is_no_job_and_no_tool():
    code = (
        "import sys, mcp_server.tools\n"
        "from app.worker import celery_app\n"
        "from mcp_server.registry import REGISTRY\n"
        "assert not [n for n in REGISTRY if 'supermarket' in n]\n"
        "assert not [n for n in celery_app.conf.beat_schedule if 'supermarket' in n]\n"
        "assert not [n for n in celery_app.conf.include if 'supermarket' in n]\n"
        "assert not [n for n in sys.modules if n.startswith('app.providers.supermarkets')]\n"
    )
    env = {**os.environ, "SUPERMARKET_PRICES_ENABLED": "false"}
    done = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr


def test_on_it_is_collected_every_morning():
    from app.worker import celery_app

    assert get_settings().supermarket_prices_enabled
    entry = celery_app.conf.beat_schedule["collect-supermarket-prices"]
    assert entry["task"] == "app.tasks.supermarket_price_tasks.collect"
    assert "app.tasks.supermarket_price_tasks" in celery_app.conf.include
    first = datetime(2027, 1, 1, min(entry["schedule"].hour), 10, tzinfo=ZoneInfo("UTC"))
    assert first.astimezone(cerrado.CERRADO.timezone).hour == 6

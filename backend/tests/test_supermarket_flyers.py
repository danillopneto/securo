"""Supermarket flyers: what each site lists, what the OCR's text means and the
way from an image to a price (ADR F0072). Nothing here calls a site or runs the OCR."""
import io
import json
import time
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from PIL import Image
from sqlalchemy import func, select

import mcp_server.tools  # noqa: F401
from app.core.config import get_settings
from app.models.supermarket_price import (
    SupermarketCollection, SupermarketFlyer, SupermarketFlyerItem, SupermarketListing, SupermarketPrice,
)
from app.providers import supermarkets
from app.providers.supermarkets import Flyer, SupermarketError, base, costa, dia_a_dia, ocr, tatico
from app.providers.supermarkets.flyer_page import Box, Layout, Page, PageOffer, days_in, read_page
from app.services import supermarket_flyer_service as flyers
from app.services import supermarket_price_service as service
from flyer_ocr import main as flyer_ocr
from mcp_server.auth import CallContext
from mcp_server.registry import call_tool

DAY = date(2027, 1, 10)
# What the OCR found on three real pages, one of each supermarket.
RECORDED = json.loads((Path(__file__).parent / "data" / "supermarket_flyers.json").read_text(encoding="utf-8"))


# --- What a page says --------------------------------------------------------


def _recorded(key: str) -> Page:
    page = RECORDED[key]
    layout = supermarkets.SUPERMARKETS[key].layout
    assert layout is not None
    return read_page(page["width"], [[Box(*box) for box in boxes] for boxes in page["readings"]], layout)


@pytest.mark.parametrize("key, days, offers, sure", [
    ("tatico", (date(2026, 12, 19), date(2027, 1, 6)), 12, 12),
    ("costa", (date(2026, 12, 30), date(2027, 1, 3)), 22, 22),
    ("dia_a_dia", (date(2026, 12, 29), date(2027, 1, 3)), 25, 23),
])
def test_a_real_page_of_each_supermarket_is_read(key, days, offers, sure):
    page = _recorded(key)
    assert (page.valid_from, page.valid_until) == days
    assert (len(page.offers), sum(offer.sure for offer in page.offers)) == (offers, sure)


def test_each_price_is_paired_with_its_own_product():
    offers = {(offer.name, str(offer.price), offer.unit) for key in RECORDED for offer in _recorded(key).offers if offer.sure}
    assert {
        ("ENXAGUANTE BUCAL ORAL-B 100% (1L)", "28.90", "UN"),
        ("CAFÉ MOINHO FINO 500G VARIOS", "23.99", "UN"),
        ("ALCATRA BOVINA PEÇA BEEF NOBRE OU PLENA KG", "51.99", "KG"),
    } <= offers


def test_a_club_price_says_so_and_keeps_the_price_for_everyone():
    [corn] = [offer for offer in _recorded("dia_a_dia").offers if offer.name.startswith("MILHO VERDE")]
    assert (corn.price, corn.normal_price, corn.club) == (Decimal("2.49"), Decimal("2.99"), True)


BELOW = Layout(name="below", reach=0.07, aside=0.06)


def _cell(price="12,90", name="ARROZ TIPO 1 (5KG)", *more):
    return [Box(450, 100, 100, 40, price), Box(420, 150, 160, 15, name), Box(410, 95, 25, 15, "R$"), *more]


def _offers(one, other, layout=BELOW):
    return [(str(o.price), o.sure) for o in read_page(1000, [one, other], layout).offers]


def test_what_only_one_reading_saw_or_read_otherwise_is_not_sure():
    assert _offers(_cell(), _cell()) == [("12.90", True)]
    assert _offers(_cell(), _cell("12,98")) == [("12.90", False)]
    assert _offers(_cell(), _cell(name="ARROZ TIPO 1 (1KG)")) == [("12.90", False)]
    assert _offers(_cell(), []) == [("12.90", False)]


def test_a_currency_sign_read_as_a_digit_never_makes_a_dearer_price():
    unsigned = [box for box in _cell("52,69") if box.text != "R$"]
    assert _offers(_cell("2,69"), unsigned) == [("2.69", True)]
    assert _offers(unsigned, unsigned) == [("52.69", False)]


ABOVE = Layout(name="above", reach=0.27, aside=0.095, sign=False)


def _above(x, price, name):
    return [Box(x, 300, 100, 40, price), Box(x - 30, 100, 160, 15, name)]


def test_where_one_sign_was_read_as_a_digit_no_price_with_that_digit_is_sure():
    bread, ham, oil = _above(100, "38,99", "PAO 360G"), _above(400, "317,99", "PRESUNTO KG"), _above(700, "28,99", "OLEO 1L")
    assert _offers(bread + oil, bread + oil, ABOVE) == [("38.99", True), ("28.99", True)]
    page = bread + ham + oil
    assert _offers(page, page, ABOVE) == [("38.99", False), ("317.99", False), ("28.99", True)]


def test_a_name_level_with_its_price_is_not_taken_by_the_price_under_it():
    # A row with the name at the left, and under it one with its name unread.
    drink = [Box(40, 300, 160, 15, "BEBIDA FRUIT SHOOT"), Box(60, 318, 120, 15, "TP 150ML"), Box(220, 295, 100, 50, "0,99")]
    page = [*drink, Box(70, 500, 100, 50, "34,89")]
    assert [(o.name, str(o.price)) for o in read_page(1000, [page, page], ABOVE).offers] == [("BEBIDA FRUIT SHOOT TP 150ML", "0.99")]


def test_a_neighbours_name_does_not_replace_the_one_above():
    neighbour = [Box(40, 300, 160, 15, "SABAO EM PO"), Box(60, 318, 120, 15, "CAIXA 2KG")]
    page = [*_above(220, "9,99", "CAFE 500G"), *neighbour]
    assert [o.name for o in read_page(1000, [page, page], ABOVE).offers] == ["CAFE 500G"]


def test_a_price_of_100_grams_is_told_by_the_kilo():
    page = [*_cell("1,79", "ALHO A GRANEL (KG)"), Box(470, 85, 60, 10, "a cada 100g")]
    [offer] = read_page(1000, [page, page], BELOW).offers
    assert (offer.price, offer.unit) == (Decimal("17.90"), "KG")


def test_two_products_at_one_price_of_a_kilo_and_of_a_pack_are_left_in_doubt():
    page = _cell("5,88", "CEBOLA (KG), MANDIOCA (1KG)")
    assert _offers(page, page) == [("5.88", False)]


@pytest.mark.parametrize("text, days", [
    ("Ofertas válidas de 30/12/2026 a 03/01/2027", (date(2026, 12, 30), date(2027, 1, 3))),
    ("30/12 a 03/01/2027", (date(2026, 12, 30), date(2027, 1, 3))),
    ("02 e 03/01/27", (date(2027, 1, 2), date(2027, 1, 3))),
    ("válido até 5 de janeiro de 2027", (None, date(2027, 1, 5))),
    ("26 a 01 de Novembro de 2026", (date(2026, 10, 26), date(2026, 11, 1))),
    ("Ofertas válidas no dia 29/08/2026", (date(2026, 8, 29), date(2026, 8, 29))),
    ("31/02/2027", None), ("sem data", None),
])
def test_the_days_a_flyer_is_valid(text, days):
    assert days_in(text) == days


@pytest.mark.parametrize("text, days", [
    ("OFERTAS VÁLIDAS DE 13 A16 DE AGOSTO.", (date(2026, 8, 13), date(2026, 8, 16))),
    ("30 de julho a 02 de agosto", (date(2026, 7, 30), date(2026, 8, 2))),
    ("válidos de 30/11 a 02/12 de 2026", (date(2026, 11, 30), date(2026, 12, 2))),
    ("28/12 a 03/01", (date(2026, 12, 28), date(2027, 1, 3))),
])
def test_a_date_without_a_year_takes_it_from_the_day_it_was_seen(text, days):
    seen_on = date(2027, 1, 2) if days[1].year == 2027 else date(2026, 8, 12)
    assert days_in(text, seen_on) == days


def test_a_law_quoted_on_the_page_does_not_hide_its_days():
    page = [Box(0, 0, 900, 20, "VÁLIDAS DE 13 A 16 DE AGOSTO"), Box(0, 900, 900, 20, "Lei 10.501 de 16/2/2000")]
    read = read_page(1000, [page, page], BELOW, date(2026, 8, 12))
    assert (read.valid_from, read.valid_until) == (date(2026, 8, 13), date(2026, 8, 16))


# --- What each site lists ----------------------------------------------------


def _image(site, name):
    return f"https://{site}/wp-content/uploads/2027/01/{name}"


@pytest.mark.parametrize("url", [
    "http://costaatacadao.com.br/wp-content/uploads/a.jpg", "https://evil.example/wp-content/uploads/a.jpg",
    "https://costaatacadao.com.br@evil.example/wp-content/uploads/a.jpg",
    "https://costaatacadao.com.br:8443/wp-content/uploads/a.jpg", "https://costaatacadao.com.br/logo.png",
    "https://costaatacadao.com.br/wp-content/uploads/a.pdf", "https://[", None, 7,
])
def test_only_images_the_site_keeps_itself_are_asked_for(url):
    assert base.image_of(costa.SITE, url) is None


def test_costa_lists_only_the_flyers_of_goiania():
    def group(city, *names):
        links = "".join(f'<a href="{_image(costa.SITE, name)}"><img></a>' for name in names)
        return f"<div>{links}</div><div> VALIDADE:  30/12/2026 A 05/01/2027 </div><div>LOJA: {city}</div>"

    page = group("BRASÍLIA", "df.jpg") + group("GOIÂNIA", "go-1.jpg", "go-2.jpg") + group("ANÁPOLIS", "an.jpg")
    first, second = (_image(costa.SITE, name) for name in ("go-1.jpg", "go-2.jpg"))
    days = {"valid_from": date(2026, 12, 30), "valid_until": date(2027, 1, 5)}
    assert costa.parse(page) == [Flyer(first, first, **days), Flyer(second, first, **days)]
    assert costa.parse(group("ANÁPOLIS", "an.jpg")) == []


def test_dia_a_dia_lists_only_the_campaigns_of_goiania():
    def campaign(number, shops, **fields):
        return {"id": number, "acf": {"segmentacao_go": shops, **fields},
                "publishpress_future_action": {"enabled": True, "date": "2027-01-04 00:00:00"}}

    one, two = (_image(dia_a_dia.SITE, name) for name in ("1.jpg", "2.jpg"))
    answer = [
        campaign(1, ["Goiânia - Centro"], tabloide=[{"paginas_do_tabloide": [one]}], logo="https://evil.example/x.png"),
        campaign(2, ["Goiânia - Centro"], ofertas_avulsas=[{"ofertas_avulsas_galeria": [two]}]),
        campaign(3, ["Anápolis"], tabloide=[{"paginas_do_tabloide": [_image(dia_a_dia.SITE, "3.jpg")]}]),
        campaign(4, False, tabloide=False),
    ]
    assert dia_a_dia.parse(answer) == [
        Flyer(one, "1", valid_until=date(2027, 1, 4)), Flyer(two, "2", valid_until=date(2027, 1, 4)),
    ]


def test_tatico_lists_the_images_that_open_large():
    url = _image(tatico.SITE, "gyn.jpg")
    assert tatico.parse(f'<img src="{_image(tatico.SITE, "logo.png")}"><a href="{url}"></a><a href="{url}"></a>') == [
        Flyer(url, url)
    ]


@pytest.mark.parametrize("parse, answer", [
    (costa.parse, "<p>em breve</p>"), (tatico.parse, "<p>em breve</p>"), (dia_a_dia.parse, {"code": "rest_no_route"}),
    (dia_a_dia.parse, [{"id": 1}]),
], ids=["costa", "tatico", "dia-a-dia-error", "dia-a-dia-fields"])
def test_a_page_that_changed_shape_is_an_error_not_an_empty_day(parse, answer):
    with pytest.raises(SupermarketError) as error:
        parse(answer)
    assert error.value.code == "unexpected_answer"


# --- From an image to a price ------------------------------------------------


def _said(name="ARROZ TIPO 1 5KG", price="19.90", until=DAY + timedelta(days=3), sure=True, **more):
    start = more.pop("start", None)
    return Page([PageOffer(name, Decimal(price), "UN", sure, **more)], start, until)


@pytest.fixture
def shop(monkeypatch, session, clean_db):
    """A supermarket of flyers. `pages` is what each image says, or the error it gives."""
    class Shop:
        day = DAY
        listed: list[Flyer] = []
        pages: dict[str, Page | SupermarketError] = {}
        asked: list[str] = []
        error: SupermarketError | None = None

        def lists(self, **pages):
            self.pages = {**self.pages, **pages}
            self.listed = [Flyer(name, "group") for name in pages]

    state = Shop()
    state.pages, state.asked = {}, []

    async def listing():
        if state.error:
            raise state.error
        return state.listed

    async def get_image(url):
        state.asked.append(url)
        if isinstance(said := state.pages[url], SupermarketError) and not said.code.startswith("ocr"):
            raise said
        return url.split("__")[0].encode()

    async def read_image(image):
        said = next(page for url, page in state.pages.items() if url.split("__")[0].encode() == image)
        if isinstance(said, SupermarketError):
            raise said
        readings: Any = [said, said]
        return ocr.Readings(1000, readings)

    monkeypatch.setattr(service, "today_in", lambda timezone: state.day)
    monkeypatch.setattr(flyers, "_PAUSE", 0)
    monkeypatch.setattr(flyers, "get_image", get_image)
    monkeypatch.setattr(ocr, "read_image", read_image)
    monkeypatch.setattr(flyers, "read_page", lambda width, readings, layout, seen_on: readings[0])
    market = replace(tatico.TATICO, flyers=listing)
    monkeypatch.setattr(service, "collected", lambda: [market])
    return state


async def _prices(session):
    rows = await session.scalars(
        select(SupermarketPrice).order_by(SupermarketPrice.first_seen_on, SupermarketPrice.price)
        .execution_options(populate_existing=True)
    )
    return [(str(r.price), (r.first_seen_on - DAY).days, (r.last_seen_on - DAY).days) for r in rows]


@pytest.mark.asyncio
async def test_an_image_is_read_once_and_its_price_follows_the_days_it_is_listed(session, shop):
    shop.lists(a=_said())
    assert await service.collect(session) == {"tatico": "ok"}
    assert await service.collect(session) == {"tatico": "already_read"}
    shop.day = DAY + timedelta(days=1)
    assert await service.collect(session) == {"tatico": "ok"}
    assert shop.asked == ["a"]
    assert await _prices(session) == [("19.90", 0, 1)]


@pytest.mark.asyncio
async def test_the_same_image_under_another_address_is_not_read_again(session, shop, monkeypatch):
    shop.lists(a=_said())
    await service.collect(session)

    async def never(image):
        raise AssertionError("read again")

    monkeypatch.setattr(ocr, "read_image", never)
    shop.day = DAY + timedelta(days=1)
    shop.lists(a__copy=_said())
    assert await service.collect(session) == {"tatico": "ok"}
    assert await _prices(session) == [("19.90", 0, 1)]


@pytest.mark.asyncio
async def test_what_is_in_doubt_is_kept_and_is_never_a_price(session, shop):
    shop.lists(a=_said(sure=False))
    assert await service.collect(session) == {"tatico": "ok"}
    assert await _prices(session) == []
    assert await session.scalar(select(func.count()).select_from(SupermarketFlyerItem)) == 1


@pytest.mark.asyncio
async def test_todays_lowest_price_wins_and_the_days_printed_are_kept_to(session, shop):
    shop.lists(
        ended=_said(price="9.90", until=DAY - timedelta(days=1)),
        later=_said(price="10.90", start=DAY + timedelta(days=1)),
        dear=_said(price="21.90"), cheap=_said(name="ARROZ TIPO 1 - 5 KG", price="18.90"),
    )
    await service.collect(session)
    assert await _prices(session) == [("18.90", 0, 0)]


@pytest.mark.asyncio
@pytest.mark.parametrize("name, price, kept", [
    ("ALHO A GRANEL", "17.90", ["KG"]),
    ("ALHO A GRANEL", "3.90", ["KG", "UN"]),
    ("ALHO A GRANEL 200G", "17.90", ["KG", "UN"]),
])
async def test_an_offer_whose_kilo_was_not_read_is_the_one_by_the_kilo(session, shop, name, price, kept):
    by_kilo = Page([PageOffer("ALHO A GRANEL (KG)", Decimal("17.90"), "KG", True)], None, DAY)
    shop.lists(a=by_kilo, b=_said(name, price))
    await service.collect(session)
    assert sorted(await session.scalars(select(SupermarketListing.unit))) == kept


@pytest.mark.asyncio
async def test_a_page_without_a_date_takes_its_groups_then_the_sites(session, shop):
    shop.lists(cover=_said(), inside=_said("FEIJÃO PRETO 1KG", "7.90", until=None))
    shop.listed += [
        Flyer("site", "alone", valid_until=DAY + timedelta(days=2)),
        Flyer("typo", "other", valid_until=DAY + timedelta(days=300)),
    ]
    shop.pages |= {"site": _said("SAL FINO 1KG", "1.90", until=None), "typo": _said("ÓLEO 900ML", "5.90", until=None)}
    await service.collect(session)
    assert [price for price, _, _ in await _prices(session)] == ["1.90", "7.90", "19.90"]
    until = {str(r.price): r.valid_until for r in await session.scalars(select(SupermarketPrice))}
    assert (until["7.90"] - DAY).days == 3 and (until["1.90"] - DAY).days == 2


@pytest.mark.asyncio
async def test_with_no_time_left_the_run_says_so_and_the_next_one_goes_on(session, shop, monkeypatch):
    shop.lists(a=_said())
    monkeypatch.setattr(service, "_READS_FOR", 0)
    assert await service.collect(session) == {"tatico": "reading"}
    assert (shop.asked, await service.coverage(session)) == ([], [{
        "key": "tatico", "supermarket": "Tatico", "city": "Goiânia", "collected_since": None, "prices_since": None, "last_collected_on": None,
        "collected_today": False, "flyers_not_read_yet": 1, "still_collected": True,
    }])
    monkeypatch.setattr(service, "_READS_FOR", 60)
    assert await service.collect(session) == {"tatico": "ok"}
    assert (await service.coverage(session))[0]["flyers_not_read_yet"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("code, tries, status", [
    ("unavailable", 3, "failed"), ("ocr_unavailable", 3, "failed"), ("gone", 1, "failed"), ("not_an_image", 1, "failed"),
])
async def test_an_image_that_fails_is_given_up_on_and_the_others_are_read(session, shop, code, tries, status):
    shop.lists(bad=SupermarketError(code), good=_said())
    for _ in range(4):
        await service.collect(session)
    bad = await session.scalar(select(SupermarketFlyer).where(SupermarketFlyer.url == "bad"))
    assert (bad.tries, bad.status, bad.error_code) == (tries, status, code)
    assert await _prices(session) == [("19.90", 0, 0)]


@pytest.mark.asyncio
@pytest.mark.parametrize("code", ["refused", "ocr_down"])
async def test_a_refusal_or_no_reader_stops_the_run_and_costs_the_image_no_try(session, shop, code):
    shop.lists(a=SupermarketError(code), b=SupermarketError(code))
    assert await service.collect(session) == {"tatico": code}
    assert shop.asked == ["a"]
    assert (await session.scalar(select(SupermarketCollection))).error_code == code
    shop.pages = {"a": _said(), "b": _said()}
    assert await service.collect(session) == {"tatico": "ok"}


@pytest.mark.asyncio
async def test_a_failure_later_in_the_day_takes_back_nothing(session, shop):
    shop.lists(a=_said(), b=SupermarketError("unavailable"))
    await service.collect(session)
    shop.error = SupermarketError("unavailable")
    assert await service.collect(session) == {"tatico": "unavailable"}
    assert (await session.scalar(select(SupermarketCollection))).status == "ok"
    [found], _ = await service.search(session, text="arroz")
    assert found.prices[0].current


@pytest.mark.asyncio
async def test_the_assistant_is_told_a_price_is_only_for_the_club(session, shop, test_user, test_workspace):
    shop.lists(a=_said(price="2.49", normal_price=Decimal("2.99"), club=True))
    await service.collect(session)
    ctx = CallContext(user_id=test_user.id, agent_id=None, conversation_id=None, workspace_id=test_workspace.id,
                      external=True, read_only=True)
    answer = await call_tool(session, ctx, "search_supermarket_prices", {"query": "arroz"})
    assert answer["products"][0]["cheapest_today"] == {"supermarket": "Tatico", "price": 2.49, "club_members_only": True}
    assert (answer["products"][0]["prices"][0]["normal_price"], answer["products"][0]["prices"][0]["club_members_only"]) == (
        2.99, True)


def test_without_the_reader_only_the_sites_that_need_none_are_collected(monkeypatch):
    assert [market.key for market in supermarkets.collected()] == ["cerrado"]
    monkeypatch.setattr(get_settings(), "supermarket_ocr_url", "http://flyer-ocr:8091")
    assert [market.key for market in supermarkets.collected()] == ["cerrado", "costa", "dia_a_dia", "tatico"]


def test_the_job_goes_on_only_while_there_are_flyers_left(monkeypatch):
    from app.tasks import supermarket_price_tasks as tasks

    again = []
    monkeypatch.setattr(tasks.collect, "apply_async", lambda **options: again.append(options))
    for answer in ({"tatico": "reading"}, {"tatico": "ok"}, {}):
        async def done(work, answer=answer):
            return answer
        monkeypatch.setattr(tasks, "_alone", done)
        assert tasks.collect() == answer
    assert again == [{"countdown": 30}]


# --- The reader's container --------------------------------------------------


def _picture(size=(400, 300), kind="PNG"):
    body = io.BytesIO()
    Image.new("RGB", size, "white").save(body, kind)
    return body.getvalue()


@pytest.fixture
def reader():
    seen = []

    def engine(pixels):
        seen.append(pixels.shape)
        return [{"x": 70.0, "y": 7.0, "w": 14.0, "h": 7.0, "text": "9,99"}]

    async def ask(body):
        transport = httpx.ASGITransport(app=flyer_ocr.create_app(engine))
        async with httpx.AsyncClient(transport=transport, base_url="http://reader") as client:
            return await client.post("/read", content=body)

    return ask, seen


@pytest.mark.asyncio
@pytest.mark.parametrize("size, read_at, x", [
    ((1400, 300), [(300, 1400, 3), (210, 980, 3)], [70.0, 100.0]),
    ((400, 300), [(600, 800, 3), (420, 560, 3)], [35.0, 50.0]),  # narrow: doubled first
    ((1000, 2400), [(2400, 1000, 3), (1680, 700, 3)], [70.0, 100.0]),  # too long to double
])
async def test_the_reader_answers_both_readings_in_the_images_own_pixels(reader, size, read_at, x):
    ask, seen = reader
    answer = (await ask(_picture(size))).json()
    assert seen == read_at
    assert (answer["width"], answer["height"]) == size
    assert [boxes[0]["x"] for boxes in answer["readings"]] == x


@pytest.mark.asyncio
async def test_the_reader_refuses_what_is_not_a_picture_of_a_fair_size(reader, monkeypatch):
    ask, seen = reader
    for body in (b"", b"<svg/>", _picture(kind="GIF"), _picture((10, 10)), _picture()[:60]):
        assert (await ask(body)).status_code == 422
    monkeypatch.setattr(flyer_ocr, "MAX_PIXELS", 1000)
    assert (await ask(_picture())).status_code == 422
    monkeypatch.setattr(flyer_ocr, "MAX_BYTES", 10)
    assert (await ask(_picture())).status_code == 413
    assert seen == []


@pytest.mark.asyncio
@pytest.mark.parametrize("answer, code", [
    (httpx.Response(422), "not_an_image"), (httpx.Response(500), "ocr_unavailable"),
    (httpx.Response(200, json={"width": 1}), "ocr_unavailable"), (httpx.ReadTimeout("slow"), "ocr_unavailable"),
    (httpx.ConnectError("down"), "ocr_down"),
])
async def test_the_readers_failures_are_codes(monkeypatch, answer, code):
    def handler(request):
        if isinstance(answer, Exception):
            raise answer
        return answer

    client = httpx.AsyncClient
    monkeypatch.setattr(ocr.httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(get_settings(), "supermarket_ocr_url", "http://flyer-ocr:8091/")
    started = time.monotonic()
    with pytest.raises(SupermarketError) as error:
        await ocr.read_image(b"x")
    assert error.value.code == code and time.monotonic() - started < 5

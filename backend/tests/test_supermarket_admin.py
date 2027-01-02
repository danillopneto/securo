"""The admin's side of supermarket prices: equal products, offers in doubt, the
switches and the AI that suggests (ADR F0072)."""
import uuid
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.agents.models.connection import LlmConnection
from app.agents.providers.base import LLMAuthError
from app.agents.services.crypto import encrypt
from app.models.supermarket_price import (
    SupermarketFlyer,
    SupermarketFlyerItem,
    SupermarketListing,
    SupermarketPrice,
    SupermarketProduct,
)
from app.models.user import User
from app.providers import supermarkets
from app.providers.supermarkets import Offer
from app.services import document_ai_settings_service as ai_settings
from app.services import supermarket_match_service as match
from app.services import supermarket_price_service as service
from app.services import supermarket_settings_service as settings
from app.services.supermarket_names import compare, parse
from app.tasks import supermarket_price_tasks as tasks
from tests.test_document_ai import FakeProvider

DAY = date(2027, 1, 10)
URL = "/api/admin/supermarket-prices"
NOBODY = uuid.UUID(int=0)


# --- Names -------------------------------------------------------------------


@pytest.mark.parametrize("one, other, unit, verdict", [
    ("LEITE CONDENSADO ITALAC SEMIDESNATADO TP 395G", "LEITE CONDENSADO SEMIDESNATADO ITALAC TP 395G", "UN", "same"),
    ("LEITE EM PÓ INTEGRAL AURORA 400G", "LEITE EM PÓ INTEGRAL AURORA (400G)", "UN", "same"),
    ("QUEIJO MUSSARELA FATIADO PIRACANJUBA 150G", "QUEIJO MUSSARELA FATIADO PIRACANJUBA150G", "UN", "same"),
    ("REFRIGERANTE COCA COLA PET 2LT", "REFRIGERANTE COCA-COLAPET 2L", "UN", "same"),
    ("CARVÃO BRASINHA TIPO EUCALIPTO (2,5KG)", "CARVÃO TIPO EUCALIPTO BRASI- NHA (2,5KG)", "UN", "same"),
    ("CERVEJA STELLA S/ GLÚTEN LONG NECK 330ML", "CERVEJA STELLA SEM GLÚTEN LONG NECK (330ML)", "UN", "same"),
    ("BACON DEFUMADO MANTA AURORA KG", "BACON DEFUMADO EM MANTA AURORA KG", "KG", "same"),
    ("ALHO A GRANEL (KG)", "ALHO KG", "KG", "same"),
    ("LEITE CONDENSADO SEMIDESNATADO PIRACANJUBA TP 395G", "LEITE CONDENSADO PIRACANJUBA TP 395G", "UN", "doubt"),
    ("CERVEJA AMSTEL PURO MALTE LATA 350ML", "CERVEIA AMSTEL PURO MALTE SLEEK LATA 350ML", "UN", "doubt"),
    ("APARELHO DE BARBEAR MACH3", "APARELHO DE BARBEAR MACH 3", "UN", "doubt"),  # no size said
    ("CERVEJA HEINEKEN LATA 350ML", "CERVEJA HEINEKEN LATA 269ML", "UN", "other"),
    ("CERVEJA HEINEKEN LATA 350ML", "CERVEJA AMSTEL LATA 350ML", "UN", "other"),
    ("REFRIGERANTE COCA COLA PET 2L", "REFRIGERANTE COCA COLA ZERO PET 2L", "UN", "other"),
    ("AZEITONA VERDE NUCETE SACHE 120G", "AZEITONA VERDE NUCETE SACHE S CAROCO 120G", "UN", "other"),
    ("RAÇÃO PEDIGREE ADULTO 7+ CARNE 100G", "RAÇÃO PEDIGREE ADULTO CARNE 100G", "UN", "other"),
    ("PICANHA KG", "PICANHA BOVINA KG", "KG", "other"),  # one word is too little to ask about
])
def test_only_the_clearly_equal_are_the_same(one, other, unit, verdict):
    assert compare(parse(one), parse(other), unit) == compare(parse(other), parse(one), unit) == verdict


# --- Grouping ----------------------------------------------------------------


@pytest.fixture
def sell(session, clean_db, monkeypatch):
    """Put names on offer in a supermarket and compare them with the others."""
    monkeypatch.setattr(service, "today_in", lambda timezone: DAY)

    async def _sell(market, *names, day=DAY, barcode=None, price="9.99"):
        offers = [Offer(barcode or name, name, Decimal(price), "UN", barcode=barcode) for name in names]
        await service.save_offers(session, supermarkets.SUPERMARKETS[market], offers, day)
        await session.commit()
        await match.group(session)
    return _sell


async def _questions(session):
    return [{question.one.name, question.other.name} for question in await match.waiting(session)]


async def _found(session, text):
    return [sorted(price.listing.supermarket for price in item.prices) for item in (await service.search(session, text=text))[0]]


CONDENSED = ("LEITE CONDENSADO PIRACANJUBA 395G", "LEITE CONDENSADO SEMIDESNATADO PIRACANJUBA 395G")


@pytest.mark.asyncio
async def test_equal_names_become_one_product_and_undoing_it_lasts(session, sell):
    await sell("cerrado", "LEITE ITALAC 1L", barcode="7896005800027")
    await sell("costa", "LEITE ITALAC (1L)")
    await sell("tatico", "ITALAC LEITE 1LT")
    assert await _found(session, "italac") == [["cerrado", "costa", "tatico"]]
    [product] = (await service.search(session, barcode="7896005800027"))[0]
    assert (product.product.barcode, len(product.prices)) == ("7896005800027", 3)
    # A product found before it was joined still answers by its old id.
    for product_id in await session.scalars(select(SupermarketProduct.id)):
        answer = await service.history(session, product_id)
        assert answer is not None and answer[0].product.id == product.product.id

    joined = (await match.answered(session, 10))[0]
    assert joined.pair.answered_by == "rule"
    await match.undo(session, joined.pair.id)
    assert len(await _found(session, "italac")) == 2
    await sell("costa", "OUTRO PRODUTO 1L")
    assert len(await _found(session, "italac")) == 2


@pytest.mark.asyncio
async def test_a_doubt_waits_for_the_admin_and_can_be_undone(session, sell):
    await sell("costa", CONDENSED[0])
    await sell("cerrado", CONDENSED[1])
    assert await _questions(session) == [set(CONDENSED)]
    assert len(await _found(session, "piracanjuba")) == 2
    [question] = await match.waiting(session)
    pair_id = question.pair.id  # read now: the refusal below rolls back
    await match.answer(session, pair_id, "same")
    assert await _found(session, "piracanjuba") == [["cerrado", "costa"]]
    with pytest.raises(match.MatchError, match="already_answered"):
        await match.answer(session, pair_id, "different")
    await match.undo(session, pair_id)
    assert await _questions(session) == [set(CONDENSED)]
    assert len(await _found(session, "piracanjuba")) == 2
    await match.answer(session, pair_id, "different")
    await match.group(session)
    assert await _questions(session) == []


@pytest.mark.asyncio
async def test_one_answer_settles_the_questions_it_makes_needless(session, sell):
    """Two scents with a barcode each can't both be the one sold with no scent said."""
    await sell("cerrado", "DESINFETANTE YPE BAK FLORAL 2L", barcode="7896005800027")
    await sell("cerrado", "DESINFETANTE YPE BAK LAVANDA 2L", barcode="7891000426098")
    await sell("tatico", "DESINFETANTE YPE BAK 2L")
    first, second = await match.waiting(session)
    await match.answer(session, first.pair.id, "same")
    assert await _questions(session) == []
    with pytest.raises(match.MatchError, match="already_answered"):
        await match.answer(session, second.pair.id, "same")
    await match.undo(session, first.pair.id)
    assert len(await _questions(session)) == 2


@pytest.mark.asyncio
async def test_a_rule_never_joins_what_the_admin_told_apart(session, sell):
    await sell("costa", CONDENSED[0])
    await sell("cerrado", CONDENSED[1])
    [question] = await match.waiting(session)
    await match.answer(session, question.pair.id, "different")
    await sell("tatico", CONDENSED[0])
    await sell("dia_a_dia", CONDENSED[1])
    assert sorted(await _found(session, "piracanjuba")) == [["cerrado", "dia_a_dia"], ["costa", "tatico"]]
    assert await _questions(session) == []


@pytest.mark.asyncio
async def test_a_shops_own_names_are_asked_about_only_when_one_may_be_misread(session, sell):
    await sell("tatico", "DESODORANTE AEROSSOL TABU 150ML", "SHAMPOO OX PRATA 400ML")
    await sell("tatico", "DESODORANTE AEROSOL TABU 150ML", "SHAMPOO OX PRATA MEN 400ML", day=DAY + timedelta(days=3))
    assert await _questions(session) == [{"DESODORANTE AEROSSOL TABU 150ML", "DESODORANTE AEROSOL TABU 150ML"}]


@pytest.mark.asyncio
async def test_two_on_offer_at_once_in_a_shop_are_two_products(session, sell):
    await sell("tatico", "DESODORANTE AEROSSOL TABU 150ML", "DESODORANTE AEROSOL TABU 150ML")
    assert await _questions(session) == []


# --- The AI ------------------------------------------------------------------


@pytest_asyncio.fixture
async def connection(session, test_user):
    test_user.is_superuser = True
    row = LlmConnection(
        id=uuid.uuid4(), user_id=test_user.id, name="Mine", kind="openai", default_model="m", extra={},
        api_key_encrypted=encrypt("k"),
    )
    session.add(row)
    await session.commit()
    return row


@pytest.mark.asyncio
async def test_the_ai_is_asked_once_and_only_suggests(session, sell, connection):
    await sell("costa", CONDENSED[0], "CAFE MOINHO FINO 500G")
    await sell("cerrado", CONDENSED[1], "CAFE MOINHO FINO TRADICIONAL 500G")
    with patch.object(ai_settings, "build_provider", side_effect=AssertionError("nobody picked an AI")):
        assert await match.suggest(session) == 0
    await settings.save(session, settings.Choices(connection_id=connection.id))
    provider = FakeProvider([{"pairs": [
        {"n": 1, "verdict": "same"}, {"n": 9, "verdict": "same"}, {"n": 2, "verdict": "join them"}, "x",
    ]}])
    with patch.object(ai_settings, "build_provider", return_value=provider):
        assert (await match.suggest(session), await match.suggest(session)) == (2, 0)
    assert [question.pair.suggestion for question in await match.waiting(session)] == ["same", "unsure"]
    assert len(await _found(session, "piracanjuba")) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["no_admin", "inactive", "deleted"])
async def test_the_ai_stops_with_its_owner(session, sell, connection, test_user, change):
    await settings.save(session, settings.Choices(connection_id=connection.id))
    assert (await settings.suggester(session)).configured
    if change == "deleted":
        await session.delete(connection)
    else:
        setattr(test_user, "is_superuser" if change == "no_admin" else "is_active", False)
    await session.commit()
    assert not (await settings.suggester(session)).configured


@pytest.mark.asyncio
async def test_an_ai_that_fails_is_told_and_keeps_the_questions(session, sell, connection):
    await sell("costa", CONDENSED[0])
    await sell("cerrado", CONDENSED[1])
    await settings.save(session, settings.Choices(connection_id=connection.id))
    with patch.object(ai_settings, "build_provider", return_value=FakeProvider([], error=LLMAuthError("no"))):
        assert await match.suggest(session) == 0
    assert await settings.ai_error(session) == "provider_auth"
    assert [question.pair.suggestion for question in await match.waiting(session)] == [None]


# --- Offers in doubt ---------------------------------------------------------


@pytest_asyncio.fixture
async def doubt(session, clean_db, monkeypatch):
    """A flyer of Tatico collected today, with one offer the readings did not agree on."""
    from app.services import supermarket_admin_service

    for module in (service, supermarket_admin_service):
        monkeypatch.setattr(module, "today_in", lambda timezone: DAY)
    monkeypatch.setattr(service, "collected", lambda: [supermarkets.SUPERMARKETS["tatico"]])
    flyer = SupermarketFlyer(
        supermarket="tatico", url="https://taticobaratotododia.com.br/wp-content/uploads/1.jpg", group_key="1",
        status="read", tries=0, listed_on=DAY, valid_until=DAY + timedelta(days=2),
    )
    session.add(flyer)
    await session.flush()
    item = SupermarketFlyerItem(
        flyer_id=flyer.id, position=0, name="ARROZ GAROTINH0 5KG", price=Decimal("22.19"),
        other_price=Decimal("22.79"), unit="UN", club=False, sure=False,
    )
    session.add(item)
    await service._note(session, supermarkets.SUPERMARKETS["tatico"], DAY, offers=0)
    await session.commit()
    return item.id


async def _prices(session):
    rows = await session.execute(
        select(SupermarketListing.name, SupermarketPrice.price).join(SupermarketPrice).order_by(SupermarketListing.name)
    )
    return [(name, str(price)) for name, price in rows]


@pytest.mark.asyncio
async def test_an_offer_in_doubt_is_a_price_only_once_confirmed_and_can_be_taken_back(session, doubt):
    await service.save_answered(session)
    assert await _prices(session) == []
    assert await service.answer_flyer_item(session, doubt, use=True, name="ARROZ GAROTINHO 5KG", price=Decimal("22.79"))
    assert not await service.answer_flyer_item(session, doubt, use=False)
    await service.save_answered(session)
    assert await _prices(session) == [("ARROZ GAROTINHO 5KG", "22.79")]
    assert await service.undo_flyer_item(session, doubt)
    await service.save_answered(session)
    assert await _prices(session) == []
    assert (await session.scalars(select(SupermarketProduct))).all() == []


# --- The page's routes -------------------------------------------------------


@pytest.fixture
def queued(monkeypatch):
    asked = []
    monkeypatch.setattr(tasks.settle, "delay", lambda: asked.append(True))
    return asked


@pytest.mark.asyncio
@pytest.mark.parametrize("method, path", [
    ("GET", ""), ("PATCH", ""), ("POST", f"/pairs/{NOBODY}/answer"), ("DELETE", f"/pairs/{NOBODY}/answer"),
    ("POST", f"/offers/{NOBODY}/answer"), ("DELETE", f"/offers/{NOBODY}/answer"),
])
async def test_only_an_admin_gets_in(client, auth_headers, method, path):
    assert (await client.request(method, URL + path, json={})).status_code == 401
    assert (await client.request(method, URL + path, json={}, headers=auth_headers)).status_code == 403


@pytest.mark.asyncio
async def test_the_page_shows_and_answers_what_waits(session, client, admin_auth_headers, doubt, queued):
    state = (await client.get(URL, headers=admin_auth_headers)).json()
    [offer] = state["offers"]
    assert (offer["price"], offer["other_price"], offer["supermarket"]) == ("22.19", "22.79", "Tatico")
    tatico = next(market for market in state["markets"] if market["key"] == "tatico")
    assert (tatico["on"], tatico["today"], tatico["status"], tatico["flyers_read"]) == (True, True, "ok", 1)
    answer = f"{URL}/offers/{doubt}/answer"
    for bad in ({"use": True, "price": "-1"}, {"use": True, "name": "  "}, {"use": True, "unit": "L"}):
        assert (await client.post(answer, json=bad, headers=admin_auth_headers)).status_code == 422
    assert (await client.post(answer, json={"use": False}, headers=admin_auth_headers)).status_code == 204
    assert (await client.post(answer, json={"use": True}, headers=admin_auth_headers)).status_code == 409
    state = (await client.get(URL, headers=admin_auth_headers)).json()
    assert (state["offers"], [entry["answer"] for entry in state["answered"]]) == ([], ["leave_out"])
    assert (await client.delete(answer, headers=admin_auth_headers)).status_code == 204
    assert len((await client.get(URL, headers=admin_auth_headers)).json()["offers"]) == 1
    assert queued == [True]


@pytest.mark.asyncio
async def test_a_pair_is_answered_and_undone_over_http(session, client, admin_auth_headers, sell):
    await sell("costa", CONDENSED[0])
    await sell("cerrado", CONDENSED[1])
    [pair] = (await client.get(URL, headers=admin_auth_headers)).json()["pairs"]
    answer = f"{URL}/pairs/{pair['id']}/answer"
    statuses = [
        (await client.request(method, answer, json={"answer": "same"}, headers=admin_auth_headers)).status_code
        for method in ("POST", "POST", "DELETE", "DELETE")
    ]
    assert statuses == [204, 409, 204, 404]


@pytest.mark.asyncio
async def test_a_supermarket_turned_off_is_not_read(session, client, admin_auth_headers, monkeypatch, clean_db):
    asked = []

    async def read():
        asked.append(True)
        return [Offer("1", "CAFE 500G", Decimal("9.99"), "UN")]

    monkeypatch.setitem(supermarkets.SUPERMARKETS, "cerrado", replace(supermarkets.SUPERMARKETS["cerrado"], read=read))
    for body in ({"markets": {"cerrado": False}}, {"markets": {"cerrado": True}, "collect": False}):
        state = (await client.patch(URL, json=body, headers=admin_auth_headers)).json()
        assert state["markets"][0]["on"] is not body.get("collect", True)
        assert await service.collect(session) == {}
    assert asked == []
    await client.patch(URL, json={"collect": True}, headers=admin_auth_headers)
    assert await service.collect(session) == {"cerrado": "ok"}
    assert (await client.patch(URL, json={"markets": {"x": True}}, headers=admin_auth_headers)).status_code == 404


@pytest.mark.asyncio
async def test_an_admin_picks_only_their_own_connection(session, client, admin_auth_headers, connection, queued, clean_db):
    refused = await client.patch(URL, json={"connection_id": str(connection.id)}, headers=admin_auth_headers)
    assert refused.status_code == 404
    admin = await session.scalar(select(User).where(User.email != (await session.get(User, connection.user_id)).email, User.is_superuser))
    connection.user_id = admin.id
    await session.commit()
    state = (await client.patch(URL, json={"connection_id": str(connection.id)}, headers=admin_auth_headers)).json()
    assert (state["suggester"]["connection_id"], queued) == (str(connection.id), [True])
    # Another change leaves it as it is; null turns it off.
    state = (await client.patch(URL, json={"collect": False}, headers=admin_auth_headers)).json()
    assert state["suggester"]["connection_id"] == str(connection.id)
    state = (await client.patch(URL, json={"connection_id": None}, headers=admin_auth_headers)).json()
    assert state["suggester"]["connection_id"] is None


def test_an_answer_waits_for_a_collection_to_end(monkeypatch):
    again = []
    monkeypatch.setattr(tasks.settle, "apply_async", lambda **options: again.append(options))
    for busy, waited in ((True, 0), (False, 0), (True, tasks._WAITS)):
        async def alone(work, busy=busy):
            return None if busy else True
        monkeypatch.setattr(tasks, "_alone", alone)
        tasks.settle(waited)
    assert again == [{"args": [1], "countdown": 60}]

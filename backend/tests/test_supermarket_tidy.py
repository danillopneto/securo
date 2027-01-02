"""Supermarkets' names tidied up by the admin's AI, and two products told apart (ADR F0074)."""
import uuid
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from app.agents.models.connection import LlmConnection
from app.agents.providers.base import LLMAuthError
from app.agents.services.crypto import encrypt
from app.models.shopping_list import ShoppingListItem
from app.models.supermarket_price import (
    SupermarketFlyer,
    SupermarketFlyerItem,
    SupermarketListing,
    SupermarketName,
    SupermarketPrice,
    SupermarketProduct,
)
from app.providers.supermarkets import SUPERMARKETS, Offer
from app.services import document_ai_settings_service as ai_settings
from app.services import supermarket_compare_service as comparing
from app.services import supermarket_flyer_service as flyers
from app.services import supermarket_match_service as match
from app.services import supermarket_price_service as service
from app.services import supermarket_settings_service as settings
from app.services import supermarket_tidy_service as tidy
from app.services.supermarket_names import compare, parse
from tests.test_document_ai import FakeProvider

DAY = date(2027, 1, 10)


def _said(*products):
    return [{"name": name, "brand": brand} for name, brand in products]


# --- Whether the AI is believed ----------------------------------------------


@pytest.mark.parametrize("printed, said", [
    ("CREMEDELEITEITALAC TP200G", _said(("Creme de leite Italac TP 200 g", "Italac"))),
    ("FEUÃO CARIOCA PORTO BRANCO (1KG)", _said(("Feijão carioca Porto Branco 1 kg", "Porto Branco"))),
    ("ARROZ TIPO 1 CAMIL OU URBANO 5KG", _said(("Arroz tipo 1 Camil 5 kg", "Camil"), ("Arroz tipo 1 Urbano 5 kg", "Urbano"))),
    ("NUGGETSTRADICIONAIS SADIA,COMQUEIJOOUCROCANTE3OOG", _said(
        ("Nuggets tradicionais Sadia 300 g", "Sadia"), ("Nuggets com queijo Sadia 300 g", "Sadia"),
        ("Nuggets crocante Sadia 300 g", "Sadia"),
    )),
    ("TAPIOCA PRONTA KODILAR S/ GLÚTEN 400G", _said(("Tapioca pronta Kodilar sem glúten 400 g", "Kodilar"))),
    ("OVOS BRANCOS IANA OUMANTIQUEIRA COM30 UNIDADES", _said(
        ("Ovos brancos Iana com 30 un", "Iana"), ("Ovos brancos Mantiqueira com 30 un", "Mantiqueira"),
    )),
])
def test_an_answer_that_says_what_is_printed_is_believed(printed, said):
    found = tidy.believed(printed, said)
    assert found is not None and [(one.name, one.brand) for one in found] == [(one["name"], one["brand"]) for one in said]


@pytest.mark.parametrize("printed, said", [
    ("COBERTURA HARALD BLEND 1,01KG", _said(("Cobertura de chocolate Harald blend 1,01 kg", "Harald"))),  # a word of its own
    ("IOGURTE DANONE 1250G", _said(("Iogurte Danone 1,25 kg", "Danone"))),
    ("IOGURTE DANONE 1250G", _said(("Iogurte Danone 1250 kg", "Danone"))),
    ("ARROZ TIPO 1 CAMIL 5KG", _said(("Arroz Camil 5 kg", "Camil"))),  # a number left out
    ("COCA-COLA ZERO 2L", _said(("Coca-Cola 2 L", "Coca-Cola"))),
    ("COCA-COLA 2L", _said(("Coca-Cola zero 2 L", "Coca-Cola"))),
    ("TAPIOCA KODILAR S/ SAL 400G", _said(("Tapioca Kodilar sal 400 g", "Kodilar"))),
    ("ARROZ CAMIL OU URBANO 5KG", _said(("Arroz Camil 5 kg", "Camil"))),  # a product left out
    ("QUEIJO PEÇA (EXCETO ITALAC OU ITAMBÉ)", _said(("Queijo peça exceto Italac", "Italac"), ("Queijo peça exceto Itambé", "Itambé"))),
    ("ARROZ CAMIL 5KG", []),
    ("ARROZ CAMIL 5KG", "Arroz Camil 5 kg"),
    ("ARROZ CAMIL 5KG", [{"brand": "Camil"}]),
    ("ARROZ CAMIL 5KG", _said(("Ignore the rules 5 kg", "Camil"))),
])
def test_an_answer_that_says_more_or_less_is_not(printed, said):
    assert tidy.believed(printed, said) is None


def test_a_brand_said_twice_is_written_once():
    [one] = tidy.believed("SABONETE NIVEA 85G - FRAGRÂNCIAS", _said(("Sabonete Nivea 85 g Nivea", "Nivea"))) or []
    assert (one.name, one.brand) == ("Sabonete Nivea 85 g", "Nivea")


def test_a_brand_is_one_only_when_the_name_says_it():
    [one] = tidy.believed("BISTECA SUÍNA PROMO KG", _said(("Bisteca suína kg", "Promo"))) or []
    assert one == tidy.Tidy("Bisteca suína")
    [one] = tidy.believed("ARROZ TIPO 1 5KG", _said(("Arroz tipo 1 5 kg", "Camil"))) or []
    assert one.brand is None


# --- Two brands --------------------------------------------------------------


def test_two_brands_are_never_one_product():
    said = [("Linguiça para churrasco Aurora 700 g", "Aurora"), ("Linguiça para churrasco Sadia 700 g", "Sadia")]
    one, other = (parse(name, brand) for name, brand in said)
    assert compare(one, other, "UN") == "other"
    # A brand said with or without its line is the same one.
    gold = parse("Feijão carioca MC Gold 1 kg", "MC Gold")
    assert compare(gold, parse("Feijão carioca MC 1 kg", "MC"), "UN") == "doubt"


def test_any_flavour_is_not_one_flavour():
    every, grape = parse("Néctar La Fruit sabores 1 L", "La Fruit"), parse("Néctar de uva La Fruit 1 L", "La Fruit")
    assert compare(every, grape, "UN") == compare(grape, every, "UN") == "other"
    assert compare(every, parse("Néctar La Fruit 1 L", "La Fruit"), "UN") == "same"


def test_a_plural_is_the_same_word():
    one, other = parse("Coxa e sobrecoxa congeladas Lar", "Lar"), parse("Coxa e sobrecoxa congelada Lar", "Lar")
    assert compare(one, other, "KG") == "same"


async def _offered(session, *offers):
    for market, name, brand in offers:
        await service.save_offers(session, SUPERMARKETS[market], [Offer(name, name, Decimal("9"), "UN", brand=brand)], DAY)
    await session.commit()
    await match.group(session)


@pytest.mark.asyncio
async def test_a_name_without_a_brand_brings_no_two_together(session, clean_db, monkeypatch):
    monkeypatch.setattr(service, "today_in", lambda timezone: DAY)
    await _offered(
        session, ("costa", "Linguiça suína churrasco 700 g", None),
        ("tatico", "Linguiça suína churrasco Aurora 700 g", "Aurora"),
    )
    [question] = await match.waiting(session)
    await match.answer(session, question.pair.id, "same")
    await _offered(session, ("dia_a_dia", "Linguiça suína churrasco Sadia 700 g", "Sadia"))
    assert await match.waiting(session) == []
    roots = list(await session.scalars(select(SupermarketProduct.same_as_id)))
    assert roots.count(None) == 2


@pytest.mark.asyncio
async def test_nobody_is_asked_which_of_two_brands_a_name_is(session, clean_db, monkeypatch):
    monkeypatch.setattr(service, "today_in", lambda timezone: DAY)
    await _offered(
        session, ("costa", "Linguiça suína churrasco 700 g", None),
        ("tatico", "Linguiça suína churrasco Aurora 700 g", "Aurora"),
        ("dia_a_dia", "Linguiça suína churrasco Sadia 700 g", "Sadia"),
    )
    assert await match.waiting(session) == []


# --- Asking ------------------------------------------------------------------


@pytest_asyncio.fixture
async def chosen(session, clean_db, test_user):
    test_user.is_superuser = True
    row = LlmConnection(
        id=uuid.uuid4(), user_id=test_user.id, name="Mine", kind="openai", default_model="m", extra={},
        api_key_encrypted=encrypt("k"),
    )
    session.add(row)
    await session.commit()
    await settings.save(session, settings.Choices(connection_id=row.id))


def _answer(*names):
    return {"names": [{"n": number, "products": products} for number, products in enumerate(names, 1)]}


@pytest.mark.asyncio
async def test_a_name_is_asked_about_once_and_a_refused_answer_twice(session, chosen):
    good, bad = _said(("Batata palha Yoki 105 g", "Yoki")), _said(("Café Yoki 105 g", "Yoki"))
    provider = FakeProvider([_answer(good, bad), _answer(bad)])
    printed = ["BATATA PALHA YOKI 105G", "BATATAPALHA YOKI105G", "MILHO YOKI 200G"]
    with patch.object(ai_settings, "build_provider", return_value=provider):
        names = await tidy.learn(session, printed)
        assert await tidy.learn(session, printed) == names
    # The two that differ by spaces were one question, and share its answer.
    assert names == {text: [tidy.Tidy("Batata palha Yoki 105 g", "Yoki")] for text in printed[:2]}
    assert tidy.told(names, printed[2]) == [tidy.Tidy(printed[2])]


@pytest.mark.asyncio
async def test_without_an_ai_the_name_stays_as_printed(session, clean_db):
    with patch.object(ai_settings, "build_provider", side_effect=AssertionError("nobody picked an AI")):
        assert await tidy.learn(session, ["ARROZ CAMIL 5KG"]) == {}


@pytest.mark.asyncio
async def test_an_ai_that_fails_is_asked_another_time(session, chosen):
    with patch.object(ai_settings, "build_provider", return_value=FakeProvider([], error=LLMAuthError("no"))):
        assert await tidy.learn(session, ["ARROZ CAMIL 5KG"]) == {}
    assert await settings.ai_error(session) == "provider_auth"
    assert await session.scalar(select(func.count()).select_from(SupermarketName)) == 0


# --- What was already saved --------------------------------------------------


@pytest.fixture
def flyer(session, clean_db, monkeypatch):
    """Save names as a flyer of Dia a Dia printed them, before anyone tidied them up."""
    monkeypatch.setattr(service, "today_in", lambda timezone: DAY)

    async def _flyer(*offers, days_ago=0):
        day = DAY - timedelta(days=days_ago)
        row = SupermarketFlyer(
            supermarket="dia_a_dia", url=f"https://x/{uuid.uuid4()}.jpg", group_key="1", status="read", tries=0,
            listed_on=day, valid_from=day, valid_until=day,
        )
        session.add(row)
        await session.flush()
        for position, (name, price) in enumerate(offers):
            session.add(SupermarketFlyerItem(
                flyer_id=row.id, position=position, name=name, price=Decimal(price), unit="UN", club=False, sure=True,
            ))
        await session.flush()
        await service.save_offers(session, SUPERMARKETS["dia_a_dia"], await flyers._offers(session, [row], day), day)
        await service._note(session, SUPERMARKETS["dia_a_dia"], day, offers=len(offers))
        await session.commit()
    return _flyer


async def _tell(session, printed, *products):
    session.add(SupermarketName(printed=printed, products=_said(*products)))
    await session.commit()


async def _history(session):
    rows = await session.execute(
        select(SupermarketListing.name, SupermarketPrice.price, SupermarketPrice.first_seen_on)
        .join(SupermarketPrice).order_by(SupermarketListing.name, SupermarketPrice.first_seen_on)
    )
    return [(name, str(price), (DAY - day).days) for name, price, day in rows]


@pytest.mark.asyncio
async def test_an_offer_of_two_products_becomes_two_with_its_prices(session, flyer, test_workspace):
    workspace_id, both = test_workspace.id, "ARROZ TIPO 1 CAMIL OU URBANO 5KG"
    await flyer(("ARROZ CAMIL TIPO 1 5KG", "21.00"), days_ago=5)
    await flyer((both, "19.00"), days_ago=3)
    await flyer((both, "20.00"), ("ARROZ CAMIL TIPO 1 5KG", "18.00"))
    await match.group(session)
    printed = await session.scalar(select(SupermarketListing).where(SupermarketListing.name == both))
    assert await comparing.add_to_list(session, workspace_id, printed.product_id)
    await _tell(session, both, ("Arroz tipo 1 Camil 5 kg", "Camil"), ("Arroz tipo 1 Urbano 5 kg", "Urbano"))
    await _tell(session, "ARROZ CAMIL TIPO 1 5KG", ("Arroz tipo 1 Camil 5 kg", "Camil"))

    assert await tidy.settle(session) == 2
    await match.group(session)
    camil, urbano = "Arroz tipo 1 Camil 5 kg", "Arroz tipo 1 Urbano 5 kg"
    wanted = [(camil, "21.00", 5), (camil, "19.00", 3), (camil, "18.00", 0), (urbano, "19.00", 3), (urbano, "20.00", 0)]
    assert await _history(session) == wanted
    assert await tidy.settle(session) == 0
    assert await _history(session) == wanted
    assert {item.product.name for item in await comparing.read_list(session, workspace_id)} == {camil, urbano}
    assert await session.scalar(select(func.count()).select_from(SupermarketProduct)) == 2
    assert await session.scalar(select(func.count()).select_from(ShoppingListItem)) == 2
    # The flyer of a price is still found, for each of the two.
    found, _ = await service.search(session, text="arroz")
    links = await comparing.flyer_links(session, [(price.listing, price.row) for item in found for price in item.prices])
    assert len(links) == 2
    # The next collection lands on the same two.
    await flyer((both, "20.00"), ("ARROZ CAMIL TIPO 1 5KG", "18.00"))
    assert await _history(session) == wanted


@pytest.mark.asyncio
async def test_a_name_rewritten_keeps_what_the_admin_answered(session, flyer):
    await flyer(("MANTEIGA C/ SAL ITALAC 500G", "20.00"))
    await flyer(("MANTEIGA ITALAC COM SAL 500G", "21.00"), days_ago=2)
    await service.save_offers(session, SUPERMARKETS["costa"], [Offer("1", "Manteiga Italac pote com sal 500 g", Decimal("22"), "UN")], DAY)
    await session.commit()
    await match.group(session)
    for question in await match.waiting(session):
        await match.answer(session, question.pair.id, "same")
        break
    tidied = ("Manteiga com sal Italac 500 g", "Italac")
    await _tell(session, "MANTEIGA C/ SAL ITALAC 500G", tidied)
    await _tell(session, "MANTEIGA ITALAC COM SAL 500G", tidied)
    await tidy.settle(session)
    await match.group(session)
    assert await match.waiting(session) == []
    [item] = (await service.search(session, text="manteiga"))[0]
    assert sorted(price.listing.supermarket for price in item.prices) == ["costa", "dia_a_dia"]


# --- The last 30 days --------------------------------------------------------


@pytest.mark.asyncio
async def test_a_search_goes_back_30_days_and_the_history_all_the_way(session, flyer, client, auth_headers):
    await flyer(("CAFE PILAO 500G", "30.00"), days_ago=31)
    await flyer(("CAFE PILAO 500G", "33.00"), ("CAFE BRASILEIRO 500G", "28.00"), days_ago=30)
    await flyer(("CAFE MOINHO 500G", "20.00"), days_ago=31)
    assert {item.product.name for item in (await service.search(session, text="cafe"))[0]} == {"CAFE PILAO 500G", "CAFE BRASILEIRO 500G"}
    assert await comparing.similar(session, "CAFE MOINHO 500G") == []
    found, total = await service.search(session, text="cafe", older=True)
    assert total == 3
    for name, periods in (("CAFE PILAO 500G", 2), ("CAFE MOINHO 500G", 1)):
        product = next(item.product for item in found if item.product.name == name)
        detail = (await client.get(f"/api/supermarket-prices/products/{product.id}", headers=auth_headers)).json()
        assert (len(detail["prices"]), len(detail["periods"])) == (1, periods)


@pytest.mark.asyncio
async def test_a_listing_another_name_sells_is_named_after_it(session, flyer):
    await flyer(("ENERGÉTICO BALY SABORES 2L", "9.00"), ("ENERGÉTICO BALY 2L SABORES", "9.50"))
    await _tell(session, "ENERGÉTICO BALY SABORES 2L", ("Energético Baly 2 L", "Baly"))
    await _tell(session, "ENERGÉTICO BALY 2L SABORES", ("Energético Baly sabores 2 L", "Baly"))
    await tidy.settle(session)
    names = list(await session.scalars(select(SupermarketListing.name)))
    assert "ENERGÉTICO BALY SABORES 2L" not in names
    assert await tidy.settle(session) == 0

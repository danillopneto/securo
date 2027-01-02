"""Supermarket prices in "Comparar preços", and the shopping list (ADR F0072)."""
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
import pytest_asyncio

from app.core.app_clock import today_in
from app.models.purchase_item import PurchaseItem
from app.models.supermarket_price import SupermarketFlyer, SupermarketFlyerItem, SupermarketProductPair
from app.models.transaction import Transaction
from app.models.workspace import Workspace
from app.providers.supermarkets import SUPERMARKETS, Offer
from app.services import supermarket_match_service
from app.services import supermarket_price_service as prices
from app.services.purchase_item_search import normalize_text

URL = "/api/supermarket-prices"
TODAY = today_in(SUPERMARKETS["costa"].timezone)


@pytest_asyncio.fixture
async def sold(session, clean_db, monkeypatch):
    """A supermarket offers a product: today, or from some days ago until then."""
    # As where there is OCR to read flyers.
    monkeypatch.setattr(prices, "collected", lambda: list(SUPERMARKETS.values()))

    async def _sold(market, name, price, *, unit="UN", until=0, days_ago=0, normal=None):
        day = TODAY - timedelta(days=days_ago)
        key = prices.supermarket_flyer_service._name_key(name, unit)
        await prices.save_offers(session, SUPERMARKETS[market], [Offer(
            key, name, Decimal(price), unit, normal_price=normal and Decimal(normal), valid_until=day + timedelta(days=until),
        )], day)
        await prices._note(session, SUPERMARKETS[market], day, offers=1)
        await session.commit()
        [product] = [item for item in (await prices.search(session, text=name))[0] if item.product.name == name]
        return product.product.id
    return _sold


@pytest_asyncio.fixture
async def bought(session, test_account, test_workspace, test_user):
    async def _bought(line, amount, *, quantity="1", unit="UN", days_ago=10, workspace_id=None, kind="debit"):
        row = Transaction(
            id=uuid.uuid4(), user_id=test_user.id, workspace_id=workspace_id or test_workspace.id, account_id=test_account.id,
            description="MERCADO", amount=Decimal(amount), date=date.today() - timedelta(days=days_ago), type=kind,
            source="manual", currency="BRL",
        )
        session.add(row)
        await session.flush()
        session.add(PurchaseItem(
            workspace_id=row.workspace_id, transaction_id=row.id, position=0, description=line,
            search_key=normalize_text(line), quantity=Decimal(quantity), unit=unit, amount=Decimal(amount),
        ))
        await session.commit()
    return _bought


async def _get(client, headers, path="", **params):
    response = await client.get(f"{URL}{path}", headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.asyncio
async def test_a_search_puts_the_lowest_by_the_kilo_first_and_ended_offers_last(client, auth_headers, sold):
    await sold("costa", "ARROZ BOM 5KG", "25.00")
    await sold("costa", "ARROZ CARO 1KG", "9.00")
    await sold("costa", "BOLINHO DE ARROZ 100G", "1.00")
    await sold("dia_a_dia", "ARROZ VELHO 5KG", "10.00", days_ago=20)
    found = await _get(client, auth_headers, "/search", q="arroz")
    assert [(p["name"], p["prices"][0]["per_measure"], p["prices"][0]["current"]) for p in found["products"]] == [
        ("ARROZ BOM 5KG", "5.00", True), ("ARROZ CARO 1KG", "9.00", True), ("BOLINHO DE ARROZ 100G", "10.00", True),
        ("ARROZ VELHO 5KG", "2.00", False),
    ]
    assert found["total"] == 4


@pytest.mark.asyncio
@pytest.mark.parametrize("name, unit, expected", [
    ("ALHO KG", "KG", (Decimal("12.00"), "kg")), ("CERVEJA 12X350ML", "UN", (Decimal("2.86"), "L")),
    ("SABAO 1KG OU 500G", "UN", None), ("KIT SHAMPOO 200ML + CONDICIONADOR", "UN", None), ("PANETONE", "UN", None),
])
async def test_the_price_of_a_kilo_is_only_said_when_the_name_leaves_no_doubt(session, sold, name, unit, expected):
    await sold("costa", name, "12.00", unit=unit)
    [found], _ = await prices.search(session, text=name)
    assert found.prices[0].per_measure == expected


@pytest.mark.asyncio
async def test_the_first_page_lists_what_ends_today_by_discount(client, auth_headers, sold):
    await sold("costa", "CAFE BOM 500G", "20.00", normal="40.00")
    await sold("costa", "FEIJAO BOM 1KG", "5.00", normal="6.00")
    await sold("costa", "OLEO BOM 900ML", "6.00", until=2)
    page = await _get(client, auth_headers)
    assert [item["name"] for item in page["ending_today"]] == ["CAFE BOM 500G", "FEIJAO BOM 1KG"]
    assert page["ending_total"] == 2
    costa = next(market for market in page["markets"] if market["key"] == "costa")
    assert (costa["name"], costa["collected_today"]) == ("Costa Atacadão", True)


@pytest.mark.asyncio
async def test_a_name_from_a_photo_finds_the_product_and_never_another_size(client, auth_headers, sold):
    await sold("costa", "CAFÉ MOINHO FINO 500G VARIOS", "23.99")
    await sold("dia_a_dia", "CAFE TORRADO MOINHO FINO TRADICIONAL 500G", "29.99")
    await sold("costa", "CAFÉ MOINHO FINO 250G", "13.00")
    await sold("costa", "COADOR DE CAFÉ MOINHO FINO", "5.00")
    found = await _get(client, auth_headers, "/similar", q="Café Moinho Fino Tradicional 500 g")
    assert [(item["name"], item["exact"]) for item in found] == [
        ("CAFE TORRADO MOINHO FINO TRADICIONAL 500G", True), ("CAFÉ MOINHO FINO 500G VARIOS", False),
    ]
    assert await _get(client, auth_headers, "/similar", q="500 g") == []


@pytest.mark.asyncio
async def test_a_price_links_to_the_flyer_of_its_days(session, client, auth_headers, sold):
    def flyer(address, price, days_ago, *, sure=True, answer=None):
        day = TODAY - timedelta(days=days_ago)
        row = SupermarketFlyer(
            id=uuid.uuid4(), supermarket="costa", url=f"https://costaatacadao.com.br/{address}.png", group_key=address,
            status="read", valid_from=day, valid_until=day, listed_on=day,
        )
        session.add(row)
        session.add(SupermarketFlyerItem(
            flyer_id=row.id, position=0, name="Alho roxo, kg", price=Decimal(price), unit="KG", sure=sure, answer=answer,
        ))

    await sold("costa", "ALHO ROXO KG", "16.90", unit="KG", days_ago=30)
    product = await sold("costa", "ALHO ROXO KG", "12.90", unit="KG")
    flyer("then", "16.90", 30)
    flyer("doubt", "12.90", 0, sure=False)
    flyer("long-ago", "12.90", 90)
    await session.commit()
    told = await _get(client, auth_headers, f"/products/{product}")
    assert [(p["price"], p["flyer_url"]) for p in told["periods"]] == [
        ("16.90", "https://costaatacadao.com.br/then.png"), ("12.90", None),
    ]
    flyer("today", "12.90", 0)
    await session.commit()
    told = await _get(client, auth_headers, f"/products/{product}")
    assert told["prices"][0]["flyer_url"] == "https://costaatacadao.com.br/today.png"


@pytest.mark.asyncio
async def test_what_was_paid_is_this_workspaces_and_of_this_product(
    session, client, auth_headers, sold, bought, test_user
):
    other = Workspace(id=uuid.uuid4(), name="Other", created_by_user_id=test_user.id)
    session.add(other)
    await session.commit()
    product = await sold("costa", "CAFÉ MOINHO FINO 500G VARIOS", "23.99")
    await bought("CAFE MOINHO FINO 500G", "51.00", quantity="2", days_ago=10)
    await bought("CAFE MOINHO FINO 500G", "24.00", days_ago=40)
    await bought("CAFE MOINHO FINO 250G", "13.00")
    await bought("CAFE MOINHO FINO 500G", "9.00", workspace_id=other.id)
    await bought("CAFE MOINHO FINO 500G", "9.00", kind="credit")
    await bought("CAFE MOINHO FINO 500G", "9.00", unit="KG")
    told = await _get(client, auth_headers, f"/products/{product}")
    assert [(one["price"], one["shop"]) for one in told["paid"]] == [("24.00", "MERCADO"), ("25.50", "MERCADO")]


@pytest.mark.asyncio
async def test_the_list_is_the_workspaces_and_follows_products_found_to_be_one(
    session, client, auth_headers, sold
):
    one = await sold("costa", "OLEO VILA VELHA 900ML", "6.29")
    other = await sold("dia_a_dia", "OLEO DE SOJA VILA VELHA 900ML", "7.69")
    for product in (one, other, other):
        assert (await client.put(f"{URL}/list/{product}", headers=auth_headers)).status_code == 204
    assert [item["id"] for item in await _get(client, auth_headers, "/list")] == [str(one), str(other)]
    assert (await _get(client, auth_headers, f"/products/{one}"))["listed"] is True

    low, high = sorted((one, other))
    session.add(SupermarketProductPair(one_id=low, other_id=high, answer=None))
    await session.commit()
    [pair] = (await session.scalars(prices.select(SupermarketProductPair))).all()
    await supermarket_match_service.answer(session, pair.id, "same")
    [item] = await _get(client, auth_headers, "/list")
    assert {price["market"] for price in item["prices"]} == {"costa", "dia_a_dia"}
    # Taken out by either of its ids, both rows go.
    assert (await client.delete(f"{URL}/list/{other}", headers=auth_headers)).status_code == 204
    assert await _get(client, auth_headers, "/list") == []


@pytest.mark.asyncio
async def test_a_viewer_reads_the_list_and_does_not_change_it(client, viewer_auth_headers, sold):
    product = await sold("costa", "OLEO VILA VELHA 900ML", "6.29")
    assert await _get(client, viewer_auth_headers, "/list") == []
    assert (await client.put(f"{URL}/list/{product}", headers=viewer_auth_headers)).status_code == 403


@pytest.mark.asyncio
async def test_a_product_that_does_not_exist_is_not_found(client, auth_headers, clean_db):
    gone = uuid.uuid4()
    assert (await client.get(f"{URL}/products/{gone}", headers=auth_headers)).status_code == 404
    assert (await client.put(f"{URL}/list/{gone}", headers=auth_headers)).status_code == 404
    assert (await client.get(URL)).status_code == 401


@pytest.mark.asyncio
async def test_suggestions_are_what_is_bought_often_and_on_offer_today(client, auth_headers, sold, bought):
    coffee = await sold("costa", "CAFÉ MOINHO FINO 500G VARIOS", "23.99")
    garlic = await sold("costa", "ALHO ROXO KG", "16.90", unit="KG")
    await sold("costa", "FEIJAO CARIOCA MC 1KG", "6.49", days_ago=9)
    for days_ago in (5, 15):
        await bought("CAFE MOINHO FINO 500G", "24.00", days_ago=days_ago)
    await bought("ALHO ROXO KG", "8.00", quantity="0.5", unit="KG")
    await bought("FEIJAO CARIOCA MC 1KG", "7.00")
    found = await _get(client, auth_headers, "/list/suggestions")
    assert [item["id"] for item in found] == [str(coffee), str(garlic)]
    await client.put(f"{URL}/list/{coffee}", headers=auth_headers)
    assert [item["id"] for item in await _get(client, auth_headers, "/list/suggestions")] == [str(garlic)]

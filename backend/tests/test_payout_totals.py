"""What each holding paid, next to its profit (ADR F0014). Every name and amount is made up."""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.core.app_clock import app_today
from app.models.asset import Asset
from app.models.fx_rate import FxRate
from app.models.payout import Payout
from app.models.user import User

PAID_ON = app_today() - timedelta(days=3)


@pytest.fixture(autouse=True)
def no_quotes(monkeypatch):
    class Quotes:
        async def get_latest_closes(self, symbols):
            return {symbol: None for symbol in symbols}

    monkeypatch.setattr(
        "app.services.stock_market_service.get_market_price_provider", lambda: Quotes()
    )


@pytest.fixture
def add(session, test_user, test_workspace):
    async def asset(ticker, units="10", **fields) -> str:
        row = Asset(**{
            "id": uuid.uuid4(), "workspace_id": test_workspace.id, "user_id": test_user.id,
            "name": ticker or "Holding", "ticker": ticker, "type": "stock", "currency": "BRL",
            "units": Decimal(units) if units else None, "valuation_method": "market_price",
            "purchase_price": Decimal("100"), "last_price": Decimal("12"), **fields,
        })
        session.add(row)
        await session.commit()
        return str(row.id)

    return asset


@pytest.fixture
def paid(session, test_user, test_workspace):
    async def payout(code, amount, **fields) -> None:
        session.add(Payout(**{
            "id": uuid.uuid4(), "workspace_id": test_workspace.id, "user_id": test_user.id,
            "date": PAID_ON, "kind": "dividend", "code": code, "name": code,
            "amount": Decimal(amount), "tax": Decimal("0"), "currency": "BRL", "source": "b3",
            **fields,
        }))
        await session.commit()

    return payout


async def read(client, headers, page="stock-market") -> dict[str, tuple]:
    response = await client.get(f"/api/{page}", headers=headers)
    assert response.status_code == 200, response.text
    return {
        row["asset_id"]: (row["payouts"], row["payouts_primary"])
        for row in response.json()["positions"]
    }


@pytest.mark.parametrize("page", ["stock-market", "investments"])
async def test_both_pages_add_up_what_each_holding_paid(client, auth_headers, add, paid, page):
    paying, silent = await add("AAAA3.SA"), await add("BBBB3.SA")
    await paid("AAAA3", "10.00")
    await paid("AAAA3", "5.50", date=PAID_ON - timedelta(days=900))
    await paid("AAAA3", "-1.00")
    await paid("AAAA3", "99.00", is_dismissed=True)

    assert await read(client, auth_headers, page) == {
        paying: ("14.50", "14.50"), silent: ("0.00", "0.00"),
    }


async def test_one_ticker_at_two_brokers_is_split_by_units(client, auth_headers, add, paid):
    large, small = await add("AAAA3.SA", "30"), await add("AAAA3.SA", "10")
    # Sold before the payment, so it is not a third broker.
    await add("AAAA3.SA", "40", sell_date=PAID_ON)
    await paid("AAAA3", "100.00")

    assert await read(client, auth_headers) == {
        large: ("75.00", "75.00"), small: ("25.00", "25.00"),
    }


async def test_titles_with_no_units_share_evenly(client, auth_headers, add, paid):
    fields = {"name": "TESOURO 2032", "type": "investment", "valuation_method": "manual"}
    first, second = await add(None, None, **fields), await add(None, "7", **fields)
    await paid("Tesouro 2032", "30.00", kind="interest")

    rows = await read(client, auth_headers, "investments")
    assert rows == {first: ("15.00", "15.00"), second: ("15.00", "15.00")}


async def test_a_payout_typed_for_one_asset_is_not_split(client, auth_headers, add, paid):
    chosen, other = await add("AAAA3.SA"), await add("AAAA3.SA")
    await paid("AAAA3", "8.00", asset_id=uuid.UUID(chosen), source="manual")

    rows = await read(client, auth_headers)
    assert rows[chosen][0] == "8.00" and rows[other][0] == "0.00"


async def test_a_dollar_payout_uses_the_days_rate_or_stays_unknown(
    client, session, auth_headers, add, paid
):
    stock = await add("VVV", currency="USD")
    await paid("VVV", "10.00", currency="USD")
    assert await read(client, auth_headers) == {stock: ("10.00", None)}

    session.add(FxRate(
        id=uuid.uuid4(), base_currency="USD", quote_currency="BRL", date=PAID_ON,
        rate=Decimal("5"), source="test",
    ))
    await session.commit()
    assert await read(client, auth_headers) == {stock: ("10.00", "50.00")}


async def test_another_persons_and_another_workspaces_payouts_stay_out(
    client, session, auth_headers, add, paid
):
    stock = await add("AAAA3.SA")
    other = User(
        id=uuid.uuid4(), email="other@example.com", hashed_password="x", is_active=True,
    )
    session.add(other)
    await session.commit()
    await paid("AAAA3", "10.00", user_id=other.id)
    await paid("AAAA3", "10.00", workspace_id=uuid.uuid4())

    assert await read(client, auth_headers) == {stock: ("0.00", "0.00")}


async def _periods(client, headers) -> dict[str, tuple]:
    response = await client.get("/api/stock-market", headers=headers)
    assert response.status_code == 200, response.text
    return {
        row["asset_id"]: tuple(row[f"{p}_payouts_primary"] for p in ("week", "month", "year"))
        for row in response.json()["positions"]
    }


@pytest.fixture
def tuesday(monkeypatch):
    monkeypatch.setattr(
        "app.services.payout_totals_service.app_today", lambda: date(2026, 12, 22)
    )


async def test_the_stock_market_page_has_what_was_paid_this_week_month_and_year(
    client, auth_headers, add, paid, tuesday
):
    paying, silent = await add("AAAA3.SA"), await add("BBBB3.SA")
    for amount, day in (
        ("1.00", date(2026, 12, 21)),  # Monday: the week's first day.
        ("2.00", date(2026, 12, 20)),
        ("4.00", date(2026, 12, 1)),
        ("8.00", date(2026, 11, 30)),
        ("16.00", date(2026, 1, 1)),
        ("32.00", date(2025, 12, 31)),
        ("64.00", date(2026, 12, 23)),  # Not paid yet.
    ):
        await paid("AAAA3", amount, date=day)

    assert await _periods(client, auth_headers) == {
        paying: ("1.00", "7.00", "31.00"), silent: ("0.00",) * 3,
    }


async def test_a_period_is_unknown_only_when_its_own_payout_has_no_rate(
    client, auth_headers, add, paid, tuesday
):
    stock = await add("VVV", currency="USD")
    await paid("VVV", "10.00", currency="USD", date=date(2026, 12, 2))

    assert await _periods(client, auth_headers) == {stock: ("0.00", None, None)}

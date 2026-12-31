"""What each holding pays (ADR F0013). Every name and amount here is made up."""

import uuid
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

import pandas as pd
import pytest

from app.core.app_clock import app_today
from app.models.asset import Asset
from app.models.asset_group import AssetGroup
from app.models.collection import Collection
from app.models.fx_rate import FxRate
from app.models.payout import Payout
from app.providers import market_data_guard, market_dividends
from app.providers.market_dividends import Dividend, get_dividends
from app.providers.market_price import LatestClose
from app.services import payout_assets_service
from app.services.payout_assets_service import monthly_dividend

TODAY = app_today()


def days_ago(*days: int, amount: str = "1") -> list[Dividend]:
    return [Dividend(TODAY - timedelta(days=d), Decimal(amount)) for d in days]


@pytest.fixture
def market(monkeypatch):
    """Quotes and dividends by symbol; a symbol in neither was not answered."""
    fake = SimpleNamespace(prices={}, dividends={}, asked=[])

    class Quotes:
        async def get_latest_closes(self, symbols):
            return {
                s: LatestClose(Decimal(fake.prices[s]), TODAY) if s in fake.prices else None
                for s in symbols
            }

    async def dividends(symbols):
        fake.asked.append(sorted(symbols))
        return {s: fake.dividends[s] for s in symbols if s in fake.dividends}

    monkeypatch.setattr(
        "app.services.stock_market_service.get_market_price_provider", lambda: Quotes()
    )
    monkeypatch.setattr(payout_assets_service, "get_dividends", dividends)
    return fake


@pytest.fixture
def add(session, test_user, test_workspace):
    async def asset(**fields) -> Asset:
        row = Asset(**{
            "id": uuid.uuid4(), "workspace_id": test_workspace.id, "user_id": test_user.id,
            "name": "Fund", "type": "reit", "currency": "BRL", "units": Decimal("10"),
            "valuation_method": "market_price", "purchase_price": Decimal("1000"), **fields,
        })
        session.add(row)
        await session.commit()
        return row

    return asset


@pytest.fixture
def paid(session, test_user, test_workspace):
    async def payout(code: str, amount: str, **fields) -> Payout:
        row = Payout(**{
            "id": uuid.uuid4(), "workspace_id": test_workspace.id, "user_id": test_user.id,
            "date": TODAY - timedelta(days=3), "kind": "yield", "code": code, "name": code,
            "amount": Decimal(amount), "tax": Decimal("0"), "currency": "BRL", "source": "b3",
            **fields,
        })
        session.add(row)
        await session.commit()
        return row

    return payout


async def read(client, headers, **params) -> list[dict]:
    response = await client.get("/api/payouts/assets", headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()["items"]


# --- A month's dividend -------------------------------------------------------


def test_a_monthly_fund_is_read_by_its_last_dividend():
    dividends = [*days_ago(70, 40, amount="2"), *days_ago(10, amount="1.5")]
    assert monthly_dividend(dividends, True, TODAY) == (Decimal("1.5"), True)


@pytest.mark.parametrize(
    "dividends, is_fund, expected",
    [
        # Quarterly, whatever it is: a quarter's dividend is not a month's.
        (days_ago(280, 190, 100, 10, amount="3"), True, "1"),
        # Monthly, but not a fund.
        (days_ago(40, 10, amount="6"), False, "1"),
        # A fund that stopped paying.
        (days_ago(130, 100, amount="6"), True, "1"),
        # Over a year ago is out.
        (days_ago(380, 10, amount="6"), False, "0.5"),
        ([], True, "0"),
    ],
)
def test_the_rest_is_the_years_average(dividends, is_fund, expected):
    assert monthly_dividend(dividends, is_fund, TODAY) == (Decimal(expected), False)


# --- The rows -----------------------------------------------------------------


async def test_a_funds_yields_and_income(client, auth_headers, add, paid, market):
    await add(ticker="ABCD11.SA")
    newest = await paid("ABCD11", "30.00")
    oldest = await paid("ABCD11", "20.00", date=TODAY - timedelta(days=700))
    await paid("OTHER11", "1")
    market.prices["ABCD11.SA"] = "80"
    market.dividends["ABCD11.SA"] = days_ago(40, 10)
    [row] = await read(client, auth_headers)
    assert row["code"] == "ABCD11" and row["is_monthly"] is True
    assert row["payout_ids"] == [str(newest.id), str(oldest.id)]
    assert row["last_ex_date"] == (TODAY - timedelta(days=10)).isoformat()
    numbers = {
        key: Decimal(row[key])
        for key in (
            "average_price", "monthly_income", "monthly_income_primary", "yield_on_cost_pct",
            "yield_pct", "yield_12m_pct", "received",
        )
    }
    assert numbers == {
        "average_price": 100, "monthly_income": 10, "monthly_income_primary": 10,
        # 1 over 100 paid, 1 over 80 today, 2 in the year over 80.
        "yield_on_cost_pct": 1, "yield_pct": Decimal("1.25"), "yield_12m_pct": Decimal("2.5"),
        # Everything it ever paid.
        "received": 50,
    }


async def test_no_answer_is_unknown_and_paying_nothing_is_left_out(
    client, auth_headers, add, paid, market
):
    await add(ticker="NOPE11.SA", purchase_price=None)
    await add(ticker="ZERO11.SA")
    await add(ticker="PAST11.SA")
    await paid("PAST11", "5")
    market.prices = {"NOPE11.SA": "80", "ZERO11.SA": "80", "PAST11.SA": "80"}
    market.dividends = {"ZERO11.SA": [], "PAST11.SA": []}
    rows = {row["code"]: row for row in await read(client, auth_headers)}
    assert set(rows) == {"NOPE11", "PAST11"}
    unknown = rows["NOPE11"]
    assert unknown["last_dividend"] is None and unknown["monthly_income"] is None
    assert unknown["yield_12m_pct"] is None
    assert unknown["yield_on_cost_pct"] is None
    assert Decimal(rows["PAST11"]["monthly_income"]) == 0


async def test_two_wallets_are_one_row_and_the_payouts_count_once(
    client, auth_headers, add, paid, market
):
    await add(ticker="ABCD11.SA", units=Decimal("10"), purchase_price=Decimal("1000"))
    await add(ticker="ABCD11.SA", units=Decimal("30"), purchase_price=Decimal("2000"))
    await paid("ABCD11", "7")
    market.prices["ABCD11.SA"] = "100"
    market.dividends["ABCD11.SA"] = days_ago(40, 10)
    [row] = await read(client, auth_headers)
    assert Decimal(row["units"]) == 40 and Decimal(row["average_price"]) == 75
    assert Decimal(row["received"]) == 7 and Decimal(row["monthly_income"]) == 40
    assert row["wallets"] == []


async def test_a_bond_has_only_what_it_paid(client, auth_headers, add, paid, market):
    await add(
        name="CDB Bank", type="investment", units=None, valuation_method="manual",
        external_metadata={"code": "CDB123", "type": "FIXED_INCOME"},
    )
    await paid("CDB123", "9", kind="interest", name="CDB - CDB123 - BANK")
    [row] = await read(client, auth_headers)
    assert (row["asset_class"], row["code"]) == ("fixed_income", "CDB123")
    assert Decimal(row["received"]) == 9 and row["before_tax"] is True
    assert row["units"] is None and row["monthly_income"] is None
    assert market.asked == [[]]


async def test_a_foreign_holding_is_converted(
    client, session, auth_headers, test_user, add, paid, market
):
    test_user.preferences = {**(test_user.preferences or {}), "currency_display": "BRL"}
    for day in (TODAY, TODAY - timedelta(days=3)):
        session.add(FxRate(
            base_currency="USD", quote_currency="BRL", date=day, rate=Decimal("5"), source="test",
        ))
    await add(ticker="XYZ", type="etf", currency="USD", purchase_price=Decimal("900"))
    await paid("XYZ", "4", currency="USD", source="inter_us")
    market.prices = {"XYZ": "100", "USDBRL=X": "6"}
    market.dividends["XYZ"] = days_ago(10, amount="12")
    [row] = await read(client, auth_headers)
    assert Decimal(row["monthly_income"]) == 10 and Decimal(row["monthly_income_primary"]) == 60
    # The payout at its own day's rate, the income at today's.
    assert Decimal(row["received_primary"]) == 20


async def test_the_collection_and_the_workspace_bound_the_rows(
    client, session, auth_headers, test_user, test_workspace, add, paid, market
):
    wallet = AssetGroup(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Broker"
    )
    session.add(wallet)
    await session.flush()
    inside = await add(ticker="ABCD11.SA", group_id=wallet.id)
    await add(ticker="ABCD11.SA")
    await add(ticker="WXYZ11.SA")
    await paid("ABCD11", "7")
    collection = Collection(
        id=uuid.uuid4(), workspace_id=test_workspace.id, user_id=test_user.id, name="Mine",
        asset_groups=[wallet]
    )
    session.add(collection)
    await session.commit()
    [row] = await read(client, auth_headers, collection_id=str(collection.id))
    assert row["asset_id"] == str(inside.id) and row["wallets"] == ["Broker"]
    assert Decimal(row["units"]) == 10 and Decimal(row["received"]) == 7
    response = await client.get(
        "/api/payouts/assets", headers=auth_headers, params={"collection_id": str(uuid.uuid4())}
    )
    assert response.status_code == 404


@pytest.mark.parametrize(
    "ago, fields, found",
    [
        (3, {"unit_amount": Decimal("1.004")}, True),
        # Another dividend's amount: an earlier one, paid late.
        (3, {"unit_amount": Decimal("0.9")}, False),
        # Before the ex-date it is the previous one.
        (12, {"unit_amount": Decimal("1")}, False),
        (3, {"unit_amount": Decimal("1"), "kind": "reimbursement"}, False),
        # Typed by hand, with no amount per unit.
        (3, {"source": "manual"}, True),
    ],
)
async def test_the_payment_day_comes_from_the_record(
    client, auth_headers, add, paid, market, ago, fields, found
):
    await add(ticker="ABCD11.SA")
    day = TODAY - timedelta(days=ago)
    await paid("ABCD11", "10", date=day, **fields)
    market.prices["ABCD11.SA"] = "80"
    market.dividends["ABCD11.SA"] = days_ago(40, 10)
    [row] = await read(client, auth_headers)
    assert row["last_paid_on"] == (day.isoformat() if found else None)


# --- The lookup ---------------------------------------------------------------


@pytest.fixture
def cache(monkeypatch):
    kept: dict[str, object] = {}

    async def read_(kind, key):
        return kept.get(key)

    async def write(kind, key, value, ttl):
        kept[key] = value

    async def slot():
        return True

    monkeypatch.setattr(market_data_guard, "read", read_)
    monkeypatch.setattr(market_data_guard, "write", write)
    monkeypatch.setattr(market_data_guard, "take_call_slot", slot)
    return kept


def frame(**symbols: tuple[list, list]) -> pd.DataFrame:
    days = pd.to_datetime([TODAY - timedelta(days=1), TODAY])
    return pd.concat(
        {
            name: pd.DataFrame({"Close": close, "Dividends": paid}, index=days)
            for name, (close, paid) in symbols.items()
        },
        axis=1,
    )


async def test_lookup_tells_nothing_paid_from_no_answer_and_asks_once(monkeypatch, cache):
    nan = float("nan")
    asked = []

    def download(tickers, **_):
        asked.append(tickers)
        return frame(
            PAYS=([1.0, 2.0], [0.0, 0.095]), NONE=([1.0, 2.0], [0.0, 0.0]),
            GONE=([nan, nan], [nan, nan]),
        )

    monkeypatch.setattr("yfinance.download", download)
    expected = {"PAYS": [Dividend(TODAY, Decimal("0.095"))], "NONE": []}
    assert await get_dividends(["pays", "NONE", "GONE", "PENCE.L"]) == expected
    assert await get_dividends(["PAYS", "NONE"]) == expected
    assert asked == [["PAYS", "NONE", "GONE"]]


async def test_a_refusal_starts_the_cooldown_and_does_not_raise(monkeypatch, cache):
    started = []

    async def cooldown():
        started.append(True)

    def refuse(*_):
        raise market_dividends.MarketPriceRateLimitedError("no")

    monkeypatch.setattr(market_data_guard, "start_cooldown", cooldown)
    monkeypatch.setattr(market_dividends, "_download", refuse)
    assert await get_dividends(["PAYS"]) == {} and started == [True]

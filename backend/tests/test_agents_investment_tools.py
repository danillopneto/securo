"""The assistant reads the investment pages, already totalled (ADR F0040)."""
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
import pytest_asyncio

import mcp_server.tools  # noqa: F401  (registers the tools)
from app.core.app_clock import app_today
from app.core.config import get_settings
from app.models.asset import Asset
from app.models.asset_group import AssetGroup
from app.models.asset_value import AssetValue
from app.models.collection import Collection
from app.models.fx_rate import FxRate
from app.models.payout import Payout
from app.providers.market_dividends import Dividend
from app.providers.market_price import LatestClose
from app.schemas.asset import FixedIncomeTermsRead
from app.schemas.stock_market import HistoryRead, IntradayPoint, IntradayRead, MarketItem, MarketRead, StockPosition, TreasuryRead
from app.services import (
    investment_summary_service as summary,
    market_history_service,
    market_watch_service,
    payout_assets_service,
)
from mcp_server.auth import CallContext
from mcp_server.registry import ToolInputError, call_tool

NOW = datetime(2026, 12, 15, 19, 0, tzinfo=timezone.utc)
# Price now and at the previous close; a symbol left out has no quote.
CLOSES = {"PETR4.SA": ("30", "25"), "HGLG11.SA": ("90", "100"), "AAPL": ("200", "160"), "USDBRL=X": ("5", "5")}


@pytest.fixture(autouse=True)
def market(monkeypatch):
    class Quotes:
        async def get_latest_closes(self, symbols):
            return {
                s: LatestClose(Decimal(CLOSES[s][0]), app_today(), Decimal(CLOSES[s][1]), NOW) if s in CLOSES else None
                for s in symbols
            }

    async def dividends(symbols):
        months = [Dividend(app_today() - timedelta(days=days), Decimal("1")) for days in (40, 10)]
        return {s: months if s.startswith("HGLG") else [] for s in symbols}

    async def indices(primary, **_):
        return MarketRead(items=[
            MarketItem(key="ibovespa", kind="index", symbol="^BVSP", price=Decimal("150000"), day_change_pct=Decimal("1.5")),
            MarketItem(key="ifix", kind="index", symbol="IFIX.SA"),
        ])

    async def no_offers():
        return []

    monkeypatch.setattr("app.services.stock_market_service.get_market_price_provider", lambda: Quotes())
    monkeypatch.setattr(payout_assets_service, "get_dividends", dividends)
    monkeypatch.setattr(market_watch_service, "get_market", indices)
    monkeypatch.setattr(market_history_service.treasury_offers, "get_offers", no_offers)
    monkeypatch.setattr(get_settings(), "performance_benchmarks_enabled", True)


@pytest.fixture
def ask(session, test_user, test_workspace):
    async def run(tool, collection_id=None, **arguments):
        ctx = CallContext(user_id=test_user.id, workspace_id=test_workspace.id, collection_id=collection_id)
        return await call_tool(session, ctx, tool, arguments)
    return run


@pytest_asyncio.fixture
async def holdings(session, test_user, test_workspace):
    """Two wallets: the broker's three listed holdings, the bank's two titles."""
    ws, user = test_workspace.id, test_user.id
    broker, bank = (AssetGroup(id=uuid.uuid4(), user_id=user, workspace_id=ws, name=n) for n in ("Broker", "Bank"))
    session.add_all([broker, bank])
    session.add(FxRate(base_currency="USD", quote_currency="BRL", date=app_today(), rate=Decimal("5"), source="test"))
    await session.flush()

    def listed(ticker, kind, units, cost, currency="BRL"):
        return Asset(
            id=uuid.uuid4(), user_id=user, workspace_id=ws, group_id=broker.id, name=ticker, ticker=ticker, type=kind,
            currency=currency, valuation_method="market_price", units=Decimal(units), purchase_price=Decimal(cost),
            average_price=Decimal(cost) / Decimal(units),
        )

    rows = {
        "petr": listed("PETR4.SA", "stock", "100", "2000"),
        "hglg": listed("HGLG11.SA", "reit", "10", "1200"),
        "aapl": listed("AAPL", "stock", "2", "300", "USD"),
        "cdb": Asset(
            id=uuid.uuid4(), user_id=user, workspace_id=ws, group_id=bank.id, name="CDB Banco Azul", type="investment",
            currency="BRL", valuation_method="manual", purchase_price=Decimal("4000"), maturity_date=date(2027, 5, 1),
            external_metadata={"type": "FIXED_INCOME", "subtype": "CDB", "rateType": "CDI", "rate": 113, "issuer": "Banco Azul"},
        ),
        # Nobody recorded what was paid for it, nor when it matures.
        "lca": Asset(
            id=uuid.uuid4(), user_id=user, workspace_id=ws, group_id=bank.id, name="LCA Crédito", type="investment",
            currency="BRL", valuation_method="manual",
        ),
    }
    session.add_all(rows.values())
    await session.flush()
    for key, worth in (("cdb", "5000"), ("lca", "1100")):
        session.add(AssetValue(asset_id=rows[key].id, workspace_id=ws, amount=Decimal(worth), date=app_today(), source="manual"))

    def paid(code, amount, day, kind="yield", **over):
        return Payout(**{
            "id": uuid.uuid4(), "user_id": user, "workspace_id": ws, "date": day, "kind": kind, "code": code, "name": code,
            "amount": Decimal(amount), "tax": Decimal(0), "currency": "BRL", "source": "b3", **over,
        })

    session.add_all([
        paid("HGLG11", "10.10", date(2026, 11, 14)), paid("HGLG11", "10.20", date(2026, 12, 14)),
        paid("PETR4", "50", date(2025, 6, 20), "dividend"),
        # Sold long ago, and a taxed title's interest, given before tax.
        paid("VALE3", "7", date(2025, 6, 21), "interest_on_equity"),
        paid("CDB OLD", "3", date(2025, 7, 1), "interest", name="CDB OLD BANK"),
    ])
    collection = Collection(id=uuid.uuid4(), user_id=user, workspace_id=ws, name="Bank only")
    collection.accounts, collection.asset_groups = [], [bank]
    session.add(collection)
    await session.commit()
    return {**rows, "bank_wallet": bank.id, "collection": collection.id}


def _by_name(groups):
    return {group["name"]: group for group in groups}


async def test_the_report_totals_every_class_fixed_income_included(ask, holdings):
    report = await ask("get_investments_report")

    # 3,000 + 900 + 2 x 200 USD at 5 + 5,000 + 1,100.
    assert report["totals"]["value"] == 12000
    assert report["totals"]["invested"] == 2000 + 1200 + 1500 + 4000
    # The LCA has no known cost: it is in the value and out of the profit.
    assert report["totals"]["profit"] == 1000 - 300 + 500 + 1000
    assert report["totals"]["without_cost"] == 1
    classes = _by_name(report["by_class"])
    assert classes["fixed_income"]["value"] == 6100 and classes["fixed_income"]["share_pct"] == 50.83
    assert sum(group["value"] for group in report["by_wallet"]) == 12000
    assert [group["name"] for group in report["by_maturity_year"]] == ["2027"]
    assert report["without_maturity"] == 1
    cdb = next(row for row in report["positions"] if row["name"] == "CDB Banco Azul")
    assert (cdb["rate"], cdb["maturity"], cdb["issuer"]) == ("113% of CDI", "2027-05-01", "Banco Azul")


async def test_the_report_filters_keep_the_share_of_everything(ask, holdings):
    due = await ask("get_investments_report", maturing_from="2027-01-01", maturing_to="2027-12-31")
    assert [row["name"] for row in due["positions"]] == ["CDB Banco Azul"]
    assert due["totals"]["share_pct"] == 41.67
    # Accents and case do not matter; the issuer counts too.
    assert (await ask("get_investments_report", search="credito"))["positions_total"] == 1
    assert (await ask("get_investments_report", search="BANCO AZUL"))["positions_total"] == 1
    funds = await ask("get_investments_report", classes=["reit", "stock"], limit=1)
    assert (funds["positions_listed"], funds["positions_total"], funds["totals"]["value"]) == (1, 3, 5900)
    with pytest.raises(ToolInputError, match="classes"):
        await ask("get_investments_report", classes=["bonds"])


async def test_the_stock_portfolio_has_results_and_ranks(ask, holdings):
    read = await ask("get_stock_portfolio", sort_by="day_change_pct", sort_dir="asc")

    assert [row["ticker"] for row in read["positions"]] == ["HGLG11.SA", "PETR4.SA", "AAPL"]
    # 500 - 100 + 2 x 40 USD at 5.
    assert read["results"]["day"]["amount"] == 800
    assert (read["results"]["day"]["up"], read["results"]["day"]["down"]) == (2, 1)
    assert read["totals"]["value"] == 5900
    # The IFIX has no quote, so the funds are compared with nothing.
    assert read["today_against_indices"] == [
        {"part": "brazilian_stocks", "part_pct": 20.0, "index": "ibovespa", "index_pct": 1.5},
    ]
    petr = await ask("get_stock_portfolio", search="petr4")
    [row] = petr["positions"]
    assert (row["average_price"], row["adjusted_average_price"], row["payouts"]) == (20, 19.5, 50)
    assert petr["totals"]["profit_with_payouts"] == 1050


async def test_an_asset_in_two_wallets_is_one_row_when_merged(ask, session, test_user, test_workspace, holdings):
    session.add(Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, group_id=holdings["bank_wallet"],
        name="HGLG11", ticker="HGLG11.SA", type="reit", currency="BRL", valuation_method="market_price",
        units=Decimal(30), purchase_price=Decimal(2800), average_price=Decimal(2800) / 30,
    ))
    await session.commit()

    apart = await ask("get_stock_portfolio", sort_by="day_change_pct", sort_dir="asc")
    merged = await ask("get_stock_portfolio", sort_by="day_change_pct", sort_dir="asc", merge_wallets=True)

    assert [row["ticker"] for row in apart["positions"][:2]] == ["HGLG11.SA", "HGLG11.SA"]
    assert [row["ticker"] for row in merged["positions"]] == ["HGLG11.SA", "PETR4.SA", "AAPL"]
    row = merged["positions"][0]
    assert (row["units"], row["value"], row["invested"], row["day_change"]) == (40, 3600, 4000, -400)
    assert (row["average_price"], row["day_change_pct"], row["profit_pct"]) == (100, -10, -10)
    assert sorted(row["wallets"]) == ["Bank", "Broker"] and len(row["asset_ids"]) == 2
    assert "asset_id" not in row and "wallet" not in row
    # The day is the same money; only what is counted changes.
    assert merged["totals"] == apart["totals"]
    days = [read["results"]["day"] for read in (apart, merged)]
    assert days[0]["amount"] == days[1]["amount"] == 500
    assert [(day["up"], day["down"]) for day in days] == [(2, 2), (2, 1)]
    assert (apart["positions_total"], merged["positions_total"]) == (4, 3)


def test_merging_keeps_apart_what_has_another_price_and_does_not_guess():
    def held(**over):
        return StockPosition(**{
            "asset_id": uuid.uuid4(), "name": "X", "ticker": "TRXF11.SA", "type": "reit", "currency": "BRL",
            "units": Decimal(10), "invested": Decimal(100), "value": Decimal(90), "month_change_primary": Decimal(5), **over,
        })

    withdrawn = held(unconfirmed_withdrawal=True)
    merged = summary.merge_wallets([held(), held(invested=None, month_change_primary=None), withdrawn])

    assert [len(parts) for _, parts in merged] == [2, 1]
    row = merged[0][0]
    # One wallet has no known cost or month, so neither has the sum.
    assert (row.units, row.value, row.invested, row.average_price, row.month_change_primary) == (20, 180, None, None, None)


def test_the_days_result_is_of_one_session():
    def held(ticker, currency, change, on, outside=False):
        return StockPosition(
            asset_id=uuid.uuid4(), name=ticker, ticker=ticker, type="stock", currency=currency,
            units=Decimal(1), price_date=on, value=Decimal(120), value_primary=Decimal(120),
            day_change=change, day_change_primary=change, week_change_primary=Decimal(20),
            outside_session=outside,
        )

    b3 = held("PETR4.SA", "BRL", Decimal(0), date(2026, 12, 30), outside=True)
    us = held("AAPL", "USD", Decimal(-30), date(2026, 12, 31))
    unquoted = held("NEW", "USD", None, date(2027, 1, 1))
    positions = [b3, us, unquoted]

    day = summary.period_result(positions, "day")
    assert day is not None
    assert (day.amount, day.pct, day.up, day.down) == (Decimal(-30), Decimal("-20.00"), 0, 1)
    assert (day.as_of, day.missing, day.outside_session) == (date(2026, 12, 31), 1, 1)
    week = summary.period_result(positions, "week")
    assert week is not None and (week.amount, week.outside_session) == (Decimal(60), 0)
    # With only the closed exchange asked for, nothing moved.
    alone = summary.period_result([b3], "day")
    assert alone is not None and (alone.amount, alone.outside_session) == (Decimal(0), 1)

    indices = [
        MarketItem(key=key, kind="index", symbol=key, day_change_pct=Decimal(1))
        for key in ("ibovespa", "sp500")
    ]
    assert [part for part, *_ in summary.against_indices(positions, indices)] == ["us_holdings"]
    still = [item.model_copy(update={"outside_session": True}) for item in indices]
    assert summary.against_indices(positions, still) == []


async def test_payouts_are_totalled_by_period_and_group(ask, holdings):
    every = await ask("list_payouts")
    assert every["total"] == {"amount": 80.3, "count": 5, "before_tax_count": 1}
    assert [(g["name"], g["amount"]) for g in every["groups"]] == [("2026", 20.3), ("2025", 60.0)]

    year = await ask("list_payouts", from_date="2026-01-01", to_date="2026-12-31", group_by="month", limit=1)
    assert [(g["name"], g["amount"]) for g in year["groups"]] == [("2026-12", 10.2), ("2026-11", 10.1)]
    assert (year["items_listed"], year["items_total"]) == (1, 2)
    assets = await ask("list_payouts", group_by="asset", kinds=["yield", "interest_on_equity"], limit=0)
    assert [(g["name"], g["amount"]) for g in assets["groups"]] == [("HGLG11", 20.3), ("VALE3", 7.0)]
    assert assets["items"] == []


async def test_payout_assets_estimate_the_month(ask, holdings):
    read = await ask("list_payout_assets")
    fund = next(item for item in read["items"] if item["code"] == "HGLG11")
    # The fund's last dividend, one a unit, on ten units.
    assert (fund["monthly_income"], fund["received"]) == (10, 20.3)
    assert read["totals"]["monthly_income"] == 10
    assert read["items"][0] == fund


async def test_a_collection_narrows_each_to_its_wallets(ask, holdings):
    scope = holdings["collection"]
    report = await ask("get_investments_report", scope)
    assert (report["totals"]["value"], report["collection"]) == (6100, {"name": "Bank only", "applied": True})
    assert report["totals"]["share_pct"] == 100
    stocks = await ask("get_stock_portfolio", scope)
    assert (stocks["positions"], stocks["results"], stocks["today_against_indices"]) == ([], {}, [])
    payouts = await ask("list_payouts", scope)
    assert payouts["collection"]["applied"] is True
    assert {item["code"] for item in payouts["items"]}.isdisjoint({"HGLG11", "PETR4"})
    assert (await ask("list_payout_assets", scope))["collection"]["applied"] is True
    # A wallet named in the call wins, and the answer says so.
    named = await ask("get_investments_report", scope, asset_group_ids=[str(holdings["bank_wallet"])])
    assert named["collection"]["applied"] is False


async def test_another_workspaces_holdings_stay_out(ask, session, test_user, holdings):
    from app.models.workspace import Workspace

    other = Workspace(id=uuid.uuid4(), name="Other", created_by_user_id=test_user.id)
    session.add(other)
    await session.flush()
    session.add(Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=other.id, name="VALE3.SA", ticker="VALE3.SA", type="stock",
        currency="BRL", valuation_method="market_price", units=Decimal("1"),
    ))
    session.add(Payout(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=other.id, date=date(2026, 1, 1), kind="dividend",
        code="ELSEWHERE", name="ELSEWHERE", amount=Decimal("999"), tax=Decimal(0), currency="BRL", source="b3",
    ))
    await session.commit()
    assert (await ask("get_investments_report"))["positions_total"] == 5
    assert (await ask("list_payouts", search="elsewhere"))["items"] == []
    with pytest.raises(ToolInputError, match="symbol"):
        await ask("get_price_history", symbol="VALE3")


async def test_history_reads_only_what_the_page_would(ask, holdings, monkeypatch):
    asked = []

    async def history(symbol, range_):
        asked.append((symbol, range_))
        prices = ("20", "35", "15", "30")
        return HistoryRead(
            symbol=symbol, range=range_, step="1d", baseline=Decimal("25"), baseline_on=date(2025, 12, 30),
            points=[IntradayPoint(at=NOW + timedelta(days=i), price=Decimal(p)) for i, p in enumerate(prices)],
        )

    async def intraday(symbol, **_):
        return IntradayRead(symbol=symbol, points=[])

    monkeypatch.setattr(market_history_service, "get_history", history)
    monkeypatch.setattr(market_watch_service, "get_intraday", intraday)

    # B3's own code finds the holding, and an index goes by its name.
    read = await ask("get_price_history", symbol="petr4", range="ytd", points=2)
    assert (read["change"], read["change_pct"]) == (5, 20)
    assert (read["highest"]["value"], read["lowest"]["value"]) == (35, 15)
    assert [point["value"] for point in read["series"]] == [20, 30]
    await ask("get_price_history", symbol="Ibovespa")
    assert asked == [("PETR4.SA", "ytd"), ("^BVSP", "1y")]
    assert "unavailable" in await ask("get_price_history", symbol="PETR4", range="1d")
    for symbol in ("TSLA", "http://example.com"):
        with pytest.raises(ToolInputError, match="symbol"):
            await ask("get_price_history", symbol=symbol)
    assert len(asked) == 2


async def test_the_market_says_what_is_switched_off(ask, holdings, monkeypatch):
    async def bonds():
        return TreasuryRead(bonds=[])

    monkeypatch.setattr(market_history_service, "get_treasury", bonds)
    monkeypatch.setattr(market_history_service, "treasury_enabled", lambda: True)
    read = await ask("get_market_overview")
    assert read["items"][0]["price"] == 150000 and "price" not in read["items"][1]
    assert read["treasury"] == []
    monkeypatch.setattr(market_history_service, "treasury_enabled", lambda: False)
    monkeypatch.setattr(get_settings(), "performance_benchmarks_enabled", False)
    off = await ask("get_market_overview")
    assert "items" not in off and "items_disabled" in off and "treasury_disabled" in off


async def test_with_nothing_invested_every_tool_still_answers(ask):
    assert (await ask("get_investments_report"))["totals"]["count"] == 0
    assert (await ask("get_stock_portfolio"))["positions"] == []
    assert (await ask("list_payouts"))["total"] == {"amount": 0, "count": 0}
    assert (await ask("list_payout_assets"))["items"] == []


@pytest.mark.parametrize("terms,said", [
    (dict(index="cdi", percent=113), "113% of CDI"),
    (dict(index="selic", percent=100, spread=0.1), "100% of SELIC + 0.1% a year"),
    (dict(index="ipca", spread=7.9), "IPCA + 7.9% a year"),
    (dict(index="pre", spread=14.52), "14.52% a year, fixed"),
    (dict(issuer="Bank"), None),
])
def test_a_rate_in_one_line(terms, said):
    assert summary.rate_text(FixedIncomeTermsRead(**terms)) == said


def test_a_thinned_series_keeps_both_ends():
    points = [IntradayPoint(at=NOW + timedelta(days=i), price=Decimal(i)) for i in range(100)]
    kept = summary.thin(points, 7)
    assert len(kept) == 7 and (kept[0], kept[-1]) == (points[0], points[-1])
    assert summary.thin(points[:3], 7) == points[:3]

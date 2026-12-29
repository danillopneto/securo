"""Payouts counted in the holdings' returns (ADR F0051). Every name and amount is made up."""

import uuid
from contextlib import asynccontextmanager
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.app_clock import app_today
from app.models.asset import Asset
from app.models.asset_income import AssetIncome
from app.models.asset_transaction import AssetTransaction
from app.models.payout import Payout
from app.models.user import User
from app.services import payout_income_service
from app.tasks import payout_income_tasks

BOUGHT = date(2025, 1, 10)
PAID = date(2025, 6, 13)


@pytest.fixture
def asset(session, test_user, test_workspace):
    async def make(ticker="ABCD11", trades=(("buy", "10", BOUGHT),), **fields) -> Asset:
        row = Asset(**{
            "id": uuid.uuid4(), "workspace_id": test_workspace.id, "user_id": test_user.id,
            "name": ticker, "ticker": ticker, "type": "reit", "currency": "BRL",
            "units": Decimal("10"), "valuation_method": "market_price", **fields,
        })
        session.add(row)
        await session.flush()
        for kind, quantity, day in trades:
            session.add(AssetTransaction(
                asset_id=row.id, workspace_id=test_workspace.id, kind=kind,
                quantity=Decimal(quantity), price=Decimal("100"), date=day,
            ))
        await session.commit()
        return row

    return make


@pytest.fixture
def payout(session, test_user, test_workspace):
    async def make(amount="10.00", day=PAID, code="ABCD11", kind="yield", **fields) -> Payout:
        row = Payout(**{
            "id": uuid.uuid4(), "workspace_id": test_workspace.id, "user_id": test_user.id,
            "date": day, "kind": kind, "code": code, "name": f"{code} - FUNDO FICTICIO FII",
            "amount": Decimal(amount), "tax": Decimal("0"), "currency": "BRL", "source": "b3", **fields,
        })
        session.add(row)
        await session.commit()
        return row

    return make


@pytest.fixture
def refreshed(session, test_workspace):
    async def run() -> dict[uuid.UUID, list[Decimal]]:
        await payout_income_service.refresh(session, test_workspace.id)
        await session.commit()
        rows = await session.execute(
            select(AssetIncome.asset_id, AssetIncome.amount)
            .where(AssetIncome.payout_id.is_not(None))
            .order_by(AssetIncome.date, AssetIncome.amount)
        )
        found: dict[uuid.UUID, list[Decimal]] = {}
        for asset_id, amount in rows:
            found.setdefault(asset_id, []).append(amount)
        return found

    return run


@pytest.mark.asyncio
async def test_a_payout_is_written_before_tax_and_once(session, asset, payout, refreshed, test_workspace):
    share = await asset("VOO", type="etf", currency="USD")
    paid = await payout("7.00", code="VOO", kind="dividend", tax=Decimal("3.00"), currency="USD")

    await refreshed()
    income = await session.scalar(select(AssetIncome))

    assert (income.payout_id, income.asset_id, income.date) == (paid.id, share.id, PAID)
    assert (income.income_type, income.currency) == ("dividend", "USD")
    assert (income.amount, income.tax_withheld) == (Decimal("10.00"), Decimal("3.00"))
    assert await payout_income_service.refresh(session, test_workspace.id) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("fields", [
    {"kind": "fraction"},
    {"is_dismissed": True},
    {"code": "WXYZ11"},
    {"day": BOUGHT - timedelta(days=1)},
])
async def test_what_stays_only_on_the_payouts_page(asset, payout, refreshed, fields):
    await asset()
    await payout(**fields)

    assert await refreshed() == {}


@pytest.mark.asyncio
async def test_fixed_income_and_funds_stay_out(asset, payout, refreshed):
    await asset("CDBX", type="investment", external_metadata={"type": "FIXED_INCOME"})
    await asset("FUNDX", type="fund")
    await payout(code="CDBX", kind="interest")
    await payout(code="FUNDX")

    assert await refreshed() == {}


@pytest.mark.asyncio
async def test_without_trades_the_purchase_date_decides_and_no_date_counts(asset, payout, refreshed):
    await asset("ABCD11", trades=(), purchase_date=PAID + timedelta(days=1))
    undated = await asset("EFGH11", trades=())
    await payout()
    await payout(code="EFGH11")

    assert await refreshed() == {undated.id: [Decimal("10.00")]}


@pytest.mark.asyncio
async def test_two_brokers_share_by_the_units_of_the_day(asset, payout, refreshed):
    # Today's units say otherwise: only the ledger on the payment day counts.
    one = await asset(trades=(("buy", "20", BOUGHT), ("sell", "19", PAID + timedelta(days=5))), units=Decimal(1))
    two = await asset(trades=(("buy", "10", BOUGHT),))
    later = await asset(trades=(("buy", "500", PAID + timedelta(days=1)),))
    await payout("10.00")

    found = await refreshed()

    assert found == {one.id: [Decimal("6.67")], two.id: [Decimal("3.33")]}
    assert later.id not in found


@pytest.mark.asyncio
async def test_paid_after_everything_was_sold_goes_to_the_one_sold_last(asset, payout, refreshed):
    await asset(trades=(("buy", "10", BOUGHT), ("sell", "10", PAID - timedelta(days=60))))
    last = await asset(trades=(("buy", "10", BOUGHT), ("sell", "10", PAID - timedelta(days=5))))
    await payout()

    assert await refreshed() == {last.id: [Decimal("10.00")]}


@pytest.mark.asyncio
async def test_money_taken_back_comes_off_the_payout_it_undoes(asset, payout, refreshed):
    fund = await asset()
    await payout("10.00", PAID)
    await payout("8.00", PAID + timedelta(days=30))
    await payout("-10.00", PAID + timedelta(days=31))
    await payout("-3.00", PAID + timedelta(days=32))

    assert await refreshed() == {fund.id: [Decimal("5.00")]}


@pytest.mark.asyncio
async def test_one_entered_on_the_holding_is_not_counted_twice(
    session, asset, payout, refreshed, test_workspace
):
    fund = await asset()
    session.add(AssetIncome(
        workspace_id=test_workspace.id, asset_id=fund.id, income_type="distribution",
        currency="BRL", amount=Decimal("10.00"), tax_withheld=Decimal("0"), date=PAID + timedelta(days=2),
    ))
    await payout("10.00")
    await payout("10.00", PAID + timedelta(days=3))

    # It stands for one of the two, not for both.
    assert await refreshed() == {fund.id: [Decimal("10.00")]}


@pytest.mark.asyncio
async def test_another_persons_holding_is_not_paid(session, asset, payout, refreshed):
    other = User(id=uuid.uuid4(), email="other@example.com", hashed_password="x")
    session.add(other)
    await session.commit()
    await asset(user_id=other.id)
    await payout()

    assert await refreshed() == {}


@pytest.mark.asyncio
async def test_a_trade_typed_later_moves_it(session, asset, payout, refreshed, test_workspace):
    fund = await asset(trades=(("buy", "10", PAID + timedelta(days=9)),))
    await payout()
    assert await refreshed() == {}

    session.add(AssetTransaction(
        asset_id=fund.id, workspace_id=test_workspace.id, kind="buy", quantity=Decimal(1),
        price=Decimal("1"), date=BOUGHT,
    ))
    await session.commit()

    assert await refreshed() == {fund.id: [Decimal("10.00")]}


@pytest.mark.asyncio
async def test_the_payouts_page_writes_changes_and_removes_it(client, session, auth_headers, asset):
    fund = await asset()
    body = {"asset_id": str(fund.id), "date": str(PAID), "kind": "yield", "amount": "12.50"}

    async def items() -> list[dict]:
        response = await client.get(f"/api/assets/{fund.id}/incomes", headers=auth_headers)
        return response.json()["items"]

    created = await client.post("/api/payouts", json=body, headers=auth_headers)
    assert created.status_code == 201
    [item] = await items()
    assert (item["amount"], item["payout_id"]) == ("12.50", created.json()["id"])

    url = f"/api/payouts/{created.json()['id']}"
    await client.put(url, json={**body, "amount": "20.00"}, headers=auth_headers)
    assert [i["amount"] for i in await items()] == ["20.00"]

    summary = await client.get("/api/assets/incomes/summary", headers=auth_headers)
    assert Decimal(summary.json()["net"]) == Decimal("20.00")

    assert (await client.delete(url, headers=auth_headers)).status_code == 204
    assert await items() == []


@pytest.mark.asyncio
async def test_it_is_not_changed_on_the_holding(client, session, auth_headers, asset, payout, refreshed):
    await asset()
    await payout()
    await refreshed()
    income_id = await session.scalar(select(AssetIncome.id))
    url = f"/api/assets/incomes/{income_id}"

    for refused in (
        await client.patch(url, json={"notes": "x"}, headers=auth_headers),
        await client.delete(url, headers=auth_headers),
    ):
        assert refused.status_code == 422
        assert refused.json()["detail"]["code"] == "asset_income_from_payout"


@pytest.mark.asyncio
async def test_the_task_reaches_every_workspace_with_payouts(session, asset, payout, monkeypatch):
    await asset()
    await payout(day=app_today())

    @asynccontextmanager
    async def maker():
        yield session

    async def makers(_):
        return [maker]

    monkeypatch.setattr(payout_income_tasks, "workspace_makers", makers)

    assert await payout_income_tasks.refresh_all(maker) == 1
    assert await payout_income_tasks.refresh_all(maker) == 0

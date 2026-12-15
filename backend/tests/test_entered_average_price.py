"""A synced holding's type and typed average price (ADR F0010)."""

import importlib.util
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Optional

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset import Asset
from app.models.bank_connection import BankConnection
from app.providers.base import HoldingData, HoldingTradeData
from app.providers.market_price import MarketPriceProvider
from app.services import asset_service
from app.services.connection_service import _sync_holdings
from app.services.stock_market_service import get_stock_market
from tests.test_sync_holdings import (  # noqa: F401 - autouse fixture
    _MockProvider,
    _register_mock_provider,
)

_PATH = (
    Path(__file__).resolve().parent.parent
    / "alembic" / "versions" / "fork008_entered_average_price.py"
)
_SPEC = importlib.util.spec_from_file_location("entered_average_price_migration", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
migration = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(migration)


class NoQuotes(MarketPriceProvider):
    async def search(self, query, limit=20):
        return []

    async def get_quote(self, symbol):
        return None

    async def get_latest_closes(self, symbols):
        return {}


@pytest_asyncio.fixture
async def conn(session: AsyncSession, test_user, test_workspace) -> BankConnection:
    connection = BankConnection(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, provider="mock",
        external_id="item-b3", institution_name="Broker", credentials={"item_id": "item-b3"},
        status="active", created_at=datetime.now(timezone.utc),
    )
    session.add(connection)
    await session.commit()
    return connection


async def _holding(session, user, workspace, connection: Optional[BankConnection], **over) -> Asset:
    fields = {
        "name": "SUZB3", "type": "stock", "currency": "BRL", "source": "mock",
        "external_id": "inv-1", "valuation_method": "market_price", "ticker": "SUZB3.SA",
        "units": Decimal("400"), "last_price": Decimal("48.50"),
        "last_price_at": datetime.now(timezone.utc),
    } | over
    asset = Asset(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id,
        connection_id=connection.id if connection else None, **fields,
    )
    session.add(asset)
    await session.commit()
    return asset


async def _sync(session, user, connection, trades=None, quantity="400") -> None:
    holding = HoldingData(
        external_id="inv-1", name="SUZB3", currency="BRL", current_value=Decimal("19400"),
        quantity=Decimal(quantity), ticker="SUZB3.SA", ticker_quotable=True,
        asset_type="stock", trades=trades,
    )
    _MockProvider._holdings = [holding]
    await _sync_holdings(session, user.id, connection, connection.credentials or {})
    await session.commit()


async def _patch(client: AsyncClient, headers, asset: Asset, **body):
    return await client.patch(f"/api/assets/{asset.id}", json=body, headers=headers)


async def test_a_typed_average_price_gives_cost_and_profit_on_both_screens(
    client, auth_headers, session, test_user, test_workspace, conn
):
    asset = await _holding(session, test_user, test_workspace, conn)

    response = await _patch(client, auth_headers, asset, entered_average_price="50.38")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["average_price"] == 50.38
    assert body["average_price_entered"] is True
    assert body["total_invested"] == 20152.0
    assert body["gain_loss"] == pytest.approx(-752.0)
    [listed] = (await client.get("/api/assets", headers=auth_headers)).json()
    assert listed["total_invested"] == 20152.0
    await session.refresh(asset)
    read = await get_stock_market(session, test_workspace.id, "BRL", market_provider=NoQuotes())
    [position] = read.positions
    assert position.average_price == Decimal("50.38")
    assert position.average_price_entered is True
    assert position.invested == Decimal("20152.00")
    assert position.profit == Decimal("-752.00")


async def test_a_sync_keeps_the_price_and_the_type_and_follows_the_units(
    client, auth_headers, session, test_user, test_workspace, conn
):
    asset = await _holding(session, test_user, test_workspace, conn)
    edited = await _patch(client, auth_headers, asset, entered_average_price="50", type="etf")
    assert edited.status_code == 200, edited.text
    await session.refresh(asset)

    await _sync(session, test_user, conn, quantity="500")

    read = await asset_service.get_asset(session, asset.id, test_workspace.id)
    assert read is not None
    assert read.type == "etf"
    assert read.average_price == 50
    assert read.total_invested == 25000


async def test_a_purchase_history_from_the_provider_wins(
    client, auth_headers, session, test_user, test_workspace, conn
):
    asset = await _holding(session, test_user, test_workspace, conn)
    await _patch(client, auth_headers, asset, entered_average_price="50")

    await _sync(session, test_user, conn, trades=[
        HoldingTradeData(
            external_id="t-1", kind="buy", quantity=Decimal("400"), price=Decimal("42"),
            date=date(2026, 1, 5),
        )
    ])

    read = await asset_service.get_asset(session, asset.id, test_workspace.id)
    assert read is not None
    assert read.average_price == 42
    assert read.average_price_entered is False
    assert read.total_invested == 16800
    refused = await _patch(client, auth_headers, asset, entered_average_price="50")
    assert refused.status_code == 422


async def test_the_price_can_be_taken_back(
    client, auth_headers, session, test_user, test_workspace, conn
):
    asset = await _holding(session, test_user, test_workspace, conn)
    await _patch(client, auth_headers, asset, entered_average_price="50")

    body = (await _patch(client, auth_headers, asset, entered_average_price=None)).json()

    assert body["average_price"] is None
    assert body["total_invested"] is None
    assert body["gain_loss"] is None


@pytest.mark.parametrize("price", ["0", "-1", "0.0000001", "1000000000000", "NaN"])
async def test_an_unusable_price_is_refused(
    client, auth_headers, session, test_user, test_workspace, conn, price
):
    asset = await _holding(session, test_user, test_workspace, conn)
    response = await _patch(client, auth_headers, asset, entered_average_price=price)
    assert response.status_code == 422


async def test_only_a_synced_market_holding_takes_one(
    client, auth_headers, session, test_user, test_workspace, conn
):
    by_hand = await _holding(
        session, test_user, test_workspace, None, source="yfinance", external_id=None
    )
    fixed_income = await _holding(
        session, test_user, test_workspace, conn, external_id="cdb", ticker=None,
        valuation_method="manual", type="investment",
    )
    for asset in (by_hand, fixed_income):
        response = await _patch(client, auth_headers, asset, entered_average_price="50")
        assert response.status_code == 422, asset.external_id


async def test_a_viewer_cannot_type_one(
    client, viewer_auth_headers, session, test_user, test_workspace, conn
):
    asset = await _holding(session, test_user, test_workspace, conn)
    response = await _patch(client, viewer_auth_headers, asset, entered_average_price="50")
    assert response.status_code == 403


async def test_the_migration_renames_only_what_pluggy_reported(
    session, test_user, test_workspace
):
    def reported(subtype: str) -> dict:
        return {"external_metadata": {"type": "EQUITY", "subtype": subtype}, "source": "pluggy"}

    cases = {
        "fii": ({"type": "fund", **reported("REAL_ESTATE_FUND")}, "reit"),
        "bdr": ({"type": "stock", **reported("BDR")}, "bdr"),
        "share": ({"type": "stock", **reported("STOCK")}, "stock"),
        "changed": ({"type": "etf", **reported("REAL_ESTATE_FUND")}, "etf"),
        "by hand": ({"type": "fund", "source": "yfinance"}, "fund"),
    }
    for key, (fields, _) in cases.items():
        await _holding(session, test_user, test_workspace, None, external_id=key, **fields)

    connection = await session.connection()
    await connection.run_sync(migration.rename_types)

    session.expire_all()
    stored = (await session.execute(select(Asset.external_id, Asset.type))).all()
    assert {key: kind for key, kind in stored} == {key: want for key, (_, want) in cases.items()}

"""The stock market page's read (ADR F0009)."""

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional
from unittest.mock import patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.models.asset import Asset
from app.models.asset_group import AssetGroup
from app.models.asset_transaction import AssetTransaction
from app.models.asset_value import AssetValue
from app.models.fx_rate import FxRate
from app.providers.market_price import (
    LatestClose,
    MarketPriceProvider,
    MarketPriceRateLimitedError,
)
from app.services.stock_market_service import get_stock_market

FETCHED = datetime(2026, 12, 15, 19, 38, tzinfo=timezone.utc)


class FakeQuotes(MarketPriceProvider):
    def __init__(self, closes: Optional[dict[str, tuple]] = None, error: Optional[Exception] = None):
        self.asked: list[list[str]] = []
        self._error = error
        self._closes = {
            symbol: LatestClose(Decimal(price), app_today(), Decimal(prev) if prev else None, FETCHED)
            for symbol, (price, prev) in (closes or {}).items()
        }

    async def search(self, query, limit=20):
        return []

    async def get_quote(self, symbol):
        raise AssertionError("the page only uses the batch read")

    async def get_latest_closes(self, symbols):
        self.asked.append(symbols)
        if self._error:
            raise self._error
        return {s: self._closes.get(s) for s in symbols}


async def _holding(session: AsyncSession, user, workspace, ticker: Optional[str], **over) -> Asset:
    fields = {
        "name": ticker or "Holding", "type": "stock", "currency": "BRL",
        "valuation_method": "market_price", "ticker": ticker, "units": Decimal("400"),
        "purchase_price": Decimal("20152.00"), "average_price": Decimal("50.38"),
        "last_price": Decimal("40"), "last_price_at": FETCHED - timedelta(days=1),
    } | over
    asset = Asset(id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, **fields)
    session.add(asset)
    await session.flush()
    return asset


async def _read(session, workspace, provider, currency="BRL"):
    return await get_stock_market(session, workspace.id, currency, market_provider=provider)


async def test_values_a_holding_at_the_quote_with_todays_change(session, test_user, test_workspace):
    wallet = AssetGroup(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="XP"
    )
    session.add(wallet)
    await session.flush()
    await _holding(session, test_user, test_workspace, "SUZB3.SA", group_id=wallet.id)
    provider = FakeQuotes({"SUZB3.SA": ("48.57", "49.75"), "USDBRL=X": ("5.00", "4.90")})

    read = await _read(session, test_workspace, provider)

    [position] = read.positions
    assert position.wallet_name == "XP"
    assert position.price == Decimal("48.57")
    assert position.day_change_pct == Decimal("-2.37")
    # 400 units at 1.18 less than the previous close.
    assert position.day_change == position.day_change_primary == Decimal("-472.00")
    assert position.value == position.value_primary == Decimal("19428.00")
    assert position.value_usd == Decimal("3885.60")
    assert position.profit == Decimal("-724.00")
    assert position.profit_pct == Decimal("-3.59")
    assert position.quoted_at == FETCHED
    assert position.is_saved_price is False
    assert provider.asked == [["SUZB3.SA", "USDBRL=X"]]
    # The dollar's quote rides on the one the conversion read.
    assert read.dollar is not None
    assert (read.dollar.currency, read.dollar.price, read.dollar.day_change_pct) == (
        "BRL", Decimal("5.0000"), Decimal("2.04"),
    )


async def test_reading_writes_nothing_to_the_holding(session, test_user, test_workspace):
    asset = await _holding(session, test_user, test_workspace, "SUZB3.SA")
    await session.commit()
    stamped = asset.last_price_at
    assert stamped is not None

    await _read(session, test_workspace, FakeQuotes({"SUZB3.SA": ("48.57", "49.75")}))

    assert not session.dirty and not session.new
    await session.refresh(asset)
    assert asset.last_price == Decimal("40")
    assert asset.last_price_at is not None
    assert asset.last_price_at.replace(tzinfo=None) == stamped.replace(tzinfo=None)
    assert (await session.execute(select(AssetValue))).first() is None


async def test_lists_only_open_exchange_traded_holdings(session, test_user, test_workspace):
    today = app_today()
    await _holding(session, test_user, test_workspace, "HGLG11.SA")
    await _holding(session, test_user, test_workspace, "BRK-B", currency="USD")
    await _holding(session, test_user, test_workspace, "TD:SELIC-2029", type="fund")
    await _holding(session, test_user, test_workspace, "0P0001XF40.F", type="fund")
    await _holding(session, test_user, test_workspace, "BTC-USD", type="crypto")
    await _holding(session, test_user, test_workspace, "ETH-BRL", type="other")
    await _holding(session, test_user, test_workspace, "SOLD3.SA", sell_date=today)
    await _holding(session, test_user, test_workspace, "ARCH3.SA", is_archived=True)
    await _holding(session, test_user, test_workspace, "ZERO3.SA", units=Decimal("0"))
    # A provider's holding with the ticker kept as a label only.
    await _holding(session, test_user, test_workspace, "LABEL3.SA", valuation_method="manual")
    await _holding(session, test_user, test_workspace, None, valuation_method="manual")

    read = await _read(session, test_workspace, FakeQuotes())

    assert sorted(p.ticker for p in read.positions) == ["BRK-B", "HGLG11.SA"]


async def test_the_same_ticker_in_two_wallets_is_two_rows_and_one_lookup(
    session, test_user, test_workspace
):
    await _holding(session, test_user, test_workspace, "BEST11.SA", units=Decimal("100"))
    await _holding(session, test_user, test_workspace, "BEST11.SA", units=Decimal("128"))
    provider = FakeQuotes({"BEST11.SA": ("105.33", "105.40")})

    read = await _read(session, test_workspace, provider)

    assert sorted(p.units for p in read.positions) == [100, 128]
    assert provider.asked[0].count("BEST11.SA") == 1


@pytest.mark.parametrize("error", [MarketPriceRateLimitedError("429"), RuntimeError("down")])
async def test_without_a_quote_it_shows_the_saved_price_marked(
    session, test_user, test_workspace, error
):
    await _holding(session, test_user, test_workspace, "SUZB3.SA")

    [position] = (await _read(session, test_workspace, FakeQuotes(error=error))).positions

    assert position.price == Decimal("40")
    assert position.is_saved_price is True
    assert position.day_change_pct is None
    assert position.day_change is position.day_change_primary is None
    assert position.value == Decimal("16000.00")


async def test_a_missing_or_zero_previous_close_has_no_change(session, test_user, test_workspace):
    await _holding(session, test_user, test_workspace, "NEW3.SA")
    await _holding(session, test_user, test_workspace, "ODD3.SA")
    provider = FakeQuotes({"NEW3.SA": ("10", None), "ODD3.SA": ("10", "0")})

    read = await _read(session, test_workspace, provider)

    assert [p.day_change_pct for p in read.positions] == [None, None]
    assert [p.day_change for p in read.positions] == [None, None]


async def test_no_cost_means_no_profit(session, test_user, test_workspace):
    await _holding(
        session, test_user, test_workspace, "SUZB3.SA", purchase_price=None, average_price=None
    )

    [position] = (
        await _read(session, test_workspace, FakeQuotes({"SUZB3.SA": ("48.57", "49.75")}))
    ).positions

    assert position.value == Decimal("19428.00")
    assert (position.average_price, position.invested, position.profit, position.profit_pct) == (
        None, None, None, None,
    )


async def test_an_american_holding_converts_to_the_primary_currency(
    session, test_user, test_workspace
):
    await _holding(
        session, test_user, test_workspace, "AAPL", currency="USD", units=Decimal("10"),
        purchase_price=Decimal("1500.00"), average_price=Decimal("150"),
    )
    provider = FakeQuotes({"AAPL": ("200", "190"), "USDBRL=X": ("5.00", None)})

    [position] = (await _read(session, test_workspace, provider)).positions

    assert position.value == position.value_usd == Decimal("2000.00")
    assert position.value_primary == Decimal("10000.00")
    assert position.invested_primary == Decimal("7500.00")
    # Today's move in dollars, converted at today's rate.
    assert position.day_change == Decimal("100.00")
    assert position.day_change_primary == Decimal("500.00")


async def test_a_missing_rate_quote_falls_back_to_the_instances_rate(
    session, test_user, test_workspace
):
    session.add(FxRate(base_currency="USD", quote_currency="BRL", date=app_today(), rate=Decimal("4"), source="test"))
    await _holding(session, test_user, test_workspace, "SUZB3.SA")

    [position] = (
        await _read(session, test_workspace, FakeQuotes({"SUZB3.SA": ("50", "50")}))
    ).positions

    assert position.day_change_pct == 0
    assert position.value_usd == Decimal("5000.00")


async def test_a_workspace_in_dollars_has_no_dollar_quote(session, test_user, test_workspace):
    await _holding(session, test_user, test_workspace, "AAPL", currency="USD")

    read = await _read(session, test_workspace, FakeQuotes({"AAPL": ("200", "190")}), currency="USD")

    assert read.dollar is None


async def test_without_any_rate_conversions_stay_empty(session, test_user, test_workspace):
    await _holding(session, test_user, test_workspace, "AAPL", currency="USD")

    read = await _read(session, test_workspace, FakeQuotes({"AAPL": ("200", "190")}))
    [position] = read.positions

    assert read.dollar is None
    assert position.value is not None
    assert position.value_primary is None
    assert position.day_change == Decimal("4000.00")
    assert position.day_change_primary is None


async def test_a_close_from_before_a_split_is_not_multiplied_by_the_new_units(
    session, test_user, test_workspace
):
    asset = await _holding(session, test_user, test_workspace, "SPLT3.SA", last_price=Decimal("5"))
    session.add(AssetTransaction(
        asset_id=asset.id, workspace_id=test_workspace.id, kind="split", quantity=Decimal("0"),
        price=Decimal("0"), date=app_today(), old_units=1, new_units=10,
    ))
    await session.flush()
    provider = FakeQuotes({"SPLT3.SA": ("50", "49")})
    provider._closes["SPLT3.SA"] = provider._closes["SPLT3.SA"]._replace(
        on=app_today() - timedelta(days=1)
    )

    [position] = (await _read(session, test_workspace, provider)).positions

    assert position.price == Decimal("5")
    assert position.is_saved_price is True


async def test_another_workspaces_holdings_stay_out(session, test_user, test_workspace):
    from app.services.workspace_service import create_workspace

    other = await create_workspace(session, name="Other", creator=test_user)
    await _holding(session, test_user, other, "PETR4.SA")
    provider = FakeQuotes()

    read = await _read(session, test_workspace, provider)

    assert read.positions == []
    # Nothing to quote: Yahoo is not asked at all.
    assert provider.asked == []


async def test_endpoint_is_open_to_a_viewer_and_closed_without_a_session(
    client: AsyncClient, session, test_user, test_workspace, viewer_auth_headers
):
    await _holding(session, test_user, test_workspace, "SUZB3.SA")
    await session.commit()
    provider = FakeQuotes({"SUZB3.SA": ("48.57", "49.75")})

    with patch("app.services.stock_market_service.get_market_price_provider", return_value=provider):
        response = await client.get("/api/stock-market", headers=viewer_auth_headers)
    anonymous = await client.get("/api/stock-market")

    assert response.status_code == 200, response.text
    assert response.json()["positions"][0]["day_change_pct"] == "-2.37"
    assert anonymous.status_code == 401

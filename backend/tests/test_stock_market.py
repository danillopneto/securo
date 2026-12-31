"""The stock market page's read (ADR F0009)."""

import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional
from unittest.mock import patch

import pandas as pd
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.models.asset import UNCONFIRMED_WITHDRAWAL_METADATA_KEY, Asset
from app.models.asset_group import AssetGroup
from app.models.asset_transaction import AssetTransaction
from app.models.asset_value import AssetValue
from app.models.fx_rate import FxRate
from app.providers.market_price import (
    LatestClose,
    MarketPriceProvider,
    MarketPriceRateLimitedError,
    _close_from_cache,
    _close_to_cache,
    _last_decimal_close,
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


async def test_a_holding_outside_the_latest_session_has_not_moved_today(session, test_user, test_workspace):
    await _holding(session, test_user, test_workspace, "PETR4.SA")
    await _holding(session, test_user, test_workspace, "AAPL", currency="USD")
    await _holding(session, test_user, test_workspace, "GONE3.SA")
    provider = FakeQuotes({"PETR4.SA": ("12", "10"), "AAPL": ("11", "10"), "USDBRL=X": ("5", "5")})
    provider._closes["PETR4.SA"] = provider._closes["PETR4.SA"]._replace(on=app_today() - timedelta(days=1))

    by_ticker = {p.ticker: p for p in (await _read(session, test_workspace, provider)).positions}
    b3, us, unquoted = by_ticker["PETR4.SA"], by_ticker["AAPL"], by_ticker["GONE3.SA"]
    assert b3.outside_session is True
    assert b3.day_change_pct == b3.day_change == b3.day_change_primary == 0
    assert b3.price == Decimal("12") and b3.price_date == app_today() - timedelta(days=1)
    assert us.outside_session is False and us.day_change_pct == Decimal("10.00")
    # With no quote there is still no move to tell, not a zero one.
    assert unquoted.outside_session is False and unquoted.day_change is None

    # When none has traded since, the last session is still the one shown.
    provider._closes["AAPL"] = provider._closes["AAPL"]._replace(on=app_today() - timedelta(days=1))
    read = await _read(session, test_workspace, provider)
    assert [p.day_change_pct for p in read.positions if p.ticker == "PETR4.SA"] == [Decimal("20.00")]


async def test_a_renamed_holding_shows_the_name_the_person_gave(session, test_user, test_workspace):
    await _holding(session, test_user, test_workspace, "PETR4.SA", display_name="My oil")
    provider = FakeQuotes({"PETR4.SA": ("12", "10")})
    [position] = (await _read(session, test_workspace, provider)).positions
    assert position.name == "My oil"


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


async def test_without_any_rate_conversions_stay_empty(session, test_user, test_workspace):
    await _holding(session, test_user, test_workspace, "AAPL", currency="USD")

    read = await _read(session, test_workspace, FakeQuotes({"AAPL": ("200", "190")}))
    [position] = read.positions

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


async def test_a_close_the_source_already_divided_by_the_split_is_used(
    session, test_user, test_workspace
):
    asset = await _holding(session, test_user, test_workspace, "SPLT3.SA", last_price=Decimal("5"))
    session.add(AssetTransaction(
        asset_id=asset.id, workspace_id=test_workspace.id, kind="split", quantity=Decimal("0"),
        price=Decimal("0"), date=app_today(), old_units=1, new_units=10,
    ))
    await session.flush()
    provider = FakeQuotes({"SPLT3.SA": ("5.10", "4.90")})
    provider._closes["SPLT3.SA"] = provider._closes["SPLT3.SA"]._replace(
        on=app_today() - timedelta(days=1), split_on=app_today()
    )

    [position] = (await _read(session, test_workspace, provider)).positions

    assert position.price == Decimal("5.10")
    assert position.is_saved_price is False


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


# --- The week's, the month's and the year's result (ADR F0029) ----------------


async def _bought(session, asset, on, quantity, price, kind="buy", **over) -> None:
    session.add(AssetTransaction(
        id=uuid.uuid4(), asset_id=asset.id, workspace_id=asset.workspace_id, kind=kind,
        quantity=Decimal(quantity), price=Decimal(price), date=on, **over,
    ))
    await session.flush()


@pytest.fixture
def tuesday():
    """2026-12-22: the week starts on the 21st and the month on the 1st."""
    today = date(2026, 12, 22)
    with (
        patch("app.services.stock_market_service.app_today", return_value=today),
        patch("app.services.asset_service.app_today", return_value=today),
    ):
        yield today


async def _results(session, workspace, *, price="12", week="10", month="8", year="6", currency="BRL"):
    provider = FakeQuotes({"SUZB3.SA": (price, None), "USDBRL=X": ("5.00", None)})
    close = provider._closes["SUZB3.SA"]
    provider._closes["SUZB3.SA"] = close._replace(
        on=date(2026, 12, 22),
        before_week=Decimal(week) if week else None, before_month=Decimal(month) if month else None,
        before_year=Decimal(year) if year else None,
    )
    [position] = (await _read(session, workspace, provider, currency)).positions
    return position.week_change_primary, position.month_change_primary, position.year_change_primary


async def test_a_holding_kept_all_along_counts_from_the_closes_before(
    session, test_user, test_workspace, tuesday
):
    asset = await _holding(session, test_user, test_workspace, "SUZB3.SA", units=Decimal("100"))
    await _bought(session, asset, date(2026, 11, 30), "100", "1")

    # In November: the week and the month count from their closes, the year from what was paid.
    assert await _results(session, test_workspace) == (Decimal("200.00"), Decimal("400.00"), Decimal("1100.00"))


async def test_units_bought_since_count_from_what_was_paid(session, test_user, test_workspace, tuesday):
    asset = await _holding(session, test_user, test_workspace, "SUZB3.SA", units=Decimal("100"))
    # After the month began and before the week did.
    await _bought(session, asset, date(2026, 12, 14), "40", "11")

    # The week: all of them from 10. The month: 60 units from 8, 40 from 11. The year: 60 from 6.
    assert await _results(session, test_workspace) == (Decimal("200.00"), Decimal("280.00"), Decimal("400.00"))


async def test_the_purchase_fee_is_part_of_what_was_paid(session, test_user, test_workspace, tuesday):
    asset = await _holding(session, test_user, test_workspace, "SUZB3.SA", units=Decimal("100"))
    await _bought(session, asset, date(2026, 1, 20), "100", "11", fee=Decimal("3.38"))

    # Bought this year and before this month, so the fee is in the year's only.
    assert await _results(session, test_workspace) == (Decimal("200.00"), Decimal("400.00"), Decimal("96.62"))


async def test_a_holding_bought_in_the_period_needs_no_close_before_it(
    session, test_user, test_workspace, tuesday
):
    asset = await _holding(session, test_user, test_workspace, "SUZB3.SA", units=Decimal("30"))
    await _bought(session, asset, date(2026, 12, 21), "20", "11")
    # Sold units leave from the older ones, so what is held was bought this week.
    await _bought(session, asset, date(2026, 12, 22), "20", "13")
    await _bought(session, asset, date(2026, 12, 22), "10", "13", kind="sell")

    assert await _results(session, test_workspace, week=None, month=None, year=None) == (Decimal("0.00"),) * 3


async def test_without_a_close_before_there_is_no_result(session, test_user, test_workspace, tuesday):
    await _holding(session, test_user, test_workspace, "SUZB3.SA", units=Decimal("100"))

    assert await _results(session, test_workspace, month=None) == (Decimal("200.00"), None, Decimal("600.00"))


async def _saved(session, asset, on, price, source="history") -> None:
    session.add(AssetValue(
        asset_id=asset.id, workspace_id=asset.workspace_id, date=on, source=source,
        price=Decimal(price), amount=Decimal(price) * 100,
    ))
    await session.flush()


async def test_a_saved_close_stands_in_for_one_the_source_lacks(session, test_user, test_workspace, tuesday):
    asset = await _holding(session, test_user, test_workspace, "SUZB3.SA", units=Decimal("100"))
    await _saved(session, asset, date(2025, 12, 29), "3")
    await _saved(session, asset, date(2025, 12, 30), "7")
    await _saved(session, asset, date(2026, 1, 2), "9")

    assert await _results(session, test_workspace, year=None) == (
        Decimal("200.00"), Decimal("400.00"), Decimal("500.00"),
    )
    # The source's own close wins.
    assert (await _results(session, test_workspace, year="6"))[2] == Decimal("600.00")


async def test_a_saved_price_that_is_not_that_close_is_not_used(session, test_user, test_workspace, tuesday):
    asset = await _holding(session, test_user, test_workspace, "SUZB3.SA", units=Decimal("100"))
    # A refresh from the middle of a session, and a close from long before.
    await _saved(session, asset, date(2025, 12, 30), "7", source="sync")
    await _saved(session, asset, date(2025, 12, 1), "5")
    assert (await _results(session, test_workspace, year=None))[2] is None

    # A close from before a split is per unit of then.
    await _saved(session, asset, date(2025, 12, 29), "14")
    assert (await _results(session, test_workspace, year=None))[2] == Decimal("-200.00")
    await _bought(session, asset, date(2026, 5, 4), "0", "0", kind="split", old_units=1, new_units=2)
    assert (await _results(session, test_workspace, year=None))[2] is None


async def test_a_purchase_from_before_a_split_reads_in_todays_units(
    session, test_user, test_workspace, tuesday
):
    asset = await _holding(session, test_user, test_workspace, "SUZB3.SA", units=Decimal("20"))
    await _bought(session, asset, date(2026, 12, 2), "10", "20")
    await _bought(session, asset, date(2026, 12, 10), "0", "0", kind="split", old_units=1, new_units=2)

    # 10 at 20 became 20 at 10.
    assert await _results(session, test_workspace) == (Decimal("40.00"),) * 3


async def test_the_results_are_in_the_primary_currency(session, test_user, test_workspace, tuesday):
    await _holding(session, test_user, test_workspace, "SUZB3.SA", units=Decimal("100"), currency="USD")

    assert await _results(session, test_workspace) == (Decimal("1000.00"), Decimal("2000.00"), Decimal("3000.00"))


async def test_a_saved_price_has_no_result(session, test_user, test_workspace, tuesday):
    await _holding(session, test_user, test_workspace, "SUZB3.SA")

    [position] = (await _read(session, test_workspace, FakeQuotes())).positions

    assert (position.week_change_primary, position.month_change_primary, position.year_change_primary) == (None,) * 3


def test_the_closes_before_the_week_month_and_year_come_with_the_latest():
    days = ["2025-12-30", "2026-11-30", "2026-12-01", "2026-12-18", "2026-12-21", "2026-12-22"]
    closes = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0, 6.0], index=pd.DatetimeIndex(days))
    with patch("app.core.app_clock.app_today", return_value=date(2026, 12, 22)):
        latest = _last_decimal_close(closes)
        listed_this_week = _last_decimal_close(closes[-2:])

    assert latest is not None and listed_this_week is not None
    assert (latest.price, latest.previous) == (Decimal("6.0"), Decimal("5.0"))
    assert (latest.before_week, latest.before_month, latest.before_year) == (Decimal("4.0"), Decimal("2.0"), Decimal("1.0"))
    assert (listed_this_week.before_week, listed_this_week.before_month, listed_this_week.before_year) == (None,) * 3
    # Kept through the shared cache.
    assert _close_from_cache(_close_to_cache(latest)) == latest


@pytest.mark.parametrize(("repeated", "expected"), [(9, Decimal("71.25")), (10, None)])
def test_a_close_the_source_stopped_updating_starts_no_period(repeated, expected):
    """B5P211 stayed at 71.25 for weeks around the new year, while trading near 101."""
    before = pd.date_range(end="2025-12-31", periods=repeated + 1, freq="B")
    index = before.append(pd.DatetimeIndex(["2026-01-08", "2026-12-18", "2026-12-22"]))
    closes = pd.Series([70.0] + [71.25] * repeated + [101.92, 117.0, 117.24], index=index)
    with patch("app.core.app_clock.app_today", return_value=date(2026, 12, 22)):
        latest = _last_decimal_close(closes)

    assert latest is not None
    assert latest.before_year == expected
    assert (latest.price, latest.before_week) == (Decimal("117.24"), Decimal("117.0"))


def test_a_symbol_that_stopped_trading_has_no_latest_close():
    index = pd.date_range("2026-11-02", periods=30, freq="B")
    closes = pd.Series([1.0] * 15 + [float("nan")] * 15, index=index)

    assert _last_decimal_close(closes) is None


async def test_a_withdrawal_without_proof_keeps_its_last_price(session, test_user, test_workspace):
    """ADR 0106: the market doesn't move it until the sale is settled."""
    await _holding(
        session, test_user, test_workspace, "SUZB3.SA",
        external_metadata={UNCONFIRMED_WITHDRAWAL_METADATA_KEY: True},
    )
    provider = FakeQuotes({"SUZB3.SA": ("48.57", "49.75"), "USDBRL=X": ("5.00", "4.90")})

    [position] = (await _read(session, test_workspace, provider)).positions

    assert position.unconfirmed_withdrawal
    assert position.price == Decimal("40")
    assert position.value == Decimal("16000.00")
    assert position.day_change is None and position.year_change_primary is None

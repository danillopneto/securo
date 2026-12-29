"""The investments report's read (ADR F0011)."""

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import patch

import pytest
from httpx import AsyncClient

from app.core.app_clock import app_today
from app.models.asset import Asset
from app.models.asset_group import AssetGroup
from app.models.asset_value import AssetValue
from app.models.fx_rate import FxRate
from app.models.workspace import Workspace
from app.providers.market_price import LatestClose, MarketPriceProvider
from app.services.investments_service import classify, get_investments


class FakeQuotes(MarketPriceProvider):
    def __init__(self, **prices: str):
        self._prices = prices

    async def search(self, query, limit=20):
        return []

    async def get_quote(self, symbol):
        raise AssertionError("the report only uses the batch read")

    async def get_latest_closes(self, symbols):
        fetched = datetime(2026, 12, 15, tzinfo=timezone.utc)
        return {
            s: LatestClose(Decimal(self._prices[s.split(".")[0]]), app_today(), None, fetched)
            if s.split(".")[0] in self._prices
            else None
            for s in symbols
        }


async def _asset(session, user, workspace, name, value=None, **over) -> Asset:
    fields = {"type": "investment", "currency": "BRL", "valuation_method": "manual"} | over
    asset = Asset(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name=name, **fields
    )
    session.add(asset)
    await session.flush()
    if value is not None:
        session.add(
            AssetValue(
                asset_id=asset.id, workspace_id=workspace.id, amount=Decimal(value),
                date=app_today(), source="manual",
            )
        )
        await session.flush()
    return asset


async def _read(session, workspace, currency="BRL", **prices):
    read = await get_investments(
        session, workspace.id, currency, market_provider=FakeQuotes(**prices)
    )
    return {position.name: position for position in read.positions}


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"external_metadata": {"type": "FIXED_INCOME", "subtype": "CDB"}}, ("fixed_income", "CDB")),
        ({"external_metadata": {"type": "FIXED_INCOME", "subtype": None}}, ("fixed_income", "FIXED_INCOME")),
        ({"external_metadata": {"type": "MUTUAL_FUND", "subtype": "X"}}, ("fund", "fund")),
        # What the person picked wins over what the bank reports.
        ({"type": "reit", "external_metadata": {"type": "EQUITY"}}, ("reit", "reit")),
        ({"type": "bdr"}, ("stock", "bdr")),
        ({"type": "fund", "ticker": "TD:SELIC-2029"}, ("fixed_income", "TREASURY")),
        ({"external_id": "reserved:abc"}, ("reserve", "reserve")),
        ({"name": "LCD BNDES (84%) - MAR/2030"}, ("fixed_income", "LCD")),
        ({"name": "lig liquidez"}, ("fixed_income", "LIG")),
        ({"name": "Tesouro Selic 2031"}, ("fixed_income", "TREASURY")),
        ({"name": "Debênture Vale"}, ("fixed_income", "DEBENTURES")),
        # Only a whole first word counts.
        ({"name": "Licença LCD"}, ("other", "other")),
        ({"name": "Lcdx"}, ("other", "other")),
        ({"external_metadata": {"type": 3}}, ("other", "other")),
    ],
)
def test_classes(fields, expected):
    assert classify(Asset(**({"name": "Holding", "type": "investment"} | fields))) == expected


async def test_values_each_kind_of_holding_from_its_own_source(session, test_user, test_workspace):
    wallet = AssetGroup(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Inter"
    )
    session.add(wallet)
    await session.flush()
    await _asset(
        session, test_user, test_workspace, "CDB - BANCO", "10374.00",
        purchase_price=Decimal("10000"), group_id=wallet.id,
    )
    await _asset(session, test_user, test_workspace, "Box", "500", external_id="reserved:1")
    await _asset(
        session, test_user, test_workspace, "Suzano", type="stock", ticker="SUZB3.SA",
        valuation_method="market_price", units=Decimal("10"), last_price=Decimal("40"),
        purchase_price=Decimal("500"),
    )

    read = await _read(session, test_workspace, SUZB3="48.57")

    cdb = read["CDB - BANCO"]
    assert (cdb.wallet_name, cdb.invested, cdb.value_primary) == (
        "Inter", Decimal("10000"), Decimal("10374.00"),
    )
    assert (read["Box"].invested, read["Box"].value) == (None, Decimal("500.00"))
    # The live quote, as on the stock market page, not the saved price.
    assert read["Suzano"].value == Decimal("485.70")


async def test_leaves_out_what_is_no_open_investment(
    session, test_user, test_workspace
):
    other = Workspace(id=uuid.uuid4(), name="Other", kind="personal", created_by_user_id=test_user.id, default_currency="BRL", locale="pt-BR")
    session.add(other)
    await session.flush()
    for kind in ("real_estate", "vehicle", "valuable"):
        await _asset(session, test_user, test_workspace, kind, "1", type=kind)
    await _asset(session, test_user, test_workspace, "Sold", "1", sell_date=app_today())
    await _asset(session, test_user, test_workspace, "Archived", "1", is_archived=True)
    await _asset(session, test_user, other, "Elsewhere", "1")
    await _asset(session, test_user, test_workspace, "Kept", "1")

    assert list(await _read(session, test_workspace)) == ["Kept"]


async def test_converts_a_foreign_holding_or_says_it_cannot(session, test_user, test_workspace):
    session.add(
        FxRate(base_currency="USD", quote_currency="BRL", date=app_today(), rate=Decimal("5"), source="test")
    )
    await _asset(
        session, test_user, test_workspace, "Bond", "110", currency="USD",
        purchase_price=Decimal("100"),
    )
    await _asset(session, test_user, test_workspace, "Unknown", "110", currency="XTS")

    read = await _read(session, test_workspace)

    assert (read["Bond"].invested_primary, read["Bond"].value_primary) == (500, 550)
    assert (read["Unknown"].value, read["Unknown"].value_primary) == (110, None)


async def test_endpoint_is_open_to_a_viewer_and_closed_without_a_session(
    client: AsyncClient, session, test_user, test_workspace, viewer_auth_headers
):
    await _asset(session, test_user, test_workspace, "CDB", "10")
    await session.commit()

    with patch(
        "app.services.stock_market_service.get_market_price_provider", return_value=FakeQuotes()
    ):
        response = await client.get("/api/investments", headers=viewer_auth_headers)
    anonymous = await client.get("/api/investments")

    assert response.status_code == 200, response.text
    assert response.json()["positions"][0]["asset_class"] == "fixed_income"
    assert anonymous.status_code == 401


async def test_a_renamed_holding_shows_the_name_the_person_gave(session, test_user, test_workspace):
    """The bank's name still says what kind of bond it is (ADR 0092)."""
    await _asset(session, test_user, test_workspace, "CDB - BANCO X", value="100", display_name="Reserva")

    [position] = (await _read(session, test_workspace)).values()

    assert (position.name, position.asset_class, position.type) == ("Reserva", "fixed_income", "CDB")

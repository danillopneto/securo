"""A synced fixed-income holding's rate and maturity (ADR F0015), and who owes it (ADR F0016)."""

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset import Asset
from app.models.bank_connection import BankConnection
from app.providers.base import HoldingData
from app.schemas.asset import FixedIncomeTermsRead
from app.services.connection_service import _sync_holdings
from app.services.fixed_income_terms import terms_from_metadata
from tests.test_sync_holdings import (  # noqa: F401 - autouse fixture
    _MockProvider,
    _register_mock_provider,
)


def _meta(**fields) -> dict:
    return {"type": "FIXED_INCOME", "subtype": "CDB"} | fields


# Each shape below is one a Pluggy connection really sent.
@pytest.mark.parametrize(
    ("fields", "index", "percent", "spread"),
    [
        # A share of CDI, with the fixed rate zero or missing.
        ({"rateType": "CDI", "rate": 113, "fixedAnnualRate": 0}, "cdi", 113, None),
        ({"rateType": "CDI", "rate": 120, "fixedAnnualRate": None}, "cdi", 120, None),
        # Marked CDI with no share of it: a fixed-rate CDB.
        ({"rateType": "CDI", "rate": 0, "fixedAnnualRate": 14.52}, "pre", None, 14.52),
        # IPCA + spread, sent two ways.
        ({"rateType": "IPCA", "rate": 100, "fixedAnnualRate": 7.9}, "ipca", None, 7.9),
        ({"rateType": "IPCA", "rate": 5.23, "fixedAnnualRate": None}, "ipca", None, 5.23),
        # Tesouro Selic.
        ({"rateType": "SELIC", "rate": 100.0738}, "selic", 100.0738, None),
        # No index: a fixed rate, in either field.
        ({"rateType": None, "rate": 100, "fixedAnnualRate": 11.48}, "pre", None, 11.48),
        ({"rateType": None, "rate": None, "fixedAnnualRate": 12.79}, "pre", None, 12.79),
        ({"rateType": None, "rate": 0, "fixedAnnualRate": 11.38}, "pre", None, 11.38),
        # A share of CDI and a fixed rate on top.
        ({"rateType": "cdi", "rate": 100, "fixedAnnualRate": 1.5}, "cdi", 100, 1.5),
    ],
)
def test_the_rate_is_read_whichever_way_it_was_sent(fields, index, percent, spread):
    terms = terms_from_metadata(_meta(**fields))
    assert terms is not None
    assert (terms.index, terms.percent, terms.spread) == (index, percent, spread)


def test_grace_period_issuer_and_tax_exemption_come_along():
    terms = terms_from_metadata(_meta(
        rateType="CDI", rate=117, gracePeriodDate="2027-04-15T03:00:00.000Z",
        issuer="  INTER DTVM  ", taxExempt=True,
    ))
    assert terms == FixedIncomeTermsRead(
        index="cdi", percent=117, grace_period_date=date(2027, 4, 15),
        issuer="INTER DTVM", tax_exempt=True, subtype="cdb",
    )


@pytest.mark.parametrize(
    "metadata",
    [
        None,
        "not a dict",
        {"type": "EQUITY", "rateType": "CDI", "rate": 100},
        _meta(),
        _meta(rateType="IPCA", rate=100),  # all of the index and no spread: unreadable
        _meta(rateType="SELIC"),
        _meta(rateType="CDI", rate="abc", gracePeriodDate="soon", taxExempt="yes", issuer=" "),
        _meta(rateType="CDI", rate=float("nan")),
        _meta(rateType="CDI", rate=True),
    ],
)
def test_nothing_readable_gives_none(metadata):
    assert terms_from_metadata(metadata) is None


def test_an_unknown_index_leaves_the_rate_out_but_keeps_the_rest():
    terms = terms_from_metadata(_meta(rateType="IGPM", fixedAnnualRate=6, issuer="ACME"))
    assert terms == FixedIncomeTermsRead(issuer="ACME", subtype="cdb")


# What Inter really sends for a debenture: its own DTVM as the issuer, no debtor.
_DEBENTURE = {
    "type": "FIXED_INCOME", "subtype": "DEBENTURES", "code": "CMIN22", "debtor": None,
    "issuer": "INTER DISTRIBUIDORA DE TITULOS E VALORES MOBILIARIOS LTDA",
    "rateType": "IPCA", "rate": 100, "fixedAnnualRate": 6.9,
}


@pytest.mark.parametrize("subtype", ["CRI", "CRA", "DEBENTURES", "debentures"])
def test_a_credit_bonds_bank_is_its_distributor_not_its_issuer(subtype):
    terms = terms_from_metadata(_DEBENTURE | {"subtype": subtype})
    assert terms is not None
    assert terms.issuer is None
    assert terms.distributor == "INTER DISTRIBUIDORA DE TITULOS E VALORES MOBILIARIOS LTDA"
    assert (terms.subtype, terms.code, terms.debtor) == (subtype.lower(), "CMIN22", None)


def _terms(metadata: dict, entered_debtor: str | None = None) -> FixedIncomeTermsRead:
    terms = terms_from_metadata(metadata, entered_debtor)
    assert terms is not None
    return terms


def test_the_debtor_is_the_typed_one_else_the_banks():
    sent = _DEBENTURE | {"debtor": "  CSN   MINERACAO S.A. "}
    assert _terms(sent).debtor == "CSN MINERACAO S.A."
    assert _terms(sent, "CSN Mineração").debtor == "CSN Mineração"
    assert _terms(_DEBENTURE, "CSN Mineração").debtor == "CSN Mineração"
    assert _terms(sent, "   ").debtor == "CSN MINERACAO S.A."


def test_a_bank_bond_keeps_its_issuer_and_takes_no_debtor():
    terms = _terms(_meta(issuer="BANCO C6 S.A.", debtor="X", code="CDB123"), "Y")
    assert (terms.issuer, terms.distributor, terms.debtor, terms.code) == (
        "BANCO C6 S.A.", None, None, "CDB123"
    )


@pytest_asyncio.fixture
async def conn(session: AsyncSession, test_user, test_workspace) -> BankConnection:
    connection = BankConnection(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, provider="mock",
        external_id="item-rf", institution_name="Bank", credentials={"item_id": "item-rf"},
        status="active", created_at=datetime.now(timezone.utc),
    )
    session.add(connection)
    await session.commit()
    return connection


async def _bond(session, user, workspace, connection, **over) -> Asset:
    fields = {
        "name": "CDB - BANCO C6 S.A.", "type": "investment", "currency": "BRL",
        "source": "mock", "external_id": "rf-1", "valuation_method": "manual",
        "external_metadata": _meta(rateType="CDI", rate=113, taxExempt=False),
    } | over
    asset = Asset(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id,
        connection_id=connection.id if connection else None, **fields,
    )
    session.add(asset)
    await session.commit()
    return asset


async def test_the_asset_list_carries_the_terms(
    client: AsyncClient, auth_headers, session, test_user, test_workspace, conn
):
    bond = await _bond(session, test_user, test_workspace, conn, maturity_date=date(2027, 3, 4))
    plain = await _bond(
        session, test_user, test_workspace, None, name="Casa", type="real_estate",
        external_id=None, source="manual", external_metadata=None,
    )

    response = await client.get("/api/assets", headers=auth_headers)

    assert response.status_code == 200, response.text
    by_id = {row["id"]: row for row in response.json()}
    assert by_id[str(bond.id)]["maturity_date"] == "2027-03-04"
    assert by_id[str(bond.id)]["fixed_income_terms"] == {
        "index": "cdi", "percent": 113.0, "spread": None,
        "grace_period_date": None, "issuer": None, "tax_exempt": False,
        "subtype": "cdb", "code": None, "debtor": None, "distributor": None,
    }
    assert by_id[str(bond.id)]["entered_debtor"] is None
    assert by_id[str(plain.id)]["fixed_income_terms"] is None


async def test_the_maturity_can_be_typed_and_taken_back(
    client: AsyncClient, auth_headers, session, test_user, test_workspace
):
    asset = await _bond(
        session, test_user, test_workspace, None, source="manual", external_id=None,
        external_metadata=None,
    )

    typed = await client.patch(
        f"/api/assets/{asset.id}", json={"maturity_date": "2028-06-17"}, headers=auth_headers
    )
    assert typed.status_code == 200, typed.text
    assert typed.json()["maturity_date"] == "2028-06-17"

    renamed = await client.patch(
        f"/api/assets/{asset.id}", json={"name": "CDB C6"}, headers=auth_headers
    )
    assert renamed.json()["maturity_date"] == "2028-06-17"

    cleared = await client.patch(
        f"/api/assets/{asset.id}", json={"maturity_date": None}, headers=auth_headers
    )
    assert cleared.json()["maturity_date"] is None


async def test_a_viewer_cannot_type_a_maturity(
    client: AsyncClient, viewer_auth_headers, session, test_user, test_workspace
):
    asset = await _bond(
        session, test_user, test_workspace, None, source="manual", external_id=None,
    )
    response = await client.patch(
        f"/api/assets/{asset.id}", json={"maturity_date": "2028-06-17"},
        headers=viewer_auth_headers,
    )
    assert response.status_code == 403
    await session.refresh(asset)
    assert asset.maturity_date is None


async def _sync(session, user, connection, maturity_date=None) -> None:
    _MockProvider._holdings = [HoldingData(
        external_id="rf-1", name="CDB - BANCO C6 S.A.", currency="BRL",
        current_value=Decimal("16399.40"), asset_type="investment",
        maturity_date=maturity_date,
    )]
    await _sync_holdings(session, user.id, connection, connection.credentials or {})
    await session.commit()


async def test_a_sync_without_a_maturity_keeps_the_typed_one(
    client: AsyncClient, auth_headers, session, test_user, test_workspace, conn
):
    asset = await _bond(session, test_user, test_workspace, conn)
    await client.patch(
        f"/api/assets/{asset.id}", json={"maturity_date": "2027-03-04"}, headers=auth_headers
    )

    await _sync(session, test_user, conn)
    await session.refresh(asset)
    assert asset.maturity_date == date(2027, 3, 4)

    await _sync(session, test_user, conn, maturity_date=date(2027, 3, 5))
    await session.refresh(asset)
    assert asset.maturity_date == date(2027, 3, 5)


async def test_a_debentures_debtor_can_be_typed_kept_by_a_sync_and_taken_back(
    client: AsyncClient, auth_headers, session, test_user, test_workspace, conn
):
    asset = await _bond(session, test_user, test_workspace, conn, external_metadata=_DEBENTURE)

    typed = await client.patch(
        f"/api/assets/{asset.id}", json={"entered_debtor": "  CSN  Mineração "},
        headers=auth_headers,
    )
    assert typed.status_code == 200, typed.text
    assert typed.json()["entered_debtor"] == "CSN Mineração"
    assert typed.json()["fixed_income_terms"]["debtor"] == "CSN Mineração"

    await _sync(session, test_user, conn)
    await session.refresh(asset)
    assert asset.entered_debtor == "CSN Mineração"

    asset.external_metadata = _DEBENTURE
    await session.commit()
    cleared = await client.patch(
        f"/api/assets/{asset.id}", json={"entered_debtor": " "}, headers=auth_headers
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["entered_debtor"] is None
    assert cleared.json()["fixed_income_terms"]["debtor"] is None


async def test_a_debtor_is_refused_on_a_bank_bond(
    client: AsyncClient, auth_headers, session, test_user, test_workspace, conn
):
    asset = await _bond(session, test_user, test_workspace, conn)
    response = await client.patch(
        f"/api/assets/{asset.id}", json={"entered_debtor": "ACME"}, headers=auth_headers
    )
    assert response.status_code == 422, response.text
    await session.refresh(asset)
    assert asset.entered_debtor is None


async def test_a_debtor_longer_than_the_column_is_refused(
    client: AsyncClient, auth_headers, session, test_user, test_workspace, conn
):
    asset = await _bond(session, test_user, test_workspace, conn, external_metadata=_DEBENTURE)
    response = await client.patch(
        f"/api/assets/{asset.id}", json={"entered_debtor": "x" * 256}, headers=auth_headers
    )
    assert response.status_code == 422


async def test_a_viewer_cannot_type_a_debtor(
    client: AsyncClient, viewer_auth_headers, session, test_user, test_workspace, conn
):
    asset = await _bond(session, test_user, test_workspace, conn, external_metadata=_DEBENTURE)
    response = await client.patch(
        f"/api/assets/{asset.id}", json={"entered_debtor": "ACME"}, headers=viewer_auth_headers
    )
    assert response.status_code == 403
    await session.refresh(asset)
    assert asset.entered_debtor is None

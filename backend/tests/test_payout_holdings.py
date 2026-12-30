"""Which holding a payout belongs to (ADR F0061). Every name and amount is made up."""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.models.asset import Asset
from app.models.asset_transaction import AssetTransaction
from app.models.payout import IN_HOLDING, NOT_IN_HOLDING, Payout
from app.services.payout_holdings import place

OWNER = uuid.uuid4()
BOUGHT = date(2025, 1, 10)
PAID = date(2025, 6, 13)


def holding(*trades, **fields) -> tuple[Asset, list[AssetTransaction]]:
    """Each trade is (kind, quantity, day); a split's quantity is (old, new)."""
    asset = Asset(**{
        "id": uuid.uuid4(), "user_id": OWNER, "name": "ABCD11", "ticker": "ABCD11.SA",
        "type": "reit", "currency": "BRL", "units": Decimal("10"), "is_archived": False, **fields,
    })
    rows = []
    for kind, quantity, day in trades:
        old, new = quantity if kind == "split" else (None, None)
        rows.append(AssetTransaction(
            asset_id=asset.id, kind=kind, quantity=Decimal(0 if kind == "split" else quantity),
            price=Decimal("1"), date=day, old_units=old, new_units=new,
        ))
    return asset, rows


def paid(quantity, broker="Broker A", day=PAID, **fields) -> Payout:
    return Payout(**{
        "id": uuid.uuid4(), "user_id": OWNER, "date": day, "kind": "yield", "code": "ABCD11",
        "name": "ABCD11 - FUND FII", "amount": Decimal("9.00"), "currency": "BRL",
        "quantity": None if quantity is None else Decimal(quantity), "unit_amount": Decimal("0.9"),
        "institution": broker, "source": "b3", **fields,
    })


def told(payouts, *holdings) -> list[str]:
    """What became of each payout: in a holding, out of all, or to be asked."""
    placed = place(payouts, [asset for asset, _ in holdings], [t for _, rows in holdings for t in rows])
    return [
        "ask" if p.id in placed.unsure else "in" if placed.payers[p.id] else "out" for p in payouts
    ]


def test_units_kept_at_another_broker_stay_out():
    own = holding(("buy", 70, BOUGHT))
    assert told([paid(70), paid(1, "Broker B")], own) == ["in", "out"]


def test_a_purchase_after_the_ex_date_does_not_make_room_for_them():
    own = holding(("buy", 70, BOUGHT), ("buy", 5, PAID - timedelta(days=9)))
    assert told([paid(70), paid(1, "Broker B")], own) == ["in", "out"]


def test_a_holding_moved_to_another_broker_keeps_what_both_paid():
    own = holding(("buy", 105, BOUGHT))
    later = PAID + timedelta(days=30)
    assert told([paid(105, "Broker B"), paid(105, "Broker A", later)], own) == ["in", "in"]


def test_a_holding_moved_in_part_adds_both_brokers_up():
    own = holding(("buy", 100, BOUGHT))
    assert told([paid(60), paid(40, "Broker B"), paid(3, "Broker C")], own) == ["in", "in", "out"]


def test_units_lent_out_are_paid_as_a_reimbursement():
    own = holding(("buy", 100, BOUGHT))
    assert told([paid(80), paid(20, kind="reimbursement")], own) == ["in", "in"]


def test_a_split_changes_what_the_units_are_checked_against():
    own = holding(("buy", 10, BOUGHT), ("split", (1, 10), date(2025, 3, 1)))
    assert told([paid(10, day=date(2025, 2, 14)), paid(100), paid(10, "Broker B")], own) == [
        "in", "in", "out",
    ]


def test_a_payment_long_after_its_ex_date_is_for_the_units_of_then():
    own = holding(("buy", 40, BOUGHT), ("buy", 60, date(2025, 2, 1)))
    assert told([paid(40)], own) == ["in"]


def test_fewer_units_than_ever_held_are_asked_about():
    own = holding(("buy", 1000, BOUGHT))
    assert told([paid(13, "Broker B")], own) == ["ask"]


def test_two_ways_to_reach_the_units_ask_only_about_the_difference():
    own = holding(("buy", 70, BOUGHT), ("buy", 1, PAID - timedelta(days=9)))
    assert told([paid(70), paid(1, "Broker B")], own) == ["in", "ask"]


def test_more_units_than_the_ledger_has_mean_it_misses_a_purchase():
    own = holding(("buy", 130, BOUGHT))
    assert told([paid(150), paid(1, "Broker B")], own) == ["in", "ask"]


@pytest.mark.parametrize("answer, expected", [(IN_HOLDING, "in"), (NOT_IN_HOLDING, "out")])
def test_the_answer_stands(answer, expected):
    own = holding(("buy", 1000, BOUGHT))
    assert told([paid(13, "Broker B", review=answer)], own) == [expected]


def test_what_can_not_be_checked_counts_from_the_first_purchase_on():
    own = holding(("buy", 10, BOUGHT))
    undated = holding(ticker="WXYZ11.SA", name="WXYZ11")
    payouts = [paid(None), paid(None, day=BOUGHT - timedelta(days=1)), paid(3, code="WXYZ11")]
    assert told(payouts, own, undated) == ["in", "out", "in"]


def test_a_title_is_not_checked_nor_dated():
    title = holding(("buy", 5000, PAID), name="CDB1", ticker=None, type="investment",
                    external_metadata={"code": "CDB1", "type": "FIXED_INCOME"})
    assert told([paid(5, code="CDB1", name="CDB - CDB1", day=BOUGHT)], title) == ["in"]


def test_two_holdings_share_what_was_paid_for_both():
    one, two = holding(("buy", 30, BOUGHT)), holding(("buy", 10, BOUGHT))
    payout = paid(40)
    placed = place([payout], [one[0], two[0]], [*one[1], *two[1]])
    assert placed.payers[payout.id] == [(one[0], Decimal("0.75")), (two[0], Decimal("0.25"))]


def test_money_taken_back_goes_where_the_payout_went():
    own = holding(("buy", 70, BOUGHT))
    small = {"amount": Decimal("0.90")}
    back = paid(1, "Broker B", PAID + timedelta(days=2), amount=Decimal("-0.90"))
    assert told([paid(70), paid(1, "Broker B", **small), back], own) == ["in", "out", "out"]


# --- Over the pages -----------------------------------------------------------


@pytest.fixture
async def moved(session, test_user, test_workspace):
    """1,000 units bought here, and 13 more another broker paid for."""
    asset, trades = holding(("buy", 1000, BOUGHT), units=Decimal(1000), user_id=test_user.id,
                            workspace_id=test_workspace.id, valuation_method="market_price")
    session.add(asset)
    await session.flush()
    rows = [paid(1000, day=PAID - timedelta(days=30)), paid(13, "Broker B", amount=Decimal("1.30"))]
    for row in [*trades, *rows]:
        row.workspace_id = test_workspace.id
    for row in rows:
        row.user_id, row.tax, row.is_dismissed = test_user.id, Decimal(0), False
    session.add_all([*trades, *rows])
    await session.commit()
    return asset, rows


@pytest.fixture
def received(client, auth_headers, monkeypatch):
    class Quotes:
        async def get_latest_closes(self, symbols):
            return {symbol: None for symbol in symbols}

    async def dividends(symbols):
        return {}

    monkeypatch.setattr("app.services.stock_market_service.get_market_price_provider", lambda: Quotes())
    monkeypatch.setattr("app.services.payout_assets_service.get_dividends", dividends)

    async def read(asset) -> set[Decimal]:
        """What each page says the holding received; one number when they agree."""
        async def get(path):
            response = await client.get(path, headers=auth_headers)
            assert response.status_code == 200, response.text
            return response.json()

        incomes = (await get(f"/api/assets/{asset.id}/incomes"))["items"]
        return {
            Decimal((await get("/api/payouts/assets"))["items"][0]["received"]),
            Decimal((await get("/api/stock-market"))["positions"][0]["payouts"]),
            Decimal((await get("/api/investments"))["positions"][0]["payouts"]),
            sum((Decimal(item["amount"]) for item in incomes), Decimal(0)),
        }

    return read


@pytest.mark.parametrize("in_holding, total", [(True, "10.30"), (False, "9.00")])
async def test_every_page_agrees_before_and_after_the_answer(
    client, auth_headers, viewer_auth_headers, moved, received, in_holding, total
):
    asset, [_, apart] = moved
    page = (await client.get("/api/payouts", headers=auth_headers)).json()
    assert [item["id"] for item in page["to_place"]] == [str(apart.id)]
    # The history has it, asked about or not.
    assert len(page["items"]) == 2

    path = f"/api/payouts/{apart.id}/place"
    body = {"in_holding": in_holding}
    assert (await client.post(path, json=body, headers=viewer_auth_headers)).status_code == 403
    assert (await client.post(path, json=body, headers=auth_headers)).status_code == 200

    assert await received(asset) == {Decimal(total)}
    page = (await client.get("/api/payouts", headers=auth_headers)).json()
    assert page["to_place"] == [] and len(page["items"]) == 2


async def test_only_an_imported_payout_is_placed(client, auth_headers):
    body = {"code": "ABCD11", "date": str(PAID), "amount": "1.00"}
    typed = (await client.post("/api/payouts", json=body, headers=auth_headers)).json()
    response = await client.post(
        f"/api/payouts/{typed['id']}/place", json={"in_holding": True}, headers=auth_headers
    )
    assert response.status_code == 409

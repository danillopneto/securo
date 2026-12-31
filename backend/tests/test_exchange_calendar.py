"""The days an exchange is closed (ADR F0065)."""

import uuid
from datetime import date
from decimal import Decimal
from unittest.mock import patch

import pytest

from app.models.asset import Asset
from app.services.exchange_calendar import exchange_day, exchange_days, exchange_of, is_open_on, last_session

# B3's own list for 2027 (Ofício Circular 057/2026-VNC), weekdays only.
B3_2027 = {
    date(2027, 1, 1), date(2027, 2, 8), date(2027, 2, 9), date(2027, 3, 26), date(2027, 4, 21),
    date(2027, 5, 27), date(2027, 9, 7), date(2027, 10, 12), date(2027, 11, 2), date(2027, 11, 15),
    date(2027, 12, 24), date(2027, 12, 31),
}


def test_the_calendar_has_the_days_b3_announced():
    weekdays = (date.fromordinal(n) for n in range(date(2027, 1, 1).toordinal(), date(2028, 1, 1).toordinal()))
    assert {d for d in weekdays if d.weekday() < 5 and not is_open_on("b3", d)} == B3_2027


@pytest.mark.parametrize(("ticker", "exchange"), [
    ("PETR4.SA", "b3"), ("petr4.sa", "b3"), ("VOO", "new_york"), ("BRK-B", "new_york"),
    ("SHEL.L", None), ("", None), (None, None),
])
def test_the_suffix_says_where_a_symbol_trades(ticker, exchange):
    assert exchange_of(ticker) == exchange


@pytest.mark.parametrize(("exchange", "day", "back"), [
    ("b3", date(2026, 12, 31), date(2027, 1, 4)),  # Then New Year's Day and a weekend.
    ("new_york", date(2026, 12, 31), None),
    ("new_york", date(2027, 1, 1), date(2027, 1, 4)),
    ("b3", date(2027, 1, 2), date(2027, 1, 4)),  # Saturday.
    ("new_york", date(2027, 1, 18), date(2027, 1, 19)),
    ("b3", date(2027, 1, 18), None),
    ("b3", date(2027, 2, 6), date(2027, 2, 10)),  # The weekend before Carnival.
])
def test_a_closed_day_says_when_trading_is_back(exchange, day, back):
    found = exchange_day(exchange, day)
    assert (found.is_open, found.next_session) == (back is None, back)


def test_the_last_session_is_the_day_itself_or_the_one_before_the_close():
    assert last_session("b3", date(2026, 12, 30)) == date(2026, 12, 30)
    assert last_session("b3", date(2027, 1, 3)) == date(2026, 12, 30)
    assert last_session("new_york", date(2027, 1, 3)) == date(2026, 12, 31)


def test_only_the_exchanges_of_the_holdings_are_there():
    day = date(2026, 12, 31)
    assert [e.exchange for e in exchange_days(["VOO", "PETR4.SA", "VT"], day)] == ["b3", "new_york"]
    assert [e.exchange for e in exchange_days(["VOO", "SHEL.L"], day)] == ["new_york"]
    assert exchange_days(["SHEL.L"], day) == []


async def test_the_page_has_the_exchanges_of_its_holdings(
    client, session, auth_headers, test_user, test_workspace, monkeypatch
):
    class Quotes:
        async def get_latest_closes(self, symbols):
            return {}

    monkeypatch.setattr(
        "app.services.stock_market_service.get_market_price_provider", lambda: Quotes()
    )
    session.add(Asset(
        id=uuid.uuid4(), workspace_id=test_workspace.id, user_id=test_user.id, name="A",
        ticker="AAAA3.SA", type="stock", currency="BRL", units=Decimal("1"),
        valuation_method="market_price",
    ))
    await session.commit()
    with patch("app.services.stock_market_service.app_today", return_value=date(2026, 12, 31)):
        response = await client.get("/api/stock-market", headers=auth_headers)

    assert response.status_code == 200, response.text
    assert response.json()["exchanges"] == [
        {"exchange": "b3", "is_open": False, "next_session": "2027-01-04"}
    ]
    assert response.json()["positions"][0]["exchange"] == "b3"

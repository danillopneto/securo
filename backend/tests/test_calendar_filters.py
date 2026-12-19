"""The calendar shows what the list's filters show (calendar_filters).

What a filter hides leaves the day's items and its income and expense totals,
never the ending balance, which stays the balance of the accounts.
"""
import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.services.calendar_filters import CalendarFilters
from app.services.transaction_calendar_service import get_transaction_calendar

JULY = date(2026, 7, 1)


@pytest_asyncio.fixture
async def setup(session: AsyncSession, test_user, test_workspace):
    def add_category(name, is_income=False):
        return Category(
            id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
            name=name, icon="tag", color="#000000", is_income=is_income,
        )

    account = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        name="Conta", type="checking", balance=Decimal("0"), currency="BRL",
    )
    market, salary, fun = add_category("Mercado"), add_category("Salário", True), add_category("Lazer")
    session.add_all([account, market, salary, fun])
    await session.flush()

    def tx(description, amount, day, kind, category, status="posted"):
        return Transaction(
            id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
            account_id=account.id, category_id=category.id, description=description,
            amount=Decimal(amount), currency="BRL", date=date(2026, 7, day), type=kind,
            source="manual", status=status,
        )

    rows = {
        "salary": tx("Salário julho", "1000", 2, "credit", salary),
        "market": tx("Mercado Tático", "200", 5, "debit", market),
        "cinema": tx("Cinema", "50", 5, "debit", fun),
        "market_pending": tx("Mercado Jampa", "80", 20, "debit", market, status="pending"),
    }
    rent = RecurringTransaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        account_id=account.id, category_id=fun.id, description="Clube",
        amount=Decimal("300"), currency="BRL", type="debit", frequency="monthly",
        start_date=date(2026, 7, 10), next_occurrence=date(2026, 7, 10),
    )
    session.add_all([*rows.values(), rent])
    await session.commit()
    return {"account": account, "market": market, "salary": salary, "fun": fun, "rows": rows}


async def _calendar(session, test_user, test_workspace, filters=None):
    calendar = await get_transaction_calendar(
        session, test_workspace.id, test_user.id, month=JULY, filters=filters,
    )
    return {day.date: day for day in calendar.days}


def _descriptions(days):
    return sorted(item.description for day in days.values() for item in day.items)


@pytest.mark.asyncio
async def test_a_category_filter_shows_and_totals_only_that_category(
    session, test_user, test_workspace, setup
):
    unfiltered = await _calendar(session, test_user, test_workspace)
    filtered = await _calendar(
        session, test_user, test_workspace,
        CalendarFilters(category_ids=[setup["market"].id]),
    )

    assert _descriptions(filtered) == ["Mercado Jampa", "Mercado Tático"]
    july_5 = filtered[date(2026, 7, 5)]
    assert july_5.expense == 200.0
    assert july_5.actual_count == 1
    assert filtered[date(2026, 7, 2)].income == 0.0
    assert filtered[date(2026, 7, 10)].projected_count == 0
    # The balance is the account's, whatever is shown.
    for day, unfiltered_day in unfiltered.items():
        assert filtered[day].ending_balance == unfiltered_day.ending_balance


@pytest.mark.asyncio
async def test_a_projection_passes_a_filter_it_matches(
    session, test_user, test_workspace, setup
):
    days = await _calendar(
        session, test_user, test_workspace,
        CalendarFilters(category_ids=[setup["fun"].id]),
    )

    assert _descriptions(days) == ["Cinema", "Clube"]
    assert days[date(2026, 7, 10)].projected_expense == 300.0


@pytest.mark.asyncio
async def test_search_and_type_combine_as_in_the_list(
    session, test_user, test_workspace, setup
):
    days = await _calendar(
        session, test_user, test_workspace,
        CalendarFilters(q="mercado", status="posted"),
    )

    assert _descriptions(days) == ["Mercado Tático"]

    days = await _calendar(session, test_user, test_workspace, CalendarFilters(type="income"))
    assert _descriptions(days) == ["Salário julho"]


@pytest.mark.asyncio
async def test_a_filter_only_a_real_row_answers_leaves_no_projection(
    session, test_user, test_workspace, setup
):
    days = await _calendar(
        session, test_user, test_workspace, CalendarFilters(flagged=True),
    )

    assert _descriptions(days) == []


@pytest.mark.asyncio
async def test_no_filter_keeps_the_calendar_as_it_was(
    session, test_user, test_workspace, setup
):
    before = await _calendar(session, test_user, test_workspace)
    after = await _calendar(session, test_user, test_workspace, CalendarFilters())

    assert _descriptions(after) == _descriptions(before)
    assert _descriptions(after) == [
        "Cinema", "Clube", "Mercado Jampa", "Mercado Tático", "Salário julho",
    ]


@pytest.mark.asyncio
async def test_the_route_reads_the_filters_and_several_accounts(
    client, auth_headers, session, test_user, test_workspace, setup
):
    other = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        name="Outra", type="checking", balance=Decimal("0"), currency="BRL",
    )
    session.add(other)
    await session.commit()

    response = await client.get(
        "/api/transactions/calendar",
        headers=auth_headers,
        params={
            "month": "2026-07-01",
            "account_ids": [str(setup["account"].id), str(other.id)],
            "category_ids": [str(setup["market"].id)],
            "q": "tico",
        },
    )

    assert response.status_code == 200, response.text
    items = [item["description"] for day in response.json()["days"] for item in day["items"]]
    assert items == ["Mercado Tático"]

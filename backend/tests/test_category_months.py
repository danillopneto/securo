"""The categories-by-month report (ADR F0004)."""
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.models.transaction_category_line import TransactionCategoryLine
from app.services.category_months_service import (
    get_category_month_transactions,
    get_category_months,
    shift_month,
)

pytestmark = pytest.mark.asyncio


async def test_shift_month_crosses_year_boundaries():
    assert shift_month(date(2026, 1, 1), -1) == date(2025, 12, 1)
    assert shift_month(date(2026, 12, 1), 1) == date(2027, 1, 1)


async def _account(session: AsyncSession, user, name: str) -> Account:
    account = Account(
        id=uuid.uuid4(), user_id=user.id, name=name, type="checking",
        balance=Decimal("0"), currency="BRL",
    )
    session.add(account)
    await session.commit()
    return account


async def _category(session: AsyncSession, user, name: str, **extra) -> Category:
    category = Category(id=uuid.uuid4(), user_id=user.id, name=name, icon="piggy-bank", color="#22C55E", **extra)
    session.add(category)
    await session.commit()
    return category


def _txn(user, account, amount, day, typ, category=None, **extra) -> Transaction:
    return Transaction(
        id=uuid.uuid4(), user_id=user.id, account_id=account.id,
        category_id=category.id if category else None, description="TXN",
        amount=Decimal(amount), date=day, type=typ,
        created_at=datetime.now(timezone.utc), **{"source": "manual", **extra},
    )


def _this_month() -> date:
    return app_today().replace(day=1)


async def test_counts_every_account_and_nets_debits_but_not_ignored_rows(
    session: AsyncSession, test_user, test_workspace,
):
    mine = await _account(session, test_user, "Mine")
    hers = await _account(session, test_user, "Hers")
    dividends = await _category(session, test_user, "Dividendos")
    savings = await _category(session, test_user, "Rendimentos")
    ignored_category = await _category(session, test_user, "Ignorada", is_ignored=True)
    salary = await _category(session, test_user, "Salário")
    month = _this_month()
    last_month = shift_month(month, -1)
    session.add_all([
        _txn(test_user, mine, "10.00", month, "credit", dividends),
        _txn(test_user, mine, "1.50", month, "debit", dividends),  # tax withheld
        _txn(test_user, hers, "20.00", month, "credit", dividends),
        _txn(test_user, mine, "2.54", month, "credit", savings),
        _txn(test_user, mine, "4.00", last_month, "credit", savings),
        # Never counted: an ignored row (a duplicate) or an ignored category.
        _txn(test_user, mine, "10.00", month, "credit", dividends, is_ignored=True),
        _txn(test_user, mine, "50.00", month, "credit", ignored_category),
        _txn(test_user, mine, "5000.00", month, "credit", salary),
        # Never counted: pending or an opening balance.
        _txn(test_user, mine, "99.00", month, "credit", dividends, status="pending"),
        _txn(test_user, mine, "99.00", month, "credit", dividends, source="opening_balance"),
    ])
    await session.commit()

    report = await get_category_months(
        session, test_workspace.id, month, 2, [dividends.id, savings.id, ignored_category.id],
        primary_currency="BRL",
    )

    assert report.months == [
        f"{last_month.year:04d}-{last_month.month:02d}",
        f"{month.year:04d}-{month.month:02d}",
    ]
    by_label = {row.label: row for row in report.rows}
    assert list(by_label) == ["Dividendos", "Rendimentos"]
    assert by_label["Dividendos"].values == [Decimal("0.00"), Decimal("28.50")]
    assert by_label["Rendimentos"].values == [Decimal("4.00"), Decimal("2.54")]
    assert report.totals == [Decimal("4.00"), Decimal("31.04")]
    assert report.total == Decimal("35.04")


async def test_leaves_out_rows_dated_after_today(
    session: AsyncSession, test_user, test_workspace,
):
    account = await _account(session, test_user, "Mine")
    dividends = await _category(session, test_user, "Dividendos")
    tomorrow = app_today() + timedelta(days=1)
    session.add(_txn(test_user, account, "99.00", tomorrow, "credit", dividends))
    await session.commit()

    report = await get_category_months(
        session, test_workspace.id, tomorrow.replace(day=1), 1, [dividends.id], "BRL",
    )

    assert report.total == Decimal("0")


async def test_filters_by_account(session: AsyncSession, test_user, test_workspace):
    mine = await _account(session, test_user, "Mine")
    hers = await _account(session, test_user, "Hers")
    dividends = await _category(session, test_user, "Dividendos")
    month = _this_month()
    session.add_all([
        _txn(test_user, mine, "10.00", month, "credit", dividends),
        _txn(test_user, hers, "20.00", month, "credit", dividends),
    ])
    await session.commit()

    only_hers = await get_category_months(
        session, test_workspace.id, month, 1, [dividends.id], "BRL", account_ids=[hers.id],
    )
    none = await get_category_months(
        session, test_workspace.id, month, 1, [dividends.id], "BRL", account_ids=[],
    )

    assert only_hers.total == Decimal("20.00")
    assert none.total == Decimal("0")
    assert [row.label for row in none.rows] == ["Dividendos"]


async def test_split_row_counts_only_its_part_in_the_chosen_category(
    session: AsyncSession, test_user, test_workspace,
):
    account = await _account(session, test_user, "Mine")
    dividends = await _category(session, test_user, "Dividendos")
    other = await _category(session, test_user, "Outros")
    month = _this_month()
    txn = _txn(test_user, account, "100.00", month, "credit", dividends)
    session.add(txn)
    await session.flush()
    session.add_all([
        TransactionCategoryLine(
            transaction_id=txn.id, category_id=dividends.id, amount=Decimal("30.00"), position=0,
        ),
        TransactionCategoryLine(
            transaction_id=txn.id, category_id=other.id, amount=Decimal("70.00"), position=1,
        ),
    ])
    await session.commit()

    report = await get_category_months(session, test_workspace.id, month, 1, [dividends.id], "BRL")

    assert report.total == Decimal("30.00")


async def test_no_categories_reads_nothing(session: AsyncSession, test_user, test_workspace):
    report = await get_category_months(session, test_workspace.id, _this_month(), 3, [], "BRL")
    assert report.rows == []
    assert report.totals == [Decimal("0")] * 3


async def test_endpoint_ignores_a_category_from_another_workspace(
    client: AsyncClient, auth_headers, session: AsyncSession, test_user,
):
    from app.services.workspace_service import create_workspace

    other_ws = await create_workspace(session, name="Other", creator=test_user)
    foreign = Category(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=other_ws.id,
        name="Foreign", icon="x", color="#000000",
    )
    session.add(foreign)
    await session.commit()

    response = await client.get(
        "/api/reports/category-months",
        params={"category_ids": [str(foreign.id)], "months": 3},
        headers=auth_headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["rows"] == []
    assert len(body["months"]) == 3


async def test_endpoint_rejects_too_many_months(client: AsyncClient, auth_headers):
    response = await client.get("/api/reports/category-months", params={"months": 25}, headers=auth_headers)
    assert response.status_code == 422


async def test_month_detail_lists_the_rows_behind_the_months_total(
    session: AsyncSession, test_user, test_workspace,
):
    mine = await _account(session, test_user, "Mine")
    hers = await _account(session, test_user, "Hers")
    dividends = await _category(session, test_user, "Dividendos")
    other = await _category(session, test_user, "Outros")
    month = _this_month()
    split = _txn(test_user, mine, "100.00", month, "credit", dividends)
    session.add_all([
        _txn(test_user, mine, "10.00", month, "credit", dividends),
        _txn(test_user, mine, "1.50", month, "debit", dividends),
        _txn(test_user, hers, "20.00", month, "credit", dividends),
        split,
        # Not in the month's total, so not in its detail either.
        _txn(test_user, mine, "10.00", month, "credit", dividends, is_ignored=True),
        _txn(test_user, mine, "99.00", month, "credit", dividends, status="pending"),
        _txn(test_user, mine, "7.00", shift_month(month, -1), "credit", dividends),
        _txn(test_user, mine, "5000.00", month, "credit", other),
    ])
    await session.flush()
    session.add_all([
        TransactionCategoryLine(
            transaction_id=split.id, category_id=dividends.id, amount=Decimal("30.00"), position=0,
        ),
        TransactionCategoryLine(
            transaction_id=split.id, category_id=other.id, amount=Decimal("70.00"), position=1,
        ),
    ])
    await session.commit()

    report = await get_category_months(session, test_workspace.id, month, 1, [dividends.id], "BRL")
    detail = await get_category_month_transactions(
        session, test_workspace.id, month, [dividends.id], "BRL",
    )

    assert detail.month == f"{month.year:04d}-{month.month:02d}"
    assert sorted(item.amount for item in detail.items) == [
        Decimal("-1.50"), Decimal("10.00"), Decimal("20.00"), Decimal("30.00"),
    ]
    assert {item.account_name for item in detail.items} == {"Mine", "Hers"}
    assert {item.category_id for item in detail.items} == {str(dividends.id)}
    assert detail.total == report.total == Decimal("58.50")

    only_hers = await get_category_month_transactions(
        session, test_workspace.id, month, [dividends.id], "BRL", account_ids=[hers.id],
    )
    none = await get_category_month_transactions(
        session, test_workspace.id, month, [dividends.id], "BRL", account_ids=[],
    )
    assert [item.amount for item in only_hers.items] == [Decimal("20.00")]
    assert none.items == []


async def test_month_detail_leaves_out_rows_dated_after_today(
    session: AsyncSession, test_user, test_workspace,
):
    account = await _account(session, test_user, "Mine")
    dividends = await _category(session, test_user, "Dividendos")
    tomorrow = app_today() + timedelta(days=1)
    session.add(_txn(test_user, account, "99.00", tomorrow, "credit", dividends))
    await session.commit()

    detail = await get_category_month_transactions(
        session, test_workspace.id, tomorrow.replace(day=1), [dividends.id], "BRL",
    )

    assert detail.items == []


async def test_month_detail_endpoint_ignores_another_workspaces_category(
    client: AsyncClient, auth_headers, session: AsyncSession, test_user,
):
    from app.services.workspace_service import create_workspace

    other_ws = await create_workspace(session, name="Other", creator=test_user)
    account = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=other_ws.id, name="Theirs",
        type="checking", balance=Decimal("0"), currency="BRL",
    )
    foreign = Category(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=other_ws.id,
        name="Foreign", icon="x", color="#000000",
    )
    session.add_all([account, foreign])
    await session.flush()
    month = _this_month()
    session.add(Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=other_ws.id, account_id=account.id,
        category_id=foreign.id, description="Theirs", amount=Decimal("10.00"), date=month,
        type="credit", source="manual", created_at=datetime.now(timezone.utc),
    ))
    await session.commit()

    response = await client.get(
        "/api/reports/category-months/transactions",
        params={"month": f"{month.year:04d}-{month.month:02d}", "category_ids": [str(foreign.id)]},
        headers=auth_headers,
    )

    assert response.status_code == 200, response.text
    assert response.json()["items"] == []


async def test_month_detail_endpoint_requires_a_valid_month(client: AsyncClient, auth_headers):
    missing = await client.get("/api/reports/category-months/transactions", headers=auth_headers)
    invalid = await client.get(
        "/api/reports/category-months/transactions", params={"month": "2026-13"}, headers=auth_headers,
    )
    assert missing.status_code == 422
    assert invalid.status_code == 422


async def test_detail_names_each_account_as_the_person_named_it(session: AsyncSession, test_user, test_workspace):
    # The name given in the app, not the bank's; an empty one counts as none.
    renamed = await _account(session, test_user, "NU PAGAMENTOS SA")
    renamed.display_name = "Nubank"
    blank = await _account(session, test_user, "ITAU UNIBANCO 1234")
    blank.display_name = ""
    dividends = await _category(session, test_user, "Dividendos")
    month = _this_month()
    session.add_all([
        _txn(test_user, renamed, "10.00", month, "credit", dividends),
        _txn(test_user, blank, "20.00", month, "credit", dividends),
    ])
    await session.commit()

    detail = await get_category_month_transactions(
        session, test_workspace.id, month, [dividends.id], "BRL",
    )

    assert {item.account_name for item in detail.items} == {"Nubank", "ITAU UNIBANCO 1234"}

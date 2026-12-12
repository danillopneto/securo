"""Categories by month: the chosen categories' net amount, month by month (ADR F0004).

The person picks any categories (dividends, groceries, a subscription). Each
one becomes a row with its net amount for each month: credits minus debits,
so a withheld tax lowers a dividend and a refund lowers a spending category.

It answers "how much does the household move here", not "how much is mine",
so it reads past one rule the other reports keep: accounts the viewer only
tracks (ADR F0001) count. The report covers every account of the workspace
unless the request names some.

Ignored rows stay out, as everywhere else: a person ignores a duplicate, or
money that never reached an account (a savings box's earnings, already
inside an investment's value). An ignored category reads nothing for the
same reason.

Everything else matches the statement: posted rows only, no opening
balances, nothing dated after today, closed accounts keep their history, and
a row split across categories counts only its parts in the chosen ones.

`get_category_month_transactions` lists the rows behind one month, read
through the same filters, so the detail always adds up to the month's total.
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.schemas.category_months import (
    CategoryMonthTransaction,
    CategoryMonthTransactionsResponse,
    CategoryMonthsResponse,
    CategoryMonthsRow,
)
from app.services._query_filters import (
    line_category_id,
    line_primary_or_amount,
    with_category_lines,
)
from app.services.viewer_currency import viewer_currency

MAX_MONTHS = 24
_CENT = Decimal("0.01")


def shift_month(month_start: date, delta: int) -> date:
    index = month_start.year * 12 + month_start.month - 1 + delta
    return date(index // 12, index % 12 + 1, 1)


def _month_key(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


async def _counted_categories(
    session: AsyncSession, workspace_id: uuid.UUID, category_ids: list[uuid.UUID]
) -> list[Category]:
    """The chosen categories that read anything: the workspace's own, not ignored."""
    if not category_ids:
        return []
    result = await session.execute(
        select(Category).where(
            Category.workspace_id == workspace_id,
            Category.id.in_(category_ids),
            Category.is_ignored.is_(False),
        )
    )
    return list(result.scalars().all())


def _row_filters(
    workspace_id: uuid.UUID,
    first: date,
    end: date,
    category_ids: list[uuid.UUID],
    account_ids: Optional[list[uuid.UUID]],
) -> list:
    """The rows the report counts, from `first` up to (not including) `end`.

    Shared by the totals and the detail, so the two never disagree."""
    filters = [
        Transaction.workspace_id == workspace_id,
        Transaction.source != "opening_balance",
        Transaction.status == "posted",
        Transaction.is_ignored.is_(False),
        Transaction.date >= first,
        Transaction.date < end,
        line_category_id().in_(category_ids),
    ]
    if account_ids is not None:
        filters.append(Transaction.account_id.in_(account_ids))
    return filters


def _end_of(month_start: date) -> date:
    """The day after the month's last counted day: never past today."""
    return min(shift_month(month_start, 1), app_today() + timedelta(days=1))


async def get_category_months(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    month: date,
    months: int,
    category_ids: list[uuid.UUID],
    primary_currency: str,
    account_ids: Optional[list[uuid.UUID]] = None,
) -> CategoryMonthsResponse:
    """Net amount per chosen category for ``month`` and the ``months - 1``
    months before it, oldest first.

    Categories outside the workspace, and ignored ones, are dropped, so such
    an id reads nothing. An empty ``account_ids`` reads no account at all.
    """
    last = month.replace(day=1)
    first = shift_month(last, -(months - 1))
    month_keys = [_month_key(shift_month(first, i)) for i in range(months)]
    end = _end_of(last)

    categories = await _counted_categories(session, workspace_id, category_ids)
    rows_by_id: dict[uuid.UUID, dict[str, Decimal]] = {
        cat.id: {key: Decimal("0") for key in month_keys} for cat in categories
    }

    if categories and (account_ids is None or account_ids):
        viewer = await viewer_currency(session, primary_currency)
        amount = func.abs(line_primary_or_amount(viewer))
        filters = _row_filters(workspace_id, first, end, list(rows_by_id), account_ids)
        result = await session.execute(
            with_category_lines(
                select(
                    line_category_id(),
                    Transaction.date,
                    Transaction.type,
                    func.sum(amount),
                ).select_from(Transaction)
            )
            .where(*filters)
            .group_by(line_category_id(), Transaction.date, Transaction.type)
        )
        for cat_id, day, txn_type, total in result.all():
            value = Decimal(str(total or 0))
            bucket = rows_by_id[cat_id]
            key = _month_key(day)
            bucket[key] += value if txn_type == "credit" else -value

    rows: list[CategoryMonthsRow] = []
    for cat in sorted(categories, key=lambda c: c.name.lower()):
        values = [rows_by_id[cat.id][key].quantize(_CENT) for key in month_keys]
        rows.append(
            CategoryMonthsRow(
                category_id=str(cat.id),
                label=cat.name,
                icon=cat.icon,
                color=cat.color,
                values=values,
                total=sum(values, Decimal("0")),
            )
        )
    totals = [
        sum((row.values[i] for row in rows), Decimal("0")) for i in range(months)
    ]
    return CategoryMonthsResponse(
        currency=primary_currency,
        months=month_keys,
        rows=rows,
        totals=totals,
        total=sum(totals, Decimal("0")),
    )


async def get_category_month_transactions(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    month: date,
    category_ids: list[uuid.UUID],
    primary_currency: str,
    account_ids: Optional[list[uuid.UUID]] = None,
) -> CategoryMonthTransactionsResponse:
    """The rows behind one month of the report, newest first.

    Each item is one row's part in one chosen category, signed and in the
    primary currency, as the month's total counts it: a row split across two
    chosen categories is listed once per category."""
    first = month.replace(day=1)
    categories = await _counted_categories(session, workspace_id, category_ids)
    items: list[CategoryMonthTransaction] = []

    if categories and (account_ids is None or account_ids):
        viewer = await viewer_currency(session, primary_currency)
        amount = func.sum(func.abs(line_primary_or_amount(viewer)))
        filters = _row_filters(
            workspace_id,
            first,
            _end_of(first),
            [cat.id for cat in categories],
            account_ids,
        )
        result = await session.execute(
            with_category_lines(
                select(
                    Transaction.id,
                    Transaction.date,
                    Transaction.description,
                    Transaction.type,
                    Transaction.account_id,
                    Account.name,
                    line_category_id(),
                    amount,
                )
                .select_from(Transaction)
                .join(Account, Account.id == Transaction.account_id)
            )
            .where(*filters)
            .group_by(
                Transaction.id,
                Transaction.date,
                Transaction.description,
                Transaction.type,
                Transaction.account_id,
                Account.name,
                line_category_id(),
            )
            .order_by(Transaction.date.desc(), Transaction.description, Transaction.id)
        )
        for tx_id, day, description, txn_type, account_id, account_name, cat_id, total in result.all():
            value = Decimal(str(total or 0)).quantize(_CENT)
            items.append(
                CategoryMonthTransaction(
                    transaction_id=str(tx_id),
                    date=day,
                    description=description,
                    account_id=str(account_id),
                    account_name=account_name,
                    category_id=str(cat_id),
                    amount=value if txn_type == "credit" else -value,
                )
            )

    return CategoryMonthTransactionsResponse(
        currency=primary_currency,
        month=_month_key(first),
        items=items,
        total=sum((item.amount for item in items), Decimal("0")),
    )

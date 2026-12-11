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
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.models.category import Category
from app.models.transaction import Transaction
from app.schemas.category_months import CategoryMonthsResponse, CategoryMonthsRow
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
    end = min(shift_month(last, 1), app_today() + timedelta(days=1))

    categories = (
        (
            await session.execute(
                select(Category).where(
                    Category.workspace_id == workspace_id,
                    Category.id.in_(category_ids),
                    Category.is_ignored.is_(False),
                )
            )
        ).scalars().all()
        if category_ids
        else []
    )
    rows_by_id: dict[uuid.UUID, dict[str, Decimal]] = {
        cat.id: {key: Decimal("0") for key in month_keys} for cat in categories
    }

    if categories and (account_ids is None or account_ids):
        viewer = await viewer_currency(session, primary_currency)
        amount = func.abs(line_primary_or_amount(viewer))
        filters = [
            Transaction.workspace_id == workspace_id,
            Transaction.source != "opening_balance",
            Transaction.status == "posted",
            Transaction.is_ignored.is_(False),
            Transaction.date >= first,
            Transaction.date < end,
            line_category_id().in_(list(rows_by_id)),
        ]
        if account_ids is not None:
            filters.append(Transaction.account_id.in_(account_ids))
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

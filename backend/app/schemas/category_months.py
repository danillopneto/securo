from decimal import Decimal

from pydantic import BaseModel


class CategoryMonthsRow(BaseModel):
    """One category of the categories-by-month report (ADR F0004).

    ``values`` are signed net amounts in the primary currency (credits
    positive, debits negative), aligned with ``CategoryMonthsResponse.months``.
    """

    category_id: str
    label: str
    icon: str | None = None
    color: str | None = None
    values: list[Decimal]
    total: Decimal


class CategoryMonthsResponse(BaseModel):
    currency: str
    # "YYYY-MM", oldest first, ending on the requested month.
    months: list[str]
    rows: list[CategoryMonthsRow]
    totals: list[Decimal]
    total: Decimal

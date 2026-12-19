"""The transaction list's filters, applied to the calendar.

The calendar used to take only a month and one account, while the filter bar
above it kept showing every filter of the list: a category, a payee or a
search looked active and changed nothing. Now the calendar shows what the
list would show.

- **Real rows** (posted, pending, future-dated) are the ones the list returns
  for the same filters: their ids come from `transaction_service.get_transactions`
  itself, so the two views cannot disagree on what a filter means.
- **Recurring projections** are not rows, so the list never sees them. They
  are judged here on what they have: account (already applied upstream),
  category, direction, amount and description. A filter only a real row can
  answer (payee, group, flag, reimbursement, tag) leaves no projection.
- **Totals** of a day (income, expense, transfers) count only what is shown.
- **The ending balance** stays the balance of the accounts: a balance "of a
  category" does not exist. The page says so when a filter is on.
"""
import unicodedata
import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import List, Optional

from fastapi import Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.schemas.transaction_calendar import TransactionCalendarItem
from app.services.transaction_service import FlagDue, ReimbursementFilter, get_transactions


@dataclass
class CalendarFilters:
    """The list's filters as the calendar route reads them (a FastAPI dependency)."""

    category_ids: Optional[List[uuid.UUID]] = field(default=None)
    uncategorized: bool = False
    payee_id: Optional[uuid.UUID] = None
    group_id: Optional[uuid.UUID] = None
    type: Optional[str] = None
    status: Optional[str] = None
    unpaid_only: bool = False
    exclude_ignored: bool = False
    flagged: bool = False
    flag_due: Optional[FlagDue] = None
    reimbursement: Optional[ReimbursementFilter] = None
    from_date: Optional[date] = None
    to_date: Optional[date] = None
    min_amount: Optional[float] = None
    max_amount: Optional[float] = None
    q: Optional[str] = None
    tags: Optional[List[str]] = field(default=None)

    @classmethod
    def from_query(
        cls,
        category_ids: Optional[List[uuid.UUID]] = Query(None),
        uncategorized: bool = Query(False),
        payee_id: Optional[uuid.UUID] = Query(None),
        group_id: Optional[uuid.UUID] = Query(None),
        type: Optional[str] = Query(None, description="As in the list: credit|debit|transfer|income|expense"),
        status: Optional[str] = Query(None, description="posted|pending"),
        unpaid_only: bool = Query(False),
        exclude_ignored: bool = Query(False),
        flagged: bool = Query(False),
        flag_due: Optional[FlagDue] = Query(None),
        reimbursement: Optional[ReimbursementFilter] = Query(None),
        from_date: Optional[date] = Query(None, alias="from"),
        to_date: Optional[date] = Query(None, alias="to"),
        min_amount: Optional[float] = Query(None, ge=0),
        max_amount: Optional[float] = Query(None, ge=0),
        q: Optional[str] = Query(None),
        tags: Optional[List[str]] = Query(None),
    ) -> "CalendarFilters":
        return cls(
            category_ids=category_ids or None,
            uncategorized=uncategorized,
            payee_id=payee_id,
            group_id=group_id,
            type=type or None,
            status=status or None,
            unpaid_only=unpaid_only,
            exclude_ignored=exclude_ignored,
            flagged=flagged,
            flag_due=flag_due,
            reimbursement=reimbursement,
            from_date=from_date,
            to_date=to_date,
            min_amount=min_amount,
            max_amount=max_amount,
            q=(q or "").strip() or None,
            tags=tags or None,
        )

    @property
    def active(self) -> bool:
        return any((
            self.category_ids, self.uncategorized, self.payee_id, self.group_id,
            self.type, self.status, self.unpaid_only, self.exclude_ignored,
            self.flagged, self.flag_due, self.reimbursement, self.from_date,
            self.to_date, self.min_amount is not None, self.max_amount is not None,
            self.q, self.tags,
        ))

    @property
    def narrows_totals(self) -> bool:
        """Whether a filter can take a counted row out of a day's totals.

        Hiding ignored rows cannot: they are out of every total already. So
        that filter alone keeps the reimbursement netting the totals carry.
        """
        return self.active and not (
            self.exclude_ignored
            and not CalendarFilters(**{**self.__dict__, "exclude_ignored": False}).active
        )

    @property
    def needs_a_real_row(self) -> bool:
        """A filter only a real transaction can answer."""
        return bool(
            self.payee_id or self.group_id or self.flagged or self.flag_due
            or self.reimbursement or self.tags or self.status == "posted"
        )


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()


async def matching_transaction_ids(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    primary_currency: str,
    month_start: date,
    month_end: date,
    account_ids: Optional[list[uuid.UUID]],
    accounting_mode: str,
    filters: CalendarFilters,
) -> set[uuid.UUID]:
    """Ids of the rows the list shows for these filters around this month.

    The calendar grid spills up to six days into the months on either side, so
    the window reaches a week past each end. The list's own date filter, when
    set, narrows it further.
    """
    start = month_start - timedelta(days=7)
    end = month_end + timedelta(days=7)
    if filters.from_date:
        start = max(start, filters.from_date)
    if filters.to_date:
        end = min(end, filters.to_date)
    if start > end:
        return set()
    rows, _, _ = await get_transactions(
        session, workspace_id, user_id,
        account_ids=account_ids,
        category_ids=filters.category_ids,
        payee_id=filters.payee_id,
        group_id=filters.group_id,
        from_date=start,
        to_date=end,
        search=filters.q,
        uncategorized=filters.uncategorized,
        txn_type=filters.type,
        status=filters.status,
        unpaid_only=filters.unpaid_only,
        exclude_ignored=filters.exclude_ignored,
        flagged_only=filters.flagged,
        flag_due=filters.flag_due,
        reimbursement=filters.reimbursement,
        tags=filters.tags,
        min_amount=filters.min_amount,
        max_amount=filters.max_amount,
        accounting_mode=accounting_mode,
        primary_currency=primary_currency,
        skip_pagination=True,
    )
    return {row.id for row in rows}


async def projection_filter(session: AsyncSession, workspace_id: uuid.UUID, filters: CalendarFilters):
    """A predicate telling whether a recurring projection passes the filters."""
    income_categories: set[uuid.UUID] = set()
    if filters.type in ("income", "expense"):
        income_categories = set((await session.execute(
            select(Category.id).where(
                Category.workspace_id == workspace_id, Category.is_income.is_(True)
            )
        )).scalars())
    categories = set(filters.category_ids or [])
    needle = _fold(filters.q) if filters.q else None

    def keep(item: TransactionCalendarItem) -> bool:
        if filters.needs_a_real_row:
            return False
        if filters.from_date and item.date < filters.from_date:
            return False
        if filters.to_date and item.date > filters.to_date:
            return False
        if filters.exclude_ignored and item.is_ignored:
            return False
        if filters.uncategorized and (item.category_id or item.has_category_lines):
            return False
        if categories and item.category_id not in categories:
            return False
        kind = filters.type
        if kind in ("credit", "debit") and item.type != kind:
            return False
        if kind == "transfer" and not item.is_transfer:
            return False
        if kind in ("income", "expense"):
            if item.is_transfer:
                return False
            # As `pnl_direction`: a credit is income unless its category is a
            # spending one, where it is money back.
            is_income = item.type == "credit" and (
                item.category_id is None or item.category_id in income_categories
            )
            if is_income != (kind == "income"):
                return False
        amount = abs(item.amount_primary if item.amount_primary is not None else item.amount)
        if filters.min_amount is not None and amount < filters.min_amount:
            return False
        if filters.max_amount is not None and amount > filters.max_amount:
            return False
        if needle and needle not in _fold(item.description or ""):
            return False
        return True

    return keep

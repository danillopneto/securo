"""Bills to pay and to receive (ADR F0019)."""

import uuid
from datetime import date
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

BillDirection = Literal["pay", "receive"]
# `card`: a credit card's bill, read from the card (ADR F0024).
# `category`: a category's month owed back by a payee (ADR F0030).
BillSource = Literal["recurring", "one_off", "card", "category"]
# `open`: nothing paid yet; `partial`: some of it; `paid`: all, or what the
# bank charged for it; `skipped`: it will not happen this time.
BillStatus = Literal["open", "partial", "scheduled", "paid", "skipped"]

_Money = Field(gt=0, max_digits=15, decimal_places=2)


class BillPaymentRead(BaseModel):
    # Null for a charge the recurring definition found on its own: it is
    # undone by unlinking the transaction, not here.
    id: Optional[uuid.UUID] = None
    amount: Decimal
    paid_on: date
    transaction_id: Optional[uuid.UUID] = None
    transaction_description: Optional[str] = None
    # Found by the recurring definition's own matching, not recorded here.
    automatic: bool = False
    # The bank reported the transaction as still to happen (pending, dated
    # after today): the bill is scheduled, not yet paid.
    scheduled: bool = False


class BillPartRead(BaseModel):
    """A transaction a category's month sums, or lists and leaves out (ADR F0030)."""

    transaction_id: uuid.UUID
    date: date
    description: str
    # A refund is negative.
    amount: Decimal
    account_id: uuid.UUID
    pending: bool = False
    installment_number: Optional[int] = None
    installment_total: Optional[int] = None
    # `recurring`: linked to a recurring item, which is its own bill.
    left_out: Optional[Literal["recurring"]] = None
    left_out_name: Optional[str] = None


class BillRead(BaseModel):
    # "r:<recurring id>:<due date>" or "b:<bill id>": stable across months.
    key: str
    source: BillSource
    recurring_id: Optional[uuid.UUID] = None
    bill_id: Optional[uuid.UUID] = None
    description: str
    # The payee on the other side, and its name to show.
    payee_id: Optional[uuid.UUID] = None
    payee_name: Optional[str] = None
    direction: BillDirection
    due_date: date
    amount: Decimal
    currency: str
    paid_amount: Decimal
    remaining: Decimal
    status: BillStatus
    overdue: bool
    responsible_user_id: Optional[uuid.UUID] = None
    account_id: Optional[uuid.UUID] = None
    category_id: Optional[uuid.UUID] = None
    notes: Optional[str] = None
    # Which installment of a recurring series this occurrence is, and of how
    # many; both empty when the series names none.
    installment_number: Optional[int] = None
    installment_total: Optional[int] = None
    # A card's bill whose cycle has not closed: its amount is what it holds so far.
    card_open: bool = False
    # A recurring bill charged on a credit card: the card's name. Its money
    # leaves with the card's bill, so it is left out of the totals.
    on_card: Optional[str] = None
    # A category's month owed back (ADR F0030): its setting, whether the month
    # (or the card's bill) still takes rows, and the rows it sums.
    receivable_id: Optional[uuid.UUID] = None
    # The card whose bill the month follows, by the name it is shown with.
    card_name: Optional[str] = None
    period_open: bool = False
    parts: list[BillPartRead] = []
    payments: list[BillPaymentRead]


class BillTotals(BaseModel):
    """The month's bills in one currency; overdue ones from before it left out."""

    currency: str
    to_pay: Decimal
    paid: Decimal
    to_receive: Decimal
    received: Decimal


class BillPerson(BaseModel):
    user_id: uuid.UUID
    name: str


class BillsRead(BaseModel):
    month: date
    items: list[BillRead]
    totals: list[BillTotals]
    overdue_count: int
    people: list[BillPerson]


class BillWrite(BaseModel):
    description: str = Field(min_length=1, max_length=500)
    payee_id: Optional[uuid.UUID] = None
    direction: BillDirection
    amount: Decimal = _Money
    currency: str = Field(min_length=3, max_length=3)
    due_date: date
    account_id: Optional[uuid.UUID] = None
    category_id: Optional[uuid.UUID] = None
    responsible_user_id: Optional[uuid.UUID] = None
    notes: Optional[str] = Field(default=None, max_length=500)

    @field_validator("description", "notes")
    @classmethod
    def _strip(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return value.strip() or None

    @field_validator("currency")
    @classmethod
    def _upper(cls, value: str) -> str:
        return value.upper()

    @model_validator(mode="after")
    def _named(self) -> "BillWrite":
        if not self.description:
            raise ValueError("description is required")
        return self


class BillInstallmentWrite(BaseModel):
    """The occurrence due on ``due_date`` is installment ``number`` of ``total``."""

    due_date: date
    number: int = Field(ge=1, le=9999)
    # Empty for a series with no known end.
    total: Optional[int] = Field(default=None, ge=1, le=9999)

    @model_validator(mode="after")
    def _within(self) -> "BillInstallmentWrite":
        if self.total is not None and self.number > self.total:
            raise ValueError("number is past the total")
        return self


class BillDetailWrite(BaseModel):
    payee_id: Optional[uuid.UUID] = None
    responsible_user_id: Optional[uuid.UUID] = None
    # Empty clears the numbering; the definition's end date is left as it is.
    installment: Optional[BillInstallmentWrite] = None


class BillTarget(BaseModel):
    """One bill: a one-off by id, a recurring definition's occurrence by its due date,
    or a category's month by its setting, due date and card (ADR F0030)."""

    bill_id: Optional[uuid.UUID] = None
    recurring_id: Optional[uuid.UUID] = None
    receivable_id: Optional[uuid.UUID] = None
    due_date: Optional[date] = None
    # A category's month that follows a card's bill: the card.
    account_id: Optional[uuid.UUID] = None

    @model_validator(mode="after")
    def _one(self) -> "BillTarget":
        named = [value for value in (self.bill_id, self.recurring_id, self.receivable_id) if value is not None]
        if len(named) != 1:
            raise ValueError("name one of bill_id, recurring_id or receivable_id")
        if (self.bill_id is None) == (self.due_date is None):
            raise ValueError("an occurrence or a month needs its due_date, a bill none")
        if self.account_id is not None and self.receivable_id is None:
            raise ValueError("account_id names a category's month only")
        return self


class BillAllocation(BillTarget):
    # Empty means what is still owed on it.
    amount: Optional[Decimal] = Field(default=None, gt=0, max_digits=15, decimal_places=2)


class BillPaymentWrite(BaseModel):
    """Pay one or more bills: by hand, or with shares of one transaction."""

    transaction_id: Optional[uuid.UUID] = None
    # By hand only; a transaction pays on its own date.
    paid_on: Optional[date] = None
    allocations: list[BillAllocation] = Field(min_length=1, max_length=50)


class CategoryReceivableWrite(BaseModel):
    """A category's spending owed back each month by a payee (ADR F0030)."""

    payee_id: Optional[uuid.UUID] = None
    # The member who charges the payee.
    responsible_user_id: Optional[uuid.UUID] = None
    # Owed the month after the one it was paid in.
    next_month: bool = False
    # Every month one line due on this day; empty follows each card's bill.
    due_day: Optional[int] = Field(default=None, ge=1, le=31)
    is_active: bool = True


class CategoryReceivableRead(CategoryReceivableWrite):
    category_id: uuid.UUID


class BillSkipWrite(BaseModel):
    recurring_id: uuid.UUID
    due_date: date


class BillCandidate(BaseModel):
    """A transaction that could pay a bill, and how much of it is still free."""

    id: uuid.UUID
    date: date
    description: str
    amount: Decimal
    currency: str
    account_id: uuid.UUID
    free: Decimal

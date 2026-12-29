"""The month sheet's movements that are investments (ADR F0056): what went into
or came out of the default Investments category, told apart from transfers and
loans. Only a mark: no amount changes."""

from collections.abc import Iterable

from app.schemas.month_sheet import MonthSheetOutside
from app.services.category_defaults import DEFAULT_KEY_TO_VARIANTS, normalize_category_name

_NAMES = DEFAULT_KEY_TO_VARIANTS["investments"]


def mark(items: Iterable[MonthSheetOutside]) -> None:
    """Mark the movements whose category is Investments, in any language."""
    for item in items:
        item.investment = item.category is not None and normalize_category_name(item.category) in _NAMES

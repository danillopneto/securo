"""The bill a pending card row is forecast to land in, as the bank says (ADR F0025).

A bank lists a scheduled charge before it posts: Itaú dates the next
installment of a purchase on the bill's due day, so cycle math from that date
files it one bill late. The row still carries the bill the bank expects it in,
`creditCardMetadata.billForecastDate` ("YYYY-MM", the month the bill is due),
and that month with the card's due day is the bill's due date.

Only a pending row not yet linked to a bill takes it: a posted row is filed by
the bill the bank links it to, and older payloads used the month the bill
closed, not the one it was due. A forecast whose bill would fall due before
the charge itself is read the other way and ignored.
"""

from __future__ import annotations

import calendar
import re
from datetime import date
from typing import Any, Optional

_MONTH = re.compile(r"^(\d{4})-(\d{2})$")


def forecast_due_date(transaction: Any, account: Any) -> Optional[date]:
    """The due date of the bill the bank forecasts for a pending card row, if any."""
    if getattr(transaction, "status", None) != "pending":
        return None
    if getattr(transaction, "bill_id", None) is not None:
        return None
    due_day = getattr(account, "payment_due_day", None)
    if not due_day:
        return None
    raw = getattr(transaction, "raw_data", None)
    metadata = raw.get("creditCardMetadata") if isinstance(raw, dict) else None
    month = metadata.get("billForecastDate") if isinstance(metadata, dict) else None
    match = _MONTH.match(month) if isinstance(month, str) else None
    if match is None:
        return None
    year, number = int(match.group(1)), int(match.group(2))
    if not 1 <= number <= 12:
        return None
    due = date(year, number, min(due_day, calendar.monthrange(year, number)[1]))
    # A bill is never due before the charge it holds: a forecast that says so
    # reads the month another way (C6 names the month the bill closes).
    on = getattr(transaction, "date", None)
    if isinstance(on, date) and due < on:
        return None
    return due

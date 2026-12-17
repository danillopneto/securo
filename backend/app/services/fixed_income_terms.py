"""What a synced fixed-income holding pays, read from its provider's payload.

Pluggy reports a fixed-income investment's rate in three fields whose
meaning shifts by product: ``rateType`` (the index: CDI, IPCA, SELIC, or
nothing for a fixed rate), ``rate`` and ``fixedAnnualRate``. The same
"IPCA + 7.9%" comes as ``rate=100, fixedAnnualRate=7.9`` from one bank and
as ``rate=7.9`` with no fixed rate from another, and a CDB marked CDI with
``rate=0, fixedAnnualRate=14.52`` is a fixed-rate one. ``terms_from_metadata``
settles those into one shape the interface can word on its own:

- ``index="cdi"`` / ``"selic"``: ``percent`` of the index, plus ``spread``
  when the bond adds a fixed rate on top.
- ``index="ipca"``: inflation plus ``spread``.
- ``index="pre"``: a fixed ``spread`` a year.

It also carries the grace period, the issuer and the tax exemption the
same payload reports. Anything it can't read gives ``None``, never a guess.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

from app.schemas.asset import FixedIncomeTermsRead

_HUNDRED = Decimal("100")
_INDEXES = {"CDI": "cdi", "SELIC": "selic", "IPCA": "ipca"}


def _number(value: Any) -> Optional[Decimal]:
    """A positive rate, or None for a missing, zero or unreadable one."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not number.is_finite() or number <= 0:
        return None
    return number


def _day(value: Any) -> Optional[date]:
    """The calendar day of an ISO timestamp such as ``2027-04-15T03:00:00.000Z``.

    Pluggy stamps dates at 03:00 UTC, midnight in Brasília, so the date part
    is the day the bank means.
    """
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        return datetime.strptime(value[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _rate(index: Optional[str], rate: Optional[Decimal], fixed: Optional[Decimal]) -> dict:
    if index in ("cdi", "selic"):
        if rate is None:
            # A share of nothing: only the fixed rate pays.
            return {"index": "pre", "spread": fixed} if fixed is not None else {}
        return {"index": index, "percent": rate, "spread": fixed}
    if index == "ipca":
        # The fixed part is the spread; with none, "rate" holds it (100 would
        # mean "all of the index", never a spread).
        spread = fixed if fixed is not None else (rate if rate != _HUNDRED else None)
        return {"index": "ipca", "spread": spread} if spread is not None else {}
    spread = fixed if fixed is not None else (rate if rate != _HUNDRED else None)
    return {"index": "pre", "spread": spread} if spread is not None else {}


def terms_from_metadata(metadata: Optional[dict[str, Any]]) -> Optional[FixedIncomeTermsRead]:
    """The terms of a synced fixed-income holding, or None if it reports none."""
    if not isinstance(metadata, dict) or metadata.get("type") != "FIXED_INCOME":
        return None
    raw_index = metadata.get("rateType")
    named = raw_index.strip().upper() if isinstance(raw_index, str) else ""
    index = _INDEXES.get(named)
    # An index this doesn't know (IGP-M, say) is not worded as a fixed rate.
    rate = (
        {}
        if named and index is None
        else _rate(index, _number(metadata.get("rate")), _number(metadata.get("fixedAnnualRate")))
    )
    issuer = metadata.get("issuer")
    tax_exempt = metadata.get("taxExempt")
    terms = FixedIncomeTermsRead(
        index=rate.get("index"),
        percent=rate.get("percent"),
        spread=rate.get("spread"),
        grace_period_date=_day(metadata.get("gracePeriodDate")),
        issuer=issuer.strip() or None if isinstance(issuer, str) else None,
        tax_exempt=tax_exempt if isinstance(tax_exempt, bool) else None,
    )
    if terms == FixedIncomeTermsRead():
        return None
    return terms

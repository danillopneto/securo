"""Reading a queued receipt (ADR F0039): its items, and what finds its transaction."""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any, Optional

from app.agents.providers.base import LLMProvider
from app.core.app_clock import app_today
from app.services.document_reader import ReaderError, to_decimal
from app.services.receipt_note import clean_summary
from app.services.purchase_items_reader import clean_answer, prompt_with, read_items

# A date further back than this is a misread year.
OLDEST = timedelta(days=400)

_FIELDS = """  "merchant": string or null,   // the shop's name customers know it by, else the company's; for a transfer or Pix, who received the money
  "date": string or null,       // the day of the purchase or payment, "YYYY-MM-DD"
  "kind": string,               // "refund" when the paper says money came back to the customer, else "purchase"
  "card_last4": string or null, // the last four digits of the card, only if printed"""

_RULES = """- Brazilian receipts print dates as day/month/year.
- The paper may list no products, such as a card slip or a Pix or transfer receipt: then "lines" is empty and the other fields are still filled in."""

PROMPT = prompt_with(_FIELDS, _RULES)


def _day(value: Any) -> Optional[date]:
    try:
        day = date.fromisoformat(str(value or "").strip()[:10])
    except ValueError:
        return None
    today = app_today()
    # A day of slack: the server's day may not be the shop's yet.
    return day if today - OLDEST <= day <= today + timedelta(days=1) else None


def _digits(value: Any) -> Optional[str]:
    digits = re.sub(r"\D", "", str(value or ""))
    return digits[-4:] if len(digits) >= 4 else None


def clean_receipt(raw: dict) -> dict[str, Any]:
    """What the model wrote, as the queue keeps it. Products are optional."""
    try:
        items: Optional[dict[str, Any]] = clean_answer(raw)
        # The receipt's own, below: products or not.
        items.pop("summary")
    except ReaderError as exc:
        if exc.code != "no_items":
            raise
        items = None
    total = to_decimal(raw.get("total"))
    if total is not None and not 0 < abs(total) < 10**12:
        total = None
    merchant = " ".join(str(raw.get("merchant") or "").split())[:200] or None
    if total is None and merchant is None and items is None:
        raise ReaderError("not_a_receipt", "No receipt could be read from the photos.")
    currency = str(raw.get("currency") or "").strip().upper()
    return {
        "merchant": merchant,
        "purchased_on": _day(raw.get("date")),
        "total": abs(total) if total is not None else None,
        "currency": currency if re.fullmatch(r"[A-Z]{3}", currency) else None,
        "kind": "refund" if str(raw.get("kind") or "").strip().lower() == "refund" else "purchase",
        "card_digits": _digits(raw.get("card_last4")),
        "items": items,
        "summary": clean_summary(raw.get("summary")),
    }


async def read_receipt(provider: LLMProvider, model: str, files: list[bytes], locale: str = "en") -> dict[str, Any]:
    return await read_items(provider, model, files, prompt=PROMPT, clean=clean_receipt, locale=locale)

"""What a supermarket's reader answers, and the one way out to its site (ADR F0072)."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Awaitable, Callable, Optional
from zoneinfo import ZoneInfo

import httpx

_TIMEOUT = httpx.Timeout(60, connect=10)
_MAX_BYTES = 10 * 1024 * 1024
# A plain name: the site learns that a program asked, and nothing of whose it is.
_HEADERS = {"User-Agent": "price-reader/1.0", "Accept": "application/json"}


class SupermarketError(Exception):
    """A short code, kept with the day's collection."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


@dataclass(frozen=True)
class Offer:
    # How the supermarket tells this product from its others.
    external_id: str
    name: str
    price: Decimal
    # KG: the price is of a kilo. UN: of each one.
    unit: str
    barcode: Optional[str] = None
    normal_price: Optional[Decimal] = None
    # The last day of the offer, when the supermarket says one.
    valid_until: Optional[date] = None


@dataclass(frozen=True)
class Supermarket:
    key: str
    name: str
    city: str
    timezone: ZoneInfo
    currency: str
    read: Callable[[], Awaitable[list[Offer]]]


async def get_json(url: str) -> Any:
    """One GET, with no redirect followed and a bounded answer. Money is Decimal (ADR 0008)."""
    body = bytearray()
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT, headers=_HEADERS) as client:
            async with client.stream("GET", url) as response:
                if response.status_code in (401, 403, 429):
                    raise SupermarketError("refused", f"HTTP {response.status_code}")
                if response.status_code != 200:
                    raise SupermarketError("unavailable", f"HTTP {response.status_code}")
                async for chunk in response.aiter_bytes():
                    body += chunk
                    if len(body) > _MAX_BYTES:
                        raise SupermarketError("unexpected_answer", "The answer is too big")
    except httpx.HTTPError as exc:
        raise SupermarketError("unavailable", type(exc).__name__) from None
    try:
        return json.loads(body, parse_float=Decimal)
    except ValueError:
        raise SupermarketError("unexpected_answer", "The answer was not JSON") from None


def shared_barcode(value: Any) -> Optional[str]:
    """A barcode that names the same product in any shop, or None.

    A shop numbers what it weighs by itself: a code starting with 2, or a short
    one filled with zeros. Another shop may use that number for something else.
    """
    digits = value.strip() if isinstance(value, str) else ""
    if not (digits.isascii() and digits.isdigit()) or len(digits) not in (8, 12, 13):
        return None
    full = digits.zfill(13)
    if full.startswith(("2", "02", "000002", "000000")):
        return None
    total = sum(int(digit) * (3 if index % 2 else 1) for index, digit in enumerate(full[:12]))
    return full if (10 - total % 10) % 10 == int(full[12]) else None

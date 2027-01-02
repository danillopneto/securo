"""What a supermarket's reader answers, and the one way out to its site (ADR F0072)."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Awaitable, Callable, Optional
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx

from app.providers.supermarkets.flyer_page import Layout

_TIMEOUT = httpx.Timeout(60, connect=10)
_MAX_BYTES = 10 * 1024 * 1024
_MAX_IMAGE_BYTES = 20 * 1024 * 1024
# A plain name: the site learns that a program asked, and nothing of whose it is.
_HEADERS = {"User-Agent": "price-reader/1.0", "Accept": "*/*"}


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
    # The price is only for who joined the shop's club.
    club: bool = False
    # Told from the name by an AI, once it was tidied up.
    brand: Optional[str] = None


@dataclass(frozen=True)
class Flyer:
    """One image of offers, as the site lists it."""

    url: str
    # Pages printed together: one without a date takes it from another.
    group: str
    # The days the site itself says. Typed by hand there, so the ones printed
    # on the image come first.
    valid_from: Optional[date] = None
    valid_until: Optional[date] = None


@dataclass(frozen=True)
class Supermarket:
    """Either `read` answers the offers, or `flyers` answers the images to read them from."""

    key: str
    name: str
    city: str
    timezone: ZoneInfo
    currency: str
    read: Optional[Callable[[], Awaitable[list[Offer]]]] = None
    flyers: Optional[Callable[[], Awaitable[list[Flyer]]]] = None
    layout: Optional[Layout] = None


async def _get(url: str, limit: int) -> bytes:
    """One GET, with no redirect followed and a bounded answer."""
    body = bytearray()
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT, headers=_HEADERS) as client:
            async with client.stream("GET", url) as response:
                if response.status_code in (401, 403, 429):
                    raise SupermarketError("refused", f"HTTP {response.status_code}")
                if response.status_code in (404, 410):
                    raise SupermarketError("gone", f"HTTP {response.status_code}")
                if response.status_code != 200:
                    raise SupermarketError("unavailable", f"HTTP {response.status_code}")
                async for chunk in response.aiter_bytes():
                    body += chunk
                    if len(body) > limit:
                        raise SupermarketError("unexpected_answer", "The answer is too big")
    except httpx.HTTPError as exc:
        raise SupermarketError("unavailable", type(exc).__name__) from None
    return bytes(body)


async def get_json(url: str) -> Any:
    """Money in the answer is Decimal (ADR 0008)."""
    body = await _get(url, _MAX_BYTES)
    try:
        return json.loads(body, parse_float=Decimal)
    except ValueError:
        raise SupermarketError("unexpected_answer", "The answer was not JSON") from None


async def get_html(url: str) -> str:
    return (await _get(url, _MAX_BYTES)).decode("utf-8", errors="replace")


async def get_image(url: str) -> bytes:
    return await _get(url, _MAX_IMAGE_BYTES)


def image_of(site: str, url: Any) -> Optional[str]:
    """The address when it is an image kept by the site itself, or None: a page
    that changed never sends the collection anywhere else."""
    if not isinstance(url, str) or len(url) > 500:
        return None
    try:
        parts = urlsplit(url.strip())
        here = (parts.scheme, parts.hostname, parts.port, parts.username) == ("https", site, None, None)
    except ValueError:
        return None
    is_image = parts.path.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))
    return url.strip() if here and "/wp-content/uploads/" in parts.path and is_image else None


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

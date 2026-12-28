"""Google Shopping through SerpApi, with a person's own key (ADR F0046).

The key travels in the address, so no address and no HTTPX message, which
quotes it, ever leaves this file.
"""
from __future__ import annotations

import json
import logging
import re
from decimal import Decimal, InvalidOperation
from typing import Any, Optional
from urllib.parse import urlsplit

import httpx

_HOST = "serpapi.com"
_TIMEOUT = httpx.Timeout(60, connect=10)
# Brazil's shops, priced in reais.
_MARKET = {
    "engine": "google_shopping", "google_domain": "google.com.br", "gl": "br", "hl": "pt-br", "location": "Brazil",
}
# Google's own image servers; a browser is sent nowhere else for a picture.
_THUMBNAIL = re.compile(r"https://encrypted-tbn[0-3]\.gstatic\.com/\S+")
_LINK_HOSTS = ("www.google.com.br", "www.google.com")
# eBay sells from abroad. Enjoei sells what people no longer use, and Google
# only says "used" of it on the listing's own page, which costs a search.
_SHOPS_LEFT_OUT = ("ebay", "enjoei")
# "Usado" only as the last word: elsewhere it may say what the product is used for.
_USED_TITLE = re.compile(r"\b(?:semi[- ]?nov[oa]s?|recondicionad[oa]s?|refurbished)\b|\busad[oa]s?\W*$", re.IGNORECASE)
_MAX_ADDRESS = 1000
MAX_LISTINGS = 60


class SerpApiError(Exception):
    """A code the UI translates, and never the address that was asked."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


class _RedactKey(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(
                arg.copy_set_param("api_key", "[redacted]")
                if isinstance(arg, httpx.URL) and arg.host == _HOST and "api_key" in arg.params
                else arg
                for arg in record.args
            )
        return True


# HTTPX logs every address at INFO.
logging.getLogger("httpx").addFilter(_RedactKey())


async def _get(path: str, params: dict[str, str], key: str) -> dict[str, Any]:
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            response = await client.get(f"https://{_HOST}/{path}", params={**params, "api_key": key})
    except httpx.HTTPError as exc:
        raise SerpApiError("search_failed", type(exc).__name__) from None
    if response.status_code in (401, 403):
        raise SerpApiError("key_rejected")
    if response.status_code == 429:
        raise SerpApiError("quota_exhausted")
    if response.status_code != 200:
        raise SerpApiError("search_failed", f"HTTP {response.status_code}")
    try:
        # Money is Decimal from the moment it is parsed (ADR 0008).
        data = json.loads(response.text, parse_float=Decimal)
    except ValueError:
        raise SerpApiError("search_failed", "The answer was not JSON") from None
    if not isinstance(data, dict):
        raise SerpApiError("search_failed", "The answer was not an object")
    return data


async def searches_left(key: str) -> Optional[int]:
    """How many searches the account still has. Asking is free, and refuses a wrong key."""
    left = (await _get("account.json", {}, key)).get("total_searches_left")
    return max(0, int(left)) if isinstance(left, (int, Decimal)) else None


async def search_shopping(query: str, key: str) -> list[dict[str, Any]]:
    """What Google Shopping lists for `query`. Spends one of the account's searches."""
    data = await _get("search.json", {**_MARKET, "q": query}, key)
    # Nothing found is an "error" too, beside a search that succeeded.
    if data.get("error") and (data.get("search_metadata") or {}).get("status") != "Success":
        raise SerpApiError("search_failed", "The search did not succeed")
    results = data.get("shopping_results")
    found = [listing for raw in results if (listing := parse_listing(raw))] if isinstance(results, list) else []
    # Google lists some of them twice.
    once = {(item["title"], item["shop"], item["price"]): item for item in reversed(found)}
    return list(reversed(once.values()))[:MAX_LISTINGS]


def _text(value: Any, limit: int) -> str:
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def parse_listing(raw: Any) -> Optional[dict[str, Any]]:
    """The few fields kept of a listing, or None for one that can't be compared."""
    if not isinstance(raw, dict):
        return None
    title, shop = _text(raw.get("title"), 200), _text(raw.get("source"), 100)
    if not title or not shop or any(name in shop.lower() for name in _SHOPS_LEFT_OUT):
        return None
    if raw.get("second_hand_condition") or _USED_TITLE.search(title):
        return None
    if not _text(raw.get("price"), 40).startswith("R$") or _sold_abroad(raw):
        return None
    try:
        price = Decimal(str(raw.get("extracted_price"))).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None
    if not price.is_finite() or not 0 < price < 10**9:
        return None
    thumbnail, link = raw.get("thumbnail"), raw.get("product_link")
    return {
        "title": title,
        "shop": shop,
        "price": str(price),
        "url": link if _is_google(link) else None,
        "thumbnail": thumbnail
        if isinstance(thumbnail, str) and len(thumbnail) <= _MAX_ADDRESS and _THUMBNAIL.fullmatch(thumbnail)
        else None,
    }


def _sold_abroad(raw: dict[str, Any]) -> bool:
    """Google converts a foreign shop's price to reais, and gives the shop's own beside it."""
    own = raw.get("alternative_price")
    price = _text(own.get("price"), 40) if isinstance(own, dict) else ""
    return bool(price) and not price.startswith("R$")


def _is_google(link: Any) -> bool:
    if not isinstance(link, str) or len(link) > _MAX_ADDRESS:
        return False
    try:
        parts = urlsplit(link)
    except ValueError:
        return False
    return parts.scheme == "https" and parts.netloc in _LINK_HOSTS

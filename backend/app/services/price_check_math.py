"""The arithmetic of a price check (ADR F0046): unit prices, the order of the
listings, the cheapest and the doubtful ones. The model has no part in it."""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from statistics import median
from typing import Any, Optional

from app.schemas.price_check import Listing, PastPurchase

_CENT = Decimal("0.01")
_UNITS = {
    "kg": ("kg", Decimal(1)), "g": ("kg", Decimal("0.001")), "gr": ("kg", Decimal("0.001")),
    "l": ("L", Decimal(1)), "lt": ("L", Decimal(1)), "lts": ("L", Decimal(1)), "litro": ("L", Decimal(1)), "litros": ("L", Decimal(1)),
    "ml": ("L", Decimal("0.001")),
}
_SIZE = re.compile(r"(?:(\d{1,3})\s*x\s*)?(\d{1,6}(?:[.,]\d{1,3})?)\s*(kg|gr|g|litros?|lts?|ml|l)\b", re.IGNORECASE)
# Words of a title that sells several, or something else along: its one size isn't all it holds.
_SEVERAL = re.compile(
    r"\+|\b(?:kit|combo|pack|fardo|caixa|cx|leve)\b|\bc/\s*\d|\b\d+\s*x\b|\bx\s*\d"
    r"|\b(?!0*1\b)\d+\s*(?:un|und|unid|unidades?|p[cç]s?|pe[cç]as?|gal[oõ]\w*|frascos?|garrafas?|potes?|latas?|pacotes?|refis)\b",
    re.IGNORECASE,
)
# Single items: "50 unidades", "Kit 50", "Caixa com 30". Not "Kit 3 em 1".
ITEM = "un"
_COUNT = re.compile(
    r"\b(?:kit|pack|pacote|caixa|cx|conjunto|jogo|fardo)\s*(?:com\b|de\b|c/)?\s*(\d{1,4})\b(?!\s*(?:em|x|cm|mm|m|v|w|gb|%)\b|[.,]\d)"
    r"|(?<![\d.,])\b(\d{1,4})\s*(?:un|und|unids?|unidades?|p[cç]s?|pe[cç]as?|itens|pares|rolos?|folhas?|fraldas?|c[aá]psulas?|comprimidos?|sach[eê]s?)\b",
    re.IGNORECASE,
)
# Beside a count, what says it isn't the whole: "2 potes 60 cápsulas".
_TIMES = re.compile(
    r"\+|\b\d+\s*x\b|\bx\s*\d|\b(?!0*1\b)\d+\s*(?:kits?|packs?|caixas?|pacotes?|potes?|frascos?|cartelas?|fardos?)\b", re.IGNORECASE
)
# The shops shown before the others, however each writes itself: "Amazon.com.br - Seller".
_SHOPS_FIRST = re.compile(r"(?:amazon|mercado\s?livre|shopee)\b", re.IGNORECASE)
# Fewer than this say too little about the usual price.
MIN_FOR_WARNING = 4


@dataclass(frozen=True)
class Content:
    amount: Decimal
    unit: str


def sells_several(title: str) -> bool:
    return _SEVERAL.search(_SIZE.sub(" ", title)) is not None


def parse_size(size: Optional[str]) -> Optional[Content]:
    """"380 g" as 0.38 kg, "12 x 350 ml" as 4.2 L. None when it isn't a weight or a volume."""
    match = _SIZE.search(size or "")
    if match is None:
        return None
    unit, scale = _UNITS[match[3].lower()]
    amount = Decimal(match[2].replace(",", ".")) * scale * int(match[1] or 1)
    return Content(amount, unit) if amount > 0 else None


def parse_count(text: Optional[str]) -> Optional[Content]:
    """"50 unidades" or "Kit 50" as 50 items. None for one, or when the text leaves the number in doubt."""
    plain = _SIZE.sub(" ", text or "")
    counts = {int(match[1] or match[2]) for match in _COUNT.finditer(plain)}
    if len(counts) != 1 or _TIMES.search(_COUNT.sub(" ", plain)):
        return None
    count = counts.pop()
    return Content(Decimal(count), ITEM) if count > 1 else None


def content_of(product: dict[str, Any], listings: Optional[list[dict[str, Any]]]) -> Optional[Content]:
    """What the product holds: a weight or a volume, or else a number of items.

    A bare "50" may be a number of items or a shoe's size: it counts items once two titles say so."""
    size, name = (product.get("size") or "").strip(), product.get("name")
    content = parse_size(size) or parse_count(size)
    if content is None and size.isdecimal():
        said = [parse_count(listing["title"]) for listing in listings or []]
        bare = Content(Decimal(size), ITEM)
        content = bare if said.count(bare) > 1 else None
    return content or parse_size(name) or parse_count(name)


def _title_size(title: str, asked: Optional[Content]) -> Optional[Content]:
    """What a listing that may be another version says it holds, when its title leaves no doubt.

    Only beside a product asked for by weight or volume: the "5G" of a phone is no weight."""
    if asked is not None and asked.unit == ITEM:
        return parse_count(title)
    if asked is None or _SEVERAL.search(_SIZE.sub(" ", title)):
        return None
    sizes = {parse_size(match[0]) for match in _SIZE.finditer(title)}
    size = sizes.pop() if len(sizes) == 1 else None
    return size if size and size.unit == asked.unit else None


def _cents(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def per_unit(price: Decimal, content: Optional[Content]) -> Optional[Decimal]:
    # Under half a cent there is nothing to show.
    return (_cents(price / content.amount) or None) if content else None


def _listing(raw: dict[str, Any], content: Optional[Content]) -> Listing:
    price, units = Decimal(raw["price"]), raw.get("units")
    each = _cents(price / units) if units else None
    verdict = raw.get("verdict") or "unsure"
    # Another version may hold another amount: its own title says how much.
    known = content if verdict in ("same", "pack") else _title_size(raw["title"], content)
    if verdict == "pack" and known and known.unit == ITEM:
        known = None  # its units are the items: `each` says it
    unit_price = per_unit(price / (units or 1), known)
    return Listing(
        title=raw["title"], shop=raw["shop"], price=price, units=units, each=each, verdict=verdict,
        unit_price=unit_price, unit=known.unit if known and unit_price else None,
        url=raw.get("url"), thumbnail=raw.get("thumbnail"), cheapest=False, suspicious=False,
    )


def _after_known(listing: Listing) -> bool:
    return _SHOPS_FIRST.match(listing.shop) is None


def group_listings(
    raw: Optional[list[dict[str, Any]]], content: Optional[Content]
) -> tuple[list[Listing], list[Listing], list[Listing]]:
    """The same product, its packs, and what may be neither.

    In each, Amazon, Mercado Livre and Shopee come before the other shops, and
    both from the lowest price. The cheapest is the lowest of any shop."""
    listings = [_listing(item, content) for item in raw or []]
    same = [listing for listing in listings if listing.verdict == "same"]
    if len(same) >= MIN_FOR_WARNING:
        half = median(listing.price for listing in same) / 2
        for listing in same:
            listing.suspicious = listing.price < half
    # A doubtful price goes last, and is never the cheapest.
    same.sort(key=lambda listing: (listing.suspicious, _after_known(listing), listing.price))
    certain = [listing for listing in same if not listing.suspicious]
    if certain:
        min(certain, key=lambda listing: listing.price).cheapest = True
    packs = sorted(
        (item for item in listings if item.verdict == "pack"),
        key=lambda item: (_after_known(item), item.each or item.price),
    )
    others = sorted(
        (item for item in listings if item.verdict in ("variant", "unsure")),
        key=lambda item: (_after_known(item), item.price),
    )
    return same, packs, others


def past_purchases(raw: Optional[list[dict[str, Any]]], content: Optional[Content]) -> Optional[list[PastPurchase]]:
    """The latest first, with the lowest price in reais marked when there are others."""
    if raw is None:
        return None
    found = []
    for item in raw:
        price, sold_by = Decimal(item["price"]), _UNITS.get((item.get("unit") or "").lower())
        # Sold by weight, the price is already the kilo's.
        weighed = Content(sold_by[1], sold_by[0]) if sold_by else content
        found.append(PastPurchase(
            shop=item["shop"], date=item["date"], description=item["description"], price=price,
            currency=item["currency"], unit_price=per_unit(price, weighed), unit=weighed.unit if weighed else None,
            lowest=False,
        ))
    comparable = [purchase for purchase in found if purchase.currency == "BRL" and purchase.unit == found[0].unit]
    if len(comparable) > 1:
        min(comparable, key=lambda purchase: (purchase.unit_price or purchase.price)).lowest = True
    return found

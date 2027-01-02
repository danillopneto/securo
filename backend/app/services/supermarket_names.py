"""Whether two supermarkets' names are of one product, by fixed rules and no AI (ADR F0072).

Names differ in order, accents and abbreviations. The size never may: 350 ml and
269 ml of one beer are two products.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from difflib import SequenceMatcher
from typing import Literal, Optional

from app.services.purchase_item_search import normalize_text

Verdict = Literal["same", "doubt", "other"]

_UNITS: dict[str, tuple[str, int]] = {
    **dict.fromkeys(("kg",), ("g", 1000)),
    **dict.fromkeys(("g", "gr", "grs"), ("g", 1)),
    **dict.fromkeys(("l", "lt", "lts", "litro", "litros"), ("ml", 1000)),
    "ml": ("ml", 1),
    **dict.fromkeys(("un", "und", "uni", "unid", "unidade", "unidades"), ("un", 1)),
    **dict.fromkeys(("m", "mt", "mts"), ("m", 1)),
    **dict.fromkeys(("fl", "fls", "folhas"), ("sheet", 1)),
}
_SIZE = re.compile(
    r"(?<![\d.,])(\d+(?:[.,]\d+)?)\s*(" + "|".join(sorted(_UNITS, key=len, reverse=True)) + r")(?![a-z])"
)
# Said by one shop and left out by another without changing the product.
_NOISE = frozenset((
    "a o e ou em no na de da do das dos com para p c kg un und cada pct pacote tipo granel promo roupa roupas"
).split())
# Of several flavours or scents at one price, not saying which.
_ANY = frozenset("sabores fragrancias tipos varios".split())
# Said of one of them only, these make another product.
TELLING = frozenset(("sem", "zero", "light", "diet"))


@dataclass(frozen=True)
class Name:
    sizes: frozenset[tuple[str, Decimal]]
    words: frozenset[str]
    # Every letter and digit but the size, in order: OCR loses spaces.
    joined: str
    # Written as `joined` is. Empty when nobody said it.
    brand: str = ""
    # Of any flavour, scent or kind.
    any: bool = False

    @property
    def numbers(self) -> frozenset[str]:
        return frozenset(word for word in self.words if word.isdigit())


def parse(name: str, brand: Optional[str] = None) -> Name:
    text = re.sub(r"(?<=[a-z])- (?=[a-z])", "", normalize_text(name))  # a word cut at the end of a line
    text = re.sub(r"\bs(?:/|\s)\s*(?=[a-z])", "sem ", text)
    sizes: set[tuple[str, Decimal]] = set()

    def take(found: re.Match[str]) -> str:
        unit, times = _UNITS[found[2]]
        sizes.add((unit, (Decimal(found[1].replace(",", ".")) * times).normalize()))
        return " "

    found = re.findall(r"[a-z]+|\d+", _SIZE.sub(take, text))
    words = [_one(word) for word in found if word not in _NOISE and word not in _ANY]
    return Name(
        frozenset(sizes), frozenset(words), "".join(words), parse(brand).joined if brand else "", bool(_ANY & set(found))
    )


def _one(word: str) -> str:
    """Without the plural: "congeladas" and "congelada" are one word."""
    return word[:-1] if len(word) > 4 and word.endswith("s") and not word.endswith("ss") else word


def compare(one: Name, other: Name, unit: str) -> Verdict:
    """Of two listings priced by the same unit. "doubt" is for a person to answer."""
    if one.sizes != other.sizes or not one.words or not other.words:
        return "other"
    if one.words == other.words or one.joined == other.joined:
        # Without a size, equal words may still be two packs, unless it is sold by the kilo.
        return "same" if one.sizes or unit == "KG" else "doubt"
    if rivals(one, other):
        return "other"
    if not one.sizes and unit != "KG":
        return "other"
    if one.numbers != other.numbers or TELLING & (one.words ^ other.words):
        return "other"
    short, long = sorted((one.words, other.words), key=len)
    # One says all the other does, and more. Two that each say something of
    # their own are two brands or two flavours.
    if len(short) < 2 or 2 * len(short) < len(long):
        return "other"
    # One says "sabores" and the other names its flavour. Joined, they would
    # bring every flavour together.
    shorter = one if one.words == short else other
    if shorter.any and not (other if shorter is one else one).any:
        return "other"
    return "doubt" if all(any(_alike(word, there) for there in long) for word in short) else "other"


def rivals(one: Name, other: Name) -> bool:
    """Of two brands. With one brand not said, nobody knows."""
    if not one.brand or not other.brand or one.brand in other.joined or other.brand in one.joined:
        return False
    return not _alike(one.brand, other.brand)


def _alike(one: str, other: str) -> bool:
    if one == other:
        return True
    short, long = sorted((one, other), key=len)
    if len(short) < 4:
        return False
    return long.startswith(short) or SequenceMatcher(None, one, other, autojunk=False).ratio() >= 0.8


def respelled(one: Name, other: Name) -> bool:
    """Word for word alike: one may be the other with a letter misread."""
    return len(one.words) == len(other.words) and all(
        any(_alike(word, there) for there in b) for a, b in ((one.words, other.words), (other.words, one.words)) for word in a
    )

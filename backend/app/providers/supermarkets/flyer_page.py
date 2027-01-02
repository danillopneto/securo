"""From the text OCR found on a flyer's page to its offers (ADR F0072).

Nothing here is AI or calls anyone. A page is read twice, at two sizes, and an
offer is sure only when both readings agree on its price and its name: OCR
errs on one of them now and then, and seldom the same way on both.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from difflib import SequenceMatcher
from typing import Iterable, Literal, Optional


@dataclass(frozen=True)
class Box:
    """A line of text and where it is, in the page's own pixels."""

    x: float
    y: float
    w: float
    h: float
    text: str

    @property
    def middle(self) -> float:
        return self.x + self.w / 2

    @property
    def bottom(self) -> float:
        return self.y + self.h


@dataclass(frozen=True)
class Layout:
    # Where the product's name is, seen from its price.
    name: Literal["above", "below"]
    # How far it may be and how far to the side, as parts of the page's width.
    reach: float
    aside: float
    # The "R$" is printed big enough to be read beside every price.
    sign: bool = True


@dataclass(frozen=True)
class PageOffer:
    name: str
    price: Decimal
    unit: str
    sure: bool
    normal_price: Optional[Decimal] = None
    # The price is only for who joined the shop's club.
    club: bool = False
    # The other reading's price, when they differ.
    other_price: Optional[Decimal] = None


@dataclass(frozen=True)
class Page:
    offers: list[PageOffer]
    valid_from: Optional[date] = None
    valid_until: Optional[date] = None


@dataclass(frozen=True)
class _Priced:
    box: Box
    price: Decimal
    name: str
    # None when no unit was read.
    unit: Optional[str]
    normal_price: Optional[Decimal]
    club: bool
    # The "R$" was read too, so no digit of the price is a misread "$".
    sign: bool


def _plain(text: str) -> str:
    """Lower case, no accents, single spaces."""
    parts = unicodedata.normalize("NFKD", text)
    return " ".join("".join(char for char in parts if not unicodedata.combining(char)).lower().split())


# A price is printed much bigger than any other text with digits.
_PRICE_HEIGHT = 0.03
# A name this close to its price has no photo between them.
_BESIDE = 0.03
# What comes before the digits is "R$", sometimes misread; what comes after is
# the unit, whose first letters may run into the cents.
_PRICE = re.compile(
    r"(?:r?\s*[$s]|r)?\W*(?:\d-)?(\d{1,3})\s*[.,]\s*(\d{2})(?:\W*(?:cada|unid|und|un|kg|pct|cx|bdj|lt|l)?\W*|[^.,\s]{1,2})",
    re.I,
)
_WHOLE = re.compile(r"(?:r?\s*[$s]|r)?\W*(\d{1,3})\s*[.,]?", re.I)
_CENTS = re.compile(r"[.,]?\s*(\d{2})")
_RETAIL = re.compile(r"varejo\W*(?:r\W*[$s]?)?\W*(\d{1,3})\D{1,2}(\d{2})\b", re.I)
_KILO = re.compile(r"(?:quilo|kg)\W*(?:por|sai por)?\W*(?:r\W*[$s]?)?\W*(\d{1,3})\D{1,2}(\d{2})\b")
_SIZE = re.compile(r"\d\s*(?:kg|g|mg|ml|l|lt|lts|litros?|m|cm|un|unid|und|unidades|folhas|rolos)\b|\bkg\b", re.I)
# Words of the flyer itself, never of a product.
_NOT_A_NAME = re.compile(
    r"\b(ofertas? (valid|exclusiv)\w*|valid[ao]s?|limite|por cliente|sai por|neste pacote|nesta embalagem|varejo|"
    r"exclusiva|clube|horario de|funcionamento|itumbiara|goianesia|caldas novas|enquanto durarem|estoques|r\$|imagens|beba com moderacao|a partir)\b"
    r"|^pacote\W*\d|^\W*((cada|unid|und|un|kg|pct|cx|bdj|bd|cr|lt)\W*)+$"
)


def read_page(width: int, readings: list[list[Box]], layout: Layout, seen_on: Optional[date] = None) -> Page:
    """What both readings of a page agree on, and what they leave in doubt. The
    day it was seen tells the year of a date printed without one."""
    first, second = (_priced(width, boxes, layout) for boxes in readings)
    swallowed = _swallowed(first, second)
    offers: list[PageOffer] = []
    matched: set[int] = set()
    for item in first:
        twin = next((i for i, other in enumerate(second) if i not in matched and _same_place(width, item, other)), None)
        if twin is not None:
            matched.add(twin)
        other = second[twin] if twin is not None else None
        name = _agreed_name(item.name, other.name) if other is not None else None
        if other is None or name is None:
            offers.append(_offer(item, False))
            continue
        price = _agreed_price(item, other, layout, swallowed)
        item = replace(item, name=name, unit=item.unit or other.unit, price=price or item.price)
        sure = price is not None and other.unit in (None, item.unit) and _believable(item, layout)
        offers.append(replace(_offer(item, sure), other_price=other.price if price is None and other.price != item.price else None))
    offers += [_offer(item, False) for i, item in enumerate(second) if i not in matched]
    start, end = _validity(readings, seen_on)
    return Page([offer for offer in offers if offer.name], start, end)


def _offer(item: _Priced, sure: bool) -> PageOffer:
    return PageOffer(item.name, item.price, item.unit or "UN", sure, item.normal_price, item.club)


def _same_place(width: int, one: _Priced, other: _Priced) -> bool:
    return (
        abs(one.box.middle - other.box.middle) < width * 0.05
        and abs((one.box.y + one.box.bottom) - (other.box.y + other.box.bottom)) / 2 < width * 0.03
    )


def _swallowed(first: list[_Priced], second: list[_Priced]) -> set[str]:
    """The digits this page's "$" was read as: "317,99" says a 3, and then a
    "38,99" of the same page may be 8,99 on both readings."""
    return {
        str(item.price)[0] for item in [*first, *second]
        if item.price >= 100 and str(item.price)[0] in "358" and not item.sign
    }


def _agreed_price(one: _Priced, other: _Priced, layout: Layout, misread: set[str]) -> Optional[Decimal]:
    """A "$" is at times read as a 3, a 5 or an 8 in front of the price."""
    if one.price != other.price:
        low, high = sorted((one, other), key=lambda item: item.price)
        swallowed = re.fullmatch(r"[358]" + re.escape(str(low.price)), str(high.price))
        return low.price if swallowed and low.sign and not high.sign else None
    extra_digit = one.price >= 10 and str(one.price)[0] in "358"
    if extra_digit and not (one.sign or other.sign) and (layout.sign or one.price >= 100 or str(one.price)[0] in misread):
        return None
    return one.price


def _agreed_name(one: str, other: str) -> Optional[str]:
    """The name two readings agree on, but for a letter or a space. Every number
    has to be equal: a size misread is another product."""
    if one and other and one != other:
        short, long = sorted((one, other), key=len)
        # A text of the package stuck to the end of one of them.
        if long.startswith(short) and _SIZE.search(short):
            return short
    plain = [re.sub(r"[^a-z0-9]", "", _plain(name)) for name in (one, other)]
    if not all(plain) or re.findall(r"\d+", plain[0]) != re.findall(r"\d+", plain[1]):
        return None
    if SequenceMatcher(None, *plain, autojunk=False).ratio() < 0.92:
        return None
    return max((one, other), key=lambda name: len(name.split()))  # the one that lost no space


# --- One reading -------------------------------------------------------------


def _priced(width: int, boxes: list[Box], layout: Layout) -> list[_Priced]:
    prices = list(_prices(width, boxes))
    blocks = _blocks(width, boxes)
    found = []
    for box, price in prices:
        if _is_aside(width, box, boxes):
            continue
        name = _name(width, box, [other for other, _ in prices], blocks, layout)
        kilo = _by_the_kilo(width, box, boxes, price)
        found.append(_Priced(
            box=box, price=kilo or price, name=name, unit="KG" if kilo else _unit(width, box, boxes, name),
            normal_price=_retail(width, box, boxes, price), club=_club(width, box, boxes),
            sign=_has_sign(width, box, boxes),
        ))
    return found


def _prices(width: int, boxes: list[Box]) -> Iterable[tuple[Box, Decimal]]:
    big = [box for box in boxes if box.h >= width * _PRICE_HEIGHT]
    for box in big:
        text = box.text.strip()
        if whole := _PRICE.fullmatch(text):
            yield box, Decimal(f"{whole[1]}.{whole[2]}")
        elif start := _WHOLE.fullmatch(text):
            # The cents are printed smaller, and come as a text of their own.
            for other in boxes:
                gap = other.x - (box.x + box.w)
                if (
                    (cents := _CENTS.fullmatch(other.text.strip()))
                    and -width * 0.01 < gap < width * 0.02
                    and abs(other.y - box.y) < width * 0.012
                    and other.h > box.h * 0.4
                ):
                    joined = replace(box, w=other.x + other.w - box.x)
                    yield joined, Decimal(f"{start[1]}.{cents[1]}")
                    break


def _has_sign(width: int, price: Box, boxes: list[Box]) -> bool:
    return bool(re.match(r"\s*(r\s*[$s]?|\$)\W*\d", price.text, re.I)) or any(
        re.fullmatch(r"\W*(r\s*[$s]?|\$)\W*", box.text, re.I)
        and abs(price.x - box.middle) < width * 0.05
        and -width * 0.02 < box.y - price.y < price.h
        for box in boxes
    )


def _is_aside(width: int, box: Box, boxes: list[Box]) -> bool:
    """A sum printed beside the price, like what the kilo comes to in this pack."""
    return any(
        "saipor" in _plain(other.text).replace(" ", "")
        and abs(other.middle - box.middle) < width * 0.07
        and -width * 0.01 < box.y - other.y < width * 0.05
        for other in boxes
    )


def _blocks(width: int, boxes: list[Box]) -> list[list[Box]]:
    """Lines of capitals, one under the other and centred on the same place."""
    lines = sorted((box for box in boxes if _may_be_name(width, box)), key=lambda box: box.y)
    blocks: list[list[Box]] = []
    for line in lines:
        for block in blocks:
            last = block[-1]
            if (
                abs(line.middle - last.middle) < width * 0.012
                and -last.h * 0.6 < line.y - last.bottom < last.h * 0.9
                and line.y > last.y + last.h * 0.3
                and 0.6 < line.h / last.h < 1.7
            ):
                block.append(line)
                break
        else:
            blocks.append([line])
    return blocks


def _may_be_name(width: int, box: Box) -> bool:
    letters = [char for char in box.text if char.isalpha()]
    return (
        len(box.text.strip()) >= 2
        and width * 0.008 < box.h < width * 0.032
        and box.w > box.h
        and sum(char.isupper() for char in letters) >= len(letters) * 0.8
        and not _NOT_A_NAME.search(_plain(box.text))
        and not _PRICE.fullmatch(box.text.strip())
    )


def _beside(width: int, price: Box, block: list[Box]) -> bool:
    """A whole name at the left of the price and level with it. Some rows of a
    page with the names above are printed like this."""
    top, bottom = block[0].y, block[-1].bottom
    gap = price.x - max(line.x + line.w for line in block)
    return (
        len(block) >= 2
        and price.y - price.h * 0.35 < (top + bottom) / 2 < price.bottom + price.h * 0.35
        and -width * 0.02 < gap < width * 0.07
        and bool(_SIZE.search(_joined(block)))
    )


def _with_size(blocks: list[list[Box]]) -> list[list[Box]]:
    return [block for block in blocks if _SIZE.search(_joined(block))]


def _distance(price: Box, block: list[Box], layout: Layout) -> float:
    return block[0].y - price.bottom if layout.name == "below" else price.y - block[-1].bottom


def _near(width: int, price: Box, prices: list[Box], blocks: list[list[Box]], layout: Layout) -> list[list[Box]]:
    """The texts that may be the name of a price, by where they are."""

    def same_cell(block: list[Box]) -> bool:
        """No other price of the same column between this one and the name."""
        top, bottom = sorted((block[0].y, price.y))
        return not any(
            other is not price and abs(other.middle - price.middle) < width * 0.07 and top < other.y < bottom
            for other in prices
        )

    return [
        block for block in blocks
        if -price.h * 0.35 < _distance(price, block, layout) < width * layout.reach
        and abs(_middle(block) - price.middle) < width * layout.aside
        and sum(char.isalpha() for line in block for char in line.text) >= 3
        and same_cell(block)
    ]


def _name(width: int, price: Box, prices: list[Box], blocks: list[list[Box]], layout: Layout) -> str:
    near = _near(width, price, prices, blocks, layout)
    if layout.name == "above":
        if not _with_size(near) and (own := [block for block in blocks if _beside(width, price, block)]):
            return _joined(own[0])[:200]
        # A name level with another price is of that one, unless it has its own above.
        alone = [other for other in prices if other is not price and any(_beside(width, other, block) for block in near)]
        alone = [other for other in alone if not _with_size(_near(width, other, prices, blocks, layout))]
        near = [block for block in near if not any(_beside(width, other, block) for other in alone)]
    if not near:
        return ""
    sized = _with_size(near) or [block for block in near if len(_joined(block).split()) >= 4] or near
    sized.sort(key=lambda block: _distance(price, block, layout))
    # Right beside the price, that is the name. Farther, the photo is between
    # them: the packages have words too, and the name is the first of the cell.
    close = layout.name == "below" or _distance(price, sized[0], layout) < width * _BESIDE
    best = sized[0] if close else sized[-1]
    return _joined(best)[:200]


def _believable(item: _Priced, layout: Layout) -> bool:
    """Whether a name reads like one: with a size, sold by the kilo, or of some
    length. A word alone is more likely from a package in the photo."""
    if re.search(r"\(kg\).*\d", _plain(item.name)):
        return False  # two products at one price, one by the kilo and one by the pack
    enough = 2 if layout.name == "below" else 4
    return bool(_SIZE.search(item.name)) or item.unit == "KG" or len(item.name.split()) >= enough


def _middle(block: list[Box]) -> float:
    return sum(line.middle for line in block) / len(block)


def _joined(block: list[Box]) -> str:
    text = " ".join(" ".join(line.text.split()) for line in block).replace("\x00", "")
    return re.sub(r"(?<![^\s(])[Il](?=(?:KG|G|L|LT)\b)", "1", text)  # "1KG" read as "IKG"


def _under(width: int, price: Box, boxes: list[Box]) -> Iterable[str]:
    """The small texts at the foot of a price."""
    for box in boxes:
        if (
            box.h < width * _PRICE_HEIGHT
            and price.x - width * 0.02 < box.middle < price.x + price.w + width * 0.05
            and -price.h * 0.5 < box.y - price.bottom < price.h * 0.35
        ):
            yield _plain(box.text).strip(" .")


def _unit(width: int, price: Box, boxes: list[Box], name: str) -> Optional[str]:
    under = set(_under(width, price, boxes))
    if "kg" in under or re.search(r"(?<![\d,.\s])\s*[\s(]kg\W*$", _plain(name)):
        return "KG"
    return "UN" if under & {"cada", "und", "unid", "un", "pct", "cx", "bdj", "lt"} else None


def _by_the_kilo(width: int, price: Box, boxes: list[Box], printed: Decimal) -> Optional[Decimal]:
    """The price of a kilo when the big one is of 100 g, so the two are never compared."""
    above = [
        _plain(box.text) for box in boxes
        if abs(box.middle - price.middle) < width * 0.04 and 0 < price.y - box.y < width * 0.03
    ]
    if not any(re.fullmatch(r"(a\s*)?(cada\s*)?100\s*g", text) for text in [*_under(width, price, boxes), *above]):
        return None
    for box in boxes:
        said = _KILO.search(_plain(box.text))
        if said and abs(box.middle - price.middle) < width * 0.1 and 0 < box.y - price.y < width * 0.12:
            return Decimal(f"{said[1]}.{said[2]}")
    return printed * 10


def _retail(width: int, price: Box, boxes: list[Box], sold_at: Decimal) -> Optional[Decimal]:
    for box in boxes:
        found = _RETAIL.search(box.text)
        if found and abs(box.middle - price.middle) < width * 0.07 and 0 < box.y - price.y < width * 0.08:
            retail = Decimal(f"{found[1]}.{found[2]}")
            return retail if retail > sold_at else None
    return None


def _club(width: int, price: Box, boxes: list[Box]) -> bool:
    return any(
        _plain(box.text).strip() in ("clube", "exclusiva", "oferta exclusiva")
        and 0 < price.x - box.x < width * 0.09
        and -price.h * 0.3 < box.y - price.y < price.h
        for box in boxes
    )


# --- The days it is valid ----------------------------------------------------

_DAY = r"(\d{1,2})\s*/\s*(\d{1,2})(?:\s*(?:/|\bde\b)\s*(\d{4}|\d{2}))?"
_RANGE = re.compile(rf"{_DAY}\s*(?:a|ate|e|-)\s*{_DAY}")
# "02 e 03/01/27": both days of the month said once.
_SHORT_RANGE = re.compile(rf"\b(\d{{1,2}})\s*(?:a|ate|e)\s*{_DAY}")
_MONTHS = ("janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro",
           "novembro", "dezembro")
_MONTH_NAME = re.compile(rf"(?<!\d)(\d{{1,2}})\s*de\s*({'|'.join(_MONTHS)})(?:(?:\s*de)?\s*(\d{{4}}))?\b")
_UNTIL = re.compile(r"(\d{1,2})\s*/\s*(\d{1,2})\s*/\s*(\d{4})")
# An offer of a supermarket doesn't last longer: a date beyond it was misread or mistyped.
LONGEST = timedelta(days=45)


def _validity(readings: list[list[Box]], seen_on: Optional[date]) -> tuple[Optional[date], Optional[date]]:
    texts = [
        " ".join(_plain(box.text) for box in sorted(boxes, key=lambda box: (round(box.y / 8), box.x)))
        for boxes in readings
    ]
    # A range said whole, then one without its year, and a lone day at last: a
    # law quoted at the foot of the page has one too.
    found = [days for text in texts if (days := days_in(text))]
    near = [days for text in texts if seen_on and (days := days_in(text, seen_on))]
    ranges = [days for days in found + near if days[0]]
    return next(iter(ranges + found), (None, None))


def days_in(text: str, seen_on: Optional[date] = None) -> Optional[tuple[Optional[date], date]]:
    """The first believable "30/12/2026 a 03/01/2027" of a text, or the single day
    it names. Without a year ("13 a 16 de agosto") it needs the day it was seen."""
    text = _MONTH_NAME.sub(
        lambda said: f"{said[1]}/{_MONTHS.index(said[2]) + 1}" + (f"/{said[3]}" if said[3] else ""), _plain(text)
    )
    for match in _RANGE.finditer(text):
        first_day, first_month, first_year, last_day, last_month, last_year = match.groups()
        year = last_year or first_year or _year_near(last_day, last_month, seen_on)
        if year is None:
            continue
        end = _date(last_day, last_month, year)
        start = _date(first_day, first_month, first_year or year)
        if start and end and start > end and not first_year:
            start = _date(first_day, first_month, str(end.year - 1))
        if start and end and timedelta(0) <= end - start <= LONGEST:
            return start, end
    for match in _SHORT_RANGE.finditer(text):
        first_day, last_day, month, year = match.groups()
        year = year or _year_near(last_day, month, seen_on)
        end = _date(last_day, month, year) if year else None
        start = _date(first_day, month, year) if year else None
        if end and int(first_day) > int(last_day):
            before = end.replace(day=1) - timedelta(days=1)  # "26 a 01 de novembro"
            start = _date(first_day, str(before.month), str(before.year))
        if start and end and timedelta(0) <= end - start <= LONGEST:
            return start, end
    for match in _UNTIL.finditer(text):
        if (day := _date(*match.groups())) is not None:
            only = re.search(r"\bno dia\s*$", text[: match.start()])
            return day if only else None, day
    return None


def _year_near(day: str, month: str, seen_on: Optional[date]) -> Optional[str]:
    """The year that puts the day closest to the one it was seen on."""
    if seen_on is None:
        return None
    near = [found for step in (-1, 0, 1) if (found := _date(day, month, str(seen_on.year + step)))]
    return str(min(near, key=lambda found: abs(found - seen_on)).year) if near else None


def _date(day: str, month: str, year: str) -> Optional[date]:
    try:
        return date(int(year) + (2000 if len(year) == 2 else 0), int(month), int(day))
    except ValueError:
        return None

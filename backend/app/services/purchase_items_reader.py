"""Reading the photos of one receipt into its items (ADR F0035).

A long receipt takes several photos, and two photos in a row show some of the
same lines. The model is asked only to write down what each photo shows; which
lines are the same one seen twice is decided here, so two milks bought one
after the other are not taken for one.
"""
from __future__ import annotations

import asyncio
import itertools
import re
from collections.abc import Callable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from difflib import SequenceMatcher
from typing import Any, Optional

from app.agents.providers.base import ChatMessage, ImagePart, LLMError, LLMProvider, LLMUnavailableError
from app.services.document_ai_capabilities import looks_like_image_refusal
from app.services.document_reader import (
    ReaderError,
    normalize_image,
    parse_json_object,
    pdf_text_pages,
    render_pdf_pages,
    sniff,
    to_decimal,
)
from app.services.purchase_item_search import normalize_text
from app.services.receipt_note import asking_summary, clean_summary

MAX_IMAGES = 12
MAX_ITEMS = 400
# A line is some 60 tokens of JSON, and a line in two photos is written twice.
MAX_OUTPUT_TOKENS = 16000
# A hosted model answers 503 when it is busy, and usually not a moment later.
RETRY_DELAYS = (3.0, 10.0)
# How alike two descriptions of one line read from two photos have to be.
SAME_LINE = 0.75
# Ways of joining the photos tried against the receipt's total.
MAX_JOINS = 512

_CENT = Decimal("0.01")
_ZERO = Decimal("0")

_PROMPT = """You transcribe shop receipts from photos. The photos show ONE receipt, in order from its top to its bottom. Two photos in a row usually show some of the same lines.

Return one JSON object, and nothing else, with this shape:
{
  "currency": string or null,   // ISO 4217 code, e.g. "BRL", "EUR"
  "total": number or null,      // the amount to pay, after discounts, as printed
  "discount": number or null,   // every discount printed, on lines or on the total, added up, as a positive number
  "extra": number or null,      // charged on top of the lines: service, delivery, a tax NOT already in the prices
  "photos": [
    {"photo": 1, "lines": [
      {"n": integer or null, "description": string, "quantity": number or null, "unit": string or null, "unit_price": number or null, "amount": number or null}
    ]}
  ]
}

Rules:
- Transcribe each photo on its own. A line that appears in two photos is written in both: never leave it out as a repeat.
- A product printed twice on the paper is two lines.
- One entry per product, top to bottom. "n" is the line number the receipt prints before a product (001, 002...), or null when it prints none. A product code or bar code is not a line number.
- "description" is the product's name as printed, without its code, quantity or price.
- "quantity", "unit" ("KG", "UN", "L"...) and "unit_price" as printed: "0,250 KG x 39,90" is quantity 0.25, unit "KG", unit_price 39.90. Use null when not printed.
- "amount" is the price printed for the line, before any discount. A product printed without a price, such as part of a combo, has amount null.
- A cancelled line and its cancellation are both left out.
- Leave out what is not a product: subtotals, totals, taxes, payments, discounts, change, notes on how to prepare it.
- A line cut by the edge of the photo is written only if its description can be read.
- Numbers use a dot as the decimal separator, whatever the receipt uses. Never invent a value: use null when it cannot be read."""


def prompt_with(fields: str, rules: str) -> str:
    """The same transcription, asking also for other fields of the receipt (ADR F0039)."""
    start, rest = _PROMPT.split('  "currency":', 1)
    return f'{start}{fields}\n  "currency":{rest}\n{rules}'


@dataclass
class ReadLine:
    number: Optional[int]
    description: str
    quantity: Optional[Decimal]
    unit: Optional[str]
    unit_price: Optional[Decimal]
    amount: Optional[Decimal]


# --- Cleaning what the model wrote ---------------------------------------------


def _number(value: Any, places: str, limit: Decimal) -> Optional[Decimal]:
    """A positive number, or None."""
    if isinstance(value, bool) or value is None:
        return None
    text = str(value).strip().replace(" ", "")
    if "," in text:
        text = text.replace(".", "").replace(",", ".") if text.rfind(",") > text.rfind(".") else text.replace(",", "")
    try:
        number = Decimal(text)
        if not number.is_finite() or number <= 0 or number >= limit:
            return None
        return number.quantize(Decimal(places), rounding=ROUND_HALF_UP) or None
    except InvalidOperation:
        return None


def _money(value: Any) -> Optional[Decimal]:
    amount = to_decimal(value)
    return amount if amount is not None and abs(amount) < Decimal("1e12") else None


def _line(raw: Any) -> Optional[ReadLine]:
    if not isinstance(raw, dict):
        return None
    description = " ".join(str(raw.get("description") or "").split())[:200]
    if not description:
        return None
    number = raw.get("n")
    if isinstance(number, str) and number.strip().isdigit():
        number = int(number)
    unit = re.sub(r"[^\w/]", "", str(raw.get("unit") or "")).upper()[:12] or None
    quantity = _number(raw.get("quantity"), "0.001", Decimal("1e8"))
    unit_price = _number(raw.get("unit_price"), "0.0001", Decimal("1e10"))
    amount = _money(raw.get("amount"))
    if amount is None and quantity and unit_price:
        amount = (quantity * unit_price).quantize(_CENT, rounding=ROUND_HALF_UP)
    if unit_price is None and quantity and amount and amount > 0:
        unit_price = (amount / quantity).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    return ReadLine(
        number=number if isinstance(number, int) and not isinstance(number, bool) and number > 0 else None,
        description=description, quantity=quantity, unit=unit, unit_price=unit_price, amount=amount,
    )


def _photos(raw: dict) -> list[list[ReadLine]]:
    photos = raw.get("photos")
    if not isinstance(photos, list):
        photos = []
    out = []
    for photo in photos:
        lines = photo.get("lines") if isinstance(photo, dict) else None
        out.append([line for item in (lines if isinstance(lines, list) else []) if (line := _line(item))])
    return out


# --- One list from several photos ----------------------------------------------


def _same(a: ReadLine, b: ReadLine) -> bool:
    if a.amount != b.amount:
        return False
    if a.quantity is not None and b.quantity is not None and a.quantity != b.quantity:
        return False
    one, two = normalize_text(a.description), normalize_text(b.description)
    return one == two or SequenceMatcher(None, one, two).ratio() >= SAME_LINE


@dataclass(frozen=True)
class _Join:
    """How a photo follows the one before: lines to drop from the end of the
    first (a last line it cut) and from the start of the second."""

    drop_end: int
    drop_start: int


def _joins(before: list[ReadLine], after: list[ReadLine]) -> list[_Join]:
    """The ways `after` may continue `before`, the likeliest first.

    The end of one photo is the start of the next. Two equal products in a row
    can make that true at more than one length: the longest is likeliest, and
    the receipt's total settles it.
    """
    found: list[tuple[int, _Join]] = []
    longest = min(len(before), len(after))
    for size in range(longest, 0, -1):
        if all(map(_same, before[-size:], after[:size])):
            found.append((size, _Join(0, size)))
    # A line cut by the photo's edge can be misread. Two whole lines that do
    # match say where the photos meet, and the photo that shows it whole wins.
    if not found:
        for cut_end, cut_start in ((1, 0), (0, 1), (1, 1)):
            first = before[: len(before) - cut_end]
            second = after[cut_start:]
            for size in range(min(len(first), len(second)), 1, -1):
                if all(map(_same, first[-size:], second[:size])):
                    found.append((size, _Join(cut_end, cut_start + size)))
                    break
    found.sort(key=lambda pair: -pair[0])
    return [join for _, join in found] + [_Join(0, 0)]


def _by_number(photos: list[list[ReadLine]]) -> Optional[list[ReadLine]]:
    """One line per printed number, or None when the receipt has none to trust."""
    lines = [line for photo in photos for line in photo]
    if not lines or any(line.number is None for line in lines):
        return None
    for photo in photos:
        numbers = [line.number for line in photo]
        if len(set(numbers)) != len(numbers):
            return None
    kept: dict[int, ReadLine] = {}
    for line in lines:
        assert line.number is not None
        seen = kept.get(line.number)
        if seen is None:
            kept[line.number] = line
        elif not _same(seen, line):
            # The same number on two products: one was misread, or it is no
            # line number at all. A price beats a line cut before its price.
            if seen.amount is None and line.amount is not None:
                kept[line.number] = line
            elif seen.amount is not None and line.amount is not None:
                return None
    return [kept[number] for number in sorted(kept)]


def items_sum(lines: list[ReadLine]) -> Decimal:
    return sum((line.amount for line in lines if line.amount is not None), _ZERO)


def merge_photos(photos: list[list[ReadLine]], expected: tuple[Decimal, ...] = ()) -> list[ReadLine]:
    """The receipt's lines, each once. `expected` holds what they may add up to."""
    photos = [photo for photo in photos if photo]
    if not photos:
        return []
    if len(photos) == 1:
        return photos[0]
    numbered = _by_number(photos)
    if numbered is not None:
        return numbered

    def joined(joins: tuple[_Join, ...]) -> list[ReadLine]:
        out = list(photos[0])
        for photo, join in zip(photos[1:], joins, strict=True):
            if join.drop_end:
                out = out[: -join.drop_end]
            out.extend(photo[join.drop_start:])
        return out

    options = [_joins(before, after) for before, after in itertools.pairwise(photos)]
    likeliest = joined(tuple(option[0] for option in options))
    if not expected or items_sum(likeliest) in expected:
        return likeliest
    for joins in itertools.islice(itertools.product(*options), MAX_JOINS):
        lines = joined(joins)
        if items_sum(lines) in expected:
            return lines
    return likeliest


def clean_answer(raw: dict) -> dict[str, Any]:
    """The model's answer as the proposal a person reviews."""
    total = _money(raw.get("total"))
    discount = abs(_money(raw.get("discount")) or _ZERO)
    extra = abs(_money(raw.get("extra")) or _ZERO)
    # The second for a discount or a tax the prices already hold.
    expected = (abs(total) + discount - extra, abs(total)) if total else ()
    lines = merge_photos(_photos(raw), expected)
    if not lines:
        raise ReaderError("no_items", "No items could be read from the photos.")
    # A discount or a tax already in the prices is a common misreading: when
    # the lines alone give the total, there is nothing to take off or add.
    if total and items_sum(lines) == abs(total):
        discount = extra = _ZERO
    currency = str(raw.get("currency") or "").strip().upper()
    return {
        "currency": currency if re.fullmatch(r"[A-Z]{3}", currency) else None,
        "total": str(abs(total)) if total else None,
        "discount": str(discount),
        "extra": str(extra),
        "summary": clean_summary(raw.get("summary")),
        "items": [
            {
                "description": line.description,
                "quantity": str(line.quantity) if line.quantity is not None else None,
                "unit": line.unit,
                "unit_price": str(line.unit_price) if line.unit_price is not None else None,
                "amount": str(line.amount) if line.amount is not None else None,
            }
            for line in lines[:MAX_ITEMS]
        ],
    }


# --- Asking the model ------------------------------------------------------------


def _images(files: list[bytes]) -> list[ImagePart]:
    images: list[ImagePart] = []
    for content in files:
        kind = sniff(content)
        if kind is None:
            raise ReaderError("unsupported_file", "Only PDF, PNG, JPEG and WebP files can be read.")
        room = MAX_IMAGES - len(images)
        if kind == "pdf":
            pages = len(pdf_text_pages(content))
            if pages > room:
                raise ReaderError("too_many_photos", f"At most {MAX_IMAGES} photos or pages can be read at once.")
            images.extend(render_pdf_pages(content, list(range(pages))))
        elif room < 1:
            raise ReaderError("too_many_photos", f"At most {MAX_IMAGES} photos or pages can be read at once.")
        else:
            images.append(normalize_image(content))
    if not images:
        raise ReaderError("empty_document", "There is nothing to read.")
    return images


def _is_busy(exc: LLMError) -> bool:
    status = getattr(exc, "status", None)
    return isinstance(exc, LLMUnavailableError) and status in (500, 502, 503, 504, 529)


async def read_items(
    provider: LLMProvider,
    model: str,
    files: list[bytes],
    *,
    prompt: str = _PROMPT,
    clean: Callable[[dict], dict[str, Any]] = clean_answer,
    locale: str = "en",
) -> dict[str, Any]:
    # Off the event loop: decoding a phone's photos takes a while.
    images = await asyncio.to_thread(_images, files)
    messages = [
        ChatMessage(role="system", content=asking_summary(prompt, locale)),
        ChatMessage(
            role="user",
            content=f"There {'is 1 photo' if len(images) == 1 else f'are {len(images)} photos'}, in order. Transcribe.",
            images=images,
        ),
    ]
    for delay in (*RETRY_DELAYS, None):
        try:
            response = await provider.chat(messages, model=model, temperature=0.0, max_tokens=MAX_OUTPUT_TOKENS)
            return clean(parse_json_object(response.content))
        except LLMError as exc:
            if delay is not None and _is_busy(exc):
                await asyncio.sleep(delay)
                continue
            if getattr(exc, "status", None) in (400, 404, 415, 422) and looks_like_image_refusal(str(exc)):
                raise ReaderError("vision_required", str(exc)[:1000]) from exc
            code = "provider_auth" if getattr(exc, "code", "") == "auth" else "provider_error"
            raise ReaderError(code, str(exc)[:1000]) from exc
    raise AssertionError("unreachable")

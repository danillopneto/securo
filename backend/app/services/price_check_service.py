"""Comparing a product's price online and with what was paid before (ADR F0046).

A photo is read into a product and kept small, the person confirms it, and only then is
anything searched, with that person's own SerpApi key. The past purchases are
kept first: they cost no search, and stay when the search can't be made.
"""
from __future__ import annotations

import asyncio
import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Optional

from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.config import get_settings
from app.models.price_check import PriceCheck
from app.models.purchase_item import PurchaseItem, PurchaseReceipt
from app.models.transaction import Transaction
from app.providers import get_storage_provider, serpapi
from app.schemas.price_check import CompareRequest, PriceCheckRead, Product, RecentCheck
from app.services import attachment_service, serpapi_key_service
from app.services import document_ai_settings_service as ai_settings
from app.services.photo_shrink import shrink_photo, small_copy
from app.services.price_check_math import ITEM, content_of, group_listings, past_purchases, per_unit
from app.services.price_check_reader import judge_listings, pick_past, read_product
from app.services.purchase_item_search import normalize_text
from app.services.workspace_status_service import hold_active

logger = logging.getLogger(__name__)

KEEP = timedelta(days=30)
REUSE = timedelta(hours=24)
# Nothing takes this long: the worker that had it is gone.
STUCK_AFTER = timedelta(minutes=10)
_BUSY = ("read_pending", "reading", "compare_pending", "comparing")
_SHOWN_AS = {"read_pending": "reading", "compare_pending": "comparing"}
_RECENT = 10
# How far back a purchase still says something about the price.
_PAST_SINCE = timedelta(days=730)
_PAST_SCANNED = 3000
_PAST_ASKED = 40
_PAST_KEPT = 6
# Enough to know the product again, at some 160 KB.
_KEPT_SHORT_SIDE = 800
# Sharp in the list of recent checks on a phone's dense screen, at a few KB.
_THUMBNAIL_SHORT_SIDE = 160
# A check that isn't among the recent ones can't be deleted by hand: its photo goes by itself.
_UNLISTED_PHOTO = timedelta(days=1)
_PHOTO_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}


class PriceCheckError(Exception):
    """A refusal, with a code the UI translates."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _is_stuck(check: PriceCheck) -> bool:
    return check.status in _BUSY and _now() - _aware(check.updated_at) > STUCK_AFTER


async def _get(
    session: AsyncSession, workspace_id: uuid.UUID, check_id: uuid.UUID, *, lock: bool = False
) -> PriceCheck:
    query = (
        select(PriceCheck)
        .where(PriceCheck.id == check_id, PriceCheck.workspace_id == workspace_id)
        .execution_options(populate_existing=True)
    )
    check = await session.scalar(query.with_for_update() if lock else query)
    if check is None:
        raise PriceCheckError("not_found", "Price check not found.", 404)
    return check


# --- What the page shows ---------------------------------------------------------------


def label_of(product: Optional[dict[str, Any]]) -> str:
    """The product in words, each said once: also what is searched."""
    words = ""
    for field in ("name", "brand", "line", "size"):
        value = ((product or {}).get(field) or "").strip()
        # "Leite Ninho" already names the brand Ninho.
        if value and f" {normalize_text(value)} " not in f" {normalize_text(words)} ":
            words = f"{words} {value}".strip()
    return words


def to_read(check: PriceCheck) -> PriceCheckRead:
    product = check.product or {}
    content = content_of(product, check.listings)
    same, packs, others = group_listings(check.listings, content)
    stuck = _is_stuck(check)
    return PriceCheckRead.model_validate({
        "id": check.id,
        "status": "failed" if stuck else _SHOWN_AS.get(check.status, check.status),
        "error_code": "timeout" if stuck else check.error_code,
        "product": Product(**product) if check.product else None,
        "store_price": check.store_price,
        "store_unit_price": per_unit(check.store_price, content) if check.store_price else None,
        "unit": content.unit if content else None,
        "past": past_purchases(check.past, content),
        "searched_at": check.searched_at,
        "same": same, "packs": packs, "others": others,
        "has_photo": bool(check.photo_key) and check.status not in ("read_pending", "reading"),
        "created_at": check.created_at,
    })


async def read_one(session: AsyncSession, workspace_id: uuid.UUID, check_id: uuid.UUID) -> PriceCheckRead:
    return to_read(await _get(session, workspace_id, check_id))


async def list_recent(session: AsyncSession, workspace_id: uuid.UUID) -> list[RecentCheck]:
    rows = await session.scalars(
        select(PriceCheck)
        .where(
            PriceCheck.workspace_id == workspace_id, PriceCheck.status == "done",
            PriceCheck.updated_at > _now() - KEEP,
            # Without a search, "not found online" would be untrue.
            PriceCheck.searched_at.is_not(None),
        )
        .order_by(PriceCheck.updated_at.desc())
        .limit(_RECENT * 5)
    )
    recent: dict[str, RecentCheck] = {}
    for check in rows:
        # The same product asked twice is listed once, as last seen.
        if check.search_key in recent or len(recent) == _RECENT:
            continue
        same, _, _ = group_listings(check.listings, None)
        cheapest = next((listing.price for listing in same if listing.cheapest), None)
        recent[check.search_key or str(check.id)] = RecentCheck(
            id=check.id, label=label_of(check.product), cheapest=cheapest, has_photo=check.photo_key is not None,
            updated_at=check.updated_at,
        )
    return list(recent.values())


async def read_photo_file(
    session: AsyncSession, workspace_id: uuid.UUID, check_id: uuid.UUID, *, thumbnail: bool = False
) -> bytes:
    """The small copy kept of the photo, always a JPEG; `thumbnail` is that copy at a list's size."""
    check = await _get(session, workspace_id, check_id)
    if check.photo_key and check.status not in ("read_pending", "reading"):
        try:
            kept = await get_storage_provider().download(check.photo_key)
        except Exception as exc:  # noqa: BLE001 -- each storage raises its own
            logger.warning("The photo of price check %s is not there: %s", check_id, exc)
        else:
            smaller = await asyncio.to_thread(small_copy, kept, _THUMBNAIL_SHORT_SIDE) if thumbnail else None
            return smaller or kept
    raise PriceCheckError("not_found", "This price check has no photo.", 404)


async def delete_check(session: AsyncSession, workspace_id: uuid.UUID, check_id: uuid.UUID) -> None:
    """Delete a check with its photo, and the product's other ones.

    The recent checks name each product once: an older one left behind would
    take the place of the one just deleted."""
    check = await _get(session, workspace_id, check_id, lock=True)
    if check.status in _BUSY and not _is_stuck(check):
        raise PriceCheckError("busy", "This product is still being looked up.", 409)
    rows = [check]
    if check.search_key:
        others = await session.scalars(
            select(PriceCheck)
            .where(
                PriceCheck.workspace_id == workspace_id, PriceCheck.search_key == check.search_key,
                PriceCheck.id != check.id,
                # Someone is waiting for its answer.
                PriceCheck.status.not_in(_BUSY),
            )
            .with_for_update()
        )
        rows += others
    photos = [row.photo_key for row in rows if row.photo_key]
    for row in rows:
        await session.delete(row)
    await session.commit()
    await attachment_service.delete_storage_files(photos)


# --- Asking ----------------------------------------------------------------------------


async def _require_key(session: AsyncSession, user_id: uuid.UUID) -> None:
    if not await serpapi_key_service.get_key(session, user_id):
        raise PriceCheckError("key_missing", "Add your SerpApi key first.", 409)


async def _require_model(session: AsyncSession, workspace_id: uuid.UUID) -> ai_settings.ResolvedModel:
    resolved = await ai_settings.resolve_model(session, workspace_id)
    if not resolved.configured:
        raise PriceCheckError("not_configured", "No model is set up to read documents.", 409)
    return resolved


async def add_photo(session: AsyncSession, workspace_id: uuid.UUID, user_id: uuid.UUID, photo: bytes) -> PriceCheck:
    """Store the photo of a product, for the caller to queue its read."""
    from app.services.document_reader import sniff

    if not photo:
        raise PriceCheckError("empty_document", "The file is empty.")
    limit = get_settings().document_ai_max_file_size_mb
    if len(photo) > limit * 1024 * 1024:
        raise PriceCheckError("file_too_large", f"File too large. Maximum size is {limit} MB.", 413)
    content_type = sniff(photo) or ""
    if content_type not in _PHOTO_TYPES:
        raise PriceCheckError("not_a_photo", "Only PNG, JPEG and WebP photos can be read.")
    # What the photo says can also be looked for in the supermarkets (ADR
    # F0072), which takes no key. `compare` asks for it.
    if not get_settings().supermarket_prices_enabled:
        await _require_key(session, user_id)
    resolved = await _require_model(session, workspace_id)
    if (await ai_settings.vision_for(resolved)).vision == "no":
        raise PriceCheckError("vision_required", f"The model {resolved.model} does not read images.", 409)

    check_id = uuid.uuid4()
    name, smaller = await asyncio.to_thread(shrink_photo, f"photo.{_PHOTO_TYPES[content_type]}", photo)
    if smaller is not photo:
        content_type = "image/jpeg"
    stored = await get_storage_provider().upload(
        f"{workspace_id}/price-checks/{check_id}/{name}", smaller, content_type
    )
    try:
        check = PriceCheck(
            id=check_id, workspace_id=workspace_id, user_id=user_id, status="read_pending",
            photo_key=stored.storage_key,
        )
        session.add(check)
        await session.commit()
    except Exception:
        await session.rollback()
        await attachment_service.delete_storage_files([stored.storage_key])
        raise
    return check


async def compare(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    data: CompareRequest,
    check_id: Optional[uuid.UUID] = None,
) -> PriceCheck:
    """Have the confirmed product compared, for the caller to queue.

    Without `check_id` the product was typed, and gets a check of its own."""
    await _require_key(session, user_id)
    await _require_model(session, workspace_id)
    product = {field: getattr(data, field) or None for field in ("name", "brand", "line", "size")}
    search_key = normalize_text(label_of(product))[:400]
    if not re.search(r"\w", search_key):
        raise PriceCheckError("no_product", "The product has no name.")
    if check_id is None:
        check = PriceCheck(id=uuid.uuid4(), workspace_id=workspace_id, status="compare_pending")
        session.add(check)
    else:
        check = await _get(session, workspace_id, check_id, lock=True)
        if check.status in _BUSY and not _is_stuck(check):
            raise PriceCheckError("busy", "This product is still being looked up.", 409)
        if check.search_key != search_key:
            check.past = check.listings = check.searched_at = None
    check.status, check.user_id = "compare_pending", user_id
    check.product, check.search_key, check.store_price = product, search_key, data.store_price
    check.error_code = check.error = None
    check.updated_at = _now()
    await session.commit()
    return check


async def mark_unqueued(session: AsyncSession, check: PriceCheck, exc: Exception) -> None:
    logger.error("Could not queue price check %s: %s", check.id, exc)
    photo, check.photo_key = check.photo_key, None
    check.status, check.error_code = "failed", "queue_unavailable"
    await session.commit()
    if photo:
        await attachment_service.delete_storage_files([photo])


# --- In the worker ---------------------------------------------------------------------


async def _claim(
    session: AsyncSession, workspace_id: uuid.UUID, check_id: uuid.UUID, before: str, after: str
) -> Optional[PriceCheck]:
    """Of two workers given the same check, one gets it."""
    if workspace_id not in await hold_active(session, [workspace_id]):
        await session.rollback()
        return None
    claimed = await session.execute(
        update(PriceCheck)
        .where(PriceCheck.id == check_id, PriceCheck.workspace_id == workspace_id, PriceCheck.status == before)
        .values(status=after, updated_at=_now())
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    if getattr(claimed, "rowcount", 0) != 1:
        return None
    return await _get(session, workspace_id, check_id)


async def _finish(
    session: AsyncSession, workspace_id: uuid.UUID, check_id: uuid.UUID, claimed: str, values: dict[str, Any]
) -> bool:
    """Record an outcome, unless the check was given up on, asked again or deleted meanwhile."""
    await session.rollback()
    finished = await session.execute(
        update(PriceCheck)
        .where(PriceCheck.id == check_id, PriceCheck.workspace_id == workspace_id, PriceCheck.status == claimed)
        .values(**values, updated_at=_now())
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    return getattr(finished, "rowcount", 0) == 1


def _failure(code: str, message: str = "") -> dict[str, Any]:
    return {"error_code": code, "error": message[:2000] or None}


async def run_read(session: AsyncSession, workspace_id: uuid.UUID, check_id: uuid.UUID) -> None:
    """Read the product off the photo, and keep a small copy in the photo's place.

    A photo that could not be read is deleted: there is no check to show it with."""
    from app.services.document_reader import ReaderError

    check = await _claim(session, workspace_id, check_id, "read_pending", "reading")
    if check is None:
        return
    photo_key = check.photo_key
    kept: Optional[str] = None
    values: dict[str, Any]
    try:
        resolved = await _require_model(session, workspace_id)
        provider = ai_settings.build_provider(resolved)
        # No transaction stays open while the model answers.
        await session.commit()
        photo = await get_storage_provider().download(photo_key or "")
        read = await read_product(provider, resolved.model, photo)
        values = {"status": "read", "product": read["product"], "store_price": read["price"]}
        kept = await _keep_small(workspace_id, check_id, photo)
    except (ReaderError, PriceCheckError) as exc:
        logger.warning("The photo of price check %s could not be read: %s", check_id, exc.code)
        values = {"status": "failed", **_failure(exc.code, exc.message)}
    except Exception as exc:  # the worker must always leave a final state
        logger.exception("Reading the photo of price check %s failed", check_id)
        values = {"status": "failed", **_failure("internal_error", str(exc))}
    if photo_key:
        await attachment_service.delete_storage_files([photo_key])
    if not await _finish(session, workspace_id, check_id, "reading", {**values, "photo_key": kept}) and kept:
        await attachment_service.delete_storage_files([kept])


async def _keep_small(workspace_id: uuid.UUID, check_id: uuid.UUID, photo: bytes) -> Optional[str]:
    """Where the small copy was stored. Without one the check is as good, only without its photo."""
    smaller = await asyncio.to_thread(small_copy, photo, _KEPT_SHORT_SIDE)
    if smaller is None:
        return None
    try:
        stored = await get_storage_provider().upload(
            f"{workspace_id}/price-checks/{check_id}/kept.jpg", smaller, "image/jpeg"
        )
    except Exception as exc:  # noqa: BLE001 -- each storage raises its own
        logger.warning("The photo of price check %s was not kept: %s", check_id, exc)
        return None
    return stored.storage_key


async def run_compare(session: AsyncSession, workspace_id: uuid.UUID, check_id: uuid.UUID, fresh: bool) -> None:
    from app.services.document_reader import ReaderError

    check = await _claim(session, workspace_id, check_id, "compare_pending", "comparing")
    if check is None:
        return
    failure: dict[str, Any] = {"error_code": None, "error": None}
    status = "done"
    try:
        await _compare(session, check, fresh)
    except serpapi.SerpApiError as exc:
        # The past purchases are there all the same.
        logger.warning("The search of price check %s failed: %s", check_id, exc.code)
        failure = _failure(exc.code, str(exc))
    except (ReaderError, PriceCheckError) as exc:
        logger.warning("Price check %s could not be judged: %s", check_id, exc.code)
        status, failure = "failed", _failure(exc.code, exc.message)
    except Exception as exc:
        logger.exception("Price check %s failed", check_id)
        status, failure = "failed", _failure("internal_error", str(exc))
    await _finish(session, workspace_id, check_id, "comparing", {"status": status, **failure})


async def _compare(session: AsyncSession, check: PriceCheck, fresh: bool) -> None:
    workspace_id, check_id, label = check.workspace_id, check.id, label_of(check.product)
    search_key, user_id, product = check.search_key or "", check.user_id, check.product or {}

    async def keep(**values: Any) -> None:
        await _finish(session, workspace_id, check_id, "comparing", values)

    resolved = await _require_model(session, workspace_id)
    provider = ai_settings.build_provider(resolved)
    likely = await _likely_purchases(session, workspace_id, search_key)
    # No transaction stays open while the model or the search answers.
    await session.commit()
    picked: set[int] = set()
    if likely:
        lines = list(dict.fromkeys(purchase["description"] for purchase in likely))
        picked = await pick_past(provider, resolved.model, label, lines)
        wanted = {lines[position] for position in picked}
        likely = [purchase for purchase in likely if purchase["description"] in wanted]
    await keep(past=likely[:_PAST_KEPT])

    found = None if fresh else await _recent_answer(session, workspace_id, search_key)
    if found is None:
        key = await serpapi_key_service.get_key(session, user_id)
        await session.commit()
        if not key:
            raise serpapi.SerpApiError("key_missing")
        found = await serpapi.search_shopping(label, key), _now()
    listings, searched_at = found
    # Kept before it is judged: should the model fail, the search isn't spent again.
    await keep(listings=listings, searched_at=searched_at)
    if listings and any(listing.get("verdict") is None for listing in listings):
        content = content_of(product, listings)
        items = int(content.amount) if content and content.unit == ITEM else None
        verdicts = await judge_listings(provider, resolved.model, label, listings, items)
        await keep(listings=[{**listing, **verdict} for listing, verdict in zip(listings, verdicts, strict=True)])


async def _recent_answer(
    session: AsyncSession, workspace_id: uuid.UUID, search_key: str
) -> Optional[tuple[list[dict[str, Any]], datetime]]:
    """What the same product's last search answered, when it is under 24 hours old."""
    row = (
        await session.execute(
            select(PriceCheck.listings, PriceCheck.searched_at)
            .where(
                PriceCheck.workspace_id == workspace_id, PriceCheck.search_key == search_key,
                PriceCheck.searched_at > _now() - REUSE, PriceCheck.listings.is_not(None),
            )
            .order_by(PriceCheck.searched_at.desc())
            .limit(1)
        )
    ).first()
    await session.commit()
    return (row[0], row[1]) if row is not None else None


# --- Past purchases --------------------------------------------------------------------


def _tokens(text: str) -> list[str]:
    return [token for token in re.split(r"[^\w]+", normalize_text(text)) if len(token) >= 3 and not token.isdigit()]


def _matches(line: str, words: list[str]) -> int:
    """How many of the product's words the receipt's line has, whole or cut short."""
    tokens = _tokens(line)
    return sum(any(word.startswith(token) or token.startswith(word) for token in tokens) for word in words)


async def _likely_purchases(session: AsyncSession, workspace_id: uuid.UUID, search_key: str) -> list[dict[str, Any]]:
    """Purchases sharing words with the product, latest first, for the model to pick from."""
    words = list(dict.fromkeys(_tokens(search_key)))
    if not words:
        return []
    rows = await session.execute(
        select(PurchaseItem, Transaction, PurchaseReceipt.currency)
        .join(Transaction, Transaction.id == PurchaseItem.transaction_id)
        .outerjoin(PurchaseReceipt, PurchaseReceipt.transaction_id == PurchaseItem.transaction_id)
        .where(
            PurchaseItem.workspace_id == workspace_id,
            Transaction.workspace_id == workspace_id,
            Transaction.type == "debit",
            Transaction.date >= app_today() - _PAST_SINCE,
            PurchaseItem.amount > 0,
            # The start of each word, since receipts cut them. `autoescape` for "_".
            or_(*(PurchaseItem.search_key.contains(word[:3], autoescape=True) for word in words)),
        )
        .order_by(Transaction.date.desc(), Transaction.created_at.desc(), PurchaseItem.position)
        .limit(_PAST_SCANNED)
    )
    found: list[tuple[int, dict[str, Any]]] = []
    for item, transaction, currency in rows:
        score = _matches(item.description, words)
        if not score:
            continue
        price = item.unit_price or (item.amount / item.quantity if item.quantity else item.amount)
        found.append((score, {
            "description": item.description,
            "shop": (transaction.payee or transaction.description or "")[:200],
            "date": transaction.date.isoformat(),
            "price": str(Decimal(price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
            "unit": item.unit,
            "currency": currency or transaction.currency,
        }))
    # The lines that say most of the product are the ones asked about.
    best: dict[str, int] = {}
    for score, purchase in found:
        best.setdefault(purchase["description"], score)
    asked = set(sorted(best, key=lambda line: -best[line])[:_PAST_ASKED])
    return [purchase for _, purchase in found if purchase["description"] in asked]


# --- Keeping it short ------------------------------------------------------------------


async def tidy(session: AsyncSession) -> int:
    """Delete checks past 30 days, and the photos no recent check shows."""
    old = PriceCheck.updated_at < _now() - KEEP
    # Sent, and the worker that had it is gone.
    left = (
        PriceCheck.photo_key.is_not(None)
        & PriceCheck.status.in_(("read_pending", "reading"))
        & (PriceCheck.updated_at < _now() - STUCK_AFTER)
    )
    # Read, and never compared.
    unlisted = (
        PriceCheck.photo_key.is_not(None)
        & or_(PriceCheck.status != "done", PriceCheck.searched_at.is_(None))
        & (PriceCheck.updated_at < _now() - _UNLISTED_PHOTO)
    )
    photos = [key for key in await session.scalars(select(PriceCheck.photo_key).where(old | left | unlisted)) if key]
    await session.execute(
        update(PriceCheck).where(left).values(photo_key=None, status="failed", error_code="timeout")
        .execution_options(synchronize_session=False)
    )
    await session.execute(
        # Its age stays as it was, or it would be kept for longer.
        update(PriceCheck).where(unlisted).values(photo_key=None, updated_at=PriceCheck.updated_at)
        .execution_options(synchronize_session=False)
    )
    deleted = await session.execute(delete(PriceCheck).where(old).execution_options(synchronize_session=False))
    await session.commit()
    if photos:
        await attachment_service.delete_storage_files(photos)
    return getattr(deleted, "rowcount", 0) or 0

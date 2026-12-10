"""A logo the workspace uploads for one of its accounts.

Follows the invoice logo (`invoice_logo_service`) on the points that matter:
the image is uploaded rather than linked, so drawing an account never fetches
anything from a third party (ADR 0016); it is decoded and re-encoded as PNG,
which drops whatever metadata the file carried; and it is bounded in size.

Where it differs: nothing freezes an account logo's id the way an issued
invoice freezes its issuer's, so a replaced or removed logo's file is deleted
rather than kept.
"""
import logging
import uuid
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.providers import get_storage_provider
from app.services.invoice_logo_service import normalise

logger = logging.getLogger(__name__)

#: The largest tile an account icon is drawn in is 40 CSS pixels. Four times
#: that keeps it sharp on a high-density screen with room to spare.
MAX_EDGE = 160

#: What an upload may weigh before it is decoded at all. A logo is a few
#: kilobytes; this leaves room for a photo taken of one.
MAX_UPLOAD_BYTES = 5 * 1024 * 1024


def storage_key(workspace_id: uuid.UUID, logo_id: uuid.UUID) -> str:
    """Where a logo lives, derived from its id and its account's workspace (ADR 0019)."""
    return f"{workspace_id}/accounts/logo/{logo_id}.png"


async def _delete_file(workspace_id: uuid.UUID, logo_id: uuid.UUID) -> None:
    """Remove a logo that no row points to any more.

    Best effort: the row has already moved on, so a file left behind costs
    storage, not correctness, and is never worth failing the request over.
    """
    try:
        await get_storage_provider().delete(storage_key(workspace_id, logo_id))
    except FileNotFoundError:
        pass
    except Exception:
        logger.warning("Could not remove account logo %s", logo_id, exc_info=True)


async def store(
    session: AsyncSession, account: Account, data: bytes, content_type: str
) -> uuid.UUID:
    """Put a new logo on an account and return its id. Raises ValueError if unusable.

    The new file is written before the row points to it, and the old file is
    removed only after the commit, so a failure at any step leaves the
    account with a logo that exists.
    """
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError(
            f"That file is too large. A logo may be at most {MAX_UPLOAD_BYTES // (1024 * 1024)} MB."
        )
    png = normalise(data, content_type, max_edge=MAX_EDGE)
    logo_id = uuid.uuid4()
    previous = account.logo_id
    await get_storage_provider().upload(storage_key(account.workspace_id, logo_id), png, "image/png")
    account.logo_id = logo_id
    await session.commit()
    if previous is not None:
        await _delete_file(account.workspace_id, previous)
    return logo_id


async def clear(session: AsyncSession, account: Account) -> None:
    """Stop using the account's logo and remove its file."""
    previous = account.logo_id
    if previous is None:
        return
    account.logo_id = None
    await session.commit()
    await _delete_file(account.workspace_id, previous)


async def read(account: Account) -> Optional[bytes]:
    """The bytes of the account's logo, or None when it has none or the file is gone."""
    if account.logo_id is None:
        return None
    try:
        return await get_storage_provider().download(
            storage_key(account.workspace_id, account.logo_id)
        )
    except FileNotFoundError:
        return None
    except Exception:
        # The icon falls back to the account type's, but an outage is not a
        # missing file: leave a trace so "the bucket is down" is not mistaken
        # for "every account lost its logo".
        logger.warning("Could not read account logo %s", account.logo_id, exc_info=True)
        return None


async def remove_after_delete(workspace_id: uuid.UUID, logo_id: Optional[uuid.UUID]) -> None:
    """Remove the logo of an account that has just been deleted."""
    if logo_id is not None:
        await _delete_file(workspace_id, logo_id)

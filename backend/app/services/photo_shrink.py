"""Keeping a transaction's photos small (ADR F0043).

A phone's photo of a receipt is some 3 MB, and the model already reads it at
the size kept here. Anything that is not plainly a big photo is kept as sent.
"""
from __future__ import annotations

import io
import logging

from app.core.config import get_settings

logger = logging.getLogger(__name__)

# The shorter side, not the longer: a 3:4 photo ends at 1500 x 2000, and a
# long screenshot of a receipt keeps the width its small print needs.
MAX_SHORT_SIDE = 1500
QUALITY = 82
# Below this there is little to gain.
MIN_BYTES = 200 * 1024
# A small file can still ask for gigabytes once decoded.
MAX_PIXELS = 100_000_000
# Encoding again costs quality, so it has to be worth it. This is also what
# keeps a photo already shrunk from being shrunk a second time.
WORTH_IT = 0.8

_EXTENSIONS = ("jpg", "jpeg", "png", "webp")


def shrink_photo(filename: str, data: bytes) -> tuple[str, bytes]:
    """The photo as it is to be stored, a JPEG, or both arguments untouched.

    Never raises: a photo that can't be made smaller is stored as it came.
    Decodes the image, so callers run it off the event loop."""
    stem, _, extension = filename.rpartition(".")
    if len(data) < MIN_BYTES or not stem or extension.lower() not in _EXTENSIONS:
        return filename, data
    if extension.lower() not in ("jpg", "jpeg"):
        allowed = {ext.strip().lower() for ext in get_settings().storage_allowed_extensions.split(",")}
        if "jpg" not in allowed:
            return filename, data
        filename_after = f"{stem}.jpg"
    else:
        filename_after = filename
    try:
        smaller = _encode(data)
    except Exception as exc:  # noqa: BLE001 -- Pillow raises many kinds; the original is always a good answer
        logger.warning("A photo was kept as sent, it could not be made smaller: %s", exc)
        return filename, data
    if smaller is None or len(smaller) > len(data) * WORTH_IT:
        return filename, data
    return filename_after, smaller


def small_copy(data: bytes, short_side: int) -> bytes | None:
    """A JPEG no more than `short_side` across, whatever was sent; None when none can be made.

    Decodes the image, so callers run it off the event loop."""
    try:
        return _encode(data, short_side)
    except Exception as exc:  # noqa: BLE001 -- as above
        logger.warning("No small copy of a photo could be made: %s", exc)
        return None


def _encode(data: bytes, short_side: int = MAX_SHORT_SIDE) -> bytes | None:
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as source:
        width, height = source.size
        if width * height > MAX_PIXELS:
            return None
        # An animation would lose all but its first frame. An MPO is a photo
        # with extras, such as an iPhone's.
        if source.format != "MPO" and getattr(source, "n_frames", 1) > 1:
            return None
        scale = min(1.0, short_side / min(width, height))
        size = (max(1, round(width * scale)), max(1, round(height * scale)))
        # A JPEG can be decoded at a fraction of its size, never below this one.
        source.draft("RGB", size)
        # The colours are only right with the profile they were taken in.
        profile = source.info.get("icc_profile") if source.mode in ("RGB", "RGBA") else None
        image: Image.Image = source
        if "A" in source.getbands() or "transparency" in source.info:
            # A JPEG has no transparency, and black behind black print is unreadable.
            layer = source.convert("RGBA")
            image = Image.new("RGB", layer.size, "white")
            image.paste(layer, mask=layer.getchannel("A"))
            image.info = dict(source.info)
        elif source.mode not in ("RGB", "L"):
            image = source.convert("RGB")
        image = image.resize(size, Image.Resampling.LANCZOS) if image.size != size else image
        # The turn a phone writes beside the picture is made in the picture
        # itself: nothing written beside it, such as the place, is kept.
        turned = ImageOps.exif_transpose(image)
        out = io.BytesIO()
        turned.save(out, format="JPEG", quality=QUALITY, optimize=True, exif=b"", icc_profile=profile)
        return out.getvalue()

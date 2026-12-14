"""The instance's own name and logo (ADR F0007).

The operator names the instance with APP_NAME and points APP_LOGO_PATH at an
image file they mount. Every visitor sees the same brand, signed in or not,
so nothing here depends on a user or a workspace.

The logo is the operator's file, but it is still decoded and re-encoded as a
PNG (`invoice_logo_service.normalise`): an SVG or anything that is not a
raster image is refused, metadata is dropped, and the served bytes are always
an image the browser can't run. A missing or unusable file never stops the
instance: it logs a warning and the default logo stays.

The file is read again when its modification time or size changes, so
replacing it takes effect without a restart. Changing APP_NAME or
APP_LOGO_PATH needs the containers recreated, like any other setting.
"""
from __future__ import annotations

import hashlib
import io
import logging
import mimetypes
import os
from dataclasses import dataclass
from typing import Optional

from PIL import Image

from app.core.config import get_settings
from app.services.invoice_logo_service import normalise

logger = logging.getLogger(__name__)

DEFAULT_NAME = "Securo"

#: Longer names break the shell header and authenticator app labels.
MAX_NAME_LENGTH = 40

#: Largest edge kept from the operator's file: the biggest icon an installed
#: app asks for is 512 pixels.
MAX_EDGE = 512

#: What the file may weigh before it is decoded at all.
MAX_FILE_BYTES = 5 * 1024 * 1024

#: Square icon sizes served for the tab, the home screen and installed apps.
ICON_SIZES = (32, 180, 192, 512)


@dataclass(frozen=True)
class Logo:
    png: bytes
    #: Short content hash, used in URLs so a replaced file is fetched anew.
    version: str


# (path, mtime_ns, size) -> Logo or None. One entry: there is only one logo.
_cache: dict[tuple[str, int, int], Optional[Logo]] = {}
_icon_cache: dict[tuple[str, int], bytes] = {}


def app_name() -> str:
    """The configured name, trimmed and bounded; Securo when unset."""
    name = " ".join((get_settings().app_name or "").split())
    if not name:
        return DEFAULT_NAME
    return name[:MAX_NAME_LENGTH]


def passkey_rp_name() -> str:
    """The name a passkey prompt shows: WEBAUTHN_RP_NAME when the operator set
    one of its own, the instance's name otherwise."""
    configured = (get_settings().webauthn_rp_name or "").strip()
    if configured and configured != DEFAULT_NAME:
        return configured
    return app_name()


def logo() -> Optional[Logo]:
    """The operator's logo as PNG, or None to keep the default."""
    path = (get_settings().app_logo_path or "").strip()
    if not path:
        return None
    try:
        stat = os.stat(path)
    except OSError:
        logger.warning("APP_LOGO_PATH %s cannot be read; using the default logo", path)
        return None
    key = (path, stat.st_mtime_ns, stat.st_size)
    if key in _cache:
        return _cache[key]
    _cache.clear()
    _icon_cache.clear()
    _cache[key] = _load(path, stat.st_size)
    return _cache[key]


def _load(path: str, size: int) -> Optional[Logo]:
    if size > MAX_FILE_BYTES:
        logger.warning(
            "APP_LOGO_PATH %s is larger than %d MB; using the default logo",
            path,
            MAX_FILE_BYTES // (1024 * 1024),
        )
        return None
    content_type = mimetypes.guess_type(path)[0] or ""
    try:
        with open(path, "rb") as handle:
            png = normalise(handle.read(), content_type, max_edge=MAX_EDGE)
    except (OSError, ValueError) as exc:
        logger.warning("APP_LOGO_PATH %s is not a usable image (%s); using the default logo", path, exc)
        return None
    return Logo(png=png, version=hashlib.sha256(png).hexdigest()[:12])


def icon(size: int) -> Optional[bytes]:
    """The logo centred on a transparent square of `size` pixels, as PNG."""
    current = logo()
    if current is None or size not in ICON_SIZES:
        return None
    key = (current.version, size)
    if key not in _icon_cache:
        with Image.open(io.BytesIO(current.png)) as image:
            image = image.convert("RGBA")
            image.thumbnail((size, size), Image.Resampling.LANCZOS)
            square = Image.new("RGBA", (size, size), (0, 0, 0, 0))
            square.paste(image, ((size - image.width) // 2, (size - image.height) // 2))
            out = io.BytesIO()
            square.save(out, format="PNG")
        _icon_cache[key] = out.getvalue()
    return _icon_cache[key]


def logo_url() -> Optional[str]:
    current = logo()
    return f"/api/branding/logo?v={current.version}" if current else None


def icon_url(size: int) -> Optional[str]:
    current = logo()
    return f"/api/branding/icon/{size}?v={current.version}" if current else None


#: The installed app's icons when no logo is set: the files in frontend/public.
_DEFAULT_ICONS = [
    {"src": "/icon-192x192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
    {"src": "/icon-512x512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
    {"src": "/icon-maskable-512x512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
]


def manifest() -> dict:
    """The web app manifest, named and iconed after the instance."""
    name = app_name()
    if logo() is not None:
        icons = [
            {"src": icon_url(size), "sizes": f"{size}x{size}", "type": "image/png", "purpose": "any"}
            for size in (192, 512)
        ]
    else:
        icons = _DEFAULT_ICONS
    return {
        "name": name,
        "short_name": name,
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "background_color": "#0C0D12",
        "theme_color": "#6366F1",
        "icons": icons,
    }

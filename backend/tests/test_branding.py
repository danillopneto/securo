"""The instance's own name and logo (ADR F0007)."""
import io
import os
from urllib.parse import unquote

import pytest
from httpx import AsyncClient
from PIL import Image

from app.core.config import get_settings
from app.services import branding_service


def _png(width: int = 300, height: int = 150) -> bytes:
    out = io.BytesIO()
    Image.new("RGBA", (width, height), (99, 102, 241, 255)).save(out, format="PNG")
    return out.getvalue()


@pytest.fixture
def brand(monkeypatch, tmp_path):
    """Set the name and, optionally, a logo file; restores both afterwards."""
    settings = get_settings()

    def _set(name: str = "Securo", logo: bytes | None = None, filename: str = "logo.png"):
        monkeypatch.setattr(settings, "app_name", name)
        path = ""
        if logo is not None:
            target = tmp_path / filename
            target.write_bytes(logo)
            path = str(target)
        monkeypatch.setattr(settings, "app_logo_path", path)
        return path

    return _set


async def test_default_brand_is_securo_without_a_logo(client: AsyncClient, brand):
    brand()
    response = await client.get("/api/branding")
    assert response.status_code == 200
    assert response.json() == {
        "name": "Securo",
        "logo_url": None,
        "icon_url": None,
        "apple_touch_icon_url": None,
    }
    assert (await client.get("/api/branding/logo")).status_code == 404
    assert (await client.get("/api/branding/icon/192")).status_code == 404


async def test_branding_needs_no_sign_in(client: AsyncClient, brand):
    """The sign-in screen and the browser tab read it before anyone signs in."""
    brand("Finanças da Família", _png())
    for path in ("/api/branding", "/api/branding/logo", "/api/branding/icon/32", "/api/branding/manifest.webmanifest"):
        assert (await client.get(path)).status_code == 200, path


async def test_configured_name_and_logo(client: AsyncClient, brand):
    brand("Finanças da Família", _png())
    data = (await client.get("/api/branding")).json()
    assert data["name"] == "Finanças da Família"
    assert data["logo_url"].startswith("/api/branding/logo?v=")
    assert data["icon_url"].startswith("/api/branding/icon/32?v=")
    assert data["apple_touch_icon_url"].startswith("/api/branding/icon/180?v=")

    logo = await client.get(data["logo_url"])
    assert logo.status_code == 200
    assert logo.headers["content-type"] == "image/png"
    assert logo.headers["x-content-type-options"] == "nosniff"
    assert Image.open(io.BytesIO(logo.content)).format == "PNG"


@pytest.mark.parametrize("size", branding_service.ICON_SIZES)
async def test_icons_are_square(client: AsyncClient, brand, size: int):
    brand("Casa", _png(300, 150))
    response = await client.get(f"/api/branding/icon/{size}")
    assert response.status_code == 200
    assert Image.open(io.BytesIO(response.content)).size == (size, size)


async def test_unknown_icon_size_is_not_found(client: AsyncClient, brand):
    brand("Casa", _png())
    assert (await client.get("/api/branding/icon/64")).status_code == 404


async def test_large_logo_is_bounded(client: AsyncClient, brand):
    brand("Casa", _png(2000, 1000))
    logo = await client.get("/api/branding/logo")
    assert max(Image.open(io.BytesIO(logo.content)).size) <= branding_service.MAX_EDGE


async def test_replacing_the_file_changes_the_url(client: AsyncClient, brand):
    path = brand("Casa", _png(300, 150))
    first = (await client.get("/api/branding")).json()["logo_url"]
    with open(path, "wb") as handle:
        handle.write(_png(200, 200))
    stat = os.stat(path)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    second = (await client.get("/api/branding")).json()["logo_url"]
    assert first != second


@pytest.mark.parametrize(
    ("content", "filename"),
    [
        (b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', "logo.svg"),
        (b"not an image at all", "logo.png"),
    ],
)
async def test_unusable_file_keeps_the_default_logo(client: AsyncClient, brand, content: bytes, filename: str):
    brand("Casa", content, filename)
    data = (await client.get("/api/branding")).json()
    assert data["name"] == "Casa"
    assert data["logo_url"] is None
    assert (await client.get("/api/branding/logo")).status_code == 404


async def test_missing_file_keeps_the_default_logo(client: AsyncClient, monkeypatch):
    monkeypatch.setattr(get_settings(), "app_logo_path", "/nowhere/logo.png")
    response = await client.get("/api/branding")
    assert response.status_code == 200
    assert response.json()["logo_url"] is None


async def test_oversized_file_keeps_the_default_logo(client: AsyncClient, brand, monkeypatch):
    monkeypatch.setattr(branding_service, "MAX_FILE_BYTES", 10)
    brand("Casa", _png())
    assert (await client.get("/api/branding")).json()["logo_url"] is None


@pytest.mark.parametrize(("configured", "expected"), [("", "Securo"), ("   ", "Securo"), ("x" * 80, "x" * 40)])
async def test_name_is_trimmed_and_bounded(client: AsyncClient, brand, configured: str, expected: str):
    brand(configured)
    assert (await client.get("/api/branding")).json()["name"] == expected


async def test_manifest_follows_the_brand(client: AsyncClient, brand):
    brand()
    default = (await client.get("/api/branding/manifest.webmanifest")).json()
    assert default["name"] == "Securo"
    assert default["icons"][0]["src"] == "/icon-192x192.png"

    brand("Casa", _png())
    response = await client.get("/api/branding/manifest.webmanifest")
    assert response.headers["content-type"].startswith("application/manifest+json")
    manifest = response.json()
    assert manifest["name"] == manifest["short_name"] == "Casa"
    assert [icon["sizes"] for icon in manifest["icons"]] == ["192x192", "512x512"]
    assert all(icon["src"].startswith("/api/branding/icon/") for icon in manifest["icons"])


async def test_authenticator_apps_show_the_instance_name(client: AsyncClient, auth_headers: dict, brand):
    brand("Casa")
    response = await client.post("/api/auth/2fa/setup", headers=auth_headers)
    assert response.status_code == 200
    assert "issuer=Casa" in unquote(response.json()["otpauth_uri"])


def test_passkeys_follow_the_name_unless_set_on_their_own(brand, monkeypatch):
    brand("Casa")
    monkeypatch.setattr(get_settings(), "webauthn_rp_name", "Securo")
    assert branding_service.passkey_rp_name() == "Casa"
    monkeypatch.setattr(get_settings(), "webauthn_rp_name", "Minha chave")
    assert branding_service.passkey_rp_name() == "Minha chave"

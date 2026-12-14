"""The instance's name and logo (ADR F0007). Public: the sign-in screens, the
browser tab and the installed app need them before anyone signs in, and they
carry nothing but what the operator chose to show every visitor."""
from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse, Response

from app.services import branding_service

router = APIRouter(prefix="/api/branding", tags=["branding"])

# The URLs carry the file's hash (`?v=`), so a replaced logo is a new URL and
# the browser can keep each one for a long time.
_IMAGE_HEADERS = {
    "Cache-Control": "public, max-age=86400",
    "X-Content-Type-Options": "nosniff",
}


@router.get("")
async def get_branding():
    return {
        "name": branding_service.app_name(),
        "logo_url": branding_service.logo_url(),
        "icon_url": branding_service.icon_url(32),
        "apple_touch_icon_url": branding_service.icon_url(180),
    }


@router.get("/logo")
async def get_logo():
    current = branding_service.logo()
    if current is None:
        raise HTTPException(status_code=404, detail="No logo is set")
    return Response(content=current.png, media_type="image/png", headers=_IMAGE_HEADERS)


@router.get("/icon/{size}")
async def get_icon(size: int):
    png = branding_service.icon(size)
    if png is None:
        raise HTTPException(status_code=404, detail="No icon of that size")
    return Response(content=png, media_type="image/png", headers=_IMAGE_HEADERS)


@router.get("/manifest.webmanifest")
async def get_manifest():
    return JSONResponse(
        branding_service.manifest(),
        media_type="application/manifest+json",
        headers={"Cache-Control": "no-cache"},
    )

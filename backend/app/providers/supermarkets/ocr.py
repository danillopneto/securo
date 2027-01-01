"""The way to the flyer reader, a container of its own (ADR F0072, `flyer_ocr/`)."""
from __future__ import annotations

from dataclasses import dataclass

import httpx

from app.core.config import get_settings
from app.providers.supermarkets.base import SupermarketError
from app.providers.supermarkets.flyer_page import Box

# Two readings of a big page take under a minute on a small Arm machine.
_TIMEOUT = httpx.Timeout(300, connect=5)


@dataclass(frozen=True)
class Readings:
    width: int
    boxes: list[list[Box]]


async def read_image(image: bytes) -> Readings:
    """Every text on the image, read at two sizes."""
    url = get_settings().supermarket_ocr_url.rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            response = await client.post(
                f"{url}/read", content=image, headers={"Content-Type": "application/octet-stream"}
            )
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        raise SupermarketError("ocr_down", type(exc).__name__) from None
    except httpx.HTTPError as exc:
        raise SupermarketError("ocr_unavailable", type(exc).__name__) from None
    if response.status_code == 422:
        raise SupermarketError("not_an_image")
    if response.status_code != 200:
        raise SupermarketError("ocr_unavailable", f"HTTP {response.status_code}")
    try:
        answer = response.json()
        return Readings(
            width=int(answer["width"]),
            boxes=[[Box(b["x"], b["y"], b["w"], b["h"], str(b["text"])) for b in boxes] for boxes in answer["readings"]],
        )
    except (ValueError, KeyError, TypeError):
        raise SupermarketError("ocr_unavailable", "The reader's answer was not understood") from None

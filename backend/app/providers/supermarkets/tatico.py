"""Tatico, in Goiânia: the images on its public offers page (ADR F0072).

The page is already the one for Goiânia and Aparecida de Goiânia, and each
image says until when it is valid.
"""
from __future__ import annotations

from html.parser import HTMLParser
from zoneinfo import ZoneInfo

from app.providers.supermarkets.base import Flyer, Supermarket, SupermarketError, get_html, image_of
from app.providers.supermarkets.flyer_page import Layout

SITE = "taticobaratotododia.com.br"
URL = f"https://{SITE}/gyn/ofertas/"


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.images: dict[str, None] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # The offers are the images that open large; the page's own art does not.
        if tag == "a" and (url := image_of(SITE, dict(attrs).get("href"))):
            self.images[url] = None


async def flyers() -> list[Flyer]:
    return parse(await get_html(URL))


def parse(html: str) -> list[Flyer]:
    page = _Page()
    page.feed(html)
    if not page.images:
        raise SupermarketError("unexpected_answer", "No offers in the page")
    return [Flyer(url, group=url) for url in page.images]


TATICO = Supermarket(
    key="tatico",
    name="Tatico",
    city="Goiânia",
    timezone=ZoneInfo("America/Sao_Paulo"),
    currency="BRL",
    flyers=flyers,
    layout=Layout(name="below", reach=0.07, aside=0.06),
)

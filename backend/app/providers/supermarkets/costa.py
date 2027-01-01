"""Costa Atacadão, in Goiânia: the flyers on its public offers page (ADR F0072).

The page shows every city. Each group of images is followed by the days it is
valid and by the city it is for ("LOJA: GOIÂNIA").
"""
from __future__ import annotations

import re
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

from app.providers.supermarkets.base import Flyer, Supermarket, SupermarketError, get_html, image_of
from app.providers.supermarkets.flyer_page import Layout, days_in

SITE = "costaatacadao.com.br"
URL = f"https://{SITE}/ofertas/"


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a" and (url := image_of(SITE, dict(attrs).get("href"))):
            self.parts.append(("image", url))

    def handle_data(self, data: str) -> None:
        if text := " ".join(data.split()):
            self.parts.append(("text", text))


async def flyers() -> list[Flyer]:
    return parse(await get_html(URL))


def parse(html: str) -> list[Flyer]:
    page = _Page()
    page.feed(html)
    found: dict[str, Flyer] = {}
    images: list[str] = []
    said = ""
    cities = 0
    for kind, value in page.parts:
        if kind == "image":
            images.append(value)
        elif re.match(r"validade\b", value, re.I):
            said = value
        elif city := re.match(r"loja\s*:\s*(.+)", value, re.I):
            cities += 1
            if images and city[1].strip().casefold() == "goiânia":
                start, end = days_in(said) or (None, None)
                for url in images:
                    found.setdefault(url, Flyer(url, group=images[0], valid_from=start, valid_until=end))
            images, said = [], ""
    if not cities:
        raise SupermarketError("unexpected_answer", "No group of offers in the page")
    return list(found.values())


COSTA = Supermarket(
    key="costa",
    name="Costa Atacadão",
    city="Goiânia",
    timezone=ZoneInfo("America/Sao_Paulo"),
    currency="BRL",
    flyers=flyers,
    # Its "R$" is too small for the OCR.
    layout=Layout(name="above", reach=0.27, aside=0.095, sign=False),
)

"""The Treasury bonds on sale now and their rates (ADR F0028).

Two public sources, neither with a key or an account:

* Tesouro Direto's own site has the list its "invest" page shows: only what is
  on sale, at today's rates. It is not documented, so every answer is checked
  and anything unexpected reads as "no answer"; the last good list is then
  shown, with the time of its rates.
* Tesouro Transparente's file, the one ``tesouro_direto.py`` reads prices from,
  has each bond's rate on every business day. It is read here on its own
  because that provider keeps neither the rates nor the days before the last.

Answers are kept in the cache every market lookup of the instance shares.
"""

import asyncio
import csv
import logging
import re
import time
from collections.abc import Iterable
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, NamedTuple, Optional
from zoneinfo import ZoneInfo

import httpx

from app.providers import market_data_guard
from app.providers.tesouro_direto import (
    TESOURO_DIRETO_CSV_URL,
    parse_brl_decimal,
    tesouro_symbol_for,
)

logger = logging.getLogger(__name__)

OFFERS_URL = "https://www.tesourodireto.com.br/o/rentabilidade/investir"

# The families the page follows. Educa+ and Renda+ are plans of dozens of
# maturities, and Tesouro Reserva pays the Selic itself: no rate to follow.
FAMILIES = ("Tesouro Selic", "Tesouro Prefixado", "Tesouro IPCA+")

_CACHE_KIND = "treasury"
_OFFERS_TTL = market_data_guard.PRICE_TTL_SECONDS
_KEEP_TTL = 7 * 24 * 60 * 60
# How long a failed lookup is not tried again.
_MISS_TTL = 5 * 60
# The site answers a well-formed but empty list for some seconds now and then,
# so that answer is asked again at once and then held for much less.
_EMPTY_TTL = 30
_EMPTY_RETRY_SECONDS = 1.5
_HISTORY_TTL = 6 * 60 * 60
# The file is some 15 MB: past this the list is answered without the day's
# change, and the read goes on for the next one.
_HISTORY_WAIT_SECONDS = 10.0
_ZONE = ZoneInfo("America/Sao_Paulo")
_HEADERS = {"User-Agent": "Securo TesouroDiretoProvider"}
_RATE = re.compile(r"^(?:(SELIC|IPCA)\s*([+-])\s*)?(-?\d[\d.]*(?:,\d+)?)\s*%$", re.IGNORECASE)
_CENTS = Decimal("0.01")

RateHistory = list[tuple[date, Decimal]]

_refresh: Optional[asyncio.Task] = None
_refresh_tried_at: Optional[float] = None


class TreasuryOffer(NamedTuple):
    # The symbol the bond has everywhere else in the app ("TD:...").
    symbol: str
    # "Tesouro IPCA+ com Juros Semestrais", without the year.
    title: str
    name: str
    maturity: date
    # What is paid on top of the rate: "SELIC", "IPCA", or None for a fixed rate.
    indexer: Optional[str]
    rate: Decimal
    price: Decimal
    # When the Treasury set the rate.
    priced_at: datetime


def _amount(value: Any) -> Optional[Decimal]:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return number if number.is_finite() and number > 0 else None


def _parse_offer(row: Any) -> Optional[TreasuryOffer]:
    if not isinstance(row, dict):
        return None
    name = str(row.get("treasuryBondName") or "").strip()
    if not name.startswith(FAMILIES):
        return None
    found = _RATE.match(str(row.get("investmentProfitabilityIndexerName") or "").strip())
    price = _amount(row.get("unitaryInvestmentValue"))
    if found is None or price is None:
        return None
    indexer, sign, number = found.groups()
    try:
        maturity = date.fromisoformat(str(row.get("maturityDate") or "")[:10])
        priced_at = datetime.fromisoformat(str(row.get("lastMarketPricingDate") or ""))
        rate = parse_brl_decimal(number)
    except ValueError:
        return None
    if priced_at.tzinfo is None:
        priced_at = priced_at.replace(tzinfo=_ZONE)
    title = re.sub(r"\s+\d{4}$", "", name)
    return TreasuryOffer(
        symbol=tesouro_symbol_for(title, maturity),
        title=title,
        name=name,
        maturity=maturity,
        indexer=indexer.upper() if indexer else None,
        rate=-rate if sign == "-" else rate,
        price=price,
        priced_at=priced_at.astimezone(timezone.utc),
    )


def _parse_offers(body: Any) -> list[TreasuryOffer]:
    rows = body.get("TesouroLegado") if isinstance(body, dict) else None
    offers = [offer for row in (rows if isinstance(rows, list) else []) if (offer := _parse_offer(row))]
    # By family in the page's order, then the nearest maturity first.
    def order(offer: TreasuryOffer):
        family = next(i for i, prefix in enumerate(FAMILIES) if offer.name.startswith(prefix))
        return family, offer.maturity, offer.name
    return sorted(offers, key=order)


def _to_cache(offers: list[TreasuryOffer]) -> list[dict]:
    return [
        {
            **offer._asdict(),
            "maturity": offer.maturity.isoformat(),
            "rate": str(offer.rate),
            "price": str(offer.price),
            "priced_at": offer.priced_at.isoformat(),
        }
        for offer in offers
    ]


def _from_cache(raw: Any) -> list[TreasuryOffer]:
    try:
        return [
            TreasuryOffer(
                symbol=row["symbol"],
                title=row["title"],
                name=row["name"],
                maturity=date.fromisoformat(row["maturity"]),
                indexer=row["indexer"],
                rate=Decimal(row["rate"]),
                price=Decimal(row["price"]),
                priced_at=datetime.fromisoformat(row["priced_at"]),
            )
            for row in raw or []
        ]
    except (KeyError, TypeError, ValueError, ArithmeticError):
        return []


async def _get_offers_json() -> Any:
    async with httpx.AsyncClient(timeout=15.0, headers=_HEADERS) as client:
        response = await client.get(OFFERS_URL)
        response.raise_for_status()
        return response.json()


def _is_empty(body: Any) -> bool:
    """The list the site sends while it has nothing to show, unlike an answer
    in another format, which asking again does not fix."""
    return isinstance(body, dict) and body.get("TesouroLegado") == []


async def get_offers() -> list[TreasuryOffer]:
    """The bonds on sale, or the last ones read when the site does not answer;
    empty when there are none. Never raises."""
    hit = await market_data_guard.read(_CACHE_KIND, "offers")
    if hit is not None:
        return _from_cache(hit)
    miss_ttl = _MISS_TTL
    try:
        body = await _get_offers_json()
        if _is_empty(body):
            miss_ttl = _EMPTY_TTL
            await asyncio.sleep(_EMPTY_RETRY_SECONDS)
            body = await _get_offers_json()
        offers = _parse_offers(body)
    except Exception:
        logger.warning("Tesouro Direto offers lookup failed", exc_info=True)
        offers = []
    if offers:
        kept = _to_cache(offers)
        await market_data_guard.write(_CACHE_KIND, "offers", kept, _OFFERS_TTL)
        await market_data_guard.write(_CACHE_KIND, "offers:last", kept, _KEEP_TTL)
        return offers
    last = await market_data_guard.read(_CACHE_KIND, "offers:last") or []
    # Held for a while, so a site that is down is not asked at each open.
    await market_data_guard.write(_CACHE_KIND, "offers", last, miss_ttl)
    return _from_cache(last)


def _parse_history(lines: Iterable[str], offers: list[TreasuryOffer]) -> dict[str, RateHistory]:
    """Each offered bond's buying rate by day, ascending."""
    wanted = {(offer.title, offer.maturity.strftime("%d/%m/%Y")): offer.symbol for offer in offers}
    reader = csv.reader(lines, delimiter=";")
    header = [name.strip().casefold() for name in next(reader, [])]

    columns = [
        next((i for i, name in enumerate(header) if name.startswith(start)), None)
        for start in ("tipo titulo", "data vencimento", "data base", "taxa compra", "pu compra")
    ]
    title, maturity, day, rate, price = columns
    if title is None or maturity is None or day is None or rate is None or price is None:
        raise ValueError("unexpected columns in the Tesouro Transparente file")
    found: dict[str, dict[date, Decimal]] = {}
    for row in reader:
        try:
            symbol = wanted.get((row[title], row[maturity]))
            # No buying price: the bond was not on sale that day, its rate reads 0.
            if symbol is None or parse_brl_decimal(row[price]) <= 0:
                continue
            on = datetime.strptime(row[day], "%d/%m/%Y").date()
            found.setdefault(symbol, {})[on] = parse_brl_decimal(row[rate])
        except (IndexError, ValueError):
            continue
    return {symbol: sorted(days.items()) for symbol, days in found.items()}


def _download_history(offers: list[TreasuryOffer]) -> dict[str, RateHistory]:
    with httpx.stream("GET", TESOURO_DIRETO_CSV_URL, timeout=30.0, headers=_HEADERS, follow_redirects=True) as response:
        response.raise_for_status()
        response.encoding = "latin-1"
        return _parse_history(response.iter_lines(), offers)


async def _refresh_history(offers: list[TreasuryOffer]) -> None:
    try:
        found = await asyncio.to_thread(_download_history, offers)
    except Exception:
        logger.warning("Tesouro Transparente rates lookup failed", exc_info=True)
        await market_data_guard.write(_CACHE_KIND, "history:read", True, _MISS_TTL)
        return
    for symbol, rates in found.items():
        kept = [[day.isoformat(), str(rate)] for day, rate in rates]
        await market_data_guard.write(_CACHE_KIND, f"history:{symbol}", kept, _KEEP_TTL)
    await market_data_guard.write(_CACHE_KIND, "history:read", True, _HISTORY_TTL)


async def _ensure_history(offers: list[TreasuryOffer]) -> None:
    global _refresh, _refresh_tried_at
    if not offers or await market_data_guard.read(_CACHE_KIND, "history:read"):
        return
    if _refresh is None or _refresh.done():
        now = time.monotonic()
        # With Redis away nothing is kept: the file is not read at each open.
        if _refresh_tried_at is not None and now - _refresh_tried_at < _MISS_TTL:
            return
        _refresh_tried_at = now
        _refresh = asyncio.create_task(_refresh_history(offers))
    try:
        await asyncio.wait_for(asyncio.shield(_refresh), _HISTORY_WAIT_SECONDS)
    except TimeoutError:
        logger.info("Tesouro Transparente rates still being read")


async def get_histories(
    offers: list[TreasuryOffer], symbols: Optional[set[str]] = None
) -> dict[str, RateHistory]:
    """The daily rates of the offered bonds (or of ``symbols`` among them).
    A bond with none is left out. Never raises."""
    await _ensure_history(offers)
    out: dict[str, RateHistory] = {}
    for offer in offers:
        if symbols is not None and offer.symbol not in symbols:
            continue
        raw = await market_data_guard.read(_CACHE_KIND, f"history:{offer.symbol}")
        try:
            rates = [(date.fromisoformat(day), Decimal(rate)) for day, rate in raw or []]
        except (TypeError, ValueError, ArithmeticError):
            continue
        if rates:
            out[offer.symbol] = rates
    return out


def priced_on(offer: TreasuryOffer) -> date:
    """The Brazilian day of the offer's rate."""
    return offer.priced_at.astimezone(_ZONE).date()


def rounded_rate(offer: TreasuryOffer) -> Decimal:
    """The rate to two places, as the daily file has it: the site gives a
    Selic bond's to three, and the difference is not a move."""
    return offer.rate.quantize(_CENTS)

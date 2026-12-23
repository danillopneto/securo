"""A B3 index's quote, its day and its closes, from B3's own public pages (ADR F0022).

Yahoo has the IFIX's level but neither its history nor a previous close that
matches B3's, so the stock market page reads that index from B3: the same
endpoints B3's own quote pages call, with no key and no account. They are not
documented, so every answer is checked and anything unexpected reads as "no
answer": the page then shows a dash, never a wrong number.

Answers are kept in the cache every market lookup of the instance shares
(``market_data_guard``), so how many people open the page does not change how
often B3 is asked. A failed lookup is remembered for a few minutes too.
"""

import base64
import json
import logging
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, NamedTuple, Optional
from zoneinfo import ZoneInfo

import httpx

from app.providers import market_data_guard

logger = logging.getLogger(__name__)

QUOTE_URL = "https://cotacao.b3.com.br/mds/api/v1/InstrumentQuotation/{index}"
DAY_URL = "https://cotacao.b3.com.br/mds/api/v1/DailyFluctuationHistory/{index}"
YEAR_URL = "https://sistemaswebb3-listados.b3.com.br/indexStatisticsProxy/IndexCall/GetPortfolioDay/{query}"

_CACHE_KIND = "b3"
_PRICE_TTL = market_data_guard.PRICE_TTL_SECONDS
_YEAR_TTL = market_data_guard.INFO_TTL_SECONDS
# A year that ended does not change; the current one gains a close a day.
_PAST_YEAR_TTL = 30 * 24 * 60 * 60
_THIS_YEAR_TTL = 60 * 60
# The first year B3 has closes of, by index.
FIRST_YEAR = {"IFIX": 2010}
# How long a failed lookup is not tried again.
_MISS_TTL = 5 * 60
_MISS = {"miss": True}
_TIMEOUT = 15.0
_B3_ZONE = ZoneInfo("America/Sao_Paulo")
# B3 sends a point every 30 seconds; the chart draws one every five minutes.
_STEP_MINUTES = 5
_CENTS = Decimal("0.01")


class B3Quote(NamedTuple):
    price: Decimal
    # The close the day's change is measured against.
    previous: Optional[Decimal]
    on: date
    fetched_at: datetime


class B3Day(NamedTuple):
    day: date
    # Ascending, in UTC.
    points: list[tuple[datetime, Decimal]]
    previous: Optional[Decimal]


def _number(value: Any) -> Optional[Decimal]:
    """A number as B3 sends it: a JSON number, or pt-BR text ("3.775,31")."""
    if value is None or isinstance(value, bool):
        return None
    try:
        if isinstance(value, str):
            value = value.strip().replace(".", "").replace(",", ".")
            if not value:
                return None
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


def _before(price: Decimal, change_pct: Optional[Decimal]) -> Optional[Decimal]:
    """The close before, from the price and its change in percent."""
    if change_pct is None or change_pct <= -100:
        return None
    return (price / (1 + change_pct / 100)).quantize(_CENTS)


async def _get_json(url: str) -> Any:
    async with httpx.AsyncClient(timeout=_TIMEOUT, headers={"User-Agent": "Securo B3IndexProvider"}) as client:
        response = await client.get(url)
        response.raise_for_status()
        return response.json()


async def _remembered(key: str, ttl: int, fetch) -> Any:
    """The cached answer for ``key``, else ``fetch()``'s, kept for ``ttl``;
    a failure is kept as a miss for a few minutes. Never raises."""
    hit = await market_data_guard.read(_CACHE_KIND, key)
    if hit == _MISS:
        return None
    if hit is not None:
        return hit
    try:
        value = await fetch()
    except Exception:
        logger.warning("B3 lookup failed for %s", key, exc_info=True)
        value = None
    if value is None:
        await market_data_guard.write(_CACHE_KIND, key, _MISS, _MISS_TTL)
        return None
    await market_data_guard.write(_CACHE_KIND, key, value, ttl)
    return value


def _parse_quote(body: Any, fetched_at: datetime) -> Optional[dict]:
    trades = (body or {}).get("Trad") or []
    if not trades:
        return None
    quote = ((trades[0].get("scty") or {}).get("SctyQtn")) or {}
    price = _number(quote.get("curPrc"))
    if price is None or price <= 0:
        return None
    previous = _before(price, _number(quote.get("prcFlcn")))
    stamp = str(((body.get("Msg") or {}).get("dtTm")) or "")
    try:
        on = date.fromisoformat(stamp[:10])
    except ValueError:
        on = fetched_at.astimezone(_B3_ZONE).date()
    return {
        "price": str(price),
        "previous": str(previous) if previous is not None else None,
        "on": on.isoformat(),
        "fetched_at": fetched_at.isoformat(),
    }


async def get_quote(index: str) -> Optional[B3Quote]:
    """The index's latest level and the close before it, or None."""

    async def fetch():
        return _parse_quote(await _get_json(QUOTE_URL.format(index=index)), datetime.now(timezone.utc))

    raw = await _remembered(f"quote:{index}", _PRICE_TTL, fetch)
    try:
        return B3Quote(
            Decimal(raw["price"]),
            Decimal(raw["previous"]) if raw["previous"] is not None else None,
            date.fromisoformat(raw["on"]),
            datetime.fromisoformat(raw["fetched_at"]),
        ) if raw else None
    except (KeyError, TypeError, ValueError, ArithmeticError):
        return None


def _parse_day(body: Any) -> Optional[dict]:
    floor = (body or {}).get("TradgFlr") or {}
    try:
        day = date.fromisoformat(str(floor.get("date") or ""))
    except ValueError:
        return None
    points: list[list[str]] = []
    previous: Optional[Decimal] = None
    last_step: Optional[tuple[int, int]] = None
    rows = ((floor.get("scty") or {}).get("lstQtn")) or []
    for position, row in enumerate(rows):
        price = _number(row.get("closPric"))
        try:
            at = datetime.combine(day, datetime.strptime(str(row.get("dtTm")), "%H:%M:%S").time(), _B3_ZONE)
        except ValueError:
            continue
        if price is None or price <= 0:
            continue
        # Each point carries its change against the close before, to many places.
        previous = _before(price, _number(row.get("prcFlcn"))) or previous
        step = (at.hour, at.minute // _STEP_MINUTES)
        if step == last_step and position != len(rows) - 1:
            continue
        last_step = step
        points.append([at.astimezone(timezone.utc).isoformat(), str(price)])
    if not points:
        return None
    return {
        "day": day.isoformat(),
        "points": points,
        "previous": str(previous) if previous is not None else None,
    }


async def get_day(index: str) -> Optional[B3Day]:
    """The index's last trading day in five-minute steps, or None."""

    async def fetch():
        return _parse_day(await _get_json(DAY_URL.format(index=index)))

    raw = await _remembered(f"day:{index}", _PRICE_TTL, fetch)
    try:
        return B3Day(
            date.fromisoformat(raw["day"]),
            [(datetime.fromisoformat(at), Decimal(price)) for at, price in raw["points"]],
            Decimal(raw["previous"]) if raw["previous"] is not None else None,
        ) if raw else None
    except (KeyError, TypeError, ValueError, ArithmeticError):
        return None


def _parse_year_close(body: Any) -> Optional[str]:
    """The last close of a year's table of closes by day and month."""
    rows = (body or {}).get("results") or []
    by_day = {row.get("day"): row for row in rows if isinstance(row, dict)}
    for month in range(12, 0, -1):
        for day in range(31, 0, -1):
            close = _number((by_day.get(day) or {}).get(f"rateValue{month}"))
            if close is not None and close > 0:
                return str(close)
    return None


def _year_url(index: str, year: int) -> str:
    query = json.dumps({"index": index, "language": "pt-br", "year": str(year)}, separators=(",", ":"))
    return YEAR_URL.format(query=base64.b64encode(query.encode()).decode())


async def get_year_close(index: str, year: int) -> Optional[Decimal]:
    """The index's last close of ``year``, or None."""

    async def fetch():
        return _parse_year_close(await _get_json(_year_url(index, year)))

    raw = await _remembered(f"year:{index}:{year}", _YEAR_TTL, fetch)
    try:
        return Decimal(raw) if raw else None
    except (TypeError, ArithmeticError):
        return None


def _parse_year(body: Any, year: int) -> Optional[list[list[str]]]:
    """Every close of a year's table, ascending."""
    closes: dict[date, Decimal] = {}
    for row in (body or {}).get("results") or []:
        for month in range(1, 13):
            close = _number(row.get(f"rateValue{month}"))
            if close is None or close <= 0:
                continue
            try:
                closes[date(year, month, int(row["day"]))] = close
            except (KeyError, TypeError, ValueError):
                continue
    return [[day.isoformat(), str(close)] for day, close in sorted(closes.items())] or None


async def get_closes(index: str, start: date, today: date) -> Optional[list[tuple[date, Decimal]]]:
    """The index's daily closes from ``start`` on, or None.

    One request per year. A past year that cannot be read leaves no answer at
    all: a series that starts late would give a change that is not the period's.
    """
    answers: list[Any] = []
    years = range(max(start.year, FIRST_YEAR.get(index, start.year)), today.year + 1)
    # One at a time: asked together, B3 answers some of the years empty.
    for year in years:

        async def fetch(year: int = year):
            # Now and then a year comes empty and is there when asked again.
            for _ in range(2):
                closes = _parse_year(await _get_json(_year_url(index, year)), year)
                if closes or year == today.year:
                    return closes
            return None

        ttl = _PAST_YEAR_TTL if year < today.year else _THIS_YEAR_TTL
        answers.append(await _remembered(f"closes:{index}:{year}", ttl, fetch))
    # The first days of January have no close yet.
    if any(raw is None and year != today.year for year, raw in zip(years, answers, strict=True)):
        return None
    try:
        closes = [(date.fromisoformat(day), Decimal(close)) for raw in answers for day, close in raw or []]
    except (TypeError, ValueError, ArithmeticError):
        return None
    return [(day, close) for day, close in closes if day >= start] or None

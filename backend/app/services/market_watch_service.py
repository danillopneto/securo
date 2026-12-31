"""Indices and currencies on the stock market page, and a symbol's day (ADR F0021).

Only reads public quotes, through the cache every market lookup of the
instance shares (``market_data_guard``): how many people open the page does
not change how often Yahoo, or B3 for the IFIX (ADR F0022), is asked.
"""

import logging
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.config import get_settings
from app.models.asset import Asset
from app.providers import b3_index, market_intraday
from app.providers.market_intraday import Intraday
from app.providers.market_price import (
    LatestClose,
    MarketPriceProvider,
    MarketPriceRateLimitedError,
    get_market_price_provider,
)
from app.schemas.stock_market import IntradayPoint, IntradayRead, MarketItem, MarketRead
from app.services.exchange_calendar import last_session
from app.services.stock_market_service import is_exchange_traded

logger = logging.getLogger(__name__)

# The fixed list, in the page's order. Indices are in points.
INDICES: tuple[tuple[str, str], ...] = (
    ("ibovespa", "^BVSP"),
    ("ifix", "IFIX.SA"),
    ("sp500", "^GSPC"),
    ("nasdaq", "^IXIC"),
)
# Rates against the primary currency; bitcoin is quoted in dollars.
CURRENCIES: tuple[str, ...] = ("USD", "EUR", "GBP")
BITCOIN = ("btc", "BTC-USD", "USD")
# Yahoo has the IFIX's level but neither its history nor B3's previous close:
# the index is read from B3 itself (ADR F0022), Yahoo's level kept only for
# when B3 does not answer.
FROM_B3: dict[str, str] = {"IFIX.SA": "IFIX"}

_PCT = Decimal("0.01")

_BAR = timedelta(minutes=5)
# A quote read this long after the last bar is from after the session: more
# than Yahoo's delay, the time the bars are kept and a bar together.
_SESSION_OVER = timedelta(minutes=45)


def market_enabled() -> bool:
    """Market indices are the same switch as the Performance tab's (ADR 0025)."""
    return get_settings().performance_benchmarks_enabled


def _items(primary_currency: str) -> list[tuple[str, str, str, Optional[str]]]:
    """(key, kind, symbol, currency) of every item for this primary currency."""
    items: list[tuple[str, str, str, Optional[str]]] = [
        (key, "index", symbol, None) for key, symbol in INDICES
    ]
    items += [
        (code.lower(), "currency", f"{code}{primary_currency}=X", primary_currency)
        for code in CURRENCIES
        if code != primary_currency
    ]
    items.append((BITCOIN[0], "currency", BITCOIN[1], BITCOIN[2]))
    return items


def market_symbols(primary_currency: str) -> set[str]:
    return {symbol for _, _, symbol, _ in _items(primary_currency)}


def _percent(now: Decimal, before: Optional[Decimal]) -> Optional[Decimal]:
    if before is None or before <= 0:
        return None
    return ((now - before) / before * 100).quantize(_PCT)


async def _latest(provider: MarketPriceProvider, symbols: list[str]) -> dict[str, Optional[LatestClose]]:
    try:
        return await provider.get_latest_closes(symbols)
    except MarketPriceRateLimitedError:
        logger.warning("Market quotes rate-limited")
    except Exception:
        logger.warning("Market quote lookup failed", exc_info=True)
    return {}


async def _year_close(provider: MarketPriceProvider, symbol: str, today: date) -> Optional[Decimal]:
    """The last close of the year before, read once a day per symbol."""
    last_year = today.year - 1
    try:
        history = await provider.get_daily_closes(
            symbol, date(last_year, 12, 1), date(last_year, 12, 31)
        )
    except MarketPriceRateLimitedError:
        return None
    except Exception:
        logger.warning("Year-end close lookup failed for %s", symbol, exc_info=True)
        return None
    if history is None or not history.closes:
        return None
    return history.closes[-1][1]


async def get_market(
    primary_currency: str, *, market_provider: Optional[MarketPriceProvider] = None
) -> MarketRead:
    provider = market_provider or get_market_price_provider()
    items = _items(primary_currency)
    symbols = [symbol for _, _, symbol, _ in items]
    closes = await _latest(provider, symbols)
    today = app_today()
    out = []
    for key, kind, symbol, currency in items:
        if symbol in FROM_B3:
            out.append(await _from_b3(key, kind, symbol, currency, closes.get(symbol), today))
            continue
        close = closes.get(symbol)
        if close is None or close.price <= 0:
            out.append(MarketItem(key=key, kind=kind, symbol=symbol, currency=currency))
            continue
        out.append(
            MarketItem(
                key=key,
                kind=kind,
                symbol=symbol,
                currency=currency,
                price=close.price,
                day_change_pct=_percent(close.price, close.previous),
                ytd_pct=_percent(close.price, await _year_close(provider, symbol, today)),
                price_date=close.on,
                quoted_at=close.fetched_at,
            )
        )
    _settle_session(out)
    return MarketRead(items=out)


def _settle_session(items: list[MarketItem]) -> None:
    """An index that did not trade in the latest session has not moved today,
    like the holdings (ADR F0066). The rates are left out: bitcoin trades every
    day, so on a weekend no index would have a change."""
    indices = [i for i in items if i.kind == "index" and i.price_date and i.day_change_pct is not None]
    latest = max((i.price_date for i in indices if i.price_date), default=None)
    for item in indices:
        if latest and item.price_date and item.price_date < latest:
            item.outside_session = True
            item.day_change_pct = Decimal("0.00")


async def _from_b3(
    key: str, kind: str, symbol: str, currency: Optional[str], fallback: Optional[LatestClose], today: date
) -> MarketItem:
    """An index read from B3; without B3's answer, Yahoo's level and no change."""
    index = FROM_B3[symbol]
    quote = await b3_index.get_quote(index)
    if quote is None:
        if fallback is None or fallback.price <= 0:
            return MarketItem(key=key, kind=kind, symbol=symbol, currency=currency)
        return MarketItem(
            key=key, kind=kind, symbol=symbol, currency=currency,
            price=fallback.price, price_date=fallback.on, quoted_at=fallback.fetched_at,
        )
    # B3 dates the quote by when it was asked, also on a day with no trading; its
    # points of the day carry the session's own date.
    session_day = await b3_index.get_day(index)
    return MarketItem(
        key=key,
        kind=kind,
        symbol=symbol,
        currency=currency,
        price=quote.price,
        day_change_pct=_percent(quote.price, quote.previous),
        ytd_pct=_percent(quote.price, await b3_index.get_year_close(index, today.year - 1)),
        price_date=session_day.day if session_day else last_session("b3", quote.on),
        quoted_at=quote.fetched_at,
    )


async def is_allowed_symbol(
    session: AsyncSession, workspace_id: uuid.UUID, primary_currency: str, symbol: str
) -> bool:
    """A market item while the switch is on, or a ticker the workspace holds on
    an exchange: the route never looks up a symbol it was merely handed."""
    if market_enabled() and symbol in market_symbols(primary_currency):
        return True
    tickers = (
        await session.execute(
            select(Asset).where(
                Asset.workspace_id == workspace_id,
                Asset.valuation_method == "market_price",
                Asset.is_archived.is_(False),
                Asset.ticker.is_not(None),
                Asset.units > 0,
            )
        )
    ).scalars()
    return any(is_exchange_traded(asset) and (asset.ticker or "").upper() == symbol for asset in tickers)


def _with_official_close(day: Intraday, close: Optional[LatestClose]) -> list[tuple[datetime, Decimal]]:
    """The day's bars, ending at the official close once the session is over.

    The bars stop at the last trade before the closing auction, whose price is
    the day's close and the one every other figure of the page uses.
    """
    # A close already divided by a coming split is on another scale than the bars.
    if close is None or close.on != day.day or close.split_on is not None or close.fetched_at is None:
        return day.points
    last_at, last_price = day.points[-1]
    if close.price == last_price or close.fetched_at - last_at < _SESSION_OVER:
        return day.points
    return [*day.points, (last_at + _BAR, close.price)]


async def get_intraday(
    symbol: str, *, market_provider: Optional[MarketPriceProvider] = None
) -> IntradayRead:
    if symbol in FROM_B3:
        b3_day = await b3_index.get_day(FROM_B3[symbol])
        return IntradayRead(
            symbol=symbol,
            day=b3_day.day if b3_day else None,
            previous_close=b3_day.previous if b3_day else None,
            points=[IntradayPoint(at=at, price=price) for at, price in b3_day.points] if b3_day else [],
        )
    day = await market_intraday.get_intraday(symbol)
    closes = await _latest(market_provider or get_market_price_provider(), [symbol])
    close = closes.get(symbol)
    previous = None
    if close is not None and day is not None:
        # Before the market opens, the latest close is the bars' own day, and the
        # line to draw them against is the close before it.
        previous = close.previous if close.on is None or close.on == day.day else close.price
    return IntradayRead(
        symbol=symbol,
        day=day.day if day is not None else None,
        previous_close=previous,
        points=[IntradayPoint(at=at, price=price) for at, price in _with_official_close(day, close)] if day else [],
    )

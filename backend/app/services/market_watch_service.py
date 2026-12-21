"""Indices and currencies on the stock market page, and a symbol's day (ADR F0021).

Only reads public quotes, through the cache every market lookup of the
instance shares (``market_data_guard``): how many people open the page does
not change how often Yahoo is asked.
"""

import logging
import uuid
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.config import get_settings
from app.models.asset import Asset
from app.providers import market_intraday
from app.providers.market_price import (
    LatestClose,
    MarketPriceProvider,
    MarketPriceRateLimitedError,
    get_market_price_provider,
)
from app.schemas.stock_market import IntradayPoint, IntradayRead, MarketItem, MarketRead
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
# Yahoo has the IFIX's level but none of its history, so the day's and the
# year's change come from the fund that tracks it; the level stays the index's.
PROXIES: dict[str, str] = {"IFIX.SA": "XFIX11.SA"}

_PCT = Decimal("0.01")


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
    closes = await _latest(provider, symbols + [PROXIES[s] for s in symbols if s in PROXIES])
    today = app_today()
    out = []
    for key, kind, symbol, currency in items:
        close = closes.get(symbol)
        if close is None or close.price <= 0:
            out.append(MarketItem(key=key, kind=kind, symbol=symbol, currency=currency))
            continue
        # The change comes from the tracking fund when there is one.
        moved = symbol
        if symbol in PROXIES:
            moved = PROXIES[symbol]
        moving = closes.get(moved)
        if moving is None or moving.price <= 0:
            moving = None
        out.append(
            MarketItem(
                key=key,
                kind=kind,
                symbol=symbol,
                currency=currency,
                price=close.price,
                day_change_pct=_percent(moving.price, moving.previous) if moving else None,
                ytd_pct=(
                    _percent(moving.price, await _year_close(provider, moved, today))
                    if moving
                    else None
                ),
                price_date=close.on,
                quoted_at=close.fetched_at,
            )
        )
    return MarketRead(items=out)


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


async def get_intraday(
    symbol: str, *, market_provider: Optional[MarketPriceProvider] = None
) -> IntradayRead:
    day = await market_intraday.get_intraday(symbol)
    proxy = PROXIES.get(symbol)
    closes = await _latest(
        market_provider or get_market_price_provider(), [symbol] + ([proxy] if proxy else [])
    )
    close = closes.get(symbol)
    previous = None
    if close is not None and day is not None and proxy is not None:
        # No history of its own: the close before is the level less the
        # tracking fund's move since its own close.
        moving = closes.get(proxy)
        if moving is not None and moving.previous and moving.previous > 0 and moving.price > 0:
            previous = (close.price * moving.previous / moving.price).quantize(Decimal("0.01"))
    elif close is not None and day is not None:
        # Before the market opens, the latest close is the bars' own day, and the
        # line to draw them against is the close before it.
        previous = close.previous if close.on is None or close.on == day.day else close.price
    return IntradayRead(
        symbol=symbol,
        day=day.day if day is not None else None,
        previous_close=previous,
        points=[IntradayPoint(at=at, price=price) for at, price in day.points] if day else [],
    )

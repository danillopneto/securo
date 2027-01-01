"""The stock market, investments and payouts pages, read by the assistant (ADR F0040).

Each tool reads through the page's own service, so the chat and the screen
show one number, and answers with the totals already added up.
"""
from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any, Optional, cast, get_args

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.workspace_context import WorkspaceContext, resolve_workspace
from app.models.asset import Asset
from app.models.user import User
from app.providers.tesouro_direto import is_tesouro_symbol
from app.schemas.investments import AssetClass
from app.schemas.payouts import PayoutKind
from app.schemas.stock_market import HistoryRange, StockPosition
from app.services import (
    investment_summary_service as summary,
    investments_service,
    market_history_service,
    market_watch_service,
    payout_assets_service,
    payout_service,
    stock_market_service,
)
from app.services.fixed_income_terms import terms_from_metadata
from app.services.payout_totals_service import add_payouts
from mcp_server.auth import CallContext
from mcp_server.registry import ToolInputError, tool
from mcp_server.tools._collection import collection_filter, wallet_filter
from mcp_server.tools._helpers import num, parse_bool, parse_date, resolve_workspace_id

_CLASSES = list(get_args(AssetClass))
_KINDS = list(get_args(PayoutKind))
_RANGES = ["1d", *get_args(HistoryRange)]
_MAX_ROWS = 100
_MAX_GROUPS = 100

_WALLETS = {
    "type": "array",
    "items": {"type": "string", "format": "uuid"},
    "description": "Restrict to these wallets (asset groups)",
}
_SEARCH = {"type": "string", "maxLength": 100, "description": "Part of a ticker or name; accents and case do not matter"}
_CLASS_FILTER = {
    "type": "array",
    "items": {"type": "string", "enum": _CLASSES},
    "description": "Restrict to these classes. reit = real estate funds (FII); reserve = a bank's savings boxes",
}


def _limit(default: int) -> dict[str, Any]:
    return {
        "type": "integer", "minimum": 0, "maximum": _MAX_ROWS, "default": default,
        "description": "Most rows listed; 0 for the totals only. The totals always cover every row",
    }


async def _workspace_context(session: AsyncSession, ctx: CallContext) -> WorkspaceContext:
    """The caller's own view of the workspace, as the pages' routes have it."""
    ws_id = await resolve_workspace_id(session, ctx)
    user = await session.get(User, ctx.user_id)
    if user is None:
        raise ValueError("No workspace available for this user")
    return await resolve_workspace(str(ws_id), user, session)


def _known(**fields: Any) -> dict[str, Any]:
    """The fields that have a value: a null costs as much to read as a number."""
    return {
        name: (
            num(value) if isinstance(value, Decimal)
            else str(value) if isinstance(value, uuid.UUID)
            else value.isoformat() if isinstance(value, date)
            else value
        )
        for name, value in fields.items()
        if value is not None
    }


def _choices(given: Any, allowed: Sequence[str], field: str) -> Optional[set[str]]:
    if not given:
        return None
    chosen = {str(value) for value in (given if isinstance(given, (list, tuple)) else [given])}
    if unknown := chosen - set(allowed):
        raise ToolInputError(f"{field}: unknown {', '.join(sorted(unknown))}; use {', '.join(allowed)}")
    return chosen


def _choice(given: str, allowed: Sequence[str], field: str) -> str:
    if given not in allowed:
        raise ToolInputError(f"{field} must be one of {', '.join(allowed)}")
    return given


def _rows(limit: Any) -> int:
    return max(0, min(int(limit), _MAX_ROWS))


def _totals(of: summary.Totals, whole: Optional[Decimal] = None) -> dict[str, Any]:
    fields = _known(
        count=of.count, value=of.value, invested=of.invested, profit=of.profit, profit_pct=of.profit_pct,
        payouts=of.payouts, profit_with_payouts=of.profit_with_payouts,
        profit_with_payouts_pct=of.profit_with_payouts_pct, rise_to_cost_pct=of.rise_to_cost_pct,
        share_pct=summary.percent(of.value, whole) if whole is not None else None,
    )
    for name in ("without_cost", "without_value", "without_payout_rate"):
        if missing := getattr(of, name):
            fields[name] = missing
    return fields


def _groups(groups: Sequence[tuple[str, summary.Totals]], whole: Decimal) -> list[dict[str, Any]]:
    return [{"name": name, **_totals(of, whole)} for name, of in groups[:_MAX_GROUPS]]


@tool(
    name="get_investments_report",
    description=(
        "The Investments report: EVERY open investment by class, fixed income "
        "(CDB, LCI, LCA, Treasury, CRI, CRA, debentures) and bank savings boxes "
        "included, not only what trades on an exchange. Use it first for 'how much "
        "do I have invested?', 'how is my portfolio split?', 'how much is in fixed "
        "income?', 'what matures in 2027?' or 'what do my CDBs pay?'. Returns "
        "`totals` and the same per class, type, wallet and, for fixed income, "
        "maturity year, all in `currency` and already added up: quote them, never "
        "add rows. share_pct is the part of everything invested, before the class, "
        "search and maturity filters. Profit is unrealized, and leaves out holdings "
        "with no known cost (`without_cost`); `payouts` is what the holdings paid, "
        "not part of `profit`. Fixed income rows carry `rate`, `maturity`, and "
        "`issuer` or `debtor` when known; `without_maturity` counts the ones "
        "with no date. For today's prices and results use get_stock_portfolio."
    ),
    parameters={
        "type": "object",
        "properties": {
            "classes": _CLASS_FILTER,
            "asset_group_ids": _WALLETS,
            "search": {**_SEARCH, "description": "Part of a ticker, name, issuer or debtor; accents and case do not matter"},
            "maturing_from": {"type": "string", "format": "date", "description": "Only holdings maturing on or after this day"},
            "maturing_to": {"type": "string", "format": "date", "description": "Only holdings maturing on or before this day"},
            "sort_by": {"type": "string", "enum": ["value", "profit_pct", "maturity"], "default": "value", "description": "Largest first; the soonest first for maturity"},
            "limit": _limit(30),
        },
        "additionalProperties": False,
    },
    tags=["read", "assets"],
)
async def get_investments_report(
    *,
    session: AsyncSession,
    ctx: CallContext,
    classes: list[str] | None = None,
    asset_group_ids: list[str] | None = None,
    search: str | None = None,
    maturing_from: str | None = None,
    maturing_to: str | None = None,
    sort_by: str = "value",
    limit: int = 30,
) -> dict[str, Any]:
    chosen = _choices(classes, _CLASSES, "classes")
    _choice(sort_by, ("value", "profit_pct", "maturity"), "sort_by")
    since, until = parse_date(maturing_from), parse_date(maturing_to)
    wallets = wallet_filter(ctx, asset_group_ids)
    ws = await _workspace_context(session, ctx)
    primary = ws.user.primary_currency
    read = await investments_service.get_investments(session, ws.id, primary)
    held = [p for p in read.positions if wallets is None or p.group_id in wallets]
    await add_payouts(session, ws.id, primary, held)
    assets = {
        asset.id: asset
        for asset in await session.scalars(select(Asset).where(Asset.workspace_id == ws.id))
    }
    terms = {p.asset_id: terms_from_metadata(assets[p.asset_id].external_metadata, assets[p.asset_id].entered_debtor) for p in held}

    def matures(asset_id: uuid.UUID) -> Optional[date]:
        return assets[asset_id].maturity_date

    def shown(p) -> bool:
        paid, due = terms[p.asset_id], matures(p.asset_id)
        if chosen is not None and p.asset_class not in chosen:
            return False
        if (since or until) and (due is None or (since and due < since) or (until and due > until)):
            return False
        return summary.matches(
            search, p.ticker, p.name, *((paid.issuer, paid.debtor, paid.code) if paid else ())
        )

    positions = [p for p in held if shown(p)]
    if sort_by == "maturity":
        positions.sort(key=lambda p: (matures(p.asset_id) or date.max, p.name))
    elif sort_by == "profit_pct":
        positions.sort(key=lambda p: (summary.percent(summary.profit_primary(p), p.invested_primary) or Decimal("-Infinity")), reverse=True)
    else:
        positions.sort(key=lambda p: p.value_primary or Decimal(0), reverse=True)

    whole = summary.totals(held).value
    fixed = [p for p in positions if p.asset_class == "fixed_income"]
    rows = []
    for p in positions[: _rows(limit)]:
        paid, profit = terms[p.asset_id], summary.profit_primary(p)
        rows.append(_known(
            asset_id=p.asset_id, name=p.name, ticker=p.ticker, asset_class=p.asset_class, type=p.type,
            wallet=p.wallet_name, native_currency=p.currency if p.currency != primary else None,
            native_value=p.value if p.currency != primary else None,
            value=p.value_primary, invested=p.invested_primary, profit=profit,
            profit_pct=summary.percent(profit, p.invested_primary), payouts=p.payouts_primary,
            share_pct=summary.percent(p.value_primary, whole),
            rate=summary.rate_text(paid), maturity=matures(p.asset_id),
            issuer=paid.issuer if paid else None, debtor=paid.debtor if paid else None,
            tax_exempt=paid.tax_exempt if paid else None,
        ))
    return {
        "currency": primary,
        "filters": _known(
            classes=sorted(chosen) if chosen else None, search=search or None,
            maturing_from=since, maturing_to=until,
        ),
        "totals": _totals(summary.totals(positions), whole),
        "by_class": _groups(summary.group_totals(positions, lambda p: p.asset_class), whole),
        "by_type": _groups(summary.group_totals(positions, lambda p: p.type), whole),
        "by_wallet": _groups(summary.group_totals(positions, lambda p: p.wallet_name or "(no wallet)"), whole),
        "by_maturity_year": _groups(sorted(summary.group_totals(
            fixed, lambda p: str(due.year) if (due := matures(p.asset_id)) else None,
        )), whole),
        "without_maturity": sum(matures(p.asset_id) is None for p in fixed),
        "positions": rows,
        "positions_listed": len(rows),
        "positions_total": len(positions),
    }


_STOCK_SORTS: dict[str, Any] = {
    "value": lambda p: p.value_primary,
    "day_change_pct": lambda p: p.day_change_pct,
    "day_change": lambda p: p.day_change_primary,
    "month_change": lambda p: p.month_change_primary,
    "year_change": lambda p: p.year_change_primary,
    "profit": summary.profit_primary,
    "profit_pct": lambda p: p.profit_pct,
    "payouts": lambda p: p.payouts_primary,
}
_STOCK_TYPES = ["stock", "bdr", "reit", "etf", "fund", "crypto"]


@tool(
    name="get_stock_portfolio",
    description=(
        "The Stock market page: holdings traded on an exchange (stocks, BDRs, real "
        "estate funds, ETFs) at the latest quote, up to 15 minutes old. Use it for 'how did my stocks do "
        "today?', 'which rose or fell the most?', 'what is my average price of "
        "PETR4?' or 'am I beating the Ibovespa today?'. `results` is what the "
        "holdings gained or lost today and since the week, month and year began; "
        "today's only counts the latest session, dated `as_of`, and `outside_session` "
        "is how many holdings it leaves out because their exchange has not traded since. "
        "A row marked `outside_session` is one of them, so its move today is 0; "
        "`totals`, `by_type` and `by_wallet` are already added up in `currency`: "
        "quote them, never add rows. An asset held in several wallets has one row in "
        "each, unless merge_wallets=true: set it to list assets, such as the biggest "
        "rises and falls. A row's units, average_price and price are in "
        "its native_currency; amounts are in `currency`. adjusted_average_price "
        "takes the payouts received off the cost. `saved_price` marks a holding "
        "whose quote could not be read. Fixed income is NOT here: for everything "
        "invested use get_investments_report, and for the return over a longer "
        "period get_portfolio_performance."
    ),
    parameters={
        "type": "object",
        "properties": {
            "types": {"type": "array", "items": {"type": "string", "enum": _STOCK_TYPES}, "description": "Restrict to these types. reit = real estate funds (FII)"},
            "asset_group_ids": _WALLETS,
            "search": _SEARCH,
            "sort_by": {"type": "string", "enum": list(_STOCK_SORTS), "default": "value"},
            "sort_dir": {"type": "string", "enum": ["desc", "asc"], "default": "desc", "description": "asc with day_change_pct lists the biggest falls first"},
            "merge_wallets": {"type": "boolean", "default": False, "description": "One row per asset, adding up the wallets that hold it, and `up` and `down` counting it once"},
            "limit": _limit(30),
        },
        "additionalProperties": False,
    },
    tags=["read", "assets"],
)
async def get_stock_portfolio(
    *,
    session: AsyncSession,
    ctx: CallContext,
    types: list[str] | None = None,
    asset_group_ids: list[str] | None = None,
    search: str | None = None,
    sort_by: str = "value",
    sort_dir: str = "desc",
    merge_wallets: bool = False,
    limit: int = 30,
) -> dict[str, Any]:
    merge_wallets = parse_bool(merge_wallets, field="merge_wallets", default=False)
    chosen = _choices(types, _STOCK_TYPES, "types")
    order = _STOCK_SORTS[_choice(sort_by, list(_STOCK_SORTS), "sort_by")]
    _choice(sort_dir, ("desc", "asc"), "sort_dir")
    wallets = wallet_filter(ctx, asset_group_ids)
    ws = await _workspace_context(session, ctx)
    primary = ws.user.primary_currency
    read = await stock_market_service.get_stock_market(session, ws.id, primary)
    held = [p for p in read.positions if wallets is None or p.group_id in wallets]
    await add_payouts(session, ws.id, primary, held)
    positions = [
        p for p in held
        if (chosen is None or p.type in chosen) and summary.matches(search, p.ticker, p.name)
    ]
    listed = summary.merge_wallets(positions) if merge_wallets else [(p, [p]) for p in positions]
    # What has no figure goes last in either direction.
    ranked = sorted((row for row in listed if order(row[0]) is not None), key=lambda row: order(row[0]), reverse=sort_dir == "desc")
    ranked += [row for row in listed if order(row[0]) is None]

    whole = summary.totals(held).value
    results = {}
    for period in summary.PERIODS:
        if (result := summary.period_result(positions, period, by_asset=merge_wallets)) is not None:
            results[period] = _known(
                amount=result.amount, pct=result.pct, up=result.up, down=result.down,
                as_of=result.as_of, missing=result.missing or None,
                outside_session=result.outside_session or None,
            )
    compared: list[tuple[str, str, Decimal, Decimal]] = []
    if positions and market_watch_service.market_enabled():
        market = await market_watch_service.get_market(primary)
        compared = summary.against_indices(positions, market.items)
    rows = [_stock_row(p, primary, whole, of) for p, of in ranked[: _rows(limit)]]
    return {
        "currency": primary,
        "filters": _known(types=sorted(chosen) if chosen else None, search=search or None),
        "totals": _totals(summary.totals(positions), whole),
        "results": results,
        "today_against_indices": [
            {"part": part, "part_pct": num(mine), "index": index, "index_pct": num(theirs)}
            for part, index, mine, theirs in compared
        ],
        "by_type": _groups(summary.group_totals(positions, lambda p: p.type), whole),
        "by_wallet": _groups(summary.group_totals(positions, lambda p: p.wallet_name or "(no wallet)"), whole),
        "sorted_by": f"{sort_by} {sort_dir}",
        "positions": rows,
        "positions_listed": len(rows),
        "positions_total": len(listed),
    }


def _stock_row(p: StockPosition, primary: str, whole: Decimal, held: Sequence[StockPosition]) -> dict[str, Any]:
    """`held` is what the row adds up: itself, or the same asset in each wallet."""
    several = len(held) > 1
    adjusted = (
        (p.average_price - p.payouts / p.units).quantize(Decimal("0.01"))
        if p.average_price is not None and p.payouts and p.units
        else None
    )
    return _known(
        asset_id=None if several else p.asset_id, asset_ids=[str(h.asset_id) for h in held] if several else None,
        ticker=p.ticker, name=p.name, type=p.type, wallet=None if several else p.wallet_name,
        wallets=[h.wallet_name or "(no wallet)" for h in held] if several else None,
        native_currency=p.currency, units=p.units, average_price=p.average_price,
        adjusted_average_price=adjusted, price=p.price, price_date=p.price_date,
        saved_price=True if p.is_saved_price else None,
        outside_session=True if p.outside_session else None,
        day_change_pct=p.day_change_pct, day_change=p.day_change_primary, week_change=p.week_change_primary,
        month_change=p.month_change_primary, year_change=p.year_change_primary,
        invested=p.invested_primary, value=p.value_primary, profit=summary.profit_primary(p),
        profit_pct=p.profit_pct, payouts=p.payouts_primary,
        share_pct=summary.percent(p.value_primary, whole),
    )


@tool(
    name="get_market_overview",
    description=(
        "The market itself, not the user's holdings: the Ibovespa, IFIX, S&P 500 and "
        "Nasdaq, the dollar, euro, pound and bitcoin, each with today's change and the "
        "year's, and the Brazilian Treasury bonds (Tesouro Direto) on sale with their "
        "yearly rate. Use it for 'how is the market today?', 'how much is the dollar?' "
        "or 'what does the Tesouro IPCA pay?'. A bond's rate changes are in percentage "
        "points. An item with no price could not be read now: say so, never guess one. "
        "One marked `outside_session` had no trading in the latest session, dated "
        "`price_date`, so its change today is 0."
    ),
    parameters={
        "type": "object",
        "properties": {
            "include_treasury": {"type": "boolean", "default": True, "description": "Include the Treasury bonds"},
        },
        "additionalProperties": False,
    },
    tags=["read", "assets"],
)
async def get_market_overview(
    *, session: AsyncSession, ctx: CallContext, include_treasury: bool = True
) -> dict[str, Any]:
    include_treasury = parse_bool(include_treasury, field="include_treasury", default=True)
    ws = await _workspace_context(session, ctx)
    answer: dict[str, Any] = {}
    if market_watch_service.market_enabled():
        market = await market_watch_service.get_market(ws.user.primary_currency)
        answer["items"] = [
            _known(
                key=item.key, kind=item.kind, symbol=item.symbol,
                price_in="points" if item.kind == "index" else item.currency, price=item.price,
                day_change_pct=item.day_change_pct, year_change_pct=item.ytd_pct, price_date=item.price_date,
                outside_session=True if item.outside_session else None,
            )
            for item in market.items
        ]
    else:
        answer["items_disabled"] = "Market indices are turned off on this server."
    if include_treasury:
        if market_history_service.treasury_enabled():
            bonds = (await market_history_service.get_treasury()).bonds
            answer["treasury"] = [
                _known(
                    symbol=bond.symbol, name=bond.name, maturity=bond.maturity,
                    pays_on_top_of=bond.indexer, rate_pct_a_year=bond.rate,
                    day_change_points=bond.day_change, year_change_points=bond.ytd_change,
                    price=bond.price, price_currency="BRL",
                )
                for bond in bonds
            ]
        else:
            answer["treasury_disabled"] = "Treasury bonds are turned off on this server."
    return answer


async def _symbol(session: AsyncSession, ws: WorkspaceContext, given: str) -> str:
    """The symbol asked for, when it is one the page itself would look up."""
    primary = ws.user.primary_currency
    asked = given.strip().upper()
    if market_watch_service.market_enabled():
        # "ibovespa" or "usd", as get_market_overview names them.
        for key, _, symbol, _ in market_watch_service._items(primary):
            if asked == key.upper():
                return symbol
    if await market_history_service.is_offered_bond(asked):
        return asked
    # B3's own code has no suffix: PETR4 is held as PETR4.SA.
    for symbol in (asked, f"{asked}.SA"):
        if await market_watch_service.is_allowed_symbol(session, ws.id, primary, symbol):
            return symbol
    raise ToolInputError(
        "symbol must be one of the user's exchange-traded holdings (get_stock_portfolio) or an item of "
        "get_market_overview; no other symbol is looked up"
    )


@tool(
    name="get_price_history",
    description=(
        "How one symbol moved over a period: a holding traded on an exchange (PETR4), an index "
        "or currency (ibovespa, usd) or a Treasury bond on sale, by its symbol. Use it "
        "for 'how did VALE3 do this year?' or 'when was the dollar at its highest?'. Returns "
        "the change over the period, the first, last, highest and lowest points, and a "
        "thinned series. For a Treasury bond the values are its yearly RATE in percent, "
        "not a price, and `change` is in percentage points. Prices do not count "
        "dividends. It is the symbol's move, not the user's result: for that use "
        "get_stock_portfolio."
    ),
    parameters={
        "type": "object",
        "properties": {
            "symbol": {"type": "string", "minLength": 1, "maxLength": 32},
            "range": {"type": "string", "enum": _RANGES, "default": "1y", "description": "1d is the last trading day; ytd since the year began"},
            "points": {"type": "integer", "minimum": 0, "maximum": 60, "default": 24, "description": "Most points of the series; 0 for the summary only"},
        },
        "required": ["symbol"],
        "additionalProperties": False,
    },
    tags=["read", "assets"],
)
async def get_price_history(
    *, session: AsyncSession, ctx: CallContext, symbol: str, range: str = "1y", points: int = 24
) -> dict[str, Any]:
    _choice(range, _RANGES, "range")
    ws = await _workspace_context(session, ctx)
    found = await _symbol(session, ws, symbol)
    is_rate = is_tesouro_symbol(found)
    baseline_on: Optional[date] = None
    if range == "1d":
        if is_rate:
            raise ToolInputError("a Treasury bond has one rate a day: use a range from 5d up")
        day = await market_watch_service.get_intraday(found)
        series, baseline = day.points, day.previous_close
    else:
        history = await market_history_service.get_history(found, cast(HistoryRange, range))
        series, baseline, baseline_on = history.points, history.baseline, history.baseline_on
    told = summary.summarize_history(series, baseline)
    answer: dict[str, Any] = {
        "symbol": found, "range": range, "values_are": "rate_pct_a_year" if is_rate else "price",
    }
    if told is None:
        return {**answer, "unavailable": "The history could not be read now. Say so; never estimate it."}
    # Within days the hour matters; from a day up a point stands for its date.
    timed = range in ("1d", "5d")

    def at(point) -> str:
        return point.at.isoformat() if timed else point.at.date().isoformat()

    def point(of) -> dict[str, Any]:
        return {"at": at(of), "value": num(of.price)}

    most = max(0, min(int(points), 60))
    return {
        **answer,
        "change": num(told.change),
        **({} if is_rate else {"change_pct": num(told.change_pct)}),
        "measured_against": _known(value=baseline, on=baseline_on) if baseline is not None else point(told.first),
        "first": point(told.first), "last": point(told.last),
        "highest": point(told.highest), "lowest": point(told.lowest),
        "series": [point(p) for p in summary.thin(series, max(most, 2))] if most else [],
    }


_PAYOUT_GROUPS = ["year", "month", "asset", "kind", "class", "person", "currency"]


@tool(
    name="list_payouts",
    description=(
        "The Payouts page: what investments PAID, meaning dividends, interest on equity, fund yields and "
        "bond interest, sold holdings included. Use it for 'how much did I receive in dividends this year?', "
        "'which month paid the most?' or 'what did MXRF11 pay me?'. `total` and `groups` are "
        "already added up in `currency` over every matching payout: quote them, never add rows. "
        "Set group_by for a breakdown and from_date/to_date for the period; with no dates it covers "
        "everything recorded. Amounts are after tax, except the `before_tax` ones, which a statement "
        "gives before income tax: mention it when there are any. For what the holdings are expected to "
        "pay a month, or their yield, use list_payout_assets."
    ),
    parameters={
        "type": "object",
        "properties": {
            "from_date": {"type": "string", "format": "date", "description": "Paid on or after this day"},
            "to_date": {"type": "string", "format": "date", "description": "Paid on or before this day"},
            "group_by": {"type": "string", "enum": _PAYOUT_GROUPS, "default": "year"},
            "search": _SEARCH,
            "kinds": {"type": "array", "items": {"type": "string", "enum": _KINDS}, "description": "yield = a fund's monthly income; interest_on_equity = JCP; reimbursement = what a borrower of lent shares passes on"},
            "classes": _CLASS_FILTER,
            "person": {"type": "string", "maxLength": 100, "description": "Part of a workspace member's name"},
            "limit": _limit(20),
        },
        "additionalProperties": False,
    },
    tags=["read", "assets"],
)
async def list_payouts(
    *,
    session: AsyncSession,
    ctx: CallContext,
    from_date: str | None = None,
    to_date: str | None = None,
    group_by: str = "year",
    search: str | None = None,
    kinds: list[str] | None = None,
    classes: list[str] | None = None,
    person: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    _choice(group_by, _PAYOUT_GROUPS, "group_by")
    chosen_kinds, chosen = _choices(kinds, _KINDS, "kinds"), _choices(classes, _CLASSES, "classes")
    since, until = parse_date(from_date), parse_date(to_date)
    ws = await _workspace_context(session, ctx)
    read = await payout_service.list_payouts(session, ws, collection_filter(ctx))
    people = {member.user_id: member.name for member in read.people}
    items = [
        item for item in read.items
        if (since is None or item.date >= since)
        and (until is None or item.date <= until)
        and (chosen_kinds is None or item.kind in chosen_kinds)
        and (chosen is None or item.asset_class in chosen)
        and summary.matches(search, item.code, item.name)
        and summary.matches(person, people.get(item.user_id, ""))
    ]
    keys = {
        "year": lambda item: str(item.date.year),
        "month": lambda item: item.date.isoformat()[:7],
        "asset": lambda item: item.code,
        "kind": lambda item: item.kind,
        "class": lambda item: item.asset_class,
        "person": lambda item: people.get(item.user_id, "(former member)"),
        "currency": lambda item: item.currency,
    }
    groups = summary.group_payouts(items, keys[group_by], by_key=group_by in ("year", "month"))
    total = summary.payout_totals(items)
    primary = read.primary_currency
    rows = [
        _known(
            date=item.date, code=item.code, name=item.name if item.name != item.code else None,
            kind=item.kind, amount=item.amount_primary,
            native_currency=item.currency if item.currency != primary else None,
            native_amount=item.amount if item.currency != primary or item.amount_primary is None else None,
            before_tax=item.before_tax or None, still_held=item.is_held,
            person=people.get(item.user_id) if len(people) > 1 else None,
        )
        for item in items[: _rows(limit)]
    ]
    return {
        "currency": primary,
        "from_date": since.isoformat() if since else None,
        "to_date": until.isoformat() if until else None,
        "filters": _known(
            search=search or None, person=person or None,
            kinds=sorted(chosen_kinds) if chosen_kinds else None, classes=sorted(chosen) if chosen else None,
        ),
        "total": _payout_totals(total),
        "group_by": group_by,
        "groups": [{"name": name, **_payout_totals(of)} for name, of in groups[:_MAX_GROUPS]],
        "groups_total": len(groups),
        "items": rows,
        "items_listed": len(rows),
        "items_total": len(items),
    }


def _payout_totals(of: summary.PayoutTotals) -> dict[str, Any]:
    return _known(
        amount=of.amount, count=of.count, without_exchange_rate=of.without_rate or None,
        before_tax_count=of.before_tax or None,
    )


@tool(
    name="list_payout_assets",
    description=(
        "The Payouts page's By asset tab: what each holding still open PAYS. Use it for 'how much do I get a "
        "month in dividends?', 'what is my dividend yield?', 'which holding pays the most?' "
        "or 'when did HGLG11 last pay?'. `totals.monthly_income` is an estimate from past "
        "dividends (a real estate fund's last one, else the year's average), not a promise: "
        "say so. yield_12m_pct is the year's dividends over today's value, yield_on_cost_pct "
        "a month's dividend over the average price. Dividends per unit are before "
        "tax and in the row's native_currency; other amounts are in `currency`. For what was actually "
        "received in a period use list_payouts."
    ),
    parameters={
        "type": "object",
        "properties": {
            "search": _SEARCH,
            "classes": _CLASS_FILTER,
            "person": {"type": "string", "maxLength": 100, "description": "Part of a workspace member's name"},
            "sort_by": {"type": "string", "enum": ["monthly_income", "yield_12m_pct", "yield_on_cost_pct", "received"], "default": "monthly_income", "description": "Largest first"},
            "limit": _limit(30),
        },
        "additionalProperties": False,
    },
    tags=["read", "assets"],
)
async def list_payout_assets(
    *,
    session: AsyncSession,
    ctx: CallContext,
    search: str | None = None,
    classes: list[str] | None = None,
    person: str | None = None,
    sort_by: str = "monthly_income",
    limit: int = 30,
) -> dict[str, Any]:
    sorts = {
        "monthly_income": lambda item: item.monthly_income_primary,
        "yield_12m_pct": lambda item: item.yield_12m_pct,
        "yield_on_cost_pct": lambda item: item.yield_on_cost_pct,
        "received": lambda item: item.received_primary,
    }
    order = sorts[_choice(sort_by, list(sorts), "sort_by")]
    chosen = _choices(classes, _CLASSES, "classes")
    ws = await _workspace_context(session, ctx)
    read = await payout_assets_service.list_payout_assets(session, ws, collection_filter(ctx))
    people = {member.user_id: member.name for member in read.people}
    items = [
        item for item in read.items
        if (chosen is None or item.asset_class in chosen)
        and summary.matches(search, item.code, item.name)
        and summary.matches(person, people.get(item.user_id, ""))
    ]
    items.sort(key=lambda item: order(item) if order(item) is not None else Decimal("-Infinity"), reverse=True)
    totals = summary.income_totals(items)
    primary = read.primary_currency
    rows = [
        _known(
            asset_id=item.asset_id, code=item.code, name=item.name if item.name != item.code else None,
            asset_class=item.asset_class, native_currency=item.currency, units=item.units,
            value=item.value_primary, last_dividend=item.last_dividend, last_ex_date=item.last_ex_date,
            last_paid_on=item.last_paid_on, dividend_12m=item.dividend_12m,
            monthly_dividend=item.monthly_dividend, monthly_income=item.monthly_income_primary,
            yield_on_cost_pct=item.yield_on_cost_pct, yield_month_pct=item.yield_pct,
            yield_12m_pct=item.yield_12m_pct, received=item.received_primary,
            before_tax=item.before_tax or None,
            person=people.get(item.user_id) if len(people) > 1 else None,
        )
        for item in items[: _rows(limit)]
    ]
    return {
        "currency": primary,
        "filters": _known(classes=sorted(chosen) if chosen else None, search=search or None, person=person or None),
        "totals": _known(
            count=totals.count, monthly_income=totals.monthly_income,
            yield_12m_pct=totals.yield_12m_pct, received=totals.received, partial=totals.partial or None,
        ),
        "items": rows,
        "items_listed": len(rows),
        "items_total": len(items),
    }

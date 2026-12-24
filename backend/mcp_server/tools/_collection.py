"""How the tools follow the collection active in the app (ADR F0038).

The chat names the collection in the call's token; the server, not the model,
narrows the queries to it and says in each answer what the numbers cover.
"""
from __future__ import annotations

import uuid
from typing import Any, Optional

from mcp_server.auth import CallContext
from mcp_server.tools._helpers import parse_uuid_list

# Matches no row, for a service that reads an empty list as "no filter": a
# collection can hold only wallets, or only accounts.
NO_ROW = uuid.UUID(int=0)

# Tools that narrow themselves with the helpers below.
FOLLOWS_COLLECTION = frozenset({
    "aggregate",
    "get_cash_flow",
    "get_dashboard_snapshot",
    "get_income_expenses",
    "get_investments_report",
    "get_net_worth",
    "get_portfolio_performance",
    "get_stock_portfolio",
    "list_accounts",
    "list_assets",
    "list_payout_assets",
    "list_payouts",
    "list_recurring_transactions",
    "list_transactions",
    "search_purchase_items",
})

# Tools whose numbers have no account filter yet: they always cover the whole
# workspace, and the answer says so.
WHOLE_WORKSPACE = frozenset({
    "get_budget_vs_actual",
    "get_cashflow_forecast",
    "get_recurring_subscriptions",
    "list_asset_transactions",
    "list_budgets",
    "list_goals",
    "search_all",
})


def account_filter(ctx: CallContext, given: Any = None) -> Optional[list[uuid.UUID]]:
    """The accounts to query: the ones asked for, else the collection's, else all (None).

    Accounts named in the call win, as an account picked on the Transactions
    page does. An empty list means the collection has none: nothing to show,
    never everything.
    """
    asked = parse_uuid_list(given)
    if asked or ctx.collection is None:
        return asked
    ctx.collection_applied = True
    return list(ctx.collection.account_ids)


def wallet_filter(ctx: CallContext, given: Any = None) -> Optional[list[uuid.UUID]]:
    """The same for wallets (asset groups)."""
    asked = parse_uuid_list(given)
    if asked or ctx.collection is None:
        return asked
    ctx.collection_applied = True
    return list(ctx.collection.wallet_ids)


def collection_filter(ctx: CallContext) -> Optional[uuid.UUID]:
    """The collection itself, for a service that narrows to one on its own."""
    if ctx.collection is None:
        return None
    ctx.collection_applied = True
    return ctx.collection.id


def say_coverage(ctx: CallContext, name: str, result: Any) -> Any:
    """Add to a tool's answer whether it covers the active collection only."""
    if ctx.collection is None or not isinstance(result, dict) or "error" in result:
        return result
    if name not in FOLLOWS_COLLECTION and name not in WHOLE_WORKSPACE:
        return result
    coverage: dict[str, Any] = {"name": ctx.collection.name, "applied": ctx.collection_applied}
    if not ctx.collection_applied:
        coverage["note"] = (
            "Not limited to this collection: these numbers cover the whole workspace. Say so in the answer."
            if name in WHOLE_WORKSPACE
            else "Not limited to this collection: these numbers cover what the call asked for by id."
        )
    return {"collection": coverage, **result}

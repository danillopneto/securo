"""Auto-imports all tool modules so they register themselves into the
shared registry on startup.
"""
from mcp_server.tools import (  # noqa: F401
    transactions,
    accounts,
    categories,
    payees,
    purchase_items,
    receipts,
    budgets,
    reports,
    search,
    aggregate,
    proposals,
    asset_proposals,
    knowledge,
    lifecycle,
    investments,
    groups,
    forecast,
    rules,
    transfers,
    routines,
)
from app.core.config import get_settings

if get_settings().supermarket_prices_enabled:
    # Supermarket prices (ADR F0072): with the switch off, no tool offers them.
    from mcp_server.tools import supermarket_prices  # noqa: F401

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

# F0001. A member can only track an account, without it counting in their totals

- Status: Superseded by [F0006](F0006-collections-replace-only-tracking-an-account.md). Kept as the record of what was built; the code it names was removed.
- Date: 2026-12-10
- Origin: this fork (numbered on the fork's own line, like the `fork` migrations, so upstream's ADR numbers never collide with it)

## Context

Two people share one workspace. Each of them sees the other's bank accounts, because a connection brings in every account it reaches. One of them wants to keep following the other's account (its balance, and the investments the connection brings as assets) without that money counting as their own: out of their available balance and net worth, out of their income and expenses, and out of their transaction list. For the other person the same account is their own and has to count as usual.

A flag on the account would change it for both people, so it cannot be a column of `accounts`. Collections (issue #105) filter what a person looks at, but they hide the account completely, have to be picked every time, and are a lens over the workspace rather than a per-person rule.

## Decision

Each member can mark an account of the workspace as one they **only track**. It is personal: it changes that member's own numbers and nothing anyone else sees.

- **Storage**: `account_view_preferences` (app/models/account_view_preference.py), one row per member and account that does not count normally, with `workspace_id` (ADR 0002), `user_id`, `account_id` and `mode` (`tracking_only`, the only mode today). No row means the account counts. Migration `backend/alembic/versions/fork002_account_view_preferences.py`, on the fork's line.
- **Who is viewing**: app/core/viewer_scope.py. `current_workspace` runs every request inside `viewing_as(workspace, user)`, and the MCP server does the same for each tool call (`mcp_server/registry.py`), so the assistant reads the same totals as the person. `counts_for_viewer(<account id column>)` is a subquery on the preferences, adding no round trip. Background work that reads for one person sets the same scope: budget alerts are read member by member (`_check_budgets` in `app/services/notification_service.py`), and the assistant's first look (`first_look_service.facts`) for the person it is for; routines and chat go through the MCP server. Work that writes shared data (sync, recurring records created when transactions land) has no viewer, and every account counts there: it builds the workspace's data, not a member's view of it.
- **Where it applies**: the definition lives in one place, and the sums go through it.
  - Balances and net worth: `_get_open_accounts` and `_balance_eligibility_filters` in `app/services/dashboard_service.py`, which the dashboard summary, the balance curve, the net worth report (`app/services/report_service.py`) and goals read.
  - Income, expenses, reports and budgets: `counts_as_user_pnl` in `app/services/_query_filters.py`. `counts_as_pnl` (the account's own ledger) is unchanged, so the account's page keeps its stats.
  - Forecast rows and recurring projections: `_get_forecast_transactions` and `_get_recurring_projections`; the cash flow forecast's starting balance and recurring rules (`app/services/cashflow_forecast_service.py`); patterns from `app/services/recurring_detector_service.py`.
  - Transaction list (`transaction_service.get_transactions`), search (`app/services/search_service.py`) and calendar (`app/services/transaction_calendar_service.py`).
- **What stays**: the account is listed with its balance and `tracking_only: true` (`account_service.serialize_account`). Assets, including the investments a connection brings, are separate from accounts and keep counting in net worth. A transfer between the two people's accounts stays a transfer, as before. The transaction list shows the account's rows when the request names the account (`account_id` or `account_ids`), which is how its own page reads them.
- **Setting it**: `PUT /api/accounts/{account_id}/view-preference` with `{"mode": "tracking_only"}` or `{"mode": null}` (app/services/account_view_preference_service.py). Any member may call it, a viewer included, because only their own numbers change. It is listed in the write-permission allowlist with that reason, and the route still refuses a workspace held from writes (ADR 0052, ADR 0059, ADR 0060). Access tokens reach it through the `accounts:write` scope.

## Consequences

- Every new query that sums money for a person, or lists transactions for them, has to go through the helpers above, or add `counts_for_viewer` itself. A query that reads `Transaction` or `Account` directly for a total, without them, counts the tracked account again.
- A new background job that reads money for one person has to run inside `viewing_as(workspace, user)`, or it counts the accounts that person only tracks. Jobs that write shared data stay without a viewer.
- Backups leave the table out (`EXCLUDED_WORKSPACE_TABLES` in `app/services/backup_service.py`), like other per-user preferences, because members are not backed up either. After a restore every account counts until marked again.
- A collection that includes the account does not bring it back into totals. In the transaction list, naming the account does bring its rows back.

## Enforced by

- `backend/tests/test_notifications.py` (`test_budget_alerts_leave_out_an_account_the_member_only_tracks`): each member's budget alert is read as that member.
- backend/tests/test_account_tracking_only.py: one member's totals, transaction list, search, forecast and the assets in net worth with the account tracked, against the other member's unchanged view; a viewer setting their own view; unknown accounts and modes refused; no filter when nobody is viewing.
- `backend/tests/test_write_permission_coverage.py` (allowlist entry), `backend/tests/test_workspace_boundary_schema.py` (the table carries `workspace_id`), and the API contract sweep (`backend/tests/api_contract/baseline.json`).

# F0006. Collections, not a per-member flag, give each person their own view

- Status: Accepted
- Date: 2026-12-14
- Origin: this fork (numbered on the fork's own line, like the `fork` migrations, so upstream's ADR numbers never collide with it)
- Supersedes: [F0001](F0001-a-member-can-only-track-an-account.md)

## Context

F0001 let each member mark accounts they only track: listed with their balance, left out of that member's totals everywhere. Two people sharing a workspace marked each other's accounts.

In use it fell short in two ways:

- **No way back to the whole.** The mark applies to every view, the workspace's "all accounts" included, so neither person can see the household's net worth any more. They want both: their own money, and the family's.
- **Only half of the money.** Accounts left the totals, but the investments a connection brings, as assets, did not. A person's net worth became their own cash plus everyone's investments, matching neither view.

Collections (issue #105) already are a switch between views: picked in the header, they filter the dashboard, accounts, assets, transactions, budgets and reports, accounts and wallets alike. F0005 gives goals one too.

## Decision

Each person's own view is a Collection. The per-member flag goes.

- **Removed**: the preferences table, its model and service, the route `PUT /api/accounts/{account_id}/view-preference`, the request-wide viewer scope that filtered sums by it, the account's `tracking_only` field, and the switch and badge on the accounts screen. Every account counts for every member, as before F0001.
- **Migration** `backend/alembic/versions/fork006_drop_account_view_preferences.py`, on the fork's line, drops the table and its rows. `fork002`, which made it, stays in the chain: an applied migration is never edited or removed (ADR 0010), and the database records which ones ran.
- **Kept**: `owner_name` ("Nubank (Ana)") still tells two people's accounts apart; the categories-by-month report (F0004) still reads every account.

## Consequences

- Each person keeps a Collection of their own accounts and wallets and switches between it and all accounts. An account or wallet added later counts in it only once added.
- The header's choice is kept per browser. On another device the view starts at all accounts.
- Screens that ignore the Collection show everyone's rows there: search, until it follows it; budget alerts and the assistant read the whole workspace. The dashboard's transaction list keeps only the collection's projected rows, as its posted rows, the Upcoming widget and the drill-down already did. The recurring page lists only the collection's records, sums only its accounts in the month summary (`GET /api/recurring-transactions/summary?account_ids=...`) and shows only their price changes.

## Enforced by

- `backend/scripts/check_migration_chain.py`: `fork006` continues the fork's line.
- `backend/tests/api_contract/baseline.json` no longer lists the route, so the contract sweep fails if it comes back unmapped.

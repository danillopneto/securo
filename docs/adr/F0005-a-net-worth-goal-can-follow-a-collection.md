# F0005. A net worth goal can follow a Collection

- Status: Accepted
- Date: 2026-12-14
- Origin: this fork (numbered on the fork's own line, like the `fork` migrations, so upstream's ADR numbers never collide with it)

## Context

Two people share one workspace and want to see everything of each other's accounts and investments, switching between a view of their own money and the family's. Collections (issue #105) are that switch: picked in the header, they filter the dashboard, accounts, assets, transactions, budgets and reports to their accounts and wallets.

Goals do not see the header's choice. A net worth goal ("net worth", or "net worth before debts") sums every account and wallet of the workspace, so neither person can have a goal for their own net worth, and a wallet that should stay out of the family's target cannot be left out.

The choice in the header lives in the browser, and a goal's amount is read on the server, by other members and on other devices. So the goal has to store which collection it follows.

## Decision

A net worth goal can name a collection of its workspace. It then sums only that collection's accounts and wallets, the same set the dashboard sums with the collection selected. With none, it sums the whole workspace, as before.

- **Storage**: `goals.collection_id`, nullable, `ON DELETE SET NULL`: deleting the collection puts the goal back on the whole workspace. Migration `backend/alembic/versions/fork005_goal_collection.py`, on the fork's line.
- **Which goals**: `net_worth` and `net_worth_gross` (`NET_WORTH_TRACKING_TYPES` in `app/schemas/goal.py`). Any other tracking type drops the collection when saved (`_clear_inactive_tracking_links` in `app/services/goal_service.py`).
- **Scope**: the collection must belong to the goal's workspace (ADR 0002), checked with the other linked targets in `_ensure_goal_link_scope`; another workspace's collection is refused as "Linked collection not found".
- **Current amount**: `_resolve_current_amount` reads the collection's members (`_collection_members`) and passes them to `_get_open_accounts` and `get_asset_values_at`. An empty list means nothing, not everything, as on the dashboard: a collection with accounts and no wallets sums no assets, and an empty collection sums zero.
- **History chart**: the goal is returned with `collection_name`, `collection_account_ids` and `collection_asset_group_ids`, and `frontend/src/lib/goal-history.ts` passes the members to the net worth report, which applies the same empty-list rule.
- **Form**: `frontend/src/pages/goals.tsx` offers the collection for the two net worth types; the empty choice reads "Whole workspace".

## Consequences

- A collection is a list of what it includes. An account or wallet added later counts in the goal only once it is added to the collection.
- Every member sees the same amount for a goal, whoever opens it: the goal follows its collection, not the viewer's header choice.

## Enforced by

- `backend/tests/test_goal_collection.py`: the goal sums only its collection, before debts too; an empty collection sums zero; other tracking types and an explicit `null` drop it; another workspace's collection is refused.
- `frontend/src/pages/goals-collection.test.tsx` and `frontend/src/lib/goal-history.test.ts`: the form saves the collection or none, the card names it, and the chart reads only its members.

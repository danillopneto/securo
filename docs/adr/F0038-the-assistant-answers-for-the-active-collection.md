# F0038. The assistant answers for the active collection

- Status: Accepted
- Date: 2026-12-24
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR 0014 (AI agents), ADR F0006 (each person's view is a Collection)

## Context

A collection selected at the top of the app narrows the dashboard, the reports and the transactions. The chat ignored it: the agents' tools always read every account, so the numbers in the chat differed from the ones on the screen behind it. Only the Transactions page passed its accounts along, as text the model could overlook.

## Decision

- **The chat sends the active collection** (`collection_id` in `POST /api/agents/{id}/chat`), and shows it above the message box.
- **The server narrows the tools, not the model.** The id travels in the call's token (claim `col_id`, built-in server only). `call_tool` loads the collection from the caller's workspace, and the tools read it through `account_filter` and `wallet_filter` in `backend/mcp_server/tools/_collection.py`.
- **Accounts, wallets or holdings named by id in a call win**, as an account picked on the Transactions page does.
- **Every answer says what it covers**: `collection.applied`. Budgets, goals, the cash flow forecast, detected subscriptions, the investment ledger and the global search have no such filter yet, so they answer for the whole workspace and say so.
- **A collection that is gone is refused**, never answered with every account.
- **Routines keep reading every account**: they run with no screen open.

## Consequences

- A new tool that reads accounts must be listed in `FOLLOWS_COLLECTION` or `WHOLE_WORKSPACE`; a test fails otherwise.
- Changing the collection mid-conversation leaves earlier answers covering the previous one. The model is told to ask again.
- This narrows a view; it is not an access rule. The collection's owner still reaches every account in the workspace.

## Enforced by

`backend/tests/test_agents_collection.py` and `frontend/src/components/global-chat-panel.test.tsx`.

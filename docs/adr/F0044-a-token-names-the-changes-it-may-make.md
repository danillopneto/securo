# F0044. A token names the changes it may make

- Status: Accepted
- Date: 2026-12-28
- Origin: this fork (on the fork's own line, like F0001)
- Changes: ADR F0037, for tokens that can change data

## Context

A token for an outside AI app either only read or could make every change a tool makes, deleting rules and budgets included. An app that should only categorize and send receipts had to be trusted with all of it: the list of tools the app itself keeps is the app's promise, not a limit.

## Decision

- **A token that can change data can name the tools it may use.** `POST /api/agents/mcp-tokens` takes `change_tools` with `read_only` false; the names travel signed in the token, in the claim `chg`. Every tool that only reads stays available.
- **The server enforces it.** The other proposal tools are neither listed nor run, previews included, whatever the person's role. The role, a suspended workspace and the module of a tool keep limiting as before.
- **The panel always sends names, and starts with none checked.** `GET /api/agents/mcp-tokens/change-tools` lists what the workspace offers. A change added to Securo later is never in a token that exists already.
- **Without the claim nothing changes**: older tokens, and scripts that leave `change_tools` out, still get every tool. A claim that can't be read is refused, never taken as no limit.

## Consequences

- To change the list, a person creates another token. The previous one works until it expires, or until `AGENTS_MCP_JWT_SECRET` changes, which ends all of them.
- Within its tools the app can still apply a change without asking: the limit bounds the damage, it is not a confirmation.
- The names of the tools are now part of what a token means: one that is renamed is lost to the tokens that had it.
- The list of a limited token is answered as private, so no cache shares it.

## Enforced by

`backend/tests/test_mcp_token_scoping.py`, `backend/tests/test_mcp_server_protocol_2026.py`, `backend/tests/test_agents_api.py` and `frontend/src/components/agents/mcp-external-panel.test.tsx`.

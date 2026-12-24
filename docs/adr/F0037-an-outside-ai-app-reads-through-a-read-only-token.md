# F0037. An outside AI app reads through a read-only token

- Status: Accepted
- Date: 2026-12-24
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR 0004 (optional capabilities), ADR 0014 (AI agents)

## Context

Securo's MCP server takes tokens a person creates for an AI app outside it. Such a token could also change data: the proposal tools write when called with `apply`, and only the tool's description asks the model to wait for the person's yes. On the VM the server answered on the machine itself alone, so a phone could not use it. Publishing it on the internet makes a leaked token, or a model that skips the question, cost more.

## Decision

- **A token only reads unless changes are asked for.** `POST /api/agents/mcp-tokens` takes `read_only`, true when left out; the panel has a switch, off, to allow changes. The token carries the claim `ro`.
- **The server enforces it, not the model.** A read-only token is not offered the proposal tools (`list_tools` in `backend/mcp_server/registry.py`), and `call_tool` refuses them before they run, previews included, whatever the person's role.
- **Tokens created before keep working as they did**: without the claim, they can change data until they expire.
- **Publishing is one setting, off by default.** With `AGENTS_EXTERNAL_MCP_URL` set, Caddy (`deploy/oracle/Caddyfile`) sends `/mcp`, and only that path, to the MCP server. Port 8765 stays closed.

## Consequences

- A script that creates tokens and needs to change data must now send `read_only: false`.
- Tokens are not stored, so one can't be revoked alone: changing `AGENTS_MCP_JWT_SECRET` ends all of them. A read-only token still reads everything in its workspace until it expires.
- Apps that only sign in with OAuth (ChatGPT, Gemini) are not covered.

## Enforced by

`backend/tests/test_mcp_token_scoping.py` (every proposal tool refused, the listing, older tokens), `backend/tests/test_mcp_server_main.py`, `backend/tests/test_agents_api.py` and `frontend/src/components/agents/mcp-external-panel.test.tsx`. No test covers the Caddyfile.

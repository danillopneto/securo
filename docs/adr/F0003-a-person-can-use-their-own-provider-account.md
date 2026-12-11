# F0003. A person can use their own provider account, in every workspace

- Status: Accepted
- Date: 2026-12-11
- Origin: this fork (numbered on the fork's own line, like the `fork` migrations, so upstream's ADR numbers never collide with it). Extends [0058](0058-workspace-provider-credentials.md).

## Context

Two people share one workspace so they can see their money together, and each marks the other's accounts as ones they only track ([F0001](F0001-a-member-can-only-track-an-account.md)). Each of them connects their own banks through Pluggy.

[0058](0058-workspace-provider-credentials.md) gives a workspace one Pluggy client, so both people's connections land in it. Pluggy's free plan only lets a client reach its owner's own banks: the second person can't connect theirs under the first person's client, and the reverse. With a workspace each they have their own client, but no view of both, because the workspace is the data boundary ([0002](0002-workspace-is-the-data-boundary.md)).

## Decision

A person can save their own values for a provider listed in `WORKSPACE_PROVIDERS` (only Pluggy). The connections they make, in any workspace, live under them.

- **Storage**: `user_provider_credentials` (`backend/app/models/user_provider_credential.py`), one row per person and field, encrypted like the instance and workspace values and never returned. It has no `workspace_id`: it belongs to the person, like their LLM keys, and is listed with them in `backend/tests/test_workspace_boundary_schema.py`. Row security has no policy for it; every read filters by `user_id`. Migration `backend/alembic/versions/fork004_user_provider_credentials.py`, on the fork's line.
- **Resolution**: `resolve_settings(session, workspace_id, user_id)` in `backend/app/services/provider_settings.py` lays the instance settings, then the workspace's values, then the person's. The person is whoever a connection's account belongs to:
  - for a new connection, the person connecting: the connect token, the institutions list, the OAuth URL, the callback, and the connection picker (`GET /api/connections/providers`), which shows Pluggy to someone with their own client even where the workspace has none;
  - for an existing connection, its `user_id`, whoever acts on it: `resolve_for_connection` for sync, holdings and trades, reauthorization, the reconnect token, a reconnecting callback, and the Pluggy webhook's status refresh. A member who reconnects someone else's connection reopens it under that person's client.
- **No fallback from an unreadable value**: like a workspace's, a saved value that can't be decrypted makes the provider unavailable for that person's connections. It never falls back to the workspace's or the instance's account.
- **Changes that would strand connections are refused** with `409 provider_account_change`, under the same per-provider lock (`lock_provider_accounts`):
  - a person given a client other than the one their connections live under, in any workspace;
  - a person's values removed while their connections would move to a workspace's different client.
  A new secret for the same client is allowed, and so is replacing a value that can't be read.
  The checks of 0058 leave out the connections of people with their own client: those don't move when a workspace's or the instance's account changes, so they don't hold it either.
- **Checked before they are saved**: `verify_account` builds the provider with the submitted values and asks it whether it accepts them (Pluggy: its `/auth`, through `PluggyProvider.verify_credentials`), before the lock is taken. A pair it refuses answers `400 provider_credentials_rejected`; a provider that can't be asked answers `502 provider_unreachable`. Either way nothing is saved, and a working pair stays in place. Without the check a mistyped secret was saved and only failed when the person connected a bank. This calls Pluggy when someone saves their own client, before any connection exists: the same destination as [0016](0016-outbound-calls-and-no-telemetry.md)'s Pluggy row, on an explicit action of the person, and only for a provider they chose.
- **The person sets them**: `GET`, `PUT` and `DELETE /api/users/me/provider-credentials[/{provider}]` (`backend/app/api/provider_credentials.py`), about the caller alone, with no workspace. They are in the write-permission allowlist with that reason, closed to access tokens (not mapped in `backend/app/core/access_token_scopes.py`), and refused on a managed instance ([0045](0045-managed-instance.md)), where the operator sets the providers up. The app opens them from the account menu (`frontend/src/components/my-provider-credentials-dialog.tsx`).
- **Instance key**: a new instance key re-encrypts the table with the other saved credentials (`backend/app/core/instance_secrets.py`, [0020](0020-instance-secrets-in-the-database.md)). Workspace backups don't hold it, as they don't hold users.

## Consequences

- Two people can share one workspace and keep their banks under their own Pluggy clients, so F0001's consolidated view works on Pluggy's free plan.
- A connection's account follows its `user_id`. Anything that builds a provider for an existing connection has to go through `resolve_for_connection`, or it uses the workspace's client, under which the item doesn't exist.
- A person who connected under a workspace's client before saving their own can only save that same client. To move to another one they delete those connections first.
- Pluggy's webhook still serves the instance client only (0058), so connections under a person's own client sync on the schedule.
- Removing a person deletes their values with their other personal rows (`PERSONAL_TABLES` in `backend/app/services/user_removal_service.py`), even when their row stays behind as an author. Connections they made in a workspace that is kept then resolve to the workspace's client, where their items don't exist, so they stop syncing until someone reconnects the banks.

## Enforced by

- `backend/tests/test_user_provider_credentials.py`:
  - each person's connections in one shared workspace on their own client, through every path above, whoever acts;
  - the picker;
  - no fallback from an unreadable value;
  - every refused change, the allowed rotation and the recovery;
  - workspace and instance changes no longer held by connections on a person's client;
  - a pair Pluggy refuses, or a Pluggy that can't be asked, saves nothing and never echoes the secret;
  - routes that never return a value, refuse invalid input without echoing it, and are refused on a managed instance and without a session.
- `backend/tests/test_instance_secrets.py`: the re-encryption.
- `backend/tests/test_delete_user_keeps_workspace_data_postgres.py`: the values go with a removed person, and the table is classified as personal.
- `backend/tests/test_workspace_boundary_schema.py`, `backend/tests/test_write_permission_coverage.py`, and the API contract sweep (`backend/tests/api_contract/baseline.json`).
- `frontend/src/components/my-provider-credentials-dialog.test.tsx`: setting, the account-change, refused and unreachable errors, and the weak-key state in the dialog.

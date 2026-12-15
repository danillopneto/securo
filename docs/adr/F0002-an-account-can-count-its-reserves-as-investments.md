# F0002. An account can count its reserved balances as investments

- Status: Accepted
- Date: 2026-12-10
- Origin: this fork (on the fork's own line, like F0001)
- Amends: ADR 0022, for the accounts that opt in

## Context

ADR 0022 shows a provider's reserved balances (Mercado Pago cofrinhos) under their account and keeps them out of every total. Pluggy does not say whether a reserve is already inside the account's balance, and a reserve can be a judicial hold or a scheduled Pix, so no rule could tell investments apart.

For some accounts the person knows. A Mercado Pago account can report a balance of zero while its cofrinhos and CDBs hold all of its money. Kept display-only, that money counts nowhere and net worth is short by all of it.

## Decision

A writer can mark one account's reserves as investments. The decision stays with the person, account by account. Nothing is inferred from the provider.

- **Storage**: `accounts.reserves_as_investments`, off by default. Migration `backend/alembic/versions/fork003_reserves_as_investments.py`, on the fork's line. It is a workspace setting, not a per-member one like F0001: it says what the account's reserves are, and that is the same for everyone.
- **How they count**: they count as assets, not in the account's balance. `app/services/reserved_investment_service.py` mirrors each stored reserve as an asset (`source = "reserved_balance"`, `type = "investment"`, the account's `connection_id`) in a wallet keyed by the account, named after it on creation. Each sync records one value per day, and the asset's currency is the reserve's. Net worth, the dashboard, reports, collections and Performance then read them like any synced holding. The account's balance keeps the meaning ADR 0022 gives it.
- **Following the reserves**: `connection_service._sync_reserved_balances` stores the reserves as before, then calls `reserved_investment_service.mirror` when the account opts in. The assets are built from the stored rows, never from the payload. An incomplete read keeps the stored rows (ADR 0022), so it keeps the assets too. A reserve gone from a complete read archives its asset with a sale date, like a redeemed holding, and one that comes back is held again. An empty reserve gets no asset until it holds money.
- **Kept apart from the holdings sync**: the source is not a provider's name, so `_sync_holdings` (which reads its own provider's source) never archives, adopts or re-buckets these assets. `holding_trade_import_status` leaves them out, since they have no trades.
- **Setting it**: `PUT /api/accounts/{account_id}/reserves-as-investments` with `{"enabled": true|false}`. It takes `current_writable_workspace` and refuses a manual account (400), which has no reserves. Turning it off deletes the mirrored assets, their values and their wallet: the reserves were not investments after all. The switch sits in the reserved balances panel of the account page (`frontend/src/components/account-reserves-investments-field.tsx`). Access tokens reach it through the `accounts` scope.
- **Beside the connection's switch**: upstream later added `reserves_as_assets`, a switch for a whole connection (ADR 0093). Both stay, and this account setting wins: `connection_service._sync_reserve_assets` treats the reserves of an account that opts in here as gone, on every sync and as soon as either switch is saved, so they never count twice.

## Consequences

- Before the setting was turned on, net worth had no history for these reserves. It starts on the day the setting goes on, and grows one value per sync.
- Hiding the reserves from someone's view takes a collection without the wallet (ADR F0006).
- Disconnecting the connection archives these assets with the others (`connection_id`), and reconnecting brings them back.
- Turning the setting off loses the values recorded while it was on. Turning it on again starts over from that day.

## Enforced by

- `backend/tests/test_reserves_as_investments.py`: off by default; on mirrors each reserve into net worth in one wallet; a sync moves the values and archives a reserve that is gone; an incomplete read keeps the assets; an account that does not opt in is left alone; off removes the assets and the wallet; empty reserves get no asset; a manual account is refused, an unknown one not found, a viewer forbidden; no trade import is asked for.
  Also there: with the connection's switch on as well, each reserve counts once.
- `frontend/src/components/account-reserves-investments-field.test.tsx` and `frontend/src/pages/account-detail-reserved-balances.test.tsx`: the switch, its failure and a viewer's read-only view.
- `backend/tests/api_contract/baseline.json` and `backend/tests/test_write_permission_coverage.py`.

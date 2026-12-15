# F0008. Reserves count through the connection's switch, not an account setting

- Status: Accepted
- Date: 2026-12-15
- Origin: this fork (numbered on the fork's own line, like the `fork` migrations)
- Supersedes: [F0002](F0002-an-account-can-count-its-reserves-as-investments.md)

## Context

F0002 let an account count its reserved balances (Mercado Pago cofrinhos) as investments. Upstream then added the same thing as a switch of the whole connection, `reserves_as_assets` ([0093](0093-reserved-balances-as-assets.md)). With both, a person has two switches for one thing, and turning on both counts the money twice.

Upstream's covers what this fork needs and does more: turning it off archives the assets instead of deleting their history, a deposit is money moved in and never return, and the assets follow an account that another connection takes over. It also needs no upkeep here.

## Decision

Only the connection's switch stays.

- **Removed**: `accounts.reserves_as_investments`, its service, the route `PUT /api/accounts/{account_id}/reserves-as-investments` and the switch on the account page.
- **Migration** `backend/alembic/versions/fork007_reserves_follow_connection_switch.py`, on the fork's line, moves the data. A connection with an account that opted in gets its switch on. Each mirrored asset whose reserve is still stored takes the key the sync looks for and keeps its values. One whose reserve is gone stays as a manual asset, archived as it was. The wallets become the user's own, so collections keep them and the sync leaves their assets there.
- **An archived reserve** takes no automatic sale date in `asset_service.update_asset`, unlike this fork's other synced holdings: ADR 0093 decides there.

## Consequences

- The switch is per connection: one with two accounts counts both accounts' reserves, or neither.
- A reserve that appears later goes to the connection's wallet, not the account's old one. A collection needs that wallet too, or the asset moved, to count it.
- The migration does not undo: a downgrade brings the column back, off, and the assets stay with the connection.

## Enforced by

- `backend/tests/test_reserves_migration.py`: the switch, the keys (against the sync's own), the values, the wallets and the gone reserves.
- `backend/tests/test_reserve_assets.py`: upstream's behavior.

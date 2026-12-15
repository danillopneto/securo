# F0010. A synced holding's type and average price can be corrected

- Status: Accepted
- Date: 2026-12-15
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: [0081](0081-synced-holdings-priced-by-a-market-ticker.md) (this amends its types and its read-only row), [F0009](F0009-a-stock-market-page-over-the-same-holdings.md)

## Context

A holding synced from a bank is read-only, so nothing typed by hand contradicts the position the bank reports. Two facts suffer from that. Pluggy rarely sends the purchase history of exchange-traded holdings, nor their cost, so most have no average price and no profit. And its type can be wrong: an ETF or a FII reported as a share. The app also stored FIIs as `fund` and BDRs as `stock`, losing a distinction people sort their portfolio by.

## Decision

- **Two more types**, `reit` (FII in Portuguese) and `bdr`, next to `stock`, `etf`, `fund` and `crypto`. Pluggy's `REAL_ESTATE_FUND` and `BDR` subtypes map to them. Migration `backend/alembic/versions/fork008_entered_average_price.py` renames the holdings Pluggy already reported that way.
- **The type is one field**, `assets.type`, edited on the assets page for synced holdings too. The sync already replaced only the generic `investment`, so a corrected type stays.
- **The typed average price has its own column**, `assets.entered_average_price`, apart from the ledger's `average_price`. No purchase or date is invented, no sync writes it, and code that reads `average_price` as "this holding has a ledger" stays right.
- **Cost is the typed price times today's units**, worked out when read (`held_cost` in `backend/app/services/asset_service.py`), so it follows the quantity the bank reports. Both the assets page and the stock market page use it. Only the assets page, where it is edited, marks the price as typed.
- **A purchase history always wins.** While one exists, the typed price is not read and can't be changed.
- **Where it is accepted**: holdings of a connection, valued at market price, without a ledger. Any other holding already has a place for its cost. `PATCH /api/assets/{asset_id}` refuses the rest with 422.

## Consequences

- After buying more, or after a split, the typed price is stale until the person updates it. The dialog says so for purchases.
- Performance and the invested line read recorded trades, so a typed price does not reach them: there is no date to place it on.
- An older app does not know the two types; the downgrade turns them back into `fund` and `stock`.

## Enforced by

- `backend/tests/test_entered_average_price.py`: cost and profit on both pages, the sync keeping price and type, the history winning, what is refused, the viewer, the migration's renames.
- `backend/tests/test_synced_holding_ticker.py`: the types Pluggy's subtypes map to.
- `frontend/src/components/synced-holding-dialog.test.tsx`, `frontend/src/pages/stock-market.test.tsx`, `frontend/src/pages/assets-row-actions.test.tsx`.

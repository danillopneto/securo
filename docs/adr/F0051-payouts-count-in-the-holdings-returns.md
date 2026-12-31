# F0051. Payouts count in the holdings' returns

- Status: Accepted
- Date: 2026-12-29
- Origin: this fork (on the fork's own line, like F0001)
- Changed by: [F0061](F0061-a-payout-counts-in-the-holding-whose-units-it-paid.md) (which payouts count)
- Changed by: [F0064](F0064-a-credit-linked-by-hand-wins-over-its-payout.md) (a credit linked by hand)
- Relates to: ADR F0012 (payouts), ADR F0014 (profit with payouts), ADR 0094 and ADR 0100 (upstream's payouts on a holding, and how returns count them)

## Context

Two records of the same money exist. The fork's payouts page (`payouts`) holds what statements say was paid, back to 2019, for assets registered here or not. Upstream later added payouts on a holding (`asset_incomes`), typed in or linked to a bank credit, and its performance, yield on cost and Income tab read only those. With statements imported and nothing in the second table, returns left out every payout already known.

## Decision

The payouts page stays the record. From it, `backend/app/services/payout_income_service.py` writes rows in `asset_incomes`, one per payout and holding, marked with `payout_id`. No reader of `asset_incomes` changes.

- **Which payouts**: those of shares, REITs and ETFs that find a registered asset, by the asset the person picked or by owner and code, as on the payouts page. Fixed income stays out: its interest can already be in what a redemption brought. A fraction sold at auction is a sale, not income.
- **Not before the holding**: a payout from before the first trade recorded here (or the purchase date, with no trades) stays out. It was paid by a position whose cost the app does not know, and would read as profit from nothing. With neither recorded, it counts. So does one for an asset picked by hand.
- **One ticker at two brokers**: each gets its part by the units it had on the payment day, in whole cents. Paid after both were sold, it goes to the one sold last. This is finer than F0014, which uses today's units.
- **Money taken back**: `asset_incomes` holds no negative amount, so a negative payout is taken off the one it undoes, else off the newest before it.
- **Never twice**: when the holding already has the same money within five days, typed in there or linked to a credit, that one stays and none is written.
- **They follow**: each change on the payouts page rewrites them in the same transaction. A task at startup and every hour covers what else moves them (a sync, a trade, a renamed asset). Only differences are written.
- **Changed in one place**: a row with `payout_id` cannot be edited or deleted on the holding, which links to the payouts page. It does not keep a holding alive when the import that made it is undone.

## Consequences

- Past returns change once, when the first run writes the rows.
- The two pages show different totals, as the Income tab only has registered holdings. The tab says so and links to the other.
- A change made outside the payouts page can take up to an hour to show.
- A payout counts on its payment day. The ex-date is not known here, so the return dips between the two.
- Undoing it is deleting the rows with `payout_id`; nothing else is stored.

## Enforced by

- `backend/tests/test_payout_incomes.py`
- `frontend/src/components/asset-income.test.tsx`, `frontend/src/components/asset-income-tab.test.tsx`

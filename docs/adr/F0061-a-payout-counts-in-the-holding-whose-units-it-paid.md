# F0061. A payout counts in the holding whose units it paid

- Status: Accepted
- Date: 2026-12-30
- Origin: this fork (on the fork's own line, like F0001)
- Changes: [F0013](F0013-what-each-holding-pays.md) (Received and its cards), [F0014](F0014-profit-counts-payouts-beside-the-plain-one.md) (which payouts), [F0051](F0051-payouts-count-in-the-holdings-returns.md) (which payouts)

## Context

The payouts page's By asset tab and the adjusted profit added up everything a ticker ever paid the person. The Assets page counted only from the first purchase recorded. So the same holding showed two totals, and one of them had the payouts of a position sold years before next to today's units and cost.

The date alone is not enough either: a unit left at another broker is paid on the same days. Comparing the broker's name fails too, since a holding moved to another broker is the same holding under a new name. On the real data that motivated this, it would have dropped dozens of payouts.

## Decision

One rule for every screen that adds up a holding, `place` in `backend/app/services/payout_holdings.py`. It covers shares, REITs and ETFs:

- **From the first purchase recorded** (or the purchase date, with no trades), as F0051 already did.
- **By units.** B3's statement says how many units each broker paid for. The brokers of one payment (same day and amount per unit) belong to the holding when their units, alone or added up, are what the ledger had on some day of the 60 before it, or else on any earlier day. The ex-date is not known, hence the days.
- **A broker that no such sum needs is out**: those units are kept apart.
- **Unsure is asked.** When the units match nothing the ledger had, or match in more than one way, the payouts page asks. Until the answer the payout is in no holding's total. The answer is kept in `payouts.review`, with no new column.
- **More units than the ledger ever had** count: the ledger misses a purchase, as it does for a synced holding whose trades came from a file.
- **What can't be checked counts**: no units in the source (typed by hand, Inter US, a bank credit) or no trades here. A payout typed for one asset is that asset's.
- **Titles and funds are as before**: found by code, at any date.

**The history has every payout**, whatever this rule says. The two cards on the By asset tab now add up its rows, so they no longer include closed positions.

## Consequences

- The Assets page, the By asset tab, the stock market page and the investments report show the same total for a holding.
- Two wallets with one ticker are still one row on the By asset tab, which counts a payout whole when any open one got a part.
- The payouts page filters by wallet with this rule: a payout is in the wallets of the holdings it counts in, or in "No wallet". Over all time, a wallet's payouts add up to what the stock market page shows for it. Like the row above, a payout two wallets share is whole in each.
- One ticker at two brokers is split by the units of the payment day, not today's, on every page.
- A bank credit from units kept apart counts until the statement replaces it.
- An answer can only be changed through the API.

## Enforced by

- `backend/tests/test_payout_holdings.py`
- `frontend/src/pages/payouts.test.tsx`, `frontend/src/components/payout-assets.test.tsx`

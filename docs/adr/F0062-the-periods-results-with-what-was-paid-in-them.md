# F0062. The periods' results with what was paid in them

- Status: Accepted
- Date: 2026-12-31
- Origin: this fork (on the fork's own line, like F0001)
- Changes: [F0029](F0029-the-weeks-months-and-years-result-on-the-stock-market-page.md) (payouts are not in the result)
- Relates to: [F0014](F0014-profit-counts-payouts-beside-the-plain-one.md) (profit with payouts), [F0061](F0061-a-payout-counts-in-the-holding-whose-units-it-paid.md) (which payouts are a holding's)

## Context

The week's, month's and year's cards on the stock market page follow the price only. A price drops by about what is paid when a holding goes ex, so the cards showed the drop and not the money received. With real estate funds, which pay every month, the year read much worse than it was.

## Decision

- **A second line on the card**, under the price result, which stays as it was: what the holdings paid in the period, then the result with it and its percentage. It has the payouts page's icon instead of a word, so it fits one line with four cards side by side, and a hint says it in full.
- **Only where something was paid.** The week with no payout has no line, and today's card never has one.
- **A payout counts on the day it was paid**, after tax, at that day's exchange rate, in the holding F0061 places it in. One dated after today waits.
- **The same holdings on both sides**: one left out of the result for want of a starting price has its payouts left out too. The percentage is against the same starting value.
- **An unknown amount is not guessed**: with a payout in the period that has no stored exchange rate, the card has no second line.

## Consequences

- The ex-date is not recorded, so the drop and the payment can fall in different periods. It matters little over a year and can matter in a week.
- Units sold in the period are not in the price result, while what they paid before the sale is in the payouts of a holding still open.

## Enforced by

- `backend/tests/test_payout_totals.py`: the edges of each period, a payout not paid yet and a missing rate.
- `frontend/src/lib/stock-market.test.ts`, `frontend/src/pages/stock-market.test.tsx`.

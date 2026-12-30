# F0014. Profit with payouts stands beside the plain profit

- Status: Accepted
- Date: 2026-12-16
- Origin: this fork (on the fork's own line, like F0001)
- Changed by: [F0061](F0061-a-payout-counts-in-the-holding-whose-units-it-paid.md) (which payouts count)
- Relates to: ADR F0009 (the stock market page), ADR F0011 (the investments report), ADR F0012 (payouts), ADR F0013 (what each holding pays)

## Context

Profit on the stock market page and on the investments report is value minus cost. A fund that pays every month and whose price fell reads as a loss there, even when what it paid covers the fall. Payouts have the missing part, but their own page has no cost or value beside it, and a profit shown there explained nothing (F0013).

## Decision

Both pages show what each holding paid, and the profit with it. The plain profit stays as it was.

- **Stock market table**: an "Adjusted profit" column after the profit, with its percentage of the cost and the payouts in it on the lines below. It is empty for a holding that paid nothing, where it would repeat the profit. It sorts and has a total. The plain profit's percentage moved under its amount, so the table stays narrow enough for a desktop screen. Under the average price, the price column shows it adjusted: less what the holding paid per unit held today. That line is there only when something was paid, and below zero it means the cost has been paid back.
- **Charts, on both pages**: the profit bars get a choice, "Profit" or "Adjusted profit". It is there only when something was recorded. It opens on the plain profit.
- **Which payouts**: every one recorded for the holding's owner and code, as on the payouts page, plus those typed for that very asset. One ticker at two brokers is split by units, since a statement does not say which broker paid; if the units are not all known, evenly.
- **Currencies**: a payout is converted at the stored rate of its day, as on the payouts page. Cost and value keep today's rate. With no rate, the amount is unknown, not zero.
- **Where**: `add_payouts` in `backend/app/services/payout_totals_service.py` fills the rows, called by the two routes and not by the services, so what else reads those services does not pay for it. No new outbound call and no new table.

## Consequences

- What a larger or earlier position of the same asset paid is included, while the gain or loss of the units sold is not. For someone who sold most of a holding, the adjusted profit reads high and the adjusted price low. The column's hint says so.
- Interest on taxed titles is before tax, as B3 gives it (F0012).
- It is as complete as the statements imported.
- "To break even" still compares the price with the cost alone.
- Price to book value was tried next and left out: the CVM's monthly file has one ISIN under two funds, and Yahoo's book value is wrong for some share classes and receipts.

## Enforced by

- `backend/tests/test_payout_totals.py`: both pages, two brokers, a sold position, currencies, another person and another workspace.
- `frontend/src/lib/stock-market.test.ts`, `frontend/src/lib/stock-charts.test.ts`, `frontend/src/pages/stock-market.test.tsx`, `frontend/src/components/reports/InvestmentsReport.test.tsx`.

# F0073. The Today column is of today alone

- Status: Accepted
- Date: 2027-01-01
- Origin: this fork (on the fork's own line, like F0001)
- Changes: [F0066](F0066-the-days-result-is-of-one-session.md) (what the table shows on a day with no trading), [F0065](F0065-the-stock-market-page-says-when-an-exchange-is-closed.md) (the exchange's days now decide a column too)

## Context

The table's Today column showed the latest session. On a holiday in both markets, New York's holdings kept the move of the day before under the title "Today", while B3's, whose last session was older, showed 0%.

## Decision

- **Closed today is 0% and says so**: a holding whose exchange has no trading today shows a grey 0.00% with "closed" under it, in place of the amount.
- **Before today's first price, a holding on an open exchange is at 0%**, without the word. A price from today always counts, whatever the calendar says.
- **The column's total follows the column**: it is zero with every exchange closed.
- **The last session stays within reach**: the card on top keeps its result, with its date, and so does the chart in each expanded row.
- **Holdings at 0% keep the order of their last session** when the table is sorted by this column, as it opens.
- **A holding on an exchange whose days are not known** keeps its last session.

## Consequences

- With both exchanges closed, the card and the column's total differ. The card's title has the session's date.
- The day's charts, the market tab and the assistant still follow F0066.

## Enforced by

- `frontend/src/lib/stock-market.test.ts`, `frontend/src/pages/stock-market.test.tsx`.

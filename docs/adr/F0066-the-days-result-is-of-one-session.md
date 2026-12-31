# F0066. The day's result is of one session

- Status: Accepted
- Date: 2026-12-31
- Origin: this fork (on the fork's own line, like F0001)
- Changes: [F0020](F0020-todays-result-and-the-dollar-on-the-stock-market-page.md) (what today's result adds up), [F0065](F0065-the-stock-market-page-says-when-an-exchange-is-closed.md) (its consequence on that result)
- Relates to: [F0040](F0040-the-assistant-reads-the-investment-pages-already-totalled.md) (the assistant's totals)

## Context

Today's result added each holding's move in its own last session. With B3 closed and New York open, or in the time between one opening and the other, that is yesterday's move of some holdings plus today's of others, under the title "Today's result".

## Decision

- **Only the latest session counts**: the holdings whose last price has the latest date among those on screen. The dates of the quotes decide, not the exchange calendar, so it also holds between the two openings and for a holding that did not trade.
- **It holds everywhere the day is added up**: the card, the table's total row, the day's contribution chart, and the assistant's result and comparison with the indices.
- **What is left out is said**: the card counts the holdings outside the session. The hint on the card and the column says the total is of the latest session.
- **Each holding's row keeps its own last move**, and the week, month and year count every holding as before.

## Consequences

- With B3 open and New York not yet, the result is of B3's holdings alone, and grows when New York opens.
- With both closed after different last days, the result is of the later one, which the card names.
- With the filters on the closed exchange only, the result is of its last session, dated.
- The rows no longer always add up to the total row.

## Enforced by

- `frontend/src/lib/stock-market.test.ts`, `frontend/src/lib/stock-charts.test.ts`, `frontend/src/pages/stock-market.test.tsx`.
- `backend/tests/test_agents_investment_tools.py`.

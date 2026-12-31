# F0066. The day's result is of one session

- Status: Accepted
- Date: 2026-12-31
- Origin: this fork (on the fork's own line, like F0001)
- Changes: [F0020](F0020-todays-result-and-the-dollar-on-the-stock-market-page.md) (what today's result adds up), [F0065](F0065-the-stock-market-page-says-when-an-exchange-is-closed.md) (its consequence on that result)
- Relates to: [F0040](F0040-the-assistant-reads-the-investment-pages-already-totalled.md) (the assistant's totals)

## Context

Today's result added each holding's move in its own last session. With B3 closed and New York open, or in the time between one opening and the other, that is yesterday's move of some holdings plus today's of others, under the title "Today's result".

## Decision

- **Only the latest session counts**: the holdings whose last price has the latest date among the workspace's. The dates of the quotes decide, not the exchange calendar, so it also holds between the two openings and for a holding that did not trade.
- **A holding outside it has not moved today**: its row shows 0%, and `outside_session` marks it. It is decided once, on the server, so a row does not change with the filters.
- **It holds everywhere the day is added up**: the card, the table's total row, the day's contribution and index charts, and the assistant's tool. The percentage is of the holdings that traded, not of the whole portfolio.
- **The indices of the market tab follow it too**, among themselves: one that did not trade in their latest session shows 0% and is compared with nothing. The rates do not, as bitcoin trades every day and would leave every index at 0% on a weekend. B3 dates the IFIX by when it is asked, so its day is that of B3's own points, or the last session by the calendar.
- **What is left out is said**: the card counts the holdings outside the session. The hint on the card and the column says what a 0% there means.
- **The week, month and year** count every holding as before.

## Consequences

- With B3 open and New York not yet, New York's holdings show 0% and the result is of B3's alone, until New York opens.
- When neither has traded since the same day, as on a weekend, that day's moves are still shown, dated on the card.
- With both closed after different last days, the moves are of the later one.

## Enforced by

- `frontend/src/lib/stock-market.test.ts`, `frontend/src/lib/stock-charts.test.ts`, `frontend/src/lib/market-watch.test.ts`, `frontend/src/pages/stock-market.test.tsx`.
- `backend/tests/test_stock_market.py`, `backend/tests/test_market_watch.py`, `backend/tests/test_agents_investment_tools.py`.

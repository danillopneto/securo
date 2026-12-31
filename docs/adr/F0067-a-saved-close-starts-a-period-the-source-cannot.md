# F0067. A saved close starts a period the source cannot

- Status: Accepted
- Date: 2026-12-31
- Origin: this fork (on the fork's own line, like F0001)
- Changes: [F0029](F0029-the-weeks-months-and-years-result-on-the-stock-market-page.md) (the daily prices already stored were not used)
- Relates to: ADR 0080 (filling in a holding's days from market closes)

## Context

The week's, month's and year's results count from the source's last close before the period. For one ETF, Yahoo Finance repeats a frozen price with no volume until the first days of 2026, so F0029 leaves it out of the whole year. The holding's days had since been filled in with market closes, the last one of 2025 included, and the page did not read them.

## Decision

- **When the source has no close before a period, the one saved for the holding is used**: the latest in the 10 days before the period begins. The source's own always wins.
- **Only closes filled in from a market** (source `history`). F0029's reason for not using stored prices holds for the refreshed ones, which can be from before the market closed.
- **Not across a split**: saved prices are as quoted that day, so with a split since, there is none.

## Consequences

- No new outbound call, and one small query only for a period the source has no start for.
- A holding whose days were never filled in stays out, and the card still says how many are.

## Enforced by

- `backend/tests/test_stock_market.py`.

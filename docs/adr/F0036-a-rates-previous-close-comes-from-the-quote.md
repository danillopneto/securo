# F0036. An exchange rate's previous close comes from the quote

- Status: Accepted
- Date: 2026-12-24
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR F0021 (indices and currencies), ADR F0034 (closes missing from Yahoo's daily bars)

## Context

The market tab measured a currency's day from Yahoo's daily bar of the day before. For an exchange rate that bar, once its day is over, holds about the price the day began with. On 2026-12-24 the dollar's bar of the 23rd said 5.6582 while the rate ended that day at 5.6463, the close Yahoo's own page uses. "Today" therefore counted nearly two days, and the dollar, the euro and the pound showed a fall on a morning they had risen. Indices, shares and bitcoin have correct bars.

## Decision

- **The close before a rate's day is the quote's** (`backend/app/providers/market_gaps.py`), for every symbol ending in `=X`. It is asked once a day per rate and kept, as in ADR F0034.
- **Once the day is over in London**, when Yahoo's day of a rate ends, and until the next has a price, the price comes from the quote too.
- **Without an answer no change is shown**, rather than a wrong one.

## Consequences

- One more request a day per currency, and one every 15 minutes at most while no new day has a price, as on weekends, only while the page is in use.
- The year's change still starts from the bar of the last day of the year before. For 2025 it is within 0.3% of the rate that day ended at.
- The charts over longer periods still draw Yahoo's daily bars.

## Enforced by

`backend/tests/test_market_gaps.py`.

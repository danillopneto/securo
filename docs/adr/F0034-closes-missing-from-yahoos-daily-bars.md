# F0034. Closes missing from Yahoo's daily bars come from its quote

- Status: Accepted
- Date: 2026-12-23
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR F0009 (the stock market page), ADR F0021 (indices and currencies), ADR F0029 (the week's, month's and year's result), ADR 0016 (outbound calls)

## Context

The latest close and the one before it are the last two daily bars Yahoo gives. Yahoo sometimes leaves a trading day out, empty or absent, for a day or more. On 2026-12-23 the 22nd was missing for the Ibovespa, the S&P 500, the NASDAQ and US stocks, and the 21st for BOVA11. Before the open the page showed the 21st's level and change as the latest; once the market opened, "today" was measured from the 21st. The quote Yahoo sends with a chart had the right price, day and previous close all along.

## Decision

- **A symbol whose bars skip a weekday is asked for its quote** (`backend/app/providers/market_gaps.py`, called from `get_latest_closes`), whether the day is missing after the latest close or between the last two. The price, its day, the close before it and the starts of the week, month and year follow.
- **One request, only for that symbol**, through the same cache, throttle and cooldown as every lookup (`market_data_guard`). The close before a day is kept for 24 hours, since it no longer changes.
- **Today's close is expected from 21:00 UTC**, when B3 and the New York exchanges are closed all year round, so the 22:30 UTC refresh stores the day's close.
- **Without an answer the bars stand**, as before.

A job that stores the closes at the end of the day was considered. It would read the same empty bar, so it would need this lookup too.

## Consequences

- The stock market page, the holdings' prices and the daily refresh all read the corrected close.
- After a holiday each symbol costs one more request, and the answer changes nothing.
- Only the last two closes are checked. A day missing further back stays missing in the charts, and values already stored are not rewritten.

## Enforced by

`backend/tests/test_market_gaps.py`.

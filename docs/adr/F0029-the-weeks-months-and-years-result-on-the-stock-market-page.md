# F0029. The week's, month's and year's result on the stock market page

- Status: Accepted
- Date: 2026-12-22
- Origin: this fork (on the fork's own line, like F0001)
- Supersedes in part: ADR F0020 (the dollar card), ADR F0021 (the index cards)
- Changed in part by: [F0067](F0067-a-saved-close-starts-a-period-the-source-cannot.md) (a saved close when the source has none)
- Changed by: [F0062](F0062-the-periods-results-with-what-was-paid-in-them.md) (what was paid in the period, on a second line)
- Relates to: ADR F0009 (the stock market page), ADR 0016 (outbound calls)

## Context

The top of the stock market page had today's result, the dollar and three indices. The person wanted the result of the week, the month and the year too, and with those the row was crowded. The dollar and the indices are on the market tab.

## Decision

- **Four cards**: today, this week, this month and this year, each with the amount in the primary currency, its percentage and how many holdings rose and fell. They add up what the filters leave on screen. The dollar and index cards are gone from the top; the market tab and the charts' comparison with the indices stay.
- **What a period counts from**: the last close before this week (Monday), this month or this year. Units bought since then count from the price paid with its fee, brought to today's units when a split came after. A sale takes the older units first.
- **The percentage** is against what the holdings were worth at the start, or cost when bought since.
- **The closes come with the quote**: the batch download that reads the latest close now starts in December of last year instead of 5 days ago. It is the same one request per ticker, in the same cache. The daily prices already stored were not used: they start when a holding was added, and a day's row can hold a price from before the market closed.
- **What cannot be counted** is left out, and the card says how many holdings that is. A card with nothing to add up is not shown. A close that did not change in the 10 trading days up to the start counts as none: Yahoo Finance kept one ETF at the same price for 24 trading days with no volume, far from where it traded.

## Consequences

- Sold units and payouts are not in the result: the page shows what is held. The charts of the assets page and the payouts page have those.
- Both ends use today's exchange rate, as today's result does, so the currency's own move is not in a foreign holding's result.
- A holding with no purchases recorded counts as held since before the period, as nothing says when it was bought. The hint says so.
- Today's result counts units bought today from the previous close (F0020), and the other cards from the price paid. On a day with purchases the two can differ.
- Each answer of the download is larger (about a year of daily rows), for the scheduled price refresh too. A symbol with no price in the last 10 rows is still read as having stopped trading.

## Enforced by

- `backend/tests/test_stock_market.py`: the closes before each period, purchases since, sales, a split, a foreign holding and a missing close.
- `frontend/src/lib/stock-market.test.ts`, `frontend/src/pages/stock-market.test.tsx`.

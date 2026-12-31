# F0021. Indices, currencies and the day on the stock market page

- Status: Accepted
- Date: 2026-12-21
- Origin: this fork (on the fork's own line, like F0001)
- Superseded in part by: ADR F0029 (the index cards are gone)
- Extended by: ADR F0028 (periods beyond the day, and Treasury bonds)
- Relates to: ADR F0009 (the stock market page), ADR F0020 (today's result and the dollar), ADR 0016 (outbound calls), ADR 0025 (market indices for the Performance tab)

## Context

The stock market page said how the holdings did today (F0020) but not how the market did, nor how a price moved through the day. The person follows a few indices and currencies every day, today on other sites.

## Decision

The page reads the market from Yahoo Finance, the source it already uses, through the same cache and throttle (`market_data_guard`).

- **Tabs**: "Table" is now "Portfolio", beside "Charts" and a new "Market".
- **Cards**: beside today's result and the dollar, a fixed set: Ibovespa (`^BVSP`), IFIX (`IFIX.SA`) and S&P 500 (`^GSPC`), each with its level and the day's change. Fixed, not chosen by what is held, so the row reads the same every day. No comparison in the cards: it is a chart.
- **Market tab**: indices (Ibovespa, IFIX, S&P 500, NASDAQ) and currencies (dollar, euro and pound against the primary currency, and bitcoin in dollars), with the last price, the day's change and the year's. The year's change is against the last close of the year before, read with the daily closes already cached for a day per symbol.
- **The IFIX**: Yahoo has its level (`IFIX.SA`) but no history, and the previous close it gives does not match B3's. It is read from B3 instead (ADR F0022).
- **The day of a symbol**: opening a market item or a holding's row draws the last trading day in five-minute steps, against the close before it. Once the session is over the line ends at the official close, set in the closing auction after the last bar, so it agrees with the "Today" column. It is asked only when drawn, kept 15 minutes per symbol for the whole instance (`app/providers/market_intraday.py`), and never for a symbol the workspace does not hold or the market list does not name: the route is not a way to look up anything on Yahoo.
- **"You vs. indices today"**: on the charts tab, under today's contribution, each part of the portfolio beside its index: Brazilian stocks and ETFs against the Ibovespa, FIIs against the IFIX, holdings in dollars against the S&P 500. A part is measured in its own currency, so the exchange rate's move is not in it, and against what it was worth at the previous close. A BDR follows a foreign company and is in none of them.
- **The switch**: the indices and the currencies sit behind `PERFORMANCE_BENCHMARKS_ENABLED` (ADR 0025), the switch of the market indices the Performance tab compares with. Off, the market route answers 404, the page asks nothing, and the cards, the market tab and the comparison are not shown. A holding's own day is part of the page (F0009) and stays.

## Consequences

- Calls to Yahoo: one batch for the market's quotes every 15 minutes at most, one history per item a day for the year's change, and one request per symbol and 15 minutes for a day that is drawn. How many people open the page does not change them.
- One switch covers both pages: market indices cannot be off on one and on on the other.
- A workspace with no exchange-traded holding sees the page's empty state, and with it no market tab.
- Prices can be up to 15 minutes late, as Yahoo gives them, and kept up to 15 more.

## Enforced by

- `backend/tests/test_market_watch.py`: the list, the year's change, a refused history, the switch, which symbols the day answers for, the line before the open, its end at the official close, and the provider's cache and throttle.
- `frontend/src/lib/market-watch.test.ts`, `frontend/src/pages/stock-market.test.tsx`.

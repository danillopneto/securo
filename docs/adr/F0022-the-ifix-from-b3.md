# F0022. The IFIX from B3

- Status: Accepted
- Date: 2026-12-21
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR F0021 (indices, currencies and the day on the stock market page), ADR 0016 (outbound calls), ADR 0025 (market indices for the Performance tab)

## Context

F0021 put the IFIX among the stock market page's indices. Yahoo has the index's level (`IFIX.SA`) but none of its history, and the previous close it gives is not B3's, so the day's and the year's change could not be read from it. Its first answer took them from XFIX11, the fund that tracks the index. That fund trades little: Yahoo missed one of its closes, and the page showed the IFIX up 3.31% on a day the index rose less than 1%.

B3 publishes the index itself on its quote pages, through JSON endpoints that need no key and no account:

- `https://cotacao.b3.com.br/mds/api/v1/InstrumentQuotation/IFIX`: the level and the day's change in percent.
- `https://cotacao.b3.com.br/mds/api/v1/DailyFluctuationHistory/IFIX`: the day's level every 30 seconds, each with its change against the previous close.
- `https://sistemaswebb3-listados.b3.com.br/indexStatisticsProxy/IndexCall/GetPortfolioDay/...`: every close of a year, by day and month.

## Decision

- **The IFIX is read from B3** (`app/providers/b3_index.py`): its level and the close before it from the quote, the year's change against the last close of the year before, and its day in five-minute steps against the close before it. XFIX11 is no longer asked.
- **Same cache, same switch**: the answers go through `market_data_guard`'s cache, shared by the whole instance: the quote and the day for 15 minutes, a year's closes for a day, a failed lookup for 5 minutes. B3 is asked only behind `PERFORMANCE_BENCHMARKS_ENABLED`, like the rest of the market list (F0021); off, it is never contacted.
- **No wrong number**: the endpoints are not documented, so an answer that does not read as expected counts as none. Without B3's answer the card keeps Yahoo's level and shows no change, and the IFIX's day is not drawn.
- **Only the IFIX**: the Ibovespa and the other items stay on Yahoo, which has their history. Another B3 index can be added to the list in `market_watch_service.FROM_B3` if Yahoo falls short on it too.

## Consequences

- One more external host while the stock market page is open, in the list of ADR 0016: at most one quote every 15 minutes, one year's closes a day, and one day every 15 minutes when someone draws it.
- B3 can change or close these endpoints without notice. The page then shows a dash for the IFIX's change until the provider is updated.
- The previous close is worked out from the price and B3's change in percent, which the quote gives to two places: within a few hundredths of a point of B3's own close, and its percent matches B3's.

## Enforced by

- `backend/tests/test_market_watch.py`: the IFIX read from B3, Yahoo's level without it, its day from B3, and the provider's parsing, five-minute steps, cache and remembered failure.

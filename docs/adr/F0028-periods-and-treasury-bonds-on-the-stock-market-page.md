# F0028. Periods and Treasury bonds on the stock market page

- Status: Accepted
- Date: 2026-12-22
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR F0021 (indices, currencies and the day on the stock market page), ADR F0022 (the IFIX from B3), ADR 0016 (outbound calls), ADR 0004 (optional capabilities)

## Context

Opening a holding or a market item drew its last trading day only (F0021). The person also follows the rates of the Brazilian Treasury's bonds, on another site.

The Treasury's open data file (`tesouro_direto.py`) has every bond's rate on every business day, but not which ones are on sale: 30 fixed, Selic and IPCA+ bonds have a price, and 10 can be bought. A list kept in the code would need a release each time the Treasury changes what it sells.

## Decision

- **Periods**: the chart of an opened row goes from the last trading day to 5 days, 1 month, 6 months, the year so far, 1 year, 5 years and everything there is. Each is asked when it is chosen. A period's change is measured from its first point; the year's, from the last close of the year before, as the market tab's column is.
- **From Yahoo Finance**, through the same cache and throttle, adjusted for splits: `get_daily_closes` gives the price of each day as it was, and a split would be drawn as a fall. Payouts are not in the change.
- **The IFIX** comes from B3's yearly tables, which F0022 already reads for the year's change, with today's level at the end. They are read one year at a time, as B3 answers some years empty when asked together. A past year that cannot be read leaves the period empty: a series that starts late would show a change that is not the period's. It has one value a day, so 5 days are five points.
- **The Treasury's bonds on sale** come from the list Tesouro Direto's own "invest" page reads (`https://www.tesourodireto.com.br/o/rentabilidade/investir`): no key, no account, and only what is on sale. The table shows the Selic, fixed and IPCA+ ones. Educa+ and Renda+ are left out, and so is Tesouro Reserva, which pays the Selic itself.
- **A rate's move** is in percentage points, against the business day before in the open data file, and so is its chart. The year's is against the last rate of the year before, from the same file, with none for a bond that was not on sale then. It has an arrow and is blue when it rises and orange when it falls, not the green and red of gain and loss: a rate that rises is good for who buys and bad for who holds.
- **The switches**: the bonds follow `TESOURO_DIRETO_ENABLED`, the switch of the Treasury's prices, and are asked only by a workspace shown in reais. `/api/info` now reads that switch from the settings, as the routes do: it read the environment alone, and said off on a server that left it at its default. They sit in the market tab, which follows `PERFORMANCE_BENCHMARKS_ENABLED` (F0021). A holding's periods are part of the page.
- **Only what the page shows**: the history route answers for a holding of the workspace, a market item or a bond on sale, like the day's.

## Consequences

- One more external host, `www.tesourodireto.com.br`, while the market tab is open: at most once every 15 minutes for the whole instance. The open data file (some 15 MB) is read for the rates at most every 6 hours, on its own, besides the read `tesouro_direto.py` does for prices.
- The list is not documented and can change without notice; the address the site used before is gone. An answer that does not read as expected counts as none: the last good list stays for up to 7 days, with the time of its rates, and then the table says it could not be read. Nothing else depends on it.
- The site now and then answers a well-formed but empty list for some seconds. That one is asked again at once and, if still empty, held for 30 seconds instead of the 5 minutes of a failure; the page asks again as often while it has no bond to show.
- When the file takes more than 10 seconds, the list is shown without today's move, which comes with a later read.
- The first time the IFIX's whole history is drawn takes a few seconds; the years that ended are then kept for 30 days.

## Enforced by

- `backend/tests/test_market_history.py`: what each period is measured from, the dates across time zones, the steps, the IFIX's years, the bonds listed and left out, the move, the last list kept, and which symbols the route answers for.
- `frontend/src/pages/stock-market.test.tsx`.

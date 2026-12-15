# F0009. A stock market page reads the same holdings at the latest quote

- Status: Accepted
- Date: 2026-12-15
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR 0005 (modules), ADR 0016 (outbound calls; this extends its list)

## Context

The assets page prices a holding once a day, or on a click, and stores that price: it is the record of what a portfolio was worth. Someone following shares through the day keeps a spreadsheet instead, for today's change next to the cost and the result. The assets page also holds fixed income, savings boxes and property, where a daily change means nothing.

## Decision

A **Stock market** page (`/stock-market`, "Bolsa" in Portuguese) lists the open holdings traded on an exchange, with today's change, cost, value, value in dollars and profit. The assets page does not change.

- **The same holdings, read only.** Nothing is copied or registered twice, and the page writes nothing: not to the holding's saved price, not to its value history. Adding and editing stay on the assets page. Each row opens its ledger by date, with the change since each purchase.
- **What is listed**: holdings valued at market price with a ticker, held today and not archived. Bonds (`TD:`), mutual funds by Morningstar id and coins are priced from a symbol too, but not on an exchange, so they stay out.
- **One quote cache for the whole instance.** Quotes come from the batch read the price refresh already uses, kept in Redis per symbol for 15 minutes with no user or workspace in the key. Each entry now also keeps the previous trading day's close and when it was fetched. Today's change is the latest close against the previous one, so on a weekend it is the last session's.
- **Filters** by type, broker (the wallet's name) and currency, and a search by ticker or name, narrow the rows, and the totals add up what is left. Several values of one filter add up; different filters narrow each other. The bar follows the one on the transactions page.
- **Exchange rates** are asked in the same batch (`USDBRL=X`); without one, the instance's own rate is used. With neither, the amount stays unconverted and out of the totals.
- **Without a quote** the row shows the price saved on the holding, marked as saved, and no change.
- **Part of the assets module**: same switch, same access-token scope (`assets`), any member can read it. `backend/app/api/stock_market.py`, `backend/app/services/stock_market_service.py`; `frontend/src/pages/stock-market.tsx`, with its types, request and sums in `frontend/src/lib/stock-market.ts`, kept out of the shared files so upstream merges touch fewer lines.

**Outbound calls.** This adds a trigger to the Yahoo Finance row of ADR 0016: the page is open and a workspace has a listed holding whose quote is older than 15 minutes. Only the public symbols are sent.

## Consequences

- A quote can be about 30 minutes old for B3: its exchange delay plus the cache. The page says when the quotes were read.
- The two pages can show different values during the day, until the assets page refreshes its prices.
- Both share Yahoo's limits. A refusal caused by one holds the other back for the cooldown.
- Profit here is value minus the cost of the held units. A foreign holding also shows it in the primary currency, with cost and value both at today's exchange rate, so the currency's own gain or loss since the purchase is not in it. The assets page's total return also counts gains already realized. Dividends are in neither.

## Enforced by

- `backend/tests/test_stock_market.py`: what is listed, the change and the conversions, nothing written, the saved-price fallback, a close from before a split, the workspace boundary.
- `backend/tests/test_market_data_guard.py`, `backend/tests/test_market_price_assets.py`: the cache entry, its older form, and pence scaled in both closes.
- `frontend/src/pages/stock-market.test.tsx`, `frontend/src/lib/stock-market.test.ts`.
- `backend/tests/api_contract/baseline.json`.

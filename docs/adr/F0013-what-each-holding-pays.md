# F0013. What each holding pays, from the market's dividends

- Status: Accepted
- Date: 2026-12-16
- Origin: this fork (on the fork's own line, like F0001)
- Changed by: [F0061](F0061-a-payout-counts-in-the-holding-whose-units-it-paid.md) (what is received and the two cards)
- Relates to: ADR F0012 (payouts), ADR F0009 (the stock market page), ADR 0016 (outbound calls; this extends its list)

## Context

The payouts page says what was received, not what a holding yields. Someone who follows real estate funds keeps a spreadsheet for that: the last dividend, the yield on the cost and on today's price, and the income of a month.

## Decision

A **By asset** tab on the payouts page, the one it opens on, one row per person and asset, read by `GET /api/payouts/assets`. It writes nothing.

- **What is listed**: open holdings that paid something, by the record or by the market in the last thirteen months. One that paid nothing is left out. Bonds have only what they paid. Positions already closed stay in the history tab.
- **One row per person and code.** Two wallets with the same ticker add up, since a statement does not say which one was paid. Two people's holdings stay apart, each with its own cost.
- **A month's dividend** is the last one for a real estate fund that pays monthly, which is how its holders read it. For anything else it is the last twelve months' total over twelve: a quarterly dividend times the units would read as three times the income.
- **Yields**: a month's dividend over the average price and over today's, and the year's over today's.
- **The tab opens on two charts of a month's income**: a donut by asset and columns by class or by person. The donut is the stock market page's, with its colours, and the table marks each asset with the same one. Columns by a fund's segment (logistics, malls) wait for a source that has it.
- **Each row opens the payouts it adds up**, newest first and read only. The history tab stays: it has the months, the closed positions and the editing.
- **Two cards of what was received**, in the last whole month and in all, are the history's own figures under the same filters, closed positions included. They can be above the sum of the rows.
- **Received**, in a row, is everything the record has for that person and code, so it includes what a larger or earlier position of the same asset paid.
- **No profit here.** Profit counting payouts was tried as a column and taken out: without cost, value and plain profit beside it, the number explains nothing. It belongs on the pages that show those.
- **Unknown is not zero.** When Yahoo does not answer, or an average price or rate is missing, the cell is a dash and the sums leave it out and say so.
- **Dividends come from Yahoo Finance**, in the same batch download the quotes use, through the same shared cache, throttle and cooldown (`market_data_guard`). They are kept for 6 hours per public symbol. The code is in `backend/app/providers/market_dividends.py`, out of the shared `market_price.py`. Symbols quoted in pence or cents are left unknown: Yahoo does not say which unit the dividend is in.
- **No monthly goal and no buy or sell signal.** Both were considered and left out.

**Outbound calls.** This adds a trigger to the Yahoo Finance row of ADR 0016: someone opens the tab and a listed holding's dividends were last read over 6 hours ago. Only the public symbols are sent.

## Consequences

- Yahoo shows a dividend from its ex-date on, without the payment date. That day comes from the record, matched by the amount per unit, and shows only once the statement is imported. One announced before that is not here yet.
- Market dividends are before tax, so for US holdings the estimate is above what reaches the account. What was received is after tax, except where F0012 says otherwise.
- A holding with less than a year of dividends has a low average, and a fund that cuts its dividend shows it only after the next ex-date.
- Price to book value is not here. It needs another source.

## Enforced by

- `backend/tests/test_payout_assets.py`: the month's dividend, the yields, unknown against zero, two wallets, bonds, currencies, the collection, the lookup and its cache.
- `frontend/src/components/payout-assets.test.tsx`, `frontend/src/pages/payouts.test.tsx`.
- `backend/tests/api_contract/baseline.json`.

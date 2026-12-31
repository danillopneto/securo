# F0020. Today's result and the dollar on the stock market page

- Status: Accepted
- Date: 2026-12-21
- Origin: this fork (on the fork's own line, like F0001)
- Superseded in part by: ADR F0029 (the dollar card is gone)
- Changed in part by: [F0066](F0066-the-days-result-is-of-one-session.md) (the day's result is of one session)
- Relates to: ADR F0009 (the stock market page), ADR F0014 (profit with payouts)

## Context

The stock market page showed each holding's change since the previous close, in percent only. That did not say how the portfolio did today, in money, or which holdings drove it. The dollar was read on every visit to convert holdings, but not shown, and it is followed as closely as the holdings themselves.

## Decision

The page shows today's result, and the dollar, from the quotes it already reads. No new outbound call, cache or table.

- **Per holding**: `day_change` is every unit held times the move since the previous close, in the holding's currency, and `day_change_primary` the same at today's rate. It sits under the percentage in the "Today" column, like the second line of the other columns, so the table gets no new column. With no previous close, or a zero one, there is none.
- **The card "Today's result"**: above the filters, it adds up the holdings the filters leave in the primary currency, with the percentage against what they were worth at the previous close and how many rose and fell. Before the market opens the quotes are the last trading day's, and the card names that day instead of "today". The table's total row has the same figure.
- **The chart "Today's contribution"**: a third panel on the charts tab, one bar per group of the current "Group by", biggest gain to biggest loss on a scale that holds zero. It draws every group, like the profit bars beside it.
- **The dollar card**: beside today's result, the `USD<primary>=X` quote the conversions already read, with its change since the previous close. It is a rate, not a holding, so privacy mode leaves it shown. A workspace kept in dollars has none.

## Consequences

- Units bought today count from the previous close too, not from what was paid for them, and units sold today are not in it. Brokers that show a day result from the purchase price will differ on those days. The hint on the column and the card says so.
- The primary amount uses today's exchange rate for both closes: the currency's own move today is not in a foreign holding's result.
- A chart of the dollar through the day would need intraday prices, a new call to Yahoo. It is left for a decision of its own.

## Enforced by

- `backend/tests/test_stock_market.py`: the amounts, a missing or zero previous close, a holding in dollars, no rate, the dollar quote and a workspace kept in dollars.
- `frontend/src/lib/stock-market.test.ts`, `frontend/src/lib/stock-charts.test.ts`, `frontend/src/pages/stock-market.test.tsx`.

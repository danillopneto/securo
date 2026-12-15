# F0004. A report of chosen categories by month counts every account

- Status: Accepted
- Date: 2026-12-11
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR F0001, ADR F0008, ADR F0006 (no account is only tracked any more; the report still reads every account)

## Context

Two people share one workspace, and each one only tracks the other's accounts (ADR F0001). They want to follow a few categories together, month by month: how much their investments pay out (dividends, interest), or how much the household spends on groceries. The statement (`category_statement_service.py`) cannot answer it: it is the viewer's own result, so it leaves out the accounts the viewer only tracks, and that is what F0001 is for.

## Decision

A **Categories by month** report, its own tab on the reports page, sums the categories the person chooses, month by month.

- **What counts**: the categories picked in the tab's options, any of them, nothing inferred. Each is one row with its net amount, credits minus debits: a withheld tax lowers a dividend, a refund lowers a spending category. A row split across categories counts only its parts in the chosen ones.
- **Every account**: it reads `Transaction` directly instead of `counts_as_user_pnl`, which once left out the accounts a viewer only tracked (F0001, removed by F0006). The tab can narrow it to some accounts.
- **Ignored rows stay out**, as in every other total: a duplicate is ignored, and so is money that never reaches an account (a savings box's earnings, already inside the asset its reserve makes, ADR 0093). An ignored category reads nothing, and the tab does not offer one.
- **Like the statement otherwise**: posted rows only, no opening balances, nothing dated after today, closed accounts keep their history, amounts in the viewer's currency.
- **The rows behind a month**: clicking a month in the table (or its bar in the chart) opens its transactions under it. They come from `GET /api/reports/category-months/transactions`, read through the same filters as the totals (`_row_filters`), not from the transaction list: that list leaves out the accounts the viewer only tracks, and its P/L filter would also drop rows the report counts. Each item is one row's part in one chosen category, so the detail adds up to the month's value.
- **Where**: `GET /api/reports/category-months` (`backend/app/api/category_months.py`, `backend/app/services/category_months_service.py`), read-only on `current_workspace`; access tokens reach it through the `reports` scope, whose prefix covers it. The tab is `frontend/src/components/reports/CategoryMonthsReport.tsx`, with its state in `frontend/src/hooks/use-category-months-state.ts` and its request and types in `frontend/src/lib/category-months.ts`, kept out of the shared `api.ts` and `types/index.ts` so upstream merges touch fewer lines.

## Consequences

- The chosen categories, accounts and number of months are kept per workspace in the browser, like the statement's options. Another browser starts empty.
- The tab is optional in the library (`frontend/src/lib/library.ts`), like a new widget: it is added from "Manage" on the reports page, and nobody's reports page changes until they do.
- Earnings that only grow an asset's value are not here; the asset's own value shows them.

## Enforced by

- `backend/tests/test_category_months.py`: every account counts; ignored rows and ignored categories do not; debits net; pending rows, opening balances and rows after today stay out; the account filter; split rows; a category from another workspace reads nothing; a month's detail lists the same rows its total counts.
- `frontend/src/components/reports/CategoryMonthsReport.test.tsx`: the request, the table, opening a month's transactions, the average of closed months, the options, and the tab waiting in the library.
- `backend/tests/api_contract/baseline.json`.

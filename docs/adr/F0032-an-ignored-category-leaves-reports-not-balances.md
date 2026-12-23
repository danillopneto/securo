# F0032. An ignored category leaves the reports, not the balances

- Status: Accepted
- Date: 2026-12-23
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR 0018 (transfers), ADR F0004 and ADR F0026 (what an ignored category means in a report and on a card bill)

## Context

A row in a category marked ignored was left out of balances as well as of income and expense. A past balance of a connected account is today's balance with the later rows undone, so leaving rows out moved it by their sum. With transfers or money lent to others in an ignored category, a checking account that received income (counted) and sent it on (ignored) got an opening balance of minus the ignored total, and the net worth report showed that as a debt on an account that was never overdrawn. The accounts on the other side were inflated the same way.

Whether money is income or expense and whether it left the account are two questions. The first is the category's; the bank answers the second.

## Decision

- **Balances count a row whatever its category**: current, past and running balances, the opening balance the sync writes, net worth, the balance curve, the calendar's ending balance, the shared-line and installment sums, and a card balance derived from its rows.
- **A projection of a recurring item in an ignored category moves the projected balance** in the dashboard summary and the calendar, as the posted row will.
- **A row ignored on its own stays out of balances too**: that is for a duplicate, a row that never happened.
- **Reports do not change**: income, expense, budgets, categories, a card bill's totals (ADR F0026) and the rules about transfers, splits and mortgages in ignored categories stay as they were.

## Consequences

- A stored opening balance computed the old way is rewritten by the account's next sync.
- A manual account with rows in an ignored category shows another balance than before: the sum of all its rows.
- A row a bank sends twice in an ignored category now counts twice in the past balances. It has to be ignored on its own.
- The change removes a condition from many balance queries in upstream files, so a sync with upstream may conflict there.

## Enforced by

`backend/tests/test_ignored_category_balances.py`, and the cases on ignored categories in `backend/tests/test_dashboard_service.py`, `backend/tests/test_transaction_calendar_service.py` and `backend/tests/test_account_running_balance.py`.

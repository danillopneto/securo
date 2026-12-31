# F0063. An open card bill has one total on every page

- Status: Accepted
- Date: 2026-12-31
- Origin: this fork (on the fork's own line, like F0001)
- Changes: [F0026](F0026-an-open-card-bill-counts-what-the-bank-will-charge.md) (the card's page could differ)
- Relates to: [F0024](F0024-card-bills-on-the-bills-page.md), [F0025](F0025-pending-card-rows-take-the-forecast-bill.md)

## Context

Upstream v0.30.0 started to total the open bill of a card alone on a shared credit line (#2689), which is every synced card here. It adds rows by their own date and leaves out ignored categories, so four of six cards showed less than the bills page for the same bill: purchases in ignored categories, a last installment dated on the due day, a purchase the bank moved to the next bill, and installments not reported yet. The bank charges all of them.

## Decision

- **The cycle still open takes the bills page's total**, `open_cycle_total` in `backend/app/services/bill_card_service.py`, called from upstream's `_open_bill_totals` in `backend/app/services/account_service.py`. The sidebar, the dashboard and the card's page read it from there.
- **The card's page keeps its rows' sum beside the total** when the two differ, as it does for a closed bill.
- **Everything else is upstream's**: a closed bill, what is left to pay of it, an overdue one, and a card with no bills from the bank, whose total also takes off the credit earlier cycles left.

## Consequences

- The rows listed on the card's page can add up to less than its total, by installments the bank has not sent.
- The hook sits in a function upstream changes often. If a merge drops it, the test fails. When upstream's own total counts what the bank charges, remove the hook.

## Enforced by

- `backend/tests/test_bill_cards.py`: both pages give one total.
- `frontend/src/pages/account-detail-bill-total.test.tsx`

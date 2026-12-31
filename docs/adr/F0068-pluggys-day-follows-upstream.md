# F0068. Pluggy's day follows upstream, but for purchase and value dates

- Status: Accepted
- Date: 2026-12-31
- Origin: this fork (on the fork's own line, like F0001)
- Changes: [F0050](F0050-pluggys-moments-are-read-by-brazils-day.md) (its own reading of the day and its own matching of stored rows give way to upstream's)

## Context

F0050 and upstream (#2719, in v0.30.0) fixed the same fault, each its own way. Keeping both readings meant a conflict in every merge that touches the sync. On the live data, the two give the same day to all 5,668 Pluggy transactions that have one, and no stored row is on the UTC day any more.

They differ in two places upstream left on the UTC day. An installment's purchase date differs in 100 of 928 rows; in the 17 of those that are a first installment, Brazil's day is the transaction's own day in all of them, and the UTC day in none. A holding's value date differs in 3 of 122.

## Decision

- **A transaction's day and the matching of stored rows are upstream's**: `transaction_day` in `backend/app/providers/pluggy.py`, `previous_date` and `_on_previous_day` in `backend/app/services/connection_service.py`. The fork's `bank_day`, `names_a_day` and `_same_listed_day` are gone.
- **The purchase date of an installment and the value date of a holding stay on Brazil's day**, through one small fork function over upstream's, `_brazil_day_or_none`. The stored rows hold that day, and so must the new ones, or the installments of one purchase stop being recognised as one.
- An installment still matches the older purchase date too (`_purchase_dates`), and `backend/scripts/correct_pluggy_days.py` stays for its undo journal.

## Consequences

- F0050 also joined two entries of one UTC day when either only stands for a day, even if Brazil's days differ. That is no longer done in the matching. In the backups from 2026-12-17 to 2026-12-31, 149 rows came back under another id, and none of them changed day in Brazil; only one of them was a pending row being posted.
- If upstream moves the purchase and value dates to Brazil's day, `_brazil_day_or_none` can go.

## Enforced by

`backend/tests/test_pluggy_bank_day.py`, and upstream's `backend/tests/test_pluggy_transaction_day.py`.

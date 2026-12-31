# F0050. Pluggy's moments are read by Brazil's day

- Status: Accepted, changed by [F0068](F0068-pluggys-day-follows-upstream.md): the day of a transaction and the matching of stored rows are now upstream's, so `bank_day`, `names_a_day` and `_same_listed_day` are gone
- Date: 2026-12-29
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR 0006 (bank sync providers), ADR 0009 (timestamps in UTC), ADR F0019 (bills to pay), ADR F0027 (equal installment purchases)

## Context

Pluggy dates a transaction with a moment in UTC. The parser kept its first ten characters, the UTC day, so anything after 21:00 in Brazil was stored on the next day. Itaú stamps many movements at the end of their day (`02:59:59.999Z`, 23:59:59 in Brasília): a third of that account's rows were a day late. A card installment's `purchaseDate` had the same fault.

On a copy of the live data, Itaú's texts that carry a date of their own ("PIX TRANSF ... 28/12") agree with Brazil's day in 21 of 28 late rows and with the UTC day in none, and its end-of-day rows fall only on weekdays once read that way.

## Decision

- **`bank_day` in `backend/app/providers/pluggy.py` reads a moment by its day in São Paulo**, for a transaction's date, an installment's purchase date and a holding's value date. The zone is the banks', not the workspace's: every bank Pluggy reaches is Brazilian.
- **Midnight UTC names the day itself**, and so does a value with no time or no zone. Nubank sends its adjustments at `00:00:00.001Z`, so the comparison stops at the second. A real purchase in that one second (21:00:00) is read a day late.
- Due, issue and payment dates keep the day as written: the bank sends them at midnight, UTC or Brasília's. So do investment trades, whose moments are not stored, so nothing shows how their banks fill them.
- **A sync never rewrites a stored date**, as before. While older rows keep the UTC day, the twin matching accepts it: two payloads naming one UTC day, stored at most a day apart, are of the same day if they name one day in Brazil or either only stands for a day, midnight or the last second (`names_a_day`), so equal purchases on both sides of midnight stay two (`_same_listed_day` in `backend/app/services/connection_service.py`), and an installment also matches the older purchase date (`_purchase_dates`).
- **Stored rows are corrected by a script someone runs**, `backend/scripts/correct_pluggy_days.py`: a dry run by default, with a journal that undoes it. It moves only a date the older parser gave, so one the person changed stays. It is not a migration: it moves months already looked at.

## Consequences

- A pending row dated 23:59 of the day it arrived is no longer dated the next day, so `is_scheduled` in `backend/app/services/bill_service.py` reads it as done, not as announced.
- Until the script runs, a purchase in installments made late in the evening has its older rows under one purchase date and the new ones under another, and the open bill's estimate can count an installment twice. Run it right after deploying, before the first sync.
- An upstream change to the parser or to `_find_synced_duplicate` may conflict when merged.

## Enforced by

`backend/tests/test_pluggy_bank_day.py`, and upstream's `backend/tests/test_pluggy_transaction_day.py`. Upstream fixed the same fault its own way (#2719); this rule stands in for it, with its choice of the equal purchase nearest in time.

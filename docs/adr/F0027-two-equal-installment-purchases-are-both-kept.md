# F0027. Two equal installment purchases are both kept

- Status: Accepted
- Date: 2026-12-22
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: upstream #101 (dedupe synced transactions across re-emitted external ids)

## Context

On sync, `_find_synced_duplicate` in `app/services/connection_service.py` takes an incoming card installment for a row already stored when both share the installment fingerprint: purchase date, installment number, count, amount and direction. It is there for a bank that lists an installment paid in advance twice, posted on the current bill and pending on the next, under two ids.

Two flights bought the same day for the same price, in six installments, have the same fingerprint too. The bank (Nubank through Pluggy) lists both, under two ids, in every fetch; the sync kept the first and dropped the second, every month. The open bill came R$ 88,01 short of the bank's, and each closed bill's rows R$ 88,02 short of its total.

## Decision

- **A stored row whose id is in the same fetch, with the incoming row's status, is not its twin.** The bank lists the two apart, so they are two purchases. The check is a few lines in the upstream function, marked as the fork's.
- An installment listed posted on one bill and pending on the next (two statuses) is still one row, and so is an installment listed again under a new id once the old one is gone.
- The twins earlier syncs dropped come back by reading the account again from before the first of them: each is inserted, and the rows already stored match by id.

## Consequences

- Two equal purchases in installments land as two rows, in the bill and in the reports.
- An upstream change to `_find_synced_duplicate` may conflict when merged.
- Two equal purchases the bank reports in different fetches (one of them later) are still taken for one; none was seen.

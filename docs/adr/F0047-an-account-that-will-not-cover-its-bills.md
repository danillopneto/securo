# F0047. An account that will not cover its bills

- Status: Accepted
- Date: 2026-12-28
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR 0041 (notifications), ADR F0018 (the phone gets them), ADR F0019 (bills to pay and receive), ADR F0024 (a card's bill among them)

## Context

The app knows what is due, from which account, and what that account holds. It said a bill was due only on the day, and never that the money was not there, which is when a person can still move it.

## Decision

- **A notification, `low_balance`**, for each account whose balance is below what leaves it today and tomorrow. It names the account, how much is missing, the bills and the balance, and opens the account. It is arithmetic in `backend/app/services/low_balance_service.py`, not an agent's routine: the figures have to be exact, and it costs nothing to run.
- **What leaves the account**: what is left to pay of the bills due today or tomorrow, recurring or one-off, added together, plus the payments of bills the bank already scheduled for tomorrow. A scheduled debit covers its bill, but the money is still in the balance.
- **Credit cards' bills are left out.** The app does not know which account pays a card, and the person who asked for this pays them by hand. So are bills charged on a card.
- **Told the day before and on the day**, from 8 in the morning where the workspace is, to whoever can write in it. It is resolved when the balance covers the bills or they are paid. Each person can turn it off, and turn on the phone for it, as for any kind.
- **Two accounts of the same name** are told apart by the end of their number.

## Consequences

- The balance is the last sync's. Money moved since then, or a bill paid outside and not synced yet, is not seen until the next one.
- An overdraft is not balance, and money expected to come in does not count: a salary due the same day may resolve it hours later.
- A bill with no account, or in another currency than its account, is not checked. Neither is one already late.
- A payment the bank scheduled that belongs to no bill is not counted.

## Enforced by

`backend/tests/test_low_balance.py` and `frontend/src/lib/notification-text.test.ts`.

# F0052. Payouts are read from the bank's credits until a statement brings them

- Status: Accepted
- Date: 2026-12-29
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR F0012 (payouts), which this changes, and ADR F0051 (payouts in the holdings' returns)

## Context

A payout reached the payouts page only when a statement was imported or someone typed it. The same money was already here: Brazilian banks and brokers name the ticker in the credit ("RENDIMENTO ABCD11"). On a year of real data, 252 of 312 payouts of shares and funds had a credit with the ticker, the same amount and the same day, which is 98% of their money. The rest was mostly from a broker with no connection.

## Decision

`backend/app/services/payout_bank_service.py` writes one row in `payouts` for each such credit, with source `bank` and its `transaction_id`. F0012's rule that a payout creates no transaction stands; now a transaction can give a payout.

- **Which credits**: posted, not ignored, not on a credit card, not a forecast from a recurring item (it repeats an old credit's words and never came from the bank). What the bank wrote must say yield, dividend or interest on equity and name exactly one code that the account's owner has as an asset or in a recorded payout. An amortization is left out, since it gives back what was invested. So are fixed income, whose credits name no title, and tickers that are not B3's.
- **The statement wins**: a credit with the same owner, code, currency and amount as an imported or typed payout, up to five days apart, writes nothing, and a row already written goes. One payout stands for one credit. A payout deleted from a statement still stands for its credit.
- **Doubts wait**: a credit no statement has waits for the person when an imported B3 statement covers its day, when a recorded payout of the same asset and kind is within five days, or when another credit there has the same amount (a bank connected twice). It has `review = pending`, is listed apart, and is in no total or return. The person counts it (`confirmed`) or deletes it. Two credits of different amounts are both real money and raise no doubt.
- **They follow**: the rows are worked out again with every change on the payouts page, after each sync or import and every hour, before F0051's. Only differences are written. A deleted row is kept, so its credit does not bring it back; a statement that has it does.
- **Not editable**, like an imported one.

## Consequences

- Payouts and returns are up to date between imports. Importing is still needed for fixed income, accounts outside Brazil and accounts with no connection.
- A payout with tax withheld shows what reached the account, with no tax, until the statement comes.
- The days a statement covers are taken from its first and last payout, as the file's own period is not stored.
- When a transaction is deleted or replaced by another, its row and the answer given about it go too, and the question can be asked again.
- Backups restore payouts after transactions.

## Enforced by

- `backend/tests/test_payout_bank.py`
- `frontend/src/pages/payouts.test.tsx`

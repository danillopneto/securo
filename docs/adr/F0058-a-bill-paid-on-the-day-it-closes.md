# F0058. A bill paid on the day it closes is paid

- Status: Accepted
- Date: 2026-12-29
- Origin: this fork (on the fork's own line, like F0001)
- Extends: [0085](0085-card-bill-settlement.md), [F0024](F0024-card-bills-on-the-bills-page.md)

## Context

ADR 0085 gives a payment made on a bill's close day to the bill before, because a card that closes on its due day is paid then. A bank that closes a week before the due date and debits the account as soon as the bill closes has every payment on a close day, so each one went to the bill before. The newest bill had none and the card was called overdue. The bills page already took the bank's list at its word (ADR F0024); the accounts did not, so the two disagreed.

The bank's list alone does not decide: some banks list a payment on the bill that was open when the money arrived, which on a close day can be the wrong one.

## Decision

A payment made on the day a bill closes is for that bill when the bank lists it there and one of these holds:

- the bill before is paid without it;
- it is exactly the closed bill's total, and not what the bill before is short of.

Otherwise ADR 0085 stands, and a late payment pays the older bill. `_paid_as_it_closed` in `backend/app/services/card_bill_status_service.py` applies it to a card's own bills and to a shared credit line.

## Consequences

- The accounts, the month sheet and the bills page read the payment the same way.
- A payment on the close day that the bank lists on no bill still goes to the bill before.

## Enforced by

`backend/tests/test_card_bill_settlement.py`.

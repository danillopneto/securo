# F0060. A card payment given back is not listed in the month sheet

- Status: Accepted
- Date: 2026-12-29
- Origin: this fork (on the fork's own line, like F0001)
- Extends: [F0059](F0059-the-month-sheet-names-what-ignored-categories-moved.md)

## Context

A bank can take a card payment, give it back and take it again. One of the payments is the bill's and counts in Cards. The other one and its reversal were listed among the other movements, where they look like bill payments the sheet forgot.

## Decision

`_undone_card_payments` in `backend/app/services/month_sheet_service.py` leaves out a card payment and its reversal when both are among the month's other movements: same account, same amount, the reversal worded as one and at most five days after the payment, and neither side linked as a transfer.

Only card payments: money lent and given back is two real movements.

## Consequences

- No total changes: the two cancel out.
- A payment at the end of a month given back in the next one is still listed in each.

## Enforced by

`backend/tests/test_month_sheet_ignored.py`.

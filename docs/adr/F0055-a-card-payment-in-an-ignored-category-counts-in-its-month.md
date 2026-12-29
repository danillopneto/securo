# F0055. A card payment in an ignored category counts in its month

- Status: Accepted
- Date: 2026-12-29
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR 0102 (the month sheet), ADR F0032 (an ignored category stays in balances), ADR F0054 (the month sheet agrees with the bills page)

## Context

The month sheet counts a card's bill in the month its payment left the accounts, and looks for that payment among rows no category hides. Here card payments are filed in ignored categories, so that reports leave them out. None was found: every paid bill read "did not leave these accounts this month", the card bills added up to zero and the money showed as an unnamed other movement. The balance was right, the groups were not.

## Decision

`backend/app/services/month_sheet_card_payments.py` finds the payments in ignored categories too, and each settles its card's bill as any other payment does.

- **Which card**: the other side of the payment's pair; else the card that received the same amount within five days, one payment for one credit, the nearest first; else the only card the payment's words name.
- **An unpaired payment must read as one**, by its category or its words: an equal amount alone is not enough.
- **A row ignored on its own** pays nothing, as before.

Categories stay ignored in reports, and no row is changed.

## Consequences

- Card bills and other movements of past months change; balances and forecasts do not.
- A payment that has no pair, no matching credit and names no card is still not found.

## Enforced by

- `backend/tests/test_month_sheet_card_payments.py`

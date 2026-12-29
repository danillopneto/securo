# F0054. The month sheet agrees with the bills page

- Status: Accepted
- Date: 2026-12-29
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR 0102 (the month sheet), ADR F0019 (bills), ADR F0024 and ADR F0026 (card bills there), ADR F0030 (a category owed back), ADR F0032 (ignored categories stay in balances)

## Context

The dashboard's detailed view forecasts what a month should leave from the recurring definitions and the cards' rows. The fork's bills page knows more, and the two gave different answers for the same month: an open card bill missed the installments the bank had not sent and every purchase in an ignored category; a bill paid by hand was still to pay; what payees owe back, recurring items in an ignored category and one-off bills were missing. The month looked better than it would end.

## Decision

The month sheet reads those from the bills page's own functions, in `backend/app/services/month_sheet_bills.py`.

- **An open card bill** adds the installments still to come (`bill_card_service.installments_due`) and the charges in an ignored category. A card with no published bills keeps leaving those charges out: its payments are read against a history that does (ADR 0085), and counting them on one side only would be wrong.
- **An occurrence paid by hand** is not expected again, one paid in part only for the rest, and a skipped one not at all. The person's word is enough: marking it writes no transaction, so an account kept by hand shows the money until its balance is updated. A purchase on a card marked paid still comes with the card's bill.
- **Recurring items in an ignored category** move the balance, so they are listed with the other movements, never as income or spending. A card's bill payment among them is left out when its card is not named, as the bill is on the sheet.
- **What a payee owes back** is listed there too, by what is still open. No account is named for it, so it shows only when every account is.
- **One-off bills** still open are rows of the month: spending, income, or money back in a spending category. One typed on a card comes with the card's bill.
- **Only the current month and those ahead** expect any of this, each bill in its own month: one late from an earlier month stays on the bills page and is not carried.

## Consequences

- Expected balances of the current and coming months change. Past months do not: what is read from a card's rows for a month that ended keeps leaving ignored categories out.
- Money received and not yet linked to its bill counts twice until it is linked, in the balance and as still to come, as the bills page shows it open.
- Income that is neither recurring nor a bill is still not expected.

## Enforced by

- `backend/tests/test_month_sheet_bills.py`

# F0030. A category's spending owed back each month

- Status: Accepted
- Date: 2026-12-22
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR F0019 (bills to pay and receive), ADR F0024 (card bills on the bills page), ADR F0025 (pending card rows take the forecast bill)

## Context

Some spending is paid by one person and owed back by another: purchases for a parent on one's own card, one-off food orders, a pharmacy bought by pix. Tracking each one as a one-off bill, or as a recurring item, means one entry per purchase. The purchases already carry a category ("Papai"), so the category itself can say who owes it back.

Two things make "the month" less obvious than it looks. A card purchase is paid with the bill it falls in, which may fall due the following month; a debit or pix is paid on its own day. And the person may be charged the same month or the month after, on the card's due date or on a fixed day.

## Decision

- **A category can be owed back by a payee** (`category_receivables`, one row per category, `app/models/bill.py`): who owes it, whether it is owed the same month or the next (`next_month`), and a fixed due day, or none to follow each card's bill. Unticking it turns it off without forgetting the setting. It is set from an icon beside the pencil on the Categories page (`frontend/src/components/category-receivable.tsx`), not in the category form.
- **Each month becomes a bill to receive** on the bills page (`app/services/category_receivable_service.py`), built when read; nothing is stored per month:
  - a row counts in the month it was paid: a card purchase by its bill's due date (`effective_date`), any other by its own date. `next_month` moves the bill one month later;
  - with a fixed day, one line a month for every account, due on that day (clamped to the month's end);
  - without one, a line per card, due with the card's bill, and one line for the other accounts, due on the month's last day.
- **What a line sums:** every charge in the category, one-off or installment, pending or ignored, less a card's refunds. Left out: a row linked to a recurring item (that item is its own bill), a row already used to pay a bill (the payee's own transfer back, whatever its category), a transfer, and credits off a card or a card's bill payment.
- **Recurring rows are listed, not summed.** The line opens to its purchases, each with its installment ("3/10", from the bank's numbers or the description) and a link to the transaction; a recurring-linked one is struck through with the item's name, so the person can drop the recurring item and let the category cover it.
- **Paying a line** is recorded like any other bill's payment (`bill_payments`), named by the setting, the due date and, for a card's line, the card (`receivable_account_id`): two cards may fall due on the same day.
- While the month (or the card's bill) is still taking rows, the line says so, as an open card bill does.
- Receive only: the money going out is already the card's or the account's transaction, so a bill to pay would count it twice.

## Consequences

- One setting per category replaces one entry per purchase. Moving a purchase into or out of the category moves it into or out of the line, including months already paid: a payment recorded on a line stays as recorded.
- A purchase is counted by the bill it falls in; when the bank moves a pending purchase to another bill, it moves line with it.
- The setting and its payments are in backups. The category form upstream is untouched; the Categories page gains the icon and a badge.

# F0019. Bills to pay and receive

- Status: Accepted
- Date: 2026-12-20
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR 0041 (notifications), ADR F0018 (the phone gets them), ADR 0005 (feature areas are modules), ADR 0008 (money is exact), ADR 0009 (today)

## Context

The Recurring page lists what repeats, but not whether this month's water bill was paid, what a relative still owes, or which bills are late. The people using this fork kept that in a spreadsheet: each bill with its due date, who looks after it, who is on the other side, and a tick once it was paid, sometimes in parts, sometimes several bills with one transfer.

## Decision

- **A page of its own, on the recurring module** (`/bills`, in the sidebar under Accounts). Its routes, `/api/bills`, use `require_module(RECURRING)` and `current_writable_workspace` for writes, and access tokens reach them with the `recurring` scope.
- **A month's bills are the recurring items' occurrences plus one-off bills.** Occurrences come from the same schedule the Recurring page uses (`get_occurrences_in_range`), so nothing is copied or generated ahead. A one-off bill (`bills`) is something to pay or receive once. The current month also lists what is still open from the two months before it, first, as late; the totals count only the month itself.
- **Who looks after it and who is on the other side** are two optional fields: `responsible_user_id`, a member of the workspace, and `counterparty`, free text (a person or a company). A recurring item keeps them in `bill_details`, one row per item, rather than as new columns on `recurring_transactions`. "Only mine" narrows the list to the bills the caller looks after.
- **Filters on the page, kept in the address**: the month, to pay or to receive, "Only mine", and through the shared filter bar a search (description, counterparty, notes, accents ignored), the status (late counts as overdue whatever it was), who looks after it (nobody included) and the counterparty. A reload or a shared link keeps them, and the summary cards add up only the bills shown.
- **Paid means a payment, never a transaction made for it.** Marking a bill paid by hand records a `bill_payments` row with an amount and a date: no transaction is created and no balance moves. A payment can be partial; the bill then shows what is left.
- **One transaction can pay several bills**, each with its share (`bill_payments.transaction_id`); together the shares never pass the transaction's amount, and the transaction and the bills share a currency. The candidates offered are the same kind (expense or income) within a month of the due date, not already linked to a recurring item, with something left to share.
- **A charge the recurring item already matched pays its occurrence**: a transaction linked to the item (`recurring_transaction_id`) that is a real charge (`is_paid`) counts as paid for its nearest occurrence within the match reach, unless it was already shared out by hand.
- **An occurrence can be skipped** (`bill_skips`): it stays on the list as skipped, owes nothing, and can be charged again.
- **A notification on the due day** (`bill_due`, ADR 0041): to the person who looks after the bill, or to the workspace's writers when nobody does, resolved once it is paid or skipped. Its push words live in `push_text.py` (ADR F0018) and a tap opens `/bills`.
- **Backups carry the four tables**, and deleting a workspace removes them.

## Consequences

- Nothing about a bill changes a balance, a report or a budget: those still read transactions. A bill paid by hand and never seen in an account stays only here.
- A bill in another currency than the paying transaction cannot be linked to it; it can still be marked paid by hand.
- The summary cards show one currency (the person's own when the month has it); a month with bills in several currencies lists them all but sums only that one.

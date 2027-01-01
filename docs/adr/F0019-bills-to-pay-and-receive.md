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
- **Who looks after it and who is on the other side** are two optional fields: `responsible_user_id`, a member of the workspace, and `payee_id`, one of the workspace's payees (a person or a company), picked or created in the dialog like on a transaction. It began as free text; migration fork013 turned each typed name into the payee of that name, or a new one, so a merge of payees carries the bills along and the Payees page is the one list of who is on the other side. A recurring item keeps them in `bill_details`, one row per item, rather than as new columns on `recurring_transactions`. The API still takes `mine` to narrow the list to the bills the caller looks after; the page does it with the filter below.
- **Filters on the page, kept in the address**: the month, to pay or to receive, and through the shared filter bar a search (description, payee, notes, accents ignored), the status (late counts as overdue whatever it was), who looks after it (nobody included) and the payee. A reload or a shared link keeps them, and the summary cards add up only the bills shown.
- **Paid means a payment, never a transaction made for it.** Marking a bill paid by hand records a `bill_payments` row with an amount and a date: no transaction is created and no balance moves. A payment can be partial; the bill then shows what is left.
- **One transaction can pay several bills**, each with its share (`bill_payments.transaction_id`); together the shares never pass the transaction's amount, and the transaction and the bills share a currency. The candidates offered are the same kind (expense or income) within a month of the due date, not already linked to a recurring item, with something left to share.
- **A charge the recurring item already matched pays its occurrence**: a transaction linked to the item (`recurring_transaction_id`) that is a real charge (`is_paid`) counts as paid for its nearest occurrence within the match reach, unless it was already shared out by hand.
- **A debit the bank only scheduled is not a payment yet**: a transaction still `pending` and dated after today (a scheduled debit the provider reports as PENDING), or whose day came but which the sync had brought before that day, makes the bill *scheduled*, not paid, whether the recurring item matched it or it was linked by hand. It stays in what is left to pay, is neither late nor offered to pay again, raises no due-day notification, and becomes paid once the bank posts it, even when that is after its day. A pending row that arrived on its day or later already happened and pays the bill, and so does a card's purchase from its day on. The transaction lists show it as projected (`frontend/src/lib/bank-scheduled.ts`).
- **A one-off bill can start from a transaction**: "New one-off bill" in a row's menu on the Transactions page (a button on the phone's row) opens the bill form filled in from it (description, payee, amount, date as due date, account, category, to pay for money out and to receive for money in, `billDraftOf` in `frontend/src/lib/bills.ts`), in `frontend/src/components/bill-from-transaction.tsx`. "Paid by this transaction" is ticked: on saving, the transaction pays the new bill as any shared-out payment does. A transfer, a shared or a virtual row offers none.
- **An occurrence can be skipped** (`bill_skips`): it stays on the list as skipped, owes nothing, and can be charged again.
- **A notification on the due day** (`bill_due`, ADR 0041): to the person who looks after the bill, or to the workspace's writers when nobody does, from 8 in the morning where the workspace is (the hour of ADR F0047), so a phone does not ring at midnight, and resolved once it is paid or skipped, or its day is over. Its push words live in `push_text.py` (ADR F0018) and a tap opens `/bills`.
- **Backups carry the four tables**, and deleting a workspace removes them.

## Consequences

- Nothing about a bill changes a balance, a report or a budget: those still read transactions. A bill paid by hand and never seen in an account stays only here.
- A bill in another currency than the paying transaction cannot be linked to it; it can still be marked paid by hand.
- The summary cards show one currency (the person's own when the month has it); a month with bills in several currencies lists them all but sums only that one.

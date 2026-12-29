# F0039. Receipts wait for their transaction

- Status: Accepted
- Date: 2026-12-24
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR 0037 (document reading), ADR F0035 (the items of a purchase), ADR F0017 (the card that made a charge), ADR 0041 (notifications)
- Changes: ADR F0035, for receipts from the queue only: items may be kept without a person saving them

## Context

A receipt is at hand when the purchase is made; its transaction arrives with a sync, hours or days later. Attaching one meant keeping the paper until then, finding the transaction and reading the items there. The receipt dialog (ADR 0037) reads one file and keeps it only while it is open.

## Decision

- **A receipt can be sent before its transaction exists.** It waits in `queued_receipts`, with up to as many photos as a transaction takes files. The Receipts page (`frontend/src/pages/receipts.tsx`) shows what needs a person and what waits; what was attached lately is on a tab of its own, which its notification opens.
- **It is read once, when sent**: the shop, the day, the total, the card's last digits and the items, by the workspace's document reading connection. Looking for the transaction asks no model.
- **It is looked for after the read, after every sync or import that lands rows, and every hour** (`backend/app/services/receipt_queue_matching.py`): the same amount, currency and direction, from 3 days before the receipt to 10 days after. Ignored rows, opening balances, a recurring item's expected row and transactions another receipt took are left out.
- **A purchase in installments is found by its first one**: marked 1/N by the bank, with an amount that is the receipt's total divided by N, give or take the cents that don't divide. The receipt goes on that first installment, under the same conditions as any other. One that fits by its amount alone gives way to a transaction of the whole total.
- **It is attached by itself only when a single transaction is possible and the shop's name or the card confirms it**, and that transaction has no file, no items and is no transfer. The name confirms with a distinctive word: words many shops share ("mercado", "restaurante", "pix") confirm nothing. A different card number refuses nothing, since a phone pays with a number of its own.
- **Everything else is asked**: several transactions, a name that confirms nothing, a date or total that could not be read, a link the person undid, and 10 days without a transaction. The person picks one, searches by name or amount, creates the transaction or discards the receipt.
- **The items are saved only when they add up to the receipt's total.** Otherwise they are left on the transaction as the proposal of ADR F0035. Items already there are never replaced.
- **What was read can be checked and corrected while the receipt waits**, in the same editor as a purchase's items. Items a person saved are kept on the transaction even when they don't add up, and a corrected total is looked for at once. Once attached, the items are the transaction's and are corrected there.
- **Attaching can be undone for 30 days.** It takes back what it left and nothing else: items saved again since then and other files stay. An undone receipt is never attached by itself again. After 30 days the receipt leaves the queue, and its attachments and items stay.
- **The person is told** when receipts were attached by themselves and when some need a decision (`receipt_linked`, `receipt_review`), in the app and through the channels they chose.

## Consequences

- Part of the agents module: with it off there is no route, page, job or import. No new outbound call: the same connection reads (ADR 0016).
- Purchases split between cards, with a tip on top, in installments with interest or in installments the bank does not mark have another amount and are linked by hand.
- A receipt keeps its own copy of the photos until it leaves the queue, so an attached one takes twice the space for 30 days.
- A read that failed for a passing reason is tried again by the hourly search, three times at most, before anyone is told.
- A pending row with a file is kept by the sync when the bank drops it, as with one attached by hand. It affects Enable Banking and plugin connections.
- Receipts still waiting are not part of the app's own backup file; attached ones are, as attachments and items.
- Access tokens don't reach these routes (ADR 0012).

## Enforced by

`backend/tests/test_receipt_queue.py` and `frontend/src/pages/receipts.test.tsx`.

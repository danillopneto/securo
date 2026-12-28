# F0045. An outside AI app sends a receipt it read

- Status: Accepted
- Date: 2026-12-28
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR F0039 (receipts wait for their transaction), ADR F0044 (the changes a token may make)

## Context

A person who shows a receipt to an AI app on the phone already has it read there. The only thing the app could do with it in Securo was create a transaction, which the bank then sends again. MCP carries text well and photos badly, and the queue of ADR F0039 already finds a receipt's transaction from what was read.

## Decision

- **The tool `propose_add_receipt` puts a receipt in the queue without photos**: shop, day, total and at least one item, as the app read them. From there it is a receipt like any other: searched for after each sync, attached by itself only when it is certain, asked otherwise, undone for 30 days.
- **It is a proposal**: the first call returns a preview and saves nothing. The preview says whether the items add up to the total and how many receipts of the same day and total are there already, perhaps the same one sent with its photos.
- **The items are a read, not a person's word**: kept with the purchase when they add up, left as a proposal to check when they don't.
- **The same receipt is refused twice**, known by its day, total, currency and the lines' amounts, since an app may write names another way each time.
- **Only apps outside Securo have it.** The app's own chat neither lists nor runs it: there the photos are sent on the Receipts page and kept.

## Consequences

- The photo stays in the other app. The transaction gets the items and no attachment.
- What the app misread is not caught when it still adds up. The items can be corrected on the Receipts page and on the transaction.
- Two purchases of the same day with the same lines' amounts are taken as one receipt; the second is sent with its photos.
- Nothing here asks a model, and no new call leaves Securo.

## Enforced by

`backend/tests/test_receipt_queue_typed.py` and `frontend/src/pages/receipts.test.tsx`.

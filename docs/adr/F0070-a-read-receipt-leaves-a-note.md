# F0070. A read receipt leaves a note on its transaction

- Status: Accepted
- Date: 2027-01-01
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR F0035 (the items of a purchase), ADR F0039 (receipts wait for their transaction), ADR F0045 (a receipt read by an outside AI app)
- Changes: ADR F0035, which left the transaction itself untouched: its empty note may now be filled in

## Context

The bank names a purchase by its shop: "amazon br sao paulo". The receipt attached to it says what was bought, but only to someone who opens it. In the list, two purchases at the same shop look the same.

## Decision

- **The model that reads a receipt also says what was bought**, in a few words and in the person's language. It is the same request, with one more field: no other call is made.
- **It becomes the transaction's note**, ending in "(written by AI)". A note is already shown in the list, searched, exported and editable, so nothing new is needed to see or correct it.
- **It never takes the place of a note.** It is written only where there is none, once: when a queued receipt is attached, or when the person saves the items of photos read on the transaction.
- **A receipt that doesn't say what was paid for leaves none**, such as a card slip or a transfer. The model is told not to guess from the shop's name.
- **Undoing a receipt takes its note back**, unless the note was changed since.
- **An outside AI app may send the same summary** with the receipt it read (`propose_add_receipt`).

## Consequences

- The mark is part of the note's text. It is in Portuguese or in English; the summary is in the person's language, or that of who owns the transaction when the photos are read on it.
- In a purchase in installments, the note is on the installment that has the receipt.
- A summary can be wrong, like anything read. It decides nothing by itself, but a rule with a condition on notes sees it like any other.
- Transactions whose receipts were read before this have no note. Transactions made by the receipt dialog of ADR 0037 get none either.

## Enforced by

`backend/tests/test_receipt_note.py` and `frontend/src/components/purchase-items-dialog.test.tsx`.

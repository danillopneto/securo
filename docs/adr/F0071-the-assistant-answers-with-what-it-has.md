# F0071. The assistant answers with what it has

- Status: Accepted
- Date: 2027-01-01
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR 0014 (agents), ADR F0035 (the items of a purchase), ADR F0039 (receipts wait for their transaction)
- Changes: ADR F0035, which answered nothing from a read before a person saved it

## Context

Asked what a roll of toilet paper had cost, the assistant searched the purchases' items five times and found nothing, though a receipt with it had been attached minutes before. Its items did not add up to its total, so they waited to be checked, and the search did not say so. The sixth call found the purchase by its note, and the limit of six rounds ended the run before the model could read that result.

## Decision

- **`search_purchase_items` also finds items read and not saved yet**, each marked `checked: false`. The tool tells the model to answer with them and to say they still have to be checked. A purchase with saved items answers with those alone, even while a new read of it waits.
- **After the last round of tools comes one more call, to answer.** It carries a notice, never stored, that no more tools can be called, and no tools, except to Claude, whose API may refuse a history with calls and no tools. A call made anyway is dropped.
- **The receipts screen says plainly that items are not saved**, in a notice with a button that opens them, and again when a receipt is attached by hand. What it says follows the purchase as it is now, not as it was when the receipt was attached, so saving ends the notice.
- **The limit notice stays** for when that call fails or says nothing.

## Consequences

- A figure misread from a receipt can now reach an answer, marked as not checked.
- The app's own searches (transactions, global) still find saved items only.
- Receipts still waiting for their transaction, and those read by the receipt dialog of ADR 0037 whose items were never saved, are not searched.
- A question that uses every round costs one more call to the model.

## Enforced by

`backend/tests/test_purchase_items.py`, `backend/tests/test_agents_executor.py`, `backend/tests/test_receipt_queue.py` and `frontend/src/pages/receipts.test.tsx`.

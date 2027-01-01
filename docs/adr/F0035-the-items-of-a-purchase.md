# F0035. The items of a purchase

- Status: Accepted, changed by ADR F0039 for receipts from the queue and by ADR F0071 for the assistant's answers
- Date: 2026-12-23
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR 0037 (reading documents with a model), ADR 0014 (agents), ADR 0043 (row security), ADR F0019 (bills from a transaction)

## Context

The bank says what a purchase cost, never what was in it. The receipt does, and a photo of it can already be attached to the transaction, but a photo cannot be searched: "how much did I pay for a kilo of garlic?" has no answer. The receipt reader (ADR 0037) reads lines too, but only to match or create a transaction: it keeps them out of sight, drops the ones without a price, stops at 100 and joins several images by listing everything twice.

A supermarket receipt is long. It takes several photos, and two photos in a row show some of the same lines, while the same product may truly be printed twice.

## Decision

- **Items hang off a transaction and never change it** (`app/models/purchase_item.py`). `purchase_items` keeps description, quantity, unit, unit price and price; `purchase_receipts` what the receipt says they add up to, with discounts and added charges, in the receipt's own currency. The transaction's amount, category and reports take nothing from them.
- **A read is a proposal.** `purchase_item_reads` holds one read per transaction, running in the background; the person corrects it and saves, or discards it. Nothing is kept, searched or answered from before that. A receipt the receipt reader had already read is offered the same way, without a second read.
- **The photos are the transaction's attachments**, read in the order shown, up to 12, all in one request to the workspace's document reading connection (`app/services/purchase_items_reader.py`). A busy model (503) is asked again twice.
- **The model transcribes, the app decides what is repeated.** Asked to merge the photos itself, a model drops real repeats or keeps false ones, and nobody can tell which. So it writes down every photo whole, and `merge_photos` joins them:
  1. by the line numbers the receipt prints, when every line has one and they agree;
  2. else where the end of a photo equals the start of the next (same price, much the same name), the longest such stretch;
  3. when more than one length fits, as with equal products in a row, the one that adds up to the receipt's total.
- **The screen shows whether it adds up:** the items' sum against the receipt's total, with the difference. A line without a price (part of a combo) is kept.
- **A screen of its own** (`frontend/src/components/purchase-items-dialog.tsx`): from the row's context menu, from a button in the transaction's dialog, and from a mark on the rows that have items. It is not part of the transaction form.
- **Finding:** the transaction list's search and the global search also match item names, ignoring accents, within the workspace. In the transaction list, a row found by an item says which, with its price. Agents get the read-only tool `search_purchase_items`.
- **Typing items needs no model.** With the agents module off or no connection chosen, the photos and the read button are hidden and the rest works.

## Consequences

- Photos go to the workspace's LLM provider, as in ADR 0037; no new outbound call or switch is added.
- An agent created before this has a fixed tool list and needs `search_purchase_items` enabled on its page.
- Receipts abbreviate names ("DETERG NEUT"). Search matches what is printed, or what the person corrected it to; the tool tells the agent to try short words.
- Without line numbers and without a legible total, equal products in a row across the edge of two photos are taken for the overlap. The missing amount cannot be shown then, since there is no total to compare with.
- Items and receipts are in backups; a read not saved yet is not. They are deleted with the transaction. A synced hold that has items is kept rather than removed, as one with an attachment is.

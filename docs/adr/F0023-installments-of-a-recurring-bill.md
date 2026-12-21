# F0023. Installments of a recurring bill

- Status: Accepted
- Date: 2026-12-21
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR F0019 (bills to pay and receive), ADR 0010 (migrations)

## Context

The bills page (F0019) lists each occurrence of a recurring item, but not which installment it is. The spreadsheet it replaces names them: a mortgage at 37 of 350, a washing machine at 3 of 12. Many of these series began long before the item was entered here, so counting from the item's start date gives the wrong number.

## Decision

- **The person names one occurrence's number, and every other one is counted from it.** `bill_details` gains `installment_anchor_date` (an occurrence's due date), `installment_anchor_number` and an optional `installment_total` (migration fork014). The dialog for a recurring bill asks "this installment" and "of how many" for the occurrence it was opened on, so nothing needs to be worked out by hand. The numbers are computed on each read in `app/services/bill_installments.py`, along the same schedule the bills use; none is stored per month.
- **A skipped occurrence takes no number.** The installment it would have been moves to the next occurrence, as a payment holiday does. Numbering a skipped occurrence is refused (`bill_installment_skipped`).
- **A total ends the series.** With a total, the recurring item's `end_date` is set to the nominal date of the last installment, and moved again when an occurrence is skipped or brought back, so forecasts and generation stop there too. This is the one change the bills page makes to a recurring item. Clearing the numbers leaves the end date as it is.
- **What is not an installment shows none**: an occurrence numbered below 1 or past the total (as after a later edit of the item on the Recurring page) has no number.
- **Only the bills page shows it**, as a badge beside the name ("04/12", "37/350"). The Recurring page, which comes from upstream, is unchanged.

## Consequences

- Editing the item's schedule on the Recurring page (its frequency, day or start) renumbers the occurrences around the anchor, and its end date is only recomputed on the next change here.
- A series without a total is numbered forever, and its end date is left to the person.

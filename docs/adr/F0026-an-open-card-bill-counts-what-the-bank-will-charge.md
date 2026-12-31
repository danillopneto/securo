# F0026. An open card bill counts what the bank will charge

- Status: Accepted
- Date: 2026-12-22
- Origin: this fork (on the fork's own line, like F0001)
- Changed by: [F0063](F0063-an-open-card-bill-has-one-total.md) (the card says the same total)
- Relates to: ADR F0024 (card bills on the bills page), ADR F0025 (pending card rows take the forecast bill)

## Context

The bills page shows a card's cycle that has not closed yet by summing its rows (`_charges` in `app/services/bill_card_service.py`). Two things kept that sum well below what the bank's app showed for the same bill:

- **Ignored categories.** The sum left out rows in a category marked ignored, as the reports do. A purchase in such a category ("lent to someone") is billed all the same: one Ultravioleta bill was R$ 321,10 short.
- **Installments not reported yet.** Some banks (the WIN card) send a purchase's next installment only once the bill that carries it closes. The open bill held the new purchases (R$ 3.052) and none of the installments of older ones; the bank's app showed R$ 8.395. Other banks (Itaú's Ultravioleta) send every future installment as a pending row, and need nothing.

## Decision

- **A charge counts whatever its category.** Only a row ignored on its own is left out of an open cycle's sum; a credit in an ignored category stays out, as before.
- **An open cycle adds the installments the bank has not reported** (`_installments_to_come`). Installments are grouped by purchase (purchase date, number of installments, description without its "n/m"). A purchase whose newest row is on the latest closed bill or later, and whose installments go on, adds that row's amount for the installment that falls due in the cycle, unless a row for it is already there (matched by purchase date, count, number and an amount within R$ 1, not by the description, which a bank may write otherwise once the row posts). A purchase whose newest row was ignored adds nothing; one that stopped before the latest closed bill (paid off early) adds nothing.
- **Only open cycles are estimated.** A published bill keeps the bank's total, and a closed cycle read from rows keeps its rows.
- Nothing is written: the estimate is part of the total and gives way to the bank's rows as they come.

## Consequences

- The bills page's open card bills come close to the bank's app before they close. The card's own page (upstream) still sums its rows only, so the two can differ until the bill closes.
- An estimate can be off by the cents banks spread over installments, or by a purchase paid off early in the current cycle, until the bill closes.

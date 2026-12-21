# F0025. A pending card row takes the bill the bank forecasts

- Status: Accepted
- Date: 2026-12-21
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR 0018 (credit card accounting), ADR F0024 (card bills on the bills page)

## Context

A card row's bill is its `effective_date`, set by `apply_effective_date` in `app/services/credit_card_service.py`: a manual override first, then the due date of the bill the bank links the row to, then cycle math from the row's date and the card's close and due days.

Itaú lists the next installment of a purchase before it posts, still pending and linked to no bill, dated on the bill's due day: the last installment of a purchase on a card that closes on the 3rd and is due on the 9th came dated 9 January. Cycle math reads a date after the close as the next cycle and files it in February, one bill late. The same row carries `creditCardMetadata.billForecastDate`, "2027-01", the month of the bill the bank expects it in. Card rows that a card's close day cannot place (none set) get their own date as their bill, which is wrong for every pending purchase.

What `billForecastDate` means changed at the provider around mid-2026: on rows posted before then it named the month the bill closed, one month before the one it is due in; on later rows and on every pending row it names the month the bill is due.

## Decision

- **A pending card row not linked to a bill takes the bill the bank forecasts**: the card's due day in the `billForecastDate` month, clamped to the month's last day, read in `app/services/card_bill_forecast.py` (`forecast_due_date`). It sits between the bank's linked bill and cycle math in `apply_effective_date`, so every path that files a row (sync, a change to the card's close or due day, manual edits) reads it the same way.
- **A manual override and a linked bill still win.** A posted row is filed by the bill the bank links it to, and is not read from the forecast, whose meaning on older rows was different.
- **Nothing happens without a due day or a well-formed month.**
- **A forecast whose bill would fall due before the charge is ignored.** C6 sends pending rows with the month the bill closes (an annual fee on 29 September forecast "2026-09"); read as the due month it would file the charge in a bill due before it, so cycle math decides.

## Consequences

- A scheduled installment shows in the bill the bank will charge it in, on the card's page and on the bills page, before it posts.
- The hook is three lines in an upstream function; the rest lives in the fork's file. An upstream change to `apply_effective_date` may conflict when merged.
- If the provider changes the field's meaning again, only pending rows are filed by it, until they post and the bank links them to their bill.

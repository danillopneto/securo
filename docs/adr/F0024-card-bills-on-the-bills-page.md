# F0024. Credit-card bills on the bills page

- Status: Accepted
- Date: 2026-12-21
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR F0019 (bills to pay and receive), ADR 0085 (whether a card bill was paid), ADR 0018 (credit card accounting)

## Context

The spreadsheet the bills page replaces lists the card bill (Nubank, due on the 10th) among the month's bills, and it is the largest of them. The page (F0019) listed only recurring items and one-off bills, so the month's main payment was missing. The card's page already knows each bill and whether it was paid (ADR 0085).

## Decision

- **Each open credit card adds the bill that falls due in the month** (`source: "card"`), named as the person named the card (`shown_name`), read in `app/services/bill_card_service.py`. A published bill (`credit_card_bills`) gives its total. A card with no published bills, or a cycle the bank has not published yet, gives its charges less refunds in the cycle, by `effective_date`, as the card's page reads them.
- **Paid is read from the card, never recorded here.** A published bill takes the card's own settlement (`get_bill_settlements`). A cycle read from rows takes the card's current settlement when it is that cycle, and is otherwise settled by the payments the card received between its close and the next close. Payments the bank only scheduled make it scheduled. A published bill that lists its own payments is also settled by that list, and the reading that finds more of it paid wins: the card's settlement gives a payment made on the close day to the bill before, as for a card that closes on its due day, while a bank that closes a week before the due date and is paid that same day lists the payment on the bill it paid. The same list settles a bill whose close is unknown. A bill with nothing to pay is left out. Marking it paid, linking a transaction or skipping it is not offered: the row links to the card's page. A past bill the card cannot settle (its close unknown) is left out rather than shown as late.
- **A cycle that has not closed is shown open, for what it holds so far**, marked "open bill, partial", and is never late. Future months therefore show the card's bill as it grows, installments already charged included.
- **The card's owner looks after it**: `Account.user_id`, the member who created or connected the card (the owner the accounts list already names), while a member of the workspace; otherwise nobody. There is no setting for it.
- **A recurring bill charged on a card is counted once.** It stays listed, marked with the card's name (`on_card`), but leaves the month's totals, is never late and raises no due-day notification: its money leaves with the card's bill.
- **No due-day notification for a card bill yet.**
- **A Source filter can leave card bills out**, with recurring and one-off bills as its other choices, among the page's filters. Totals follow it, as they follow every filter. The choice is remembered in the browser (`securo:bills:sources`) and used on the next visit; a link that names its sources wins, and clearing the filters forgets it.

## Consequences

- When the person who connected a card is not the one who pays it, the bill shows the wrong person; changing that needs a setting this decision leaves out.
- One payment for a shared credit line lands on one of its cards, so another card of the line may read as unpaid here, as each card does on its own page.
- A recurring bill on a card is paid, on this page, only by its own matching or by hand, as before.

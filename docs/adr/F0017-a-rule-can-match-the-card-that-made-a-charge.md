# F0017. A rule can match the card that made a charge

- Status: Accepted
- Date: 2026-12-20
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR 0076 (the rules' last line), ADR F0006 (each person's view is a Collection)

## Context

One credit card account holds the holder's card and its additional and virtual cards: Itaú's Ultravioleta shows one bill for all of them. Pluggy names the card behind each purchase (`creditCardMetadata.cardNumber`, its last four digits), and the sync already keeps it on the row as `Transaction.card_masked_number`. A rule could not read it, so an additional card given to a relative (here, the user's mother's, ending 6942) could not send its purchases to her own category: the account is shared with the holder's purchases, and the descriptions ("Supermercado Globo") say nothing about who bought.

## Decision

- **`card_masked_number` is a rule condition field.** `rule_service` accepts it, the engine reads it like any other column, and the rule editor offers it as "Card ending" in every language.
- **It is text.** Only the text operators are accepted (equals, ends with, contains...); a numeric comparison of four digits would mean nothing, and the route refuses it with the field's name.
- **A row without a card never matches**, not even "is not 6942": a purchase on a checking account, or an older row from before the sync kept the card, is not "another card". The same rule already holds for `provider_category`.
- **Preview reads it too**: the column joins the few the preview loads, so the editor's table shows the same rows saving would change.

## Consequences

- Only connections that report the card fill the column (Pluggy today). Elsewhere the condition matches nothing.
- A rule on a card and a rule on a merchant can both fit one purchase; as everywhere, the lower priority wins. A card rule meant to override should sit before the others.

## Enforced by

- `backend/tests/test_rule_card_number.py`: the engine on each operator, no card never matching, preview and apply touching only that card's purchases, numeric operators refused.
- `frontend/src/lib/rule-condition-operators.test.ts`.

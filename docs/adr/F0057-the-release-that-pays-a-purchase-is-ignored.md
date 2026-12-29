# F0057. The release that pays a purchase from a savings box is ignored

- Status: Accepted
- Date: 2026-12-29
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR F0033 (the second line of a savings box movement)

## Context

ADR F0033 ignores the bare line Mercado Pago prints beside each savings box movement. A withdrawal made to pay a Mercado Livre purchase has another bare line: "Liberação de dinheiro", a debit, beside "Dinheiro retirado Cofrinho Mercado Livre", a credit. Its amount is 0.9% to 2% above the credit, so the two never matched and the release counted as money that left the account.

The live feed shows it is the box's side: on one day the account received 149.41 and 4.90, paid 152.35 and put 1.96 back, which adds up to zero only without the two releases beside them. All four releases there had their withdrawal at most 0.23 seconds away.

## Decision

`backend/app/services/reserve_mirror_service.py` reads a "Liberação de dinheiro" debit as the bare line of a withdrawal, under every rule of ADR F0033, except that its amount may be up to 5% above what the account received.

- A release without a withdrawal beside it counts, and so does a credit with the same words: that is the money of a sale.
- "Dinheiro reservado" and "Dinheiro retirado" still need equal amounts.

## Consequences

- Rows synced before this change are not touched; they are ignored by hand.
- A purchase paid straight from the box, with no withdrawal line at all, still counts as leaving the account. Nothing in the feed tells it apart.

## Enforced by

`backend/tests/test_reserve_mirror.py`.

# F0033. The second line of a savings box movement is ignored

- Status: Accepted
- Date: 2026-12-23
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR 0093 (reserved balances as assets), ADR F0032 (an ignored category leaves reports, not balances), ADR F0057 (the line of a withdrawal that pays a purchase)

## Context

Mercado Pago's feed prints a deposit in a savings box (a "cofrinho") twice in the checking account: "Dinheiro reservado Cofrinho X", a debit, and "Dinheiro reservado", a credit of the same amount. A withdrawal comes as "Dinheiro retirado Cofrinho X", a credit, and "Dinheiro retirado", a debit. The bare line is the box's side of the movement, and the box is not an account here (ADR 0093). Counted, it cancels the real one, so the account looks as if the money had never left and every earlier balance is off by the amount. Since ADR F0032 its category no longer hides that.

On the live instance every bare line had exactly one partner, written at most 0.2 seconds away. Transfer detection had also paired some bare lines with the Pix that funded the box, instead of the Pix received.

## Decision

- **A sync ignores the bare line of each pair it brings** (`app/services/reserve_mirror_service.py`, called from `_set_aside_card_mirrors` in `app/services/connection_service.py`), before transfer detection. The account's opening balance is then reconciled.
- **A bare line set aside is never half of a transfer**: detection skips it (`is_set_aside`, read in `_pool` of `app/services/transfer_detection_service.py`), in this sync or a later one, so the Pix that funded the box pairs with the Pix received. Other ignored rows are paired as before.
- **A pair** is a bare line and one that names a box, in the same account, with the same verb, amount and currency, opposite types and at most one second apart. Each line is in one pair at most.
- **The bank's own words and time are read**, from `raw_data`, so a renamed row is still recognised. A line without a time of day is not matched.
- **Pluggy only**, since the wording and the time come from its payload.
- **History and people's choices stay**: a pair is looked at only when the running sync wrote one of its lines, so a line someone brings back is not ignored again. A line already linked as a transfer or split is left alone.

## Consequences

- Rows synced before this change are not touched; they are ignored by hand.
- If Mercado Pago changes the wording, the lines count again until the rule follows.

## Enforced by

`backend/tests/test_reserve_mirror.py`.

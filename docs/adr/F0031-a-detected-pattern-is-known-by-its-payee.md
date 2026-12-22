# F0031. A detected pattern is known by its payee

- Status: Accepted
- Date: 2026-12-22
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR 0077 (recurring records created when transactions land), ADR F0019 (bills to pay and receive)

## Context

Detection (ADR 0077) skips a pattern an existing record already stands for, comparing them by merchant key: the record's description, or the key it was detected under. Two records were made twice on the live instance:

- "Spotify (Marlla)" had been detected while the bank printed the sender's document number as the payee, then renamed. Once the bank printed her name instead, the pattern's key matched neither, and "Marlla Kemilly Vieira Pinheiro" was created beside it.
- "Spotify (Nayara)" had been made by hand under that name, and the same happened.

Both records already named the payee on the bills page (`BillDetail.payee_id`), the same payee the synced transactions were filed under.

## Decision

- A record that names the payee of a pattern's latest transaction stands for that pattern when direction, cadence and amount band also match, as detection checks them (`app/services/recurring_payee_match.py`, hooked into `_create_from_patterns` in `app/services/recurring_detection_service.py`).
- The payee stands in for the name only: another amount from the same payee, or the same amount from another payee, is still a pattern of its own.
- A record that names no payee is compared as before.

## Consequences

- Renaming a detected record, or making one by hand, no longer brings it back as a duplicate once its payee is set on the bills page.
- The hook is a few lines in an upstream file; the logic is in the fork's own module.

# F0053. What an investment pays is not a recurring record

- Status: Accepted
- Date: 2026-12-29
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR 0077 (recurring records created when transactions land), ADR F0052 (payouts read from the bank's credits)

## Context

Detection (ADR 0077) makes a record of any credit that repeats with a similar amount. A real estate fund pays every month within that band, so records were made of three funds' yields. Their forecasts had the amount of an earlier month and stayed pending beside the real credit, and a forecast already written outlives the record when it is deleted. Deleting one stops only its own words: some banks print the units held ("RENDIMENTO 90 ABCD11"), so buying more makes a new pattern.

## Decision

`_create_from_patterns` in `backend/app/services/recurring_detection_service.py` skips a pattern whose credits are payouts of an asset here, as F0052 reads them (`payout_bank_service.credit_ids`).

- A record made by hand, or one that exists, is not touched.
- The forecast's suggestions, which write nothing, stay as they are.
- A credit of a ticker nobody here has, or of a kind F0052 does not read, is detected as before.

## Consequences

- Forecasts already written stay until deleted.
- The hook is a few lines in an upstream file; what a payout is stays defined in one place.

## Enforced by

- `backend/tests/test_recurring_payouts.py`

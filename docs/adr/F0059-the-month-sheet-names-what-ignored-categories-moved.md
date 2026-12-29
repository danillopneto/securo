# F0059. The month sheet names what ignored categories moved

- Status: Accepted
- Date: 2026-12-29
- Origin: this fork (on the fork's own line, like F0001)
- Extends: ADR 0102, [F0032](F0032-an-ignored-category-leaves-reports-not-balances.md), [F0055](F0055-a-card-payment-in-an-ignored-category-counts-in-its-month.md)

## Context

The month sheet ends on the real account balance, and what no movement explains is one last line, "Other". An ignored category leaves the reports but not the balances (ADR F0032), so its rows went into that line without a name. Someone who files transfers and loans in ignored categories saw thousands on a line that opened nothing.

## Decision

`_outside_items` in `backend/app/services/month_sheet_service.py` lists, among the other movements:

- each row of the cash accounts in an ignored category, by name, date and amount. A transfer between two of the accounts is still not listed, and of a card payment only what goes beyond the bill is;
- the balance an account began with in the month, with the account's name.

A row ignored on its own is still not listed: the person asked not to see that one.

## Consequences

- No total changes, only how much of "Other movements" has a name.
- "Other" is left with what nothing names: what exchange rates did to the balance, or rows ignored one by one on an account whose balance is the bank's.
- A transfer whose two sides were never paired shows as two lines that cancel out.

## Enforced by

`backend/tests/test_month_sheet_ignored.py`.

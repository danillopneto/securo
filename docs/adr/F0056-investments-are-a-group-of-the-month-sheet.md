# F0056. Investments are a group of the month sheet

- Status: Accepted
- Date: 2026-12-29
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR 0102 (the month sheet), ADR F0055 (card payments in ignored categories)

## Context

The month sheet lists what is neither income nor spending as "other movements": transfers, loans, investments and what nothing names. Money put into a CDB or a Treasury bond is a choice the person follows every month, and it was lost among the rest.

## Decision

Movements in the default Investments category get a group of their own in the sheet, beside the others, with its total, its colour and its name in the chart.

- **Which rows**: the category's name, in any language the app gives the default category, as `category_defaults` compares names. The Transfers category moves money between accounts, so it stays among the other movements, and so does a loan.
- **The sign stays**: money put in is negative, money taken out or matured is positive, as it moves the balance.
- `backend/app/services/month_sheet_investments.py` only marks the movements (`investment` on each one). `outside` still holds all of them, and the screen takes the marked ones off it.

## Consequences

- No balance, forecast or report changes, and no row does.
- A category renamed to something else, such as "Treasury", stays among the other movements.
- An investment filed in an ignored category stays unnamed among the other movements, as everything ignored does.

## Enforced by

- `backend/tests/test_month_sheet_investments.py`
- `frontend/src/components/month-sheet-investments.test.tsx`

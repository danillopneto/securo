# F0048. A report names the account and colours the amount

- Status: Accepted
- Date: 2026-12-28
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR 0070 (routines), ADR 0014 (AI agents)

## Context

The daily summary listed two equal charges of the same day. They were on two people's cards, but the agent got the bank's name for both accounts, the same one, and when asked it named the wrong account. The app already knew the name the person gave the account, its owner and the label of the card.

## Decision

- **`list_transactions` returns `account_label`**, written by the app for the agent to copy: the account's shown name, its owner's first name in brackets when another open account has the same name, and then the card's label, or its ending without one ("Ultravioleta (Ana) · Virtual"). Two accounts of the same name and owner, or in a workspace of one person, are told apart by the end of their number. `account_name` is now the shown name too.
- **The owner is who added the account**, as on the accounts page, not who made the purchase.
- **A listed transaction's signed amount is coloured** in a routine's report: green for money in, red for money out, with no arrow. Only an amount with a sign and a currency, after a bar and at the end of the line, so a sentence about spending more never turns green.
- **The report has its colours in the chat too.** The API marks the messages a routine's run wrote (`routine_report`), up to the first question; the answers after it stay plain, since nobody asked them for the marks.

## Consequences

- The sign and the account appear only if the routine's instructions ask for them; an older routine reads as before.
- An outside AI app with a token sees the owner's first name and the card's label as well.

## Enforced by

`backend/tests/test_transaction_account_label.py`, `backend/tests/test_agent_routines.py` and `frontend/src/components/agents/markdown.test.tsx`.

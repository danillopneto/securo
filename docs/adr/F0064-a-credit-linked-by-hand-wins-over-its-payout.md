# F0064. A credit linked by hand wins over its payout

- Status: Accepted
- Date: 2026-12-31
- Origin: this fork (on the fork's own line, like F0001)
- Changes: [F0051](F0051-payouts-count-in-the-holdings-returns.md) (never twice)
- Relates to: [F0052](F0052-payouts-are-read-from-the-banks-credits.md), ADR 0094 (upstream's links)

## Context

Upstream lets a person link bank credits to a holding, several at once since v0.30.0. The fork already writes the same money from the payouts page. F0051 told them apart by amount, per holding, once an hour. So a new link counted twice until the next run, and for good when the payout was shared between two brokers' holdings and the link named one.

## Decision

- **The link stands and the payout's rows go.** The payout stays on the payouts page.
- **The credit is what is compared**: a payout read from the bank is known by its transaction; one from a statement by the whole credit's amount, within five days, linked to a holding of that asset. One credit stands for one payout.
- **At once**: linking, changing or removing a payout on a holding refreshes the rows right after it is saved (`follow_links` in `backend/app/services/payout_income_service.py`), in a transaction of its own. If it fails, the link stays and the hourly run settles it.

## Consequences

- Linking only part of a credit leaves the rest out of the returns: the person said where the money belongs.
- A link made by a rule outside a sync still waits for the hourly run.

## Enforced by

- `backend/tests/test_payout_incomes.py`

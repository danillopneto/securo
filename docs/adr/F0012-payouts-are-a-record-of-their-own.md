# F0012. What investments pay is a record of its own, read from statements

- Status: Accepted
- Date: 2026-12-16
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR F0009 (the stock market page), ADR F0011 (classes of investments), ADR 0006 (bank sync)

## Context

Profit on the stock market page and on the investments report is value minus cost. Dividends, interest and funds' yields are not in it, and nothing said how much each investment paid.

Banks do report most of them as transactions, but with no link to the asset, with the ticker sometimes cut short, and only since the account was connected. Two people of one workspace can also hold the same ticker, so a ticker alone does not say whose it is.

## Decision

A **payout** is a row of a new table, `payouts`, shown on its own page.

- **It stands alone.** A payout never creates a transaction, and never changes an asset, a balance or a report. The same money may also be a transaction in a bank account, and is not counted twice.
- **Three sources**: B3's "Movimentação" spreadsheet, the monthly PDF of Inter's US account, and typing one in. The readers are pure functions in `backend/app/services/payout_statements.py`, with no language model and no outbound call.
- **Nothing is dropped silently.** A B3 row with money of a kind the reader does not know is shown before importing. Inter's rows must add up to the statement's own total, or the file is refused. One unreadable file stops the whole upload.
- **Importing again is safe.** Rows are the same payout when source, day, kind, code and amount match, and equal rows are told apart by how many there are: two brokers can pay the same amount on the same day. The name is not compared, since funds change names.
- **The person is chosen, never guessed.** B3's file does not say whose it is. An upload can be undone whole.
- **The asset is found when read**, by the person and the code (ticker, bond code, ISIN or name), never by the code alone. It is not stored for imported rows, so a connection made again does not lose them. A payout with no asset keeps its place: positions closed years ago paid too.
- **A deleted imported row is kept, hidden**, so next month's statement does not bring it back.
- **Amounts** are what was received, after tax, in the currency it was paid in. The exception is interest on CDBs, other taxed bank titles and treasury bonds: B3 gives it before income tax, and the tax depends on each purchase, so it is shown as B3 gives it and marked. Totals use the stored rate of the day.
- **Where**: `/api/payouts` (`backend/app/api/payouts.py`), part of the assets module and of the `assets` token scope. The page is `frontend/src/pages/payouts.tsx`, with its types and requests in `frontend/src/lib/payouts.ts`. The history opens on this month, and its period bar (`frontend/src/components/period-bar.tsx`) is a copy of the reports' one.

## Consequences

- The history is as fresh as the last import.
- Payouts of B3 positions are dated by payment. Dates announced and not paid yet are not here.
- **The active Collection narrows the page** to the payouts of the assets in its wallets. An asset held in two wallets counts in both, since a statement does not say which is which. A position closed long ago is in no wallet, so a payout with no asset follows its person: it counts when the Collection has a wallet of theirs and, if it has accounts at all, an account of theirs. A Collection with only some of a person's wallets therefore still shows all their closed positions.
- Inter's yearly total tells when an earlier month was not imported. Interest on idle cash is in that total and is no payout, so it can read as missing.
- A change of layout in either file makes the import refuse it until the reader is updated.

## Enforced by

- `backend/tests/test_payouts.py`: the readers, importing twice, duplicates, undo, whose asset it is, who can write, the workspace boundary.
- `frontend/src/pages/payouts.test.tsx`, `frontend/src/lib/payouts.test.ts`.
- `backend/tests/api_contract/baseline.json`.

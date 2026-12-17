# F0016. A CRI, CRA or debenture shows who owes it

- Status: Accepted
- Date: 2026-12-17
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR F0015 (a fixed-income holding's terms), ADR F0010 (correcting a synced holding)

## Context

F0015 showed the `issuer` Pluggy reports. On a CDB, an LCI or an LCA that is the bank that owes the money. On a CRI, CRA or debenture bought through Inter it is not: every one of them comes as "INTER DISTRIBUIDORA DE TITULOS E VALORES MOBILIARIOS LTDA", the broker that sold and holds the bond. Their names are built from it too ("DEBENTURES - INTER DISTRIBUIDORA…"), so two debentures looked the same. Pluggy's payload has a `debtor` field, but on a live instance it came empty for all 67 fixed-income holdings. The only field that tells the bonds apart is `code` (`CMIN22`, `STBP45`, or a registry code such as `24I1980390` for a CRI).

## Decision

- **The bank is called the distributor.** For Pluggy subtypes `CRI`, `CRA` and `DEBENTURES`, `terms_from_metadata` moves the `issuer` it reads into `distributor` and leaves `issuer` empty. Other fixed income keeps its issuer. The terms also carry `subtype` (lower case) and `code`.
- **The debtor is the one typed, or else the bank's.** A new column, `assets.entered_debtor` (migration `fork010`), holds what the person types in the synced holding's dialog (F0010). It lives apart from `external_metadata` because each sync replaces that blob whole, so a sync never erases it. Only a synced CRI, CRA or debenture takes one; anywhere else the route answers 422. A blank value takes it back. When nothing is typed, `debtor` is the payload's `debtor`, should a bank ever send it.
- **On the holding's line**, before the rate: the debtor, or the code when there is none. **In the detail panel**: debtor, code and distributor.
- **Nothing is fetched.** Finding the debtor from the code would mean an outbound call to the B3 or Anbima (ADR 0016), behind its own switch. No free, stable source was found, so it is left out.

## Consequences

- Until someone types it, a CRI or CRA shows a registry code that means little by itself. A debenture's code usually names the company.
- The holding's name stays the one the sync sends.

## Enforced by

- `backend/tests/test_fixed_income_terms.py`: distributor instead of issuer on the three subtypes, the typed debtor over the bank's, typing, keeping across a sync and clearing it, refused on a CDB, too long, a viewer refused.
- `frontend/src/lib/fixed-income.test.ts`, `frontend/src/pages/assets-fixed-income.test.tsx`, `frontend/src/components/synced-holding-dialog.test.tsx`.

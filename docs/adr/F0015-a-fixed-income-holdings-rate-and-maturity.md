# F0015. A fixed-income holding shows its rate and maturity

- Status: Accepted
- Date: 2026-12-17
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR 0006 (bank connections), ADR F0010 (correcting a synced holding)

## Context

A CDB, LCA or Treasury bond synced from Pluggy already stored its maturity in `assets.maturity_date`, and its rate, grace period, issuer and tax exemption in `external_metadata`, the provider's raw payload. None of it was on screen, and a manual holding had no way to get a maturity at all: the edit route did not take one. Someone with dozens of bonds across banks kept a spreadsheet just to see what pays how much and when it ends.

## Decision

The Assets page shows those terms; nothing is fetched or stored anew.

- **The rate is read when the asset is.** `terms_from_metadata` in `backend/app/services/fixed_income_terms.py` turns the payload into `fixed_income_terms` on every asset read: `index` (`cdi`, `selic`, `ipca` or `pre`), `percent` of a CDI or Selic index, `spread` on top of it or the whole fixed rate, `grace_period_date`, `issuer`, `tax_exempt`. Pluggy words the same rate several ways (IPCA + 7.9% as `rate=100, fixedAnnualRate=7.9` or as `rate=7.9` alone; a "CDI" bond with `rate=0, fixedAnnualRate=14.52` is fixed-rate), and those shapes, taken from a live instance, are the tests. An index it does not know, such as IGP-M, gives no rate rather than a wrong one.
- **On the holding's line**, after its type: the rate ("113% CDI", "IPCA + 7,9%", "Pré 14,52%") and the maturity. Within 30 days the maturity reads "vence em 12 dias" in amber (amber-700 on the light card, 5.03:1; amber-400 on the dark card, 10.41:1); after it, "venceu …". No column was added: the table also holds stocks and funds, where it would stay empty.
- **In the detail panel**, a "Condições do título" block lists maturity, rate, grace period, issuer and income tax, each only when known.
- **The maturity can be typed** for a holding of type `investment`, in the manual form and in the synced holding's dialog (F0010), and cleared. A sync that reports a maturity replaces it; one that reports none keeps it. The dialog says so.

## Consequences

- Only Pluggy's payload is read. Another provider's fixed income shows its maturity, if it stores one, and no rate.
- The rate is the one contracted, not what the bond earned; the profit columns still say that.
- A holding typed by hand gets a maturity but no rate: there is no field for it.

## Enforced by

- `backend/tests/test_fixed_income_terms.py`: every rate shape seen, unreadable payloads, the asset list, typing and clearing the maturity, a viewer refused, a sync with and without a maturity.
- `frontend/src/lib/fixed-income.test.ts`, `frontend/src/pages/assets-fixed-income.test.tsx`, `frontend/src/components/synced-holding-dialog.test.tsx`.

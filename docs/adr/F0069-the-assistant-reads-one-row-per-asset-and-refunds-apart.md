# F0069. The assistant reads one row per asset, and refunds apart from spending

- Status: Accepted
- Date: 2026-12-31
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR 0086 (a credit in a spending category is money back), ADR F0040, ADR F0066

## Context

Two of the routines' reports were wrong on real data. The market's close listed TRXF11 twice among the three biggest falls, because two wallets hold it and the tool gives a row per holding. The day's summary said R$ 90.00 had been spent on a day whose only movement in a spending category was R$ 90.00 coming back: the net was -90, and the model dropped the sign.

## Decision

- **`get_stock_portfolio` takes `merge_wallets`**, off by default: one row per asset, adding up the wallets that hold it, with `wallets` and `asset_ids` in place of `wallet` and `asset_id`. `up` and `down` then count an asset once. Totals and results stay the same money.
- **A sum with a part missing is left out**, not given as if whole: one wallet with no known cost leaves the merged row without one.
- **What has another price is not merged**: a holding the bank stopped showing (ADR 0106), or one outside the session.
- **`aggregate` says what was spent and what came back**, as `spent` and `money_back` in `overall`, both positive, for a sum of expenses. `value` stays the net, the number the app's reports show.

## Consequences

- A report that shows both gives a spending total that is not the net one of the reports page; the difference is the refunds beside it.
- A routine only gets this when its instructions ask for `merge_wallets`, and quote `spent` and `money_back`.
- Each bucket of `aggregate` still has the net alone.

## Enforced by

`backend/tests/test_agents_investment_tools.py` and `backend/tests/test_agents_mcp_tools.py`.

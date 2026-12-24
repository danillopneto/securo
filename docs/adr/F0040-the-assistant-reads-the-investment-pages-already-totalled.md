# F0040. The assistant reads the investment pages, already totalled

- Status: Accepted
- Date: 2026-12-24
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR 0014 (AI agents), ADR F0009, ADR F0011, ADR F0012, ADR F0013, ADR F0021, ADR F0028, ADR F0038

## Context

The assistant could list assets and measure a portfolio's return, but knew nothing of the Stock market page, the payouts or the Investments report, fixed income's rates and maturities included. Those pages receive rows and total them in the browser, and a small model given rows adds them up wrong.

## Decision

- **Six read-only tools, one per view**, in `backend/mcp_server/tools/investments.py`: `get_investments_report` (every class, fixed income included), `get_stock_portfolio`, `get_market_overview`, `get_price_history`, `list_payouts` and `list_payout_assets`.
- **They read through the pages' own services**, so the chat and the screen show one number.
- **Totals come added up**, from `backend/app/services/investment_summary_service.py`, over every matching row even when fewer are listed. The descriptions tell the model to quote them.
- **What is missing is said**: holdings with no cost, price, rate or maturity date are counted, never treated as zero without a word.
- **They follow the active collection** as the pages do, and belong to the assets module.
- **`get_price_history` looks up only what the page would**: the workspace's listed holdings, the market tab's items and the Treasury bonds on sale. No new outbound call: quotes come through the pages' caches and switches (ADR 0016).

## Consequences

- The same totals are written twice, here and in `frontend/src/lib/stock-market.ts`, `payouts.ts` and `market-watch.ts`. A change to how a page totals has to be made in both.
- An agent whose tools were already chosen does not get these by itself: they are switched on in its Tools tab.
- The tools show data. Whether to buy or sell is not for them, nor for the assistant, to say.

## Enforced by

`backend/tests/test_agents_investment_tools.py` and `backend/tests/test_agents_collection.py`.

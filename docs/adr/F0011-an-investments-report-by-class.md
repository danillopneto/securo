# F0011. An investments report sorts every holding by class

- Status: Accepted
- Date: 2026-12-16
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR F0009 (the stock market page), ADR F0010 (corrected types), ADR F0004 (an optional report tab), ADR 0093 (reserves as assets)

## Context

The stock market page charts where the money is and what it earned, but only for what trades on an exchange. Fixed income is often the larger part, and it has no live price, no change today and no average price, so on that page most of its columns would be empty. The net worth report lists accounts and assets one by one, with no classes and no profit.

## Decision

An **Investments** tab on the reports page draws the stock market page's two charts over every open investment.

- **What is listed**: every asset held today and not archived, except property (`real_estate`, `vehicle`, `valuable`).
- **Class and type** are worked out when read and stored nowhere, in `classify` (`backend/app/services/investments_service.py`). The asset's own type wins, as the person can correct it. A generic "investment" takes what the bank reports (`external_metadata`: a CDB, a treasury bond). One typed by hand is read from the first word of its name, if that is a known title ("LCD BNDES 2030"). A reserve is its own class. What is left is "unclassified".
- **One number on both screens**: exchange-traded holdings come from `get_stock_market`, with its shared quote cache; the rest is worth what the assets page says. No new outbound call.
- **Grouped by asset**, holdings with one ticker, or one name when there is no ticker, are one: the same bond at two brokers adds up.
- **Shared parts**: the filter bar and the charts are the stock market page's (`frontend/src/components/stock-filter-bar.tsx`, `frontend/src/components/stock-charts.tsx`), with the class as one more filter and grouping.
- **Where**: `GET /api/investments` (`backend/app/api/investments.py`), read-only, part of the assets module and of the `assets` token scope. The tab is `frontend/src/components/reports/InvestmentsReport.tsx`, with its types in `frontend/src/lib/investments.ts`.

## Consequences

- The tab is optional in the library, like the categories-by-month one: it is added from "Manage" on the reports page.
- It shows today, so the page's period controls are hidden on it.
- Profit is value minus cost. Interest and dividends already paid out are not in it, so a title that pays along the way looks worse than it is; the tab says so, and [F0014](F0014-profit-counts-payouts-beside-the-plain-one.md) adds them on request.
- A savings box has no known cost: it counts in the value and not in the profit.
- A bank's savings box that is a CDB underneath (Nubank's) is reported as a CDB, and is fixed income here.
- Titles with one name and different maturities are one when grouped by asset.

## Enforced by

- `backend/tests/test_investments.py`: the classes, where each value comes from, what is left out, conversions, the workspace boundary, who can read it.
- `frontend/src/components/reports/InvestmentsReport.test.tsx`.
- `backend/tests/api_contract/baseline.json`.

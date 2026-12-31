# F0065. The stock market page says when an exchange is closed

- Status: Accepted
- Date: 2026-12-31
- Origin: this fork (on the fork's own line, like F0001)
- Changed in part by: [F0066](F0066-the-days-result-is-of-one-session.md) (the day's result is of one session)
- Relates to: [F0009](F0009-a-stock-market-page-over-the-same-holdings.md) (the stock market page), [F0020](F0020-todays-result-and-the-dollar-on-the-stock-market-page.md) (today's result), ADR 0016 (outbound calls)

## Context

On a holiday the page looks as on any day: the last session's prices, with no word that nothing trades. With holdings on B3 and in New York, one can be closed while the other is not.

## Decision

- **A quiet bar above the quotes** says which exchange is closed today, the day it is back and, when the other one trades, that it does. It is neutral, as a closed market is no problem. On a day all of them trade, there is no bar.
- **Only the exchanges of the holdings** in the active collection. A symbol with the suffix SA is on B3 and one with no suffix in New York, NASDAQ included, which keeps the same days. Other exchanges are not mentioned.
- **The days come from the `holidays` package**, already used for the bank calendars, so no service is asked.
- **Whole days only**, by the person's own today. Opening hours and half days are left out.

## Consequences

- A close called at short notice is not known, and a change in an exchange's calendar arrives with an update of the package.
- The bar does not change today's result, which still adds each holding's last session. With one exchange closed, that is two different days.

## Enforced by

- `backend/tests/test_exchange_calendar.py`: B3's announced days for 2027, the next session and which exchanges are there.
- `frontend/src/pages/stock-market.test.tsx`.

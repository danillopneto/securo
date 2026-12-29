# F0049. A routine lists what arrived since its last report

- Status: Accepted
- Date: 2026-12-29
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR 0070 (routines), ADR 0009 (today is the workspace's), ADR F0048 (what a report shows)

## Context

The daily summary has a part for transactions that arrived late: dated yesterday, sent by the bank after yesterday's report. The model was asked to find them by comparing the list with the text of its past reports. In trials it repeated ones already told and left out new ones, whatever the wording. A run was also told the time in UTC, so one after 21:00 in São Paulo dated its report the next day.

## Decision

- **`list_transactions` takes `new_since_last_report`**, which returns only the transactions stored since the routine's previous finished run. The app picks them by when the row was stored, not by its date. The other filters still apply.
- **A failed run does not count as a report; a silent one does**: it looked and had nothing to tell. On the first run everything is new.
- **Each run notes the rows of its last hour** in its own `data`, and the next run reads that hour again without them. A sync stamps rows before it commits them, so a row can appear after a run with an earlier stamp.
- **It works only in a routine's run**, found by the call's conversation. Anywhere else the tool says so instead of returning everything.
- **A run reads the time on the workspace's clock**, for now, its last run and its past reports.

## Consequences

- A routine uses it only if its instructions ask for it.
- A row the bank sends again under a new id, stored as a new one, is listed again.
- A transaction that lands while a run is reading may be told in that run and again in the next.
- Shares of group expenses kept in another workspace are not in this list.

## Enforced by

`backend/tests/test_routine_news.py`.

# F0042. The dashboard shows the active collection's goals

- Status: Accepted
- Date: 2026-12-24
- Origin: this fork (numbered on the fork's own line, like the `fork` migrations, so upstream's ADR numbers never collide with it)

## Context

The collection picked in the header narrows the dashboard, but its goals widget kept showing the workspace's first three goals. Someone looking at their own money still saw the family's goals.

## Decision

With a collection active, the dashboard's goals widget shows only the goals that belong to it:

- **Account, wallet**: the goal's account or wallet is in the collection.
- **Asset**: the asset's wallet is in the collection. An asset in no wallet belongs to no collection.
- **Net worth**: the goal follows that same collection (ADR F0005).
- **Manual goals and those on the whole workspace** belong to no collection, so they show only with none active.

`GET /api/goals/summary` takes `collection_id` and filters before it applies its limit, so a goal past the third place is still found. A collection of another workspace answers 404. With no goal left, the widget is not shown, as when there are no goals.

## Consequences

- A goal's amount does not change with the header's choice; only which goals are listed does.
- The Goals page still lists every goal.

## Enforced by

- `backend/tests/test_goal_collection.py`: each kind of goal, the limit applied after the filter, an empty collection, another workspace's collection.
- `frontend/src/pages/dashboard.test.tsx`: the widget asks for the active collection's goals and is not shown when there are none.

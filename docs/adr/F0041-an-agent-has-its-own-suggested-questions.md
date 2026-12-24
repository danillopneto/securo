# F0041. An agent has its own suggested questions

- Status: Accepted
- Date: 2026-12-24
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR 0014 (AI agents), ADR F0040 (the investment tools)

## Context

An empty chat suggested three questions from one fixed list about spending, whatever the agent does. The investments agent offered questions on budgets and recurring transactions, which it has no tools to answer.

## Decision

- **Each agent may have up to five questions of its own**, typed one per line in its form and shown in that order. An agent without any keeps the general, translated list.
- **They live in `Agent.extra["starter_questions"]`**, which the API already carries, so there is no migration. The API checks their number and length; `extra`'s other keys stay free-form.
- **They are written by the person, in their language**, and not translated. They are not guessed from the agent's tools: having a tool does not say what the agent is for.

## Consequences

- Saving an agent replaces the whole `extra`, so the form keeps the keys it does not know.
- Older clients that ignore the key keep showing the general list.

## Enforced by

`backend/tests/test_agents_starter_questions.py`, `frontend/src/lib/starter-questions.test.ts` and `frontend/src/components/agents/starter-questions-field.test.tsx`.

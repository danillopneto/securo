"""The transactions a routine has not reported yet, and the clock it reads (ADR F0049)."""
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

import mcp_server.tools  # noqa: F401
from app.agents.models.conversation import Conversation
from app.agents.models.routine import AgentRoutine, AgentRoutineRun
from app.agents.services import routine_news_service, routine_service
from app.models.transaction import Transaction
from app.models.workspace import Workspace
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY, ToolInputError

NOW = datetime(2026, 12, 28, 23, 45, tzinfo=timezone.utc)
YESTERDAY = NOW - timedelta(days=1)


@pytest.fixture
async def routine(session, test_workspace, test_user, test_agent):
    row = AgentRoutine(
        workspace_id=test_workspace.id, agent_id=test_agent.id, user_id=test_user.id, name="Day",
        instructions="Sum up the day.", schedule={"frequency": "daily", "time": "20:45"},
    )
    session.add(row)
    await session.commit()
    return row


@pytest.fixture
def ran(session, routine, test_user, test_agent):
    """A run of the routine started at `at`, in a conversation of its own."""
    async def _ran(at, status="reported", *, of=None, note=True):
        conv = Conversation(
            workspace_id=routine.workspace_id, user_id=test_user.id, agent_id=test_agent.id, channel="routine",
        )
        session.add(conv)
        await session.flush()
        run = AgentRoutineRun(
            workspace_id=routine.workspace_id, routine_id=(of or routine).id, scheduled_for=at, started_at=at,
            status=status, conversation_id=conv.id, data={},
        )
        session.add(run)
        if note:
            await routine_news_service.note_seen(session, run)
        await session.commit()
        return run
    return _ran


@pytest.fixture
def arrive(session, test_account, test_user):
    async def _arrive(description, at, *, day=date(2026, 12, 27)):
        session.add(Transaction(
            id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_account.workspace_id, account_id=test_account.id,
            description=description, amount=Decimal("30"), currency="BRL", type="debit", date=day, source="sync",
            created_at=at,
        ))
        await session.commit()
    return _arrive


@pytest.fixture
def news(session, test_user, test_workspace):
    async def _news(run, **kwargs):
        ctx = CallContext(
            user_id=test_user.id, workspace_id=test_workspace.id, conversation_id=run.conversation_id if run else None,
        )
        result = await REGISTRY["list_transactions"].handler(
            session=session, ctx=ctx, new_since_last_report=True, limit=50, **kwargs
        )
        assert result["total"] == len(result["items"])
        return {row["description"] for row in result["items"]}
    return _news


async def test_only_what_arrived_since_the_last_report(ran, arrive, news):
    await arrive("told", YESTERDAY - timedelta(hours=3))
    await ran(YESTERDAY)
    await arrive("late", YESTERDAY + timedelta(hours=3))
    assert await news(await ran(NOW, "running")) == {"late"}


async def test_other_filters_still_apply(ran, arrive, news):
    await ran(YESTERDAY)
    await arrive("late", NOW - timedelta(hours=2))
    await arrive("old", NOW - timedelta(hours=2), day=date(2026, 12, 1))
    assert await news(await ran(NOW, "running"), from_date="2026-12-26") == {"late"}


async def test_nothing_new_is_an_empty_list_not_everything(ran, arrive, news):
    await arrive("told", YESTERDAY - timedelta(hours=3))
    await ran(YESTERDAY)
    assert await news(await ran(NOW, "running")) == set()


async def test_a_row_committed_after_the_run_with_an_earlier_stamp_is_not_lost(ran, arrive, news):
    await arrive("told", YESTERDAY - timedelta(minutes=5))
    await ran(YESTERDAY)
    await arrive("still syncing", YESTERDAY - timedelta(minutes=2))
    assert await news(await ran(NOW, "running")) == {"still syncing"}


async def test_a_run_from_before_the_note_counts_from_its_start(ran, arrive, news):
    await arrive("told", YESTERDAY - timedelta(minutes=5))
    await ran(YESTERDAY, note=False)
    await arrive("late", YESTERDAY + timedelta(minutes=5))
    assert await news(await ran(NOW, "running")) == {"late"}


async def test_a_failed_run_told_nothing_and_a_silent_one_looked(ran, arrive, news):
    await ran(YESTERDAY - timedelta(days=1), "silent")
    await arrive("late", YESTERDAY - timedelta(hours=5))
    await ran(YESTERDAY, "failed")
    assert await news(await ran(NOW, "running")) == {"late"}


async def test_the_first_run_has_reported_nothing(ran, arrive, news):
    await arrive("any", YESTERDAY)
    assert await news(await ran(NOW, "running")) == {"any"}


async def test_another_routines_report_does_not_count(session, routine, ran, arrive, news):
    other = AgentRoutine(
        workspace_id=routine.workspace_id, agent_id=routine.agent_id, user_id=routine.user_id, name="Week",
        instructions="Sum up the week.", schedule=routine.schedule,
    )
    session.add(other)
    await session.commit()
    await ran(YESTERDAY - timedelta(days=1))
    await arrive("late", YESTERDAY - timedelta(hours=5))
    await ran(YESTERDAY, of=other)
    assert await news(await ran(NOW, "running")) == {"late"}


async def test_asked_outside_a_routine_it_says_so(session, test_workspace, test_user, news):
    with pytest.raises(ToolInputError, match="routine's run"):
        await news(None)
    chat = AgentRoutineRun(conversation_id=uuid.uuid4())
    with pytest.raises(ToolInputError, match="routine's run"):
        await news(chat)


async def test_a_run_reads_the_workspaces_clock(session, routine, ran, monkeypatch):
    workspace = await session.get(Workspace, routine.workspace_id)
    workspace.timezone = "America/Sao_Paulo"
    routine.last_run_at = YESTERDAY
    past = await ran(YESTERDAY)
    past.created_at, past.report = datetime(2026, 12, 28, 1, 0, tzinfo=timezone.utc), "Rent is due."
    await session.commit()

    class Late(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 29, 0, 10, tzinfo=timezone.utc)

    monkeypatch.setattr(routine_service, "datetime", Late)
    text = await routine_service._context(session, routine, past)
    # Ten past nine in the evening of the 28th there, already the 29th in UTC.
    assert "It is now 2026-12-28 21:10 (America/Sao_Paulo)" in text
    assert "last ran 2026-12-27 20:45 (America/Sao_Paulo)" in text
    assert "Your report of 2026-12-27 22:00 (America/Sao_Paulo)" in text

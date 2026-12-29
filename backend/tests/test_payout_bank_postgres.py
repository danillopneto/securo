"""The bank's payouts on real PostgreSQL, which enforces their link to the credit
on a restore and when the credit is deleted (ADR F0052)."""

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.core.database import get_async_session
from app.main import app
from tests.test_payout_bank import (  # noqa: F401 -- rerun on PostgreSQL
    account,
    credit,
    read,
    statement,
    test_a_backup_brings_them_back_with_their_credit_and_answer,
    test_a_deleted_or_changed_credit_is_followed,
    test_the_statement_takes_the_place_of_the_credit,
)


@pytest_asyncio.fixture
async def session(postgres_sessions):
    async with postgres_sessions() as session:
        yield session
        await session.rollback()


@pytest.fixture
def clean_db(postgres_sessions):
    """Each test starts in a fresh per-test PostgreSQL schema."""


@pytest_asyncio.fixture
async def client(postgres_sessions, monkeypatch):
    async def pg_session():
        async with postgres_sessions() as session:
            yield session

    monkeypatch.setitem(app.dependency_overrides, get_async_session, pg_session)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client

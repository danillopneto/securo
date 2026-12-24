"""A receipt's installments on real PostgreSQL.

The query multiplies a numeric by a smallint and compares cents, and
PostgreSQL's types and rounding are not SQLite's.
"""

import pytest
import pytest_asyncio

from tests.test_receipt_queue import (  # noqa: F401 -- rerun here, with their fixtures
    purchase,
    read_queue,
    ready,
    send,
    storage,
    test_the_first_installment_takes_the_receipt,
    test_the_whole_total_wins_over_an_installment_by_chance,
    test_what_is_not_its_first_installment,
)


@pytest_asyncio.fixture
async def session(postgres_sessions):
    async with postgres_sessions() as session:
        yield session
        await session.rollback()


@pytest.fixture
def clean_db(postgres_sessions):
    """The reused user fixture starts in a fresh per-test PostgreSQL schema."""

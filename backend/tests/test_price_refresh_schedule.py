"""The daily price refresh runs once, after the exchanges held here close."""

from datetime import datetime, time
from zoneinfo import ZoneInfo

import pytest

from app.worker import celery_app


@pytest.mark.parametrize("month", [1, 7])
def test_the_daily_prices_are_read_after_the_markets_close(month):
    schedule = celery_app.conf.beat_schedule["refresh-market-prices-daily"]["schedule"]
    assert (len(schedule.hour), len(schedule.minute)) == (1, 1)
    [hour], [minute] = schedule.hour, schedule.minute
    assert celery_app.conf.timezone == "UTC"

    run = datetime(2026, month, 15, hour, minute, tzinfo=ZoneInfo("UTC"))
    new_york, sao_paulo = (run.astimezone(ZoneInfo(z)) for z in ("America/New_York", "America/Sao_Paulo"))

    assert new_york.time() > time(16, 0)
    # B3's session ends by 18:00; the same day there, so the row is that day's.
    assert sao_paulo.time() > time(18, 0)
    assert sao_paulo.date() == new_york.date() == run.date()

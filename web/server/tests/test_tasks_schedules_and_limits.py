"""Background tasks' schedules and provider limits (requirements S13.4): a daily task is due at
its time of day in its own time zone, whatever the machine's; the provider limits are one set
for every run, and a wait on them ends when the server stops, however short."""

import datetime as dt
import threading
import time

import pytest

from moolakata.tasks import (
    Daily,
    Every,
    Later,
    ProviderLimits,
    Stopping,
    TaskContext,
    TaskRun,
    Tasks,
)


@pytest.fixture
def tokyo(monkeypatch):
    """The machine's local time far from both UTC and Chicago, so a day or a result read in
    local time rather than the task's own time zone or UTC shows."""
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def at(hour: int, zone: str) -> Daily:
    return Daily(lambda: (dt.time(hour), zone))


def test_a_daily_task_is_due_on_its_own_time_zones_day_and_said_in_utc(tokyo):
    """S13.4: Chicago's 11 PM after a run at 10 PM Chicago (already the next day in UTC and in
    Tokyo) is that same Chicago evening, given in UTC."""
    last = dt.datetime(2026, 9, 2, 3, tzinfo=dt.UTC)  # Sep 1, 10 PM in Chicago
    due = at(23, "America/Chicago").next_due(last, last)
    assert due == dt.datetime(2026, 9, 2, 4, tzinfo=dt.UTC)  # Sep 1, 11 PM in Chicago
    assert due.utcoffset() == dt.timedelta(0)


def test_a_daily_task_never_run_is_due_at_its_latest_time_at_or_before_start():
    """S13.4: a day missed runs once at start: never run, the run due is the latest at its
    time of day, the start's own day once that time has passed, else the day before."""
    started = dt.datetime(2026, 9, 2, 15, tzinfo=dt.UTC)
    assert at(8, "UTC").next_due(None, started) == dt.datetime(2026, 9, 2, 8, tzinfo=dt.UTC)
    assert at(18, "UTC").next_due(None, started) == dt.datetime(2026, 9, 1, 18, tzinfo=dt.UTC)
    assert at(15, "UTC").next_due(None, started) == started


def test_a_provider_without_limits_is_called_at_once():
    limits = ProviderLimits(clock=lambda: 0.0)
    assert limits.delay("unlimited") == 0
    limits.acquire("unlimited", threading.Event())


def test_a_wait_on_a_providers_limits_ends_when_the_server_stops_however_short():
    """S13.4: a task waiting on its provider's limits stops with the server, even for a wait
    under a second; past LONGEST_WAIT it ends at once with Later."""
    clock = [0.0]
    limits = ProviderLimits(clock=lambda: clock[0])
    limits.set("massive", [(1, 60)])
    stop = threading.Event()
    ctx = TaskContext("prices", stop, limits)
    ctx.wait_for("massive")  # the first call, at once
    stop.set()
    clock[0] = 59.5  # half a second left in the window
    with pytest.raises(Stopping):
        ctx.wait_for("massive")


def test_the_calls_one_run_makes_count_against_the_next_runs_limits():
    """S13.4: every run of every task waits on the same provider limits, so a provider's
    hourly call made by one run holds the next past the longest wait (Later)."""
    ended = threading.Semaphore(0)
    tasks = Tasks(record=lambda name, run: ended.release())

    def body(ctx):
        ctx.limits.set("tiingo", [(1, 3600)])
        ctx.wait_for("tiingo")

    tasks.register("prices", body, None)
    try:
        for _ in range(2):
            tasks.run_now("prices")
            tasks.tick()
            assert ended.acquire(timeout=30)
        assert tasks.status()["prices"]["lastError"] == Later.__name__
        assert tasks.limits.delay("tiingo") > 3000
    finally:
        tasks.stop()


def test_a_task_registered_with_its_last_run_shows_it_and_is_due_from_it():
    """S13.4: the last run and error recorded before a restart are what Settings shows, and the
    next run counts from it."""
    started = dt.datetime(2026, 9, 2, 12, tzinfo=dt.UTC)
    last = TaskRun(
        started=dt.datetime(2026, 9, 2, 11, tzinfo=dt.UTC),
        finished=dt.datetime(2026, 9, 2, 11, 5, tzinfo=dt.UTC),
        error="TaskError: Tiingo answered 401",
    )
    tasks = Tasks(now=lambda: started)
    tasks.register("prices", lambda ctx: None, Every(3600), last=last)
    try:
        assert tasks.status() == {
            "prices": {
                "running": False,
                "lastRun": last.started,
                "lastFinished": last.finished,
                "lastError": "TaskError: Tiingo answered 401",
                "nextRun": dt.datetime(2026, 9, 2, 12, tzinfo=dt.UTC),
            }
        }
    finally:
        tasks.stop()


def test_a_tick_starts_a_scheduled_task_at_its_due_instant_from_its_last_run():
    """S13.4: a tick starts a task once its schedule's next run has come, at that instant on:
    counted from its last run, or from the start for one never run; a task with no schedule
    runs only when asked."""
    started = dt.datetime(2026, 9, 2, 12, tzinfo=dt.UTC)
    now = [started]
    ran: list[str] = []
    ended = threading.Semaphore(0)
    tasks = Tasks(record=lambda name, run: ended.release(), now=lambda: now[0])

    def body(ctx):
        ran.append(ctx.name)

    tasks.register("prices", body, Every(3600, first_after=30))
    hour_ago = TaskRun(started=started - dt.timedelta(hours=1))
    tasks.register("prune", body, Every(3600, first_after=30), last=hour_ago)
    tasks.register("backups", body, None)
    try:
        tasks.tick()  # prune is due now, an hour after its last run
        assert ended.acquire(timeout=30)
        assert ran == ["prune"]
        now[0] = started + dt.timedelta(seconds=29)
        tasks.tick()
        assert ran == ["prune"]
        now[0] = started + dt.timedelta(seconds=30)  # prices' first run, 30 s after start
        tasks.tick()
        assert ended.acquire(timeout=30)
        assert ran == ["prune", "prices"]
    finally:
        tasks.stop()

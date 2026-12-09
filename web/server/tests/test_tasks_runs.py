"""Background tasks' runs (requirements S13.4, S13.6): a run asked for before the tasks start
waits for the first tick, a tick starts every task due past one still running, a task's next
run is the earlier of its schedule's and the one it asked for, and stopping the server stops
the runs without waiting on them."""

import datetime as dt
import threading

from moolakata.tasks import Every, TaskRun, Tasks

START = dt.datetime(2026, 9, 2, 12, tzinfo=dt.UTC)


class Gated:
    """A task's body that holds its worker until the test opens the gate, so a run is seen
    while it is still going. The gate's timeout only ends a run a broken stop never released."""

    def __init__(self) -> None:
        self.gate = threading.Event()
        self.began = threading.Event()
        self.finished = threading.Event()

    def __call__(self, ctx) -> None:
        self.began.set()
        self.gate.wait(10)
        self.finished.set()


def test_asking_for_a_task_not_registered_says_so():
    """Backup Now and Refresh Prices refuse when their task isn't there (S13.8.7)."""
    tasks = Tasks()
    try:
        assert tasks.run_now("backups") is False
    finally:
        tasks.stop()


def test_a_run_asked_for_before_the_tasks_start_waits_for_the_first_tick():
    """S13.4: until the tasks have started, a run asked for starts at the first tick, which
    shows it running, and a tick while it runs doesn't start it again."""
    body = Gated()
    ended = threading.Semaphore(0)
    tasks = Tasks(record=lambda name, run: ended.release())
    tasks.register("backups", body, None)
    try:
        assert tasks.run_now("backups") is True
        assert tasks.status()["backups"]["running"] is False
        tasks.tick()
        assert tasks.status()["backups"]["running"] is True
        assert body.began.wait(30)
        tasks.tick()
        body.gate.set()
        assert ended.acquire(timeout=30)
        assert tasks.status()["backups"]["running"] is False
    finally:
        body.gate.set()
        tasks.stop()


def test_a_tick_starts_every_task_due_past_one_still_running():
    """S13.4: a long run holds only its own task: the mail asked for behind it still starts."""
    slow = Gated()
    tasks = Tasks()
    tasks.register("backups", slow, None)
    tasks.register("mail", lambda ctx: None, None)
    sent = threading.Event()
    try:
        tasks.run_now("backups")
        tasks.tick()
        assert slow.began.wait(30)
        tasks.run_now("mail", lambda run: sent.set())
        tasks.tick()
        assert sent.wait(30)
    finally:
        slow.gate.set()
        tasks.stop()


def test_a_tasks_next_run_is_the_earlier_of_its_schedules_and_the_one_it_asked_for():
    """S13.4: a run that asks to run again in ten minutes, of a task due again in a minute,
    is next run in a minute; a task with no schedule is next run when it asked."""
    ended = threading.Semaphore(0)
    tasks = Tasks(record=lambda name, run: ended.release(), now=lambda: START)

    def body(ctx):
        ctx.again(600)

    tasks.register("quotes", body, Every(60))
    tasks.register("links", body, None)
    try:
        for name in ("quotes", "links"):
            tasks.run_now(name)
        tasks.tick()
        assert ended.acquire(timeout=30) and ended.acquire(timeout=30)
        status = tasks.status()
        assert status["quotes"]["nextRun"] == START + dt.timedelta(seconds=60)
        assert status["links"]["nextRun"] == START + dt.timedelta(seconds=600)
    finally:
        tasks.stop()


def test_a_run_learns_the_server_is_stopping_and_records_so():
    """S13.6: a run checking as it goes ends once the server stops, and its last run says so."""
    gate = threading.Event()
    began = threading.Event()
    runs: list[TaskRun] = []
    ended = threading.Semaphore(0)

    def record(name, run):
        runs.append(run)
        ended.release()

    def body(ctx):
        ctx.check()  # not stopping yet: carries on
        began.set()
        gate.wait(30)
        ctx.check()

    tasks = Tasks(record=record)
    tasks.register("links", body, None)
    try:
        tasks.run_now("links")
        tasks.tick()
        assert began.wait(30)
        tasks.stop()
        gate.set()
        assert ended.acquire(timeout=30)
        assert [r.error for r in runs] == ["stopped when the server stopped"]
    finally:
        gate.set()
        tasks.stop()


def test_stopping_doesnt_wait_on_a_run_and_one_waiting_for_a_worker_never_starts():
    """S13.6: the server stops without waiting on a run still going, and a run still waiting
    for a worker is dropped, not started after the stop."""
    first, second = Gated(), Gated()
    tasks = Tasks(workers=1)
    tasks.register("backups", first, None)
    tasks.register("links", second, None)
    try:
        tasks.run_now("backups")
        tasks.run_now("links")
        tasks.tick()  # both launched: the second waits for the one worker
        assert first.began.wait(30)
        tasks.stop()
        assert not first.finished.is_set()
    finally:
        first.gate.set()
        second.gate.set()
        # Joining the worker is the only way to know nothing is left to run.
        tasks._pool.shutdown(wait=True)
    assert first.finished.is_set()
    assert not second.began.is_set()


def test_a_run_a_stop_cut_off_is_made_again_once_the_server_is_back():
    """S13.6: the stop doesn't wait for a run, so one it cut off (its last run says so) runs
    again at the next start, a daily backup the same day; one that ended runs at its time."""
    from moolakata.tasks import STOPPED, Daily

    now = dt.datetime(2026, 12, 9, 12, 0, tzinfo=dt.UTC)
    ran = []
    for error in (STOPPED, None, "OSError"):
        tasks = Tasks(now=lambda: now)
        last = TaskRun(started=now - dt.timedelta(hours=9), finished=now, error=error)
        tasks.register("backups", lambda ctx: None, Daily(lambda: (dt.time(3, 0), "UTC")), last)
        tasks.tick()
        ran.append(tasks._tasks["backups"].running or tasks._tasks["backups"].last is not last)
        tasks.stop()
    assert ran == [True, False, False]

"""Long work's jobs (requirements S13.8.7): a job's id, its states while its work runs and once it
ends, its result, and how long it is kept (schema.md §4.4)."""

import datetime as dt
import threading

import pytest

from moolakata import clock, ids
from moolakata.dev.waits import eventually
from moolakata.jobs import KEEP, Jobs


def test_a_job_is_named_by_an_id_of_its_own_kind():
    """schema.md §1.4: an id is its kind's prefix, an underscore and a UUIDv7; a job's is `Job`,
    as `/ui/api/jobs/{id}` carries it."""
    job = Jobs().create("import", "User_a")
    assert ids.prefix_of(job.id) == "Job" and ids.is_id(job.id, "Job")


def test_a_started_job_runs_its_work_on_its_own_thread_and_ends_with_the_dict_it_returns():
    """S13.8.7: while its work runs the job is `running`, and the work is given the job itself
    (to report progress on); it ends `done` with the dict the work returned as its result. The
    work's thread never holds a stopping server (S13.6: it stops once requests in flight end)."""
    seen = []
    jobs = Jobs()

    def work(job):
        me = threading.current_thread()
        seen.append((job, job.state, me.daemon))
        return {"added": 3, "skipped": 1}

    job = jobs.start("import", "User_a", work)
    eventually(lambda: job.finished is not None, what="the job ended")
    assert seen == [(job, "running", True)]
    assert (job.progress, job.result, job.error) == (1.0, {"added": 3, "skipped": 1}, None)
    assert job.finished is not None


def test_a_job_ends_and_is_announced_when_it_is_done_or_has_failed_and_not_before():
    """S13.8.7, S12.6: the live stream announces a job's end, whichever end it was."""
    seen = []
    jobs = Jobs(announce=seen.append)
    failed, done = jobs.create("import", "User_a"), jobs.create("import", "User_a")
    jobs.update(failed, state="running")
    assert seen == [] and failed.finished is None
    jobs.update(failed, state="failed", error={"code": "failed", "message": "OSError"})
    assert seen == [failed] and failed.finished is not None
    jobs.update(done, state="done", progress=1.0)
    assert seen == [failed, done] and done.finished is not None


def test_a_finished_job_is_kept_until_a_day_after_it_ended():
    """schema.md §4.4: a job is kept a day; a moment short of that it is still there."""
    jobs = Jobs()
    at = dt.datetime(2026, 3, 2, 9, 0, tzinfo=dt.UTC)
    try:
        clock.fix(at)
        job = jobs.create("import", "User_a")
        jobs.update(job, state="done")
        clock.fix(at + KEEP - dt.timedelta(seconds=1))
        jobs.create("import", "User_a")
    finally:
        clock.fix(None)
    assert jobs.get(job.id, "User_a") is job


@pytest.mark.xfail(strict=True, reason="walk: an expiry counts from its instant on")
def test_a_finished_job_is_gone_from_the_instant_its_day_is_up():
    """schema.md §4.4: a job is kept a day; like every expiry, it counts from its instant on."""
    jobs = Jobs()
    at = dt.datetime(2026, 3, 2, 9, 0, tzinfo=dt.UTC)
    try:
        clock.fix(at)
        job = jobs.create("import", "User_a")
        jobs.update(job, state="done")
        clock.fix(at + KEEP)
        jobs.create("import", "User_a")
    finally:
        clock.fix(None)
    assert jobs.get(job.id, "User_a") is None

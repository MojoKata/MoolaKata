"""The server as main.py builds it at unlock: its background tasks and start-up work."""

import pytest

from moolakata import runtime
from moolakata.app import Server
from moolakata.config import RefuseStart
from moolakata.dev import waits
from moolakata.ids import SYSTEM
from moolakata.runtime import build
from moolakata.store import maintenance


def test_build_registers_every_background_task(keyed_config, master_key):
    server = Server(config=keyed_config)
    build(server, master_key)
    try:
        assert set(server.tasks.status()) == {
            "backups",
            "pruning",
            "certificate",
            "prices",
            "mail",
            "alerts",
            "alert-summaries",
            "options",
            "bitcoin",
            "links",
            "linked-copies",
            "host-events",
            "quotes",
            "courier",
        }
        assert server.tasks.run_now("prices")
        # The Watchlist's quotes at the interval Settings › Prices sets, read at each run (S4.4.1).
        assert server.tasks._tasks["quotes"].schedule.minutes() == 120
    finally:
        server.db.dispose()


def test_the_hourly_prune_clears_a_lapsed_sign_up_requests_password_hash(keyed_config, master_key):
    """A request whose link lapsed unopened keeps no password hash; one still within its
    hours, or waiting for the admins, keeps it (schema.md §4.4.1)."""
    import datetime as dt

    from moolakata import clock, ids
    from moolakata.store.entities.users import SignupRequest

    server = Server(config=keyed_config)
    build(server, master_key)
    try:
        now = clock.now()
        made = {}
        with server.db.tx(unscoped="test") as s:
            for name, status, hours in [
                ("lapsed", "confirming", -1),
                ("open", "confirming", 1),
                ("waiting", "waiting", -1),
            ]:
                req = SignupRequest(
                    id=ids.new_id("Sgnup"),
                    displayName=name,
                    username=name,
                    email=f"{name}@shaw.family",
                    passwordHash="hash",
                    sex="female",
                    status=status,
                    confirmBy=now + dt.timedelta(hours=hours),
                )
                s.add(req)
                made[name] = req.id
        server.tasks._tasks["pruning"].run(None)
        with server.db.read(unscoped="test") as s:
            kept = {n: s.get(SignupRequest, rid).passwordHash for n, rid in made.items()}
        assert kept == {"lapsed": None, "open": "hash", "waiting": "hash"}
    finally:
        server.db.dispose()


def test_a_failure_after_the_store_opens_leaves_the_server_locked(
    keyed_config, master_key, monkeypatch
):
    """The server is locked again, not half open, and a restore's follow-up is kept for the next
    unlock."""
    (keyed_config.data_dir / maintenance.RESTORED_MARK).write_text('{"at": null}')

    def fail(*a):
        raise RuntimeError("a secret that will not open")

    monkeypatch.setattr(runtime, "check_restored", fail)
    server = Server(config=keyed_config)
    with pytest.raises(RuntimeError):
        build(server, master_key)
    assert server.store is None and not server.ready
    assert (keyed_config.data_dir / maintenance.RESTORED_MARK).exists()
    monkeypatch.undo()
    build(server, master_key)
    try:
        assert server.store is not None
        assert not (keyed_config.data_dir / maintenance.RESTORED_MARK).exists()
        assert maintenance.restore_report(keyed_config) is not None
    finally:
        server.tasks.stop()
        server.db.dispose()


def _task(server, name):
    """A registered background task's body, run once here, as the tasks run it."""
    import threading

    from moolakata.tasks import TaskContext

    runtime.register_tasks(server)
    stop = threading.Event()
    server.tasks._tasks[name].run(TaskContext(name, stop, server.tasks.limits))
    return stop


def test_the_mail_task_sends_what_waits_with_smtp_as_settings_have_it(server, monkeypatch):
    """S16.2: with emails waiting, the task sends them by Settings › Email's SMTP, its password
    opened with the server's secrets key, through the egress guard (S13.5), stopping when the
    server does; with none, it asks nothing of SMTP."""
    from moolakata import settings
    from moolakata.mail import SMTP_SECRET
    from moolakata.store.repos import secrets as secret_repo

    mailer = server.services.mailer
    sent = []
    monkeypatch.setattr(
        mailer, "send_waiting", lambda smtp, guard, stop: sent.append((smtp, guard, stop))
    )
    _task(server, "mail")
    assert sent == [], "nothing waiting"
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "smtpHost", "smtp.home.lan", SYSTEM)
        secret_repo.put(s, server.keys.secrets, *SMTP_SECRET, "an smtp password", SYSTEM)
    monkeypatch.setattr(mailer, "waiting", lambda: ["an email"])
    stop = _task(server, "mail")
    [(smtp, guard, given)] = sent
    assert smtp.host == "smtp.home.lan" and smtp.password == "an smtp password"
    assert guard is server.guard and given is stop


def test_a_phrase_checked_on_the_host_reruns_the_alerts_at_once(server, monkeypatch):
    """S15.4.7: a key.verified (or verify-failed) event from the host clears or raises its
    alert without waiting for the alerts' own run; other events wait for it."""
    asked = []
    monkeypatch.setattr(runtime.Tasks, "run_now", lambda tasks, name: asked.append(name))
    for kinds, expected in (
        ({"db.backup"}, []),
        ({"key.verified"}, ["alerts"]),
        ({"key.verify-failed", "db.backup"}, ["alerts"]),
    ):
        monkeypatch.setattr(runtime, "take_host_events", lambda srv, k=kinds: k)
        _task(server, "host-events")
        assert asked == expected, kinds
        asked.clear()


def test_relocking_stops_the_reader_and_is_safe_with_no_store(config):
    """An unlock that failed part-way: the receipt reader stops, and with no store open there
    is nothing to close."""
    stopped = []

    class Reader:
        def stop(self):
            stopped.append(True)

    server = Server(config=config)
    server.reader = Reader()
    runtime.relock(server)
    assert stopped == [True] and server.reader is None and server.store is None
    runtime.relock(server)  # nothing open: nothing to do
    assert not server.ready


def test_the_first_unlock_after_a_restore_reports_what_its_keys_cant_open(server):
    """S15.6.8: a receipt whose file the restored keys can't open, and a secret sealed under
    other keys, are each reported, by id and by where the secret was."""
    from moolakata import ids
    from moolakata.store.entities.receipts import Receipt
    from moolakata.store.entities.users import User
    from moolakata.store.repos import secrets as secret_repo

    with server.db.tx(unscoped="test") as s:
        admin = s.query(User).filter(User.id != SYSTEM).one()
        receipt = Receipt(
            id=ids.new_id("Rcpt"), ownerId=admin.id, fileName="r.pdf", mediaType="application/pdf",
            size=3, sha256="0" * 64, fileId="gone",
        )  # fmt: skip
        s.add(receipt)
        secret_repo.put(s, b"k" * 32, "Setting", "smtp", "password", "pw", SYSTEM)
    runtime.check_restored(server, {"at": "2026-11-01T00:00:00Z", "source": "b.db"})
    report = maintenance.restore_report(server.config)
    assert report["receiptsUnopened"] == [receipt.id]
    assert report["secretsUnopened"] == ["Setting/password"]
    assert report["receiptsSetAside"] == [] and report["source"] == "b.db"


def _restored_household(server):
    """A receipt and a secret the restored keys open, one of each they don't, and a receipt
    deleted and one whose file was pruned, neither with a file to open. Returns the id of the
    receipt that doesn't open."""
    import datetime as dt

    from moolakata import ids
    from moolakata.keys import files
    from moolakata.store.entities.receipts import Receipt
    from moolakata.store.entities.users import User
    from moolakata.store.repos import secrets as secret_repo

    keys = server.store.keys.keys
    folder = server.config.receipts_dir
    folder.mkdir(parents=True, exist_ok=True)
    files.write(folder / "opens.mkr", [b"one"], keys.receipts.public_key(), "opens")
    with server.db.tx(unscoped="test") as s:
        admin = s.query(User).filter(User.id != SYSTEM).one()

        def receipt(file_id):
            r = Receipt(
                id=ids.new_id("Rcpt"), ownerId=admin.id, fileName=f"{file_id}.pdf",
                mediaType="application/pdf", size=3, sha256="0" * 64, fileId=file_id,
            )  # fmt: skip
            s.add(r)
            return r

        receipt("opens")
        gone = receipt("gone")
        receipt("deleted").mark_deleted(admin.id)
        pruned = receipt("pruned")
        pruned.filePrunedAt, pruned.filePrunedById = dt.datetime(2026, 10, 1, tzinfo=dt.UTC), SYSTEM
        secret_repo.put(s, keys.secrets, "Setting", "smtp", "password", "pw", SYSTEM)
        secret_repo.put(s, b"k" * 32, "Link", "l1", "token", "t", SYSTEM)
        return gone.id


def test_a_restores_report_names_what_doesnt_open_of_the_live_receipts_and_every_secret(server):
    """S15.6.8: at the first unlock after a restore, Settings › Key storage reports when the
    restore was, from which backup, the receipts it set aside, and the live receipts and the
    secrets the restored keys can't open; a receipt that opens, a deleted one and one whose
    file was pruned (S14.10.5) are not among them, nor is a secret that opens."""
    gone = _restored_household(server)
    runtime.check_restored(
        server,
        {
            "at": "2026-11-01T00:00:00+00:00",
            "source": "b.db",
            "receiptsSetAside": ["a.mkr", "b.mkr"],
        },
    )
    assert maintenance.restore_report(server.config) == {
        "at": "2026-11-01T00:00:00+00:00",
        "source": "b.db",
        "receiptsSetAside": ["a.mkr", "b.mkr"],
        "receiptsUnopened": [gone],
        "secretsUnopened": ["Link/token"],
    }


def test_a_restores_check_is_in_activity_for_the_admins_with_what_doesnt_open(server):
    """S15.6.8, S10.8: the check is reported in Activity, by the server (no one did it), for
    the admins, with how many receipts and secrets don't open (the counts its text names) and
    how many receipts the restore set aside: the entry is the audit record, whole."""
    import json

    from moolakata.store.entities.core import Activity

    _restored_household(server)
    runtime.check_restored(server, {"at": "2026-11-01T00:00:00+00:00", "source": "b.db",
                                    "receiptsSetAside": ["a.mkr", "b.mkr"]})  # fmt: skip
    with server.db.read(unscoped="test") as s:
        entry = s.query(Activity).filter(Activity.kind == "db.restore-checked").one()
        assert entry.actorId == SYSTEM and entry.forAdmins is True
        detail = json.loads(entry.detail)
    assert detail == {"receipts": 1, "secrets": 1, "setAside": 2}


def test_a_restores_check_reads_in_activity_as_how_many_receipts_and_secrets_dont_open(server):
    """S15.6.8: the entry's text says how many receipts and secrets don't open."""
    from moolakata.store.entities.core import Activity
    from moolakata.ui import activity as activity_ui

    runtime.check_restored(server, {"at": "2026-11-01T00:00:00+00:00", "source": "b.db"})
    with server.db.read(unscoped="test") as s:
        entry = s.query(Activity).filter(Activity.kind == "db.restore-checked").one()
        text = activity_ui.render(entry, {})
    assert text == "After the restore: 0 receipts and 0 secrets do not open"


def test_no_reencryption_done_records_nothing(server):
    from moolakata.store.entities.core import Activity

    runtime.record_reencryption(server)
    with server.db.read(unscoped="test") as s:
        assert s.query(Activity).filter_by(kind="keys.reencrypted").count() == 0


def test_a_reencryption_the_unlock_ran_is_in_activity_for_the_admins(server):
    """S15.7.4, S10.8: the re-encryption an unlock carried out is recorded in Activity by the
    server (no one did it), and the admins see it in theirs."""
    import json

    from moolakata.store import reencrypt
    from moolakata.store.entities.core import Activity
    from moolakata.store.entities.users import User

    copies = {"moolakata-20261101.db": "reencrypted", "moolakata-20261102.db": "deleted"}
    (server.config.data_dir / reencrypt.REPORT).write_text(
        json.dumps({"why": "settings", "receiptsSetAside": ["a.mkr"],
                    "secretsSetAside": ["Link/token", "Smtp/password"], "copies": copies})
    )  # fmt: skip
    runtime.record_reencryption(server)
    with server.db.read(unscoped="test") as s:
        admin = s.query(User).filter(User.id != SYSTEM).one().id
    with server.db.read(user=admin) as s:
        entry = s.query(Activity).filter_by(kind="keys.reencrypted").one()
        assert entry.actorId == SYSTEM
        # The audit record, whole (S10.8): why, how many receipts and secrets were set aside,
        # and what became of each copy.
        assert json.loads(entry.detail) == {
            "why": "settings", "receiptsSetAside": 1, "secretsSetAside": 2, "copies": copies,
        }  # fmt: skip
    (server.config.data_dir / reencrypt.REPORT).write_text(json.dumps({"why": "host"}))
    runtime.record_reencryption(server)
    with server.db.read(unscoped="test") as s:
        entries = s.query(Activity).filter_by(kind="keys.reencrypted").all()
        assert sorted(json.loads(e.detail)["why"] for e in entries) == ["host", "settings"]
        [bare] = [json.loads(e.detail) for e in entries if json.loads(e.detail)["why"] == "host"]
    assert bare == {"why": "host", "receiptsSetAside": 0, "secretsSetAside": 0, "copies": {}}


def test_each_links_copy_folder_is_known_by_its_name_at_the_unlock(server):
    """S11.9.1: a link's copy folder, by its random name, is loaded for its copy's paths."""
    from moolakata import ids
    from moolakata.links import copy as linked
    from moolakata.store.entities.links import Link

    with server.db.tx(unscoped="test") as s:
        link = Link(
            createdById=SYSTEM,
            id=ids.new_id("Link"),
            state="active",
            address="https://peer.test",
            role="inviter",
            copyPublicKey="k",
        )
        link.copyFolder = "f1a2"
        s.add(link)
    runtime.load_copy_folders(server)
    try:
        assert linked.NAMES[link.id] == "f1a2"
    finally:
        linked.NAMES.pop(link.id, None)


def test_an_unlock_while_reencrypting_or_once_open_is_refused(server, master_key):
    """S15.4.3: the phrase opens the store once per start; while a re-encryption runs, a second
    phrase is refused as one."""
    import asyncio

    with pytest.raises(runtime.AlreadyUnlocked):
        asyncio.run(runtime.unlock(server, master_key))
    server.reencrypting = object()
    with pytest.raises(runtime.Reencrypting):
        asyncio.run(runtime.unlock(server, master_key))


@pytest.mark.parametrize(
    ("error", "shown"),
    [
        (
            RefuseStart("the database is from a newer release"),
            "the database is from a newer release",
        ),
        (OSError("/data/moolakata.db: no space left"), "OSError"),
    ],
)
def test_a_reencryption_that_fails_at_the_unlock_says_why_on_the_locked_screen(
    config, monkeypatch, caplog, error, shown
):
    """S15.7.2: a refusal's own words are shown; any other failure only by its kind, its
    detail (a path) in the log; and the re-encryption is no longer running."""
    import asyncio

    from moolakata.store import reencrypt

    async def fail(*a):
        raise error

    monkeypatch.setattr(reencrypt, "pending", lambda config: True)
    monkeypatch.setattr(reencrypt, "check_phrase", lambda config, key: None)
    monkeypatch.setattr(runtime, "_open", fail)
    server = Server(config=config)
    asyncio.run(runtime.unlock(server, b"key", wait=True))
    assert server.unlock_error == shown and server.reencrypting is None
    assert f"the re-encryption at the unlock failed: {type(error).__name__}: {error}" in caplog.text


def test_a_failure_once_the_store_is_open_locks_the_server_again(config, monkeypatch):
    import asyncio

    relocked = []

    async def fail(server, seed):
        raise RuntimeError("the reader would not start")

    monkeypatch.setattr(runtime, "build", lambda server, key: None)
    monkeypatch.setattr(runtime, "_serve", fail)
    monkeypatch.setattr(runtime, "relock", lambda server: relocked.append(server))
    server = Server(config=config)
    with pytest.raises(RuntimeError, match="would not start"):
        asyncio.run(runtime._open(server, b"key", False))
    assert relocked == [server]


def test_stopping_an_unlocked_server_stops_its_tasks_and_reader_and_closes_its_store(
    keyed_config, store, monkeypatch, caplog
):
    """The server as main.py starts it: once unlocked, the first signal (on_stop) marks it not
    ready and stops its tasks and the receipt reader; when the listener ends, its database is
    closed."""
    import asyncio
    import logging

    from moolakata import listener, sandbox

    stopped = []

    class Reader:
        def stop(self):
            stopped.append("reader")

    async def serve(app, config, on_stop, host_app):
        server = app.state.server
        server.store, server.reader, server.ready = store, Reader(), True
        await on_stop()
        assert not server.ready
        stopped.append("tasks" if server.tasks._stop.is_set() else "-")

    monkeypatch.setattr(sandbox, "not_dumpable", lambda: None)  # never this test process's
    monkeypatch.setattr(listener, "run", serve)
    caplog.set_level(logging.INFO, "moolakata")
    assert asyncio.run(runtime.start(keyed_config)) == 0
    assert stopped == ["reader", "tasks"]
    assert "listening on http://" in caplog.text and "locked until" in caplog.text
    assert "stopped" in caplog.messages


def test_a_server_stopped_while_locked_or_uninitialized_has_nothing_to_stop(
    config, monkeypatch, caplog
):
    """S15.4.4: with no keyring the server starts uninitialized, the page making the key; a stop
    before any unlock ends the streams alone, and a restart asked for is answered as one."""
    import asyncio
    import logging

    from moolakata import listener, sandbox

    async def serve(app, config, on_stop, host_app):
        await on_stop()
        app.state.server.restarting = True

    monkeypatch.setattr(sandbox, "not_dumpable", lambda: None)
    monkeypatch.setattr(listener, "run", serve)
    caplog.set_level(logging.INFO, "moolakata")
    assert asyncio.run(runtime.start(config)) == runtime.RESTART
    assert "uninitialized, the page makes the key (S15.4.4)" in caplog.text


def test_the_certificate_task_loads_a_renewed_one_on_the_listeners_loop(server, monkeypatch):
    """S13.3: the daily look at the self-signed certificate hands the load to the event loop
    the listener runs on, or does it in place when there is none (a test's server)."""
    from moolakata import listener

    seen = []
    monkeypatch.setattr(listener, "renew", lambda config, call: seen.append(call))
    _task(server, "certificate")

    class Loop:
        def call_soon_threadsafe(self, f, *a):
            pass

    server.loop = Loop()
    _task(server, "certificate")
    assert seen == [None, server.loop.call_soon_threadsafe]


def test_a_tasks_last_run_is_kept_by_its_name_each_run_replacing_the_one_before(server):
    """S13.4: each task records its last run and error, which Settings shows: the first run
    is kept whole, a later one takes its place, its error cleared when it has none."""
    import datetime as dt

    from moolakata.tasks import TaskRun as Run

    record = runtime.record_run(server)
    at = dt.datetime(2026, 12, 1, 3, 0, tzinfo=dt.UTC)
    failed = Run(at, at + dt.timedelta(seconds=40), "TaskError: Tiingo answered 401")
    record("prices", failed)
    assert runtime.last_runs(server) == {"prices": failed}
    later = Run(at + dt.timedelta(hours=2), at + dt.timedelta(hours=2, seconds=5), None)
    record("prices", later)
    record("backups", failed)
    assert runtime.last_runs(server) == {"prices": later, "backups": failed}


def test_a_tasks_end_is_told_by_its_name_and_looks_at_the_alerts_unless_it_raises_none(server):
    """A task's end is told to every stream by its name alone (Settings › Backups and Key
    storage reload on theirs), and asks the alerts task to look at once (S12.11.2), but for
    the alerts' own tasks, the linked copies' sweeper and the Watchlist's quotes."""
    import asyncio
    import datetime as dt

    from moolakata.events import Event
    from moolakata.tasks import TaskRun as Run

    record = runtime.record_run(server)
    server.tasks.register("alerts", lambda ctx: None, None)
    alerts = server.tasks._tasks["alerts"]
    at = dt.datetime(2026, 12, 1, 3, 0, tzinfo=dt.UTC)

    async def ended(name):
        server.events.bind(asyncio.get_running_loop())
        sub = server.events.subscribe("User_a", "h1")
        try:
            alerts.requested = False
            record(name, Run(at, at, None))
            told = [sub.queue.get_nowait() for _ in range(sub.queue.qsize())]
            return told, alerts.requested
        finally:
            server.events.unsubscribe(sub)

    for name, looks in (
        ("backups", True),
        ("prices", True),
        ("alerts", False),
        ("alert-summaries", False),
        ("linked-copies", False),
        ("quotes", False),
        ("courier", False),
    ):
        assert asyncio.run(ended(name)) == ([Event("task", {"name": name})], looks), name


def test_each_task_resumes_from_its_last_run_on_the_schedule_its_requirement_names(server):
    """S13.4: a task's last run, kept across a restart, is where its schedule runs on from: the
    hourly prune, bitcoin reads (S1.6.2) and link pulls (S11.4), the daily look at the
    certificate (S13.3), email every five minutes (S16.2), the copies' sweeper every minute
    (S11.9.4.2), the alerts every 15 minutes (S12.11.2), the host's events within a quarter
    of an hour (S15.4.7) and Courier's status every minute (S19.8); backups (S14.6) and prices
    at the times Settings has, the quotes at its interval (S4.4.1)."""
    import datetime as dt

    from moolakata import settings, timezones
    from moolakata.store.entities.core import TaskRun
    from moolakata.tasks import Daily, Every, Spaced
    from moolakata.tasks import TaskRun as Run

    names = [
        "backups", "pruning", "certificate", "prices", "quotes", "mail", "options", "bitcoin",
        "links", "linked-copies", "alerts", "host-events", "alert-summaries", "courier",
    ]  # fmt: skip
    at = dt.datetime(2026, 12, 1, 3, 0, tzinfo=dt.UTC)
    # Each its own run, so one task's can't stand in for another's.
    runs = {
        name: Run(at + dt.timedelta(minutes=i), at + dt.timedelta(minutes=i, seconds=9), f"E{i}")
        for i, name in enumerate(names)
    }
    with server.db.tx(unscoped="test") as s:
        for name, run in runs.items():
            s.add(
                TaskRun(name=name, startedAt=run.started, finishedAt=run.finished, error=run.error)
            )
        settings.put(s, "backupTime", "04:15", SYSTEM)
        settings.put(s, "priceRefreshTime", "18:05", SYSTEM)
        settings.put(s, "priceRefreshZone", "America/Chicago", SYSTEM)
        settings.put(s, "watchlistQuoteMinutes", 45, SYSTEM)
    runtime.register_tasks(server)
    tasks = server.tasks._tasks
    assert {name: task.last for name, task in tasks.items()} == runs
    every = {
        "pruning": 3600, "certificate": 86400, "mail": 300, "bitcoin": 3600, "links": 3600,
        "linked-copies": 60, "alerts": 900, "host-events": 900, "courier": 60,
    }  # fmt: skip
    assert {name: tasks[name].schedule for name in every} == {
        name: Every(seconds) for name, seconds in every.items()
    }
    backups, prices, quotes = (tasks[n].schedule for n in ("backups", "prices", "quotes"))
    assert type(backups) is Daily and backups.at() == (dt.time(4, 15), timezones.host_zone())
    assert type(prices) is Daily and prices.at() == (dt.time(18, 5), "America/Chicago")
    assert type(quotes) is Spaced and quotes.minutes() == 45
    # How often option expiry and the daily summaries look is no requirement's number: only
    # that they come round again after their last run.
    status = server.tasks.status()
    for name in ("options", "alert-summaries"):
        assert type(tasks[name].schedule) is Every, name
        assert status[name]["nextRun"] > runs[name].started, name


def test_the_registered_tasks_record_each_run_as_their_last(server):
    """S13.4: each task's run, once it ends, is recorded as its last, which Settings shows."""
    import datetime as dt

    from moolakata.tasks import TaskRun as Run

    runtime.register_tasks(server)
    at = dt.datetime(2026, 12, 1, 3, 0, tzinfo=dt.UTC)
    run = Run(at, at + dt.timedelta(seconds=3), "TaskError: Tiingo answered 401")
    server.tasks._record("prices", run)
    assert runtime.last_runs(server) == {"prices": run}


def test_a_backup_run_makes_one_of_this_store_and_keeps_the_days_settings_say(server, monkeypatch):
    """S14.6, S16.12: the backups task makes a backup of this server's store, then keeps the
    most recent days that have one, as many as Settings › Backups' *Copies kept*, the rest
    pruned. The backup itself is a stand-in making today's folder (a real one takes seconds
    of the database's key derivation, and its own tests are maintenance's)."""
    from moolakata import clock, settings
    from moolakata.store import maintenance
    from moolakata.store.maintenance import BACKUP_PREFIX, backups

    config = server.config
    config.backup_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    older = [f"{BACKUP_PREFIX}2020010{d}-023000" for d in range(1, 6)]
    for name in older:
        (config.backup_dir / name).mkdir()
    today = BACKUP_PREFIX + clock.now().strftime("%Y%m%d-%H%M%S")
    made = []

    def backup(config, store):
        made.append((config, store))
        (config.backup_dir / today).mkdir()

    monkeypatch.setattr(maintenance, "backup", backup)
    with server.db.tx(unscoped="test") as s:
        # Neither the default 14 nor the least kept, 3: only the setting gives 4.
        settings.put(s, "backupCopies", 4, SYSTEM)
    _task(server, "backups")
    assert made == [(config, server.store)]
    assert [p.name for p in backups(config)] == [*older[-3:], today]


def test_the_hourly_prune_removes_one_time_tokens_from_their_expiry_on(server):
    """schema.md §4.4.1: a one-time token is removed from the instant it expires (an expiry
    counts from its instant on); one still live is kept."""
    import datetime as dt

    from sqlalchemy import select

    from moolakata import clock
    from moolakata.store.entities.users import OneTimeToken, User

    now = dt.datetime(2026, 12, 1, 12, 0, tzinfo=dt.UTC)
    clock.fix(now)
    try:
        with server.db.tx(unscoped="test") as s:
            admin = s.scalars(select(User.id).where(User.id != SYSTEM)).one()
            for seconds in (-1, 0, 1):
                s.add(
                    OneTimeToken(
                        tokenHash=f"token {seconds}",
                        purpose="reset",
                        userId=admin,
                        createdAt=now - dt.timedelta(hours=1),
                        expiresAt=now + dt.timedelta(seconds=seconds),
                    )
                )
        _task(server, "pruning")
        with server.db.read(unscoped="test") as s:
            kept = s.scalars(select(OneTimeToken.tokenHash)).all()
    finally:
        clock.fix(None)
    assert kept == ["token 1"]


def test_option_expiry_runs_as_the_server_for_todays_date(server, monkeypatch):
    """S3.6: the options task looks at every account's options, as the server's own work
    (schema.md §7.6), for today: the real look runs, with no option to end."""
    import datetime as dt

    from moolakata import clock, options

    looked = []
    real = options.expire_due

    def expire_due(s, today):
        looked.append(today)
        return real(s, today)

    monkeypatch.setattr(options, "expire_due", expire_due)
    clock.fix(dt.datetime(2026, 12, 1, 12, 0, tzinfo=dt.UTC))
    try:
        _task(server, "options")
    finally:
        clock.fix(None)
    assert looked == [dt.date(2026, 12, 1)]


def test_each_task_hands_its_work_the_server_and_its_run(server, monkeypatch):
    """S13.4: each task's body is its own work, given this server and, where it takes one, the
    run's context (its stop and the providers' limits): prices and the Watchlist's quotes
    (S4.4), bitcoin wallets (S1.6.2), link pulls after the certificate's announcement (S11.4),
    the copies' sweeper (S11.9.4.2), the alerts and their daily summaries (S12.11), the host's
    events (S15.4.7). Each is a stand-in recording what it was given."""
    import threading

    from moolakata import alerts
    from moolakata.bitcoin import sync
    from moolakata.links import copies, manage
    from moolakata.tasks import TaskContext

    given = []

    def records(name, answer=None):
        return lambda *a: given.append((name, a)) or answer

    monkeypatch.setattr(runtime.pricing, "refresh", records("prices"))
    monkeypatch.setattr(runtime.quotes, "refresh", records("quotes"))
    monkeypatch.setattr(sync, "sync_all", records("bitcoin"))
    monkeypatch.setattr(manage, "announce_certificate", records("announce"))
    monkeypatch.setattr(manage, "exchange_all", records("links"))
    monkeypatch.setattr(copies, "sweep", records("linked-copies", []))
    monkeypatch.setattr(alerts, "evaluate", records("alerts", []))
    monkeypatch.setattr(alerts, "daily_summaries", records("alert-summaries", 0))
    monkeypatch.setattr(runtime, "take_host_events", records("host-events", set()))
    from moolakata.courier import manage as courier

    monkeypatch.setattr(courier, "check", records("courier"))
    runtime.register_tasks(server)
    expected = []
    for name, with_run in (
        ("prices", True),
        ("quotes", True),
        ("bitcoin", True),
        ("links", True),
        ("linked-copies", False),
        ("alerts", False),
        ("alert-summaries", False),
        ("host-events", False),
        ("courier", True),
    ):
        ctx = TaskContext(name, threading.Event(), server.tasks.limits)
        server.tasks._tasks[name].run(ctx)
        if name == "links":
            expected.append(("announce", (server,)))
        expected.append((name, (server, ctx) if with_run else (server,)))
    assert given == expected


def test_an_email_queued_asks_the_mail_task_at_once(server):
    """S16.2: email is sent at once when it is queued, not at the task's next five minutes."""
    runtime.register_tasks(server)
    mail = server.tasks._tasks["mail"]
    assert not mail.requested
    server.services.mailer.notify()
    assert mail.requested


def test_a_restart_stops_the_process_with_sigterm_once_the_answer_has_had_its_time(
    config, monkeypatch
):
    """S15.7.2: the server stops itself cleanly (a SIGTERM to its own process, which start()
    answers as a restart) on its listener's loop, after the time it gives the request's answer
    to go out first. The signal is a stand-in: it would stop this test."""
    import asyncio
    import os
    import signal

    loop = asyncio.new_event_loop()
    sent = []

    def kill(pid, sig):
        sent.append((pid, sig, loop.time()))
        loop.stop()

    monkeypatch.setattr(os, "kill", kill)
    server = Server(config=config, loop=loop)
    try:
        asked = loop.time()
        runtime.restart(server, after=0.05)
        assert server.restarting
        # Bounds the wait when nothing is sent: the test then fails rather than hangs.
        loop.call_later(2, loop.stop)
        loop.run_forever()
    finally:
        loop.close()
    assert [(pid, sig) for pid, sig, _ in sent] == [(os.getpid(), signal.SIGTERM)]
    assert sent[0][2] - asked >= 0.05


def _build(server, migrated, master_key):
    """The server unlocked as build() does it, on a copy of the worker's database at head (no
    migrations to run)."""
    import shutil

    shutil.copy2(migrated[0] / server.config.db_path.name, server.config.db_path)
    build(server, master_key)


@pytest.mark.parametrize(
    ("dev", "stubs", "stub_source"),
    [(True, True, True), (True, False, False), (False, True, False)],
)
def test_the_stub_price_source_is_saved_only_in_dev_mode_with_stubs(
    keyed_config, migrated, master_key, dev, stubs, stub_source
):
    """S17.7: dev mode's `--stubs` saves the stub price source at the unlock; without dev mode
    the stubs never stand in for a real source, whatever the config says."""
    import dataclasses

    from sqlalchemy import select

    from moolakata.store.entities.prices import PriceSource

    server = Server(config=dataclasses.replace(keyed_config, dev=dev, stubs=stubs))
    _build(server, migrated, master_key)
    try:
        with server.db.read(unscoped="test") as s:
            names = s.scalars(select(PriceSource.name)).all()
        assert ("stub" in names) is stub_source
    finally:
        server.tasks.stop()
        server.db.dispose()


def test_the_unlock_hands_the_locked_screens_progress_to_the_store_it_opens(
    keyed_config, migrated, master_key, monkeypatch
):
    """S15.7.2: a re-encryption pending runs as the store opens, moving the progress the locked
    screen follows. `open_store` is wrapped and called through: a real run takes over 2 s
    (a backup and the database rekeyed), and opening the store is what hands the progress on."""
    from moolakata.store import reencrypt

    given = []
    real = maintenance.open_store

    def open_store(config, master_key, **kw):
        given.append(kw.get("progress"))
        return real(config, master_key, **kw)

    monkeypatch.setattr(maintenance, "open_store", open_store)
    server = Server(config=keyed_config)
    server.reencrypting = reencrypt.Progress()
    _build(server, migrated, master_key)
    try:
        assert len(given) == 1 and given[0] is server.reencrypting
    finally:
        server.tasks.stop()
        server.db.dispose()


def _host_entries(server, *kinds):
    """The entries of these kinds an admin sees in Activity, through their own scoped session
    (so its access view decides): kind, by whom, via, and the text the list shows."""
    from moolakata.store.entities.core import Activity
    from moolakata.store.entities.users import User
    from moolakata.ui.activity import render

    with server.db.read(unscoped="test") as s:
        admin = s.query(User).filter(User.id != SYSTEM).one().id
    with server.db.read(user=admin) as s:
        rows = s.query(Activity).filter(Activity.kind.in_(kinds)).order_by(Activity.kind)
        return [(a.kind, a.actorId, a.via, render(a, {("user", SYSTEM): "System"})) for a in rows]


def test_what_a_host_command_did_is_in_activity_on_the_host_for_the_admins(server):
    """S15.4.7, S15.7.4: what a one-off command on the host did reaches Activity from its
    queue: done by System, through the host, for the admins, its text naming what it did.
    The kinds taken are returned (a phrase checked on the host reruns the alerts), and a queue
    taken is gone."""
    maintenance.queue_host_event(server.config, "db.backup", {"name": "moolakata-20261204.db"})
    maintenance.queue_host_event(server.config, "key.unlock-refused", {})
    assert runtime.take_host_events(server) == {"db.backup", "key.unlock-refused"}
    assert _host_entries(server, "db.backup", "key.unlock-refused") == [
        ("db.backup", SYSTEM, "the host", "A backup was made on the host (moolakata-20261204.db)"),
        ("key.unlock-refused", SYSTEM, "the host", "An unlock from the host was refused"),
    ]
    assert runtime.take_host_events(server) == set()


def test_a_queued_line_naming_no_kind_still_reaches_activity_as_the_hosts(server):
    """A line in the host's queue that names no kind (one written by hand: every command's
    names its own) is not lost: it is in Activity as the host's, of the kind `host`."""
    import json

    (server.config.data_dir / maintenance.HOST_EVENTS).write_text(
        json.dumps({"at": "2026-12-01T09:30:00+00:00", "detail": {}}) + "\n"
    )
    runtime.take_host_events(server)
    assert _host_entries(server, "host") == [("host", SYSTEM, "the host", "System: host")]


def test_a_host_commands_entry_is_dated_when_the_host_ran_it(server, monkeypatch):
    """S15.7.4: Activity records when a command run on the host happened; one run while the
    server was down is recorded at the next unlock, still at its own time."""
    import datetime as dt
    import json

    from moolakata import clock
    from moolakata.store.entities.core import Activity

    ran = dt.datetime(2026, 12, 1, 9, 30, tzinfo=dt.UTC)
    monkeypatch.setattr(clock, "_fixed", ran)
    maintenance.queue_host_event(server.config, "db.backup", {"name": "moolakata-20261201.db"})
    monkeypatch.setattr(clock, "_fixed", ran + dt.timedelta(days=2))
    runtime.take_host_events(server)
    with server.db.read(unscoped="test") as s:
        entry = s.query(Activity).filter_by(kind="db.backup").one()
    assert entry.at.replace(tzinfo=entry.at.tzinfo or dt.UTC) == ran
    # Its detail, the audit record (S10.8), keeps what the host queued and the time it gave.
    assert json.loads(entry.detail) == {"name": "moolakata-20261201.db", "at": ran.isoformat()}


def test_a_queued_line_without_a_time_of_its_own_is_dated_when_taken(server, monkeypatch):
    """A line in the host's queue with no time, or one that isn't a time (written by hand:
    every command's carries its own), is recorded when the server takes it."""
    import datetime as dt
    import json

    from moolakata import clock
    from moolakata.store.entities.core import Activity

    taken = dt.datetime(2026, 12, 3, 8, 0, tzinfo=dt.UTC)
    monkeypatch.setattr(clock, "_fixed", taken)
    (server.config.data_dir / maintenance.HOST_EVENTS).write_text(
        json.dumps({"kind": "db.backup", "detail": {}}) + "\n"
        + json.dumps({"kind": "db.restore", "at": "soon", "detail": {}}) + "\n"
    )  # fmt: skip
    runtime.take_host_events(server)
    with server.db.read(unscoped="test") as s:
        ats = [a.at for a in s.query(Activity).filter(Activity.via == "the host")]
    assert [a.replace(tzinfo=a.tzinfo or dt.UTC) for a in ats] == [taken, taken]


def _stand_in_the_open(monkeypatch, seen):
    """The store's opening (`build`) and its serving (`_serve`) stood in, each recording what
    it was given: both are tested on their own, and a real unlock opens the database under
    its key derivation and starts every task and the receipt reader."""
    import asyncio

    monkeypatch.setattr(runtime, "build", lambda server, key: seen.append(("build", key)))

    async def serve(server, seed):
        here = asyncio.current_task()
        seen.append(("serve", seed, type(server.reencrypting), server.unlock_error))
        seen.append(("held", server.background == {here}))

    monkeypatch.setattr(runtime, "_serve", serve)


def test_an_unlock_with_a_reencryption_pending_runs_it_held_by_the_server_and_waits_for_it(
    config, monkeypatch
):
    """S15.7.2: with a re-encryption pending, the phrase is checked and the store opens in a run
    of its own, the seed asked for passed on: the locked screen follows its progress, an
    earlier failure's words cleared; the server holds the run while it lasts and lets it go
    once it ends; and an unlock that waits (the default, dev mode's at start) returns only once
    it has ended."""
    import asyncio

    from moolakata.store import reencrypt

    monkeypatch.setattr(reencrypt, "pending", lambda config: True)
    monkeypatch.setattr(reencrypt, "check_phrase", lambda config, key: None)
    seen = []
    _stand_in_the_open(monkeypatch, seen)
    server = Server(config=config)
    server.unlock_error = "OSError"  # the last try's

    async def unlock():
        await runtime.unlock(server, b"key", seed=True)
        ended = (list(seen), server.reencrypting)
        await waits.turn()  # the run's own callbacks
        return ended, set(server.background)

    assert asyncio.run(unlock()) == (
        (
            [("build", b"key"), ("serve", True, reencrypt.Progress, None), ("held", True)],
            None,
        ),
        set(),
    )


@pytest.mark.parametrize(("asked", "seed"), [({"seed": True}, True), ({}, False)])
def test_an_unlock_seeds_the_sample_household_only_when_asked(config, monkeypatch, asked, seed):
    """S17.7: dev mode's `--seed` seeds the sample household at the unlock; an unlock not
    asking (the unlock page's, the welcome's) seeds nothing."""
    import asyncio

    from moolakata.store import reencrypt

    monkeypatch.setattr(reencrypt, "pending", lambda config: False)
    seen = []
    _stand_in_the_open(monkeypatch, seen)
    asyncio.run(runtime.unlock(Server(config=config), b"key", **asked))
    assert seen[:2] == [("build", b"key"), ("serve", seed, type(None), None)]


def _serve(server, seed):
    """The store's serving as the unlock runs it, on the test's own loop, its tasks and the
    receipt reader (no receipts waiting: no worker starts) stopped once it has served."""
    import asyncio

    async def serve():
        await runtime._serve(server, seed)
        server.tasks.stop()

    try:
        asyncio.run(serve())
    finally:
        server.reader.stop()
        for t in server.reader.threads:
            t.join(5)


def test_every_unlock_is_in_activity_for_the_admins_as_a_check_of_the_phrase(server):
    """S15.6.5: every unlock is a check of the recovery phrase, recorded in Activity by no one,
    for the admins, naming the key it opened by its fingerprint: Settings › Key Storage and the
    yearly reminder count it as a confirmation of that key."""
    from moolakata.keys import master

    _serve(server, False)
    fingerprint = master.fingerprint(server.store.keys.master_id)
    assert fingerprint
    assert _host_entries(server, "key.unlocked") == [
        (
            "key.unlocked",
            SYSTEM,
            None,
            f"The server was unlocked with the recovery phrase ({fingerprint})",
        )
    ]


@pytest.mark.parametrize(("dev", "seed"), [(True, True), (True, False), (False, True)])
def test_dev_mode_hands_the_served_server_and_the_seed_asked_to_its_start(
    server, monkeypatch, dev, seed
):
    """S17.7: in dev mode, the unlock's serving hands its server and the `--seed` asked for to
    dev mode's start-up work (seeding the sample household when asked), off the event loop;
    without dev mode there is none. Dev mode's start-up is the stand-in: seeding is its own."""
    import dataclasses
    import threading

    from moolakata.dev import devmode

    seen = []
    monkeypatch.setattr(
        devmode,
        "after_start",
        lambda srv, sd: seen.append(
            (srv, sd, threading.current_thread() is threading.main_thread())
        ),
    )
    server.config = dataclasses.replace(server.config, dev=dev)
    _serve(server, seed)
    assert seen == ([(server, seed, False)] if dev else [])


@pytest.mark.parametrize(("asked", "seed"), [({"seed": True}, True), ({}, False)])
def test_a_dev_server_starts_unlocked_with_its_own_phrase_holding_its_data_directory(
    keyed_config, master_key, monkeypatch, asked, seed
):
    """S17.7: dev mode unlocks at start with the phrase kept beside its data, seeding the sample
    household only when `--seed` asks. Started as main.py starts it (S13.3, S9.8.4.2): it holds
    its data directory, the reader's workers are kept out of it, the listener serves this
    server's app and host app with its config, and the server knows the listener's loop, which
    every stream's news reaches, from any thread. The listener, and the store's opening and
    serving at the unlock, are the stand-ins (each tested on its own)."""
    import asyncio
    import dataclasses

    from moolakata import listener, parsing, sandbox
    from moolakata.config import RefuseStart
    from moolakata.dev import devmode

    config = dataclasses.replace(keyed_config, dev=True)
    devmode.remember_phrase(config, master_key)
    seen = []
    _stand_in_the_open(monkeypatch, seen)
    monkeypatch.setattr(sandbox, "not_dumpable", lambda: None)  # never this test process's
    monkeypatch.setattr(parsing, "_data_dir", None)  # put back after
    found = {}

    async def serve(app, cfg, on_stop, host_app):
        server = app.state.server
        found["config"] = cfg is config
        found["host app"] = host_app is not None and host_app.state.server is server
        found["loop"] = server.loop is asyncio.get_running_loop()
        found["workers kept out of"] = parsing._data_dir == config.data_dir
        try:
            maintenance.lock_data_dir(config, "a restore").close()
            found["held"] = False
        except RefuseStart:
            found["held"] = True
        sub = server.events.subscribe("Usr1", "hash")
        await asyncio.to_thread(server.events.publish, "task", {"name": "prices"})
        await waits.turn()  # the loop's turn to hand it on
        found["news"] = None if sub.queue.empty() else sub.queue.get_nowait().kind

    monkeypatch.setattr(listener, "run", serve)
    assert asyncio.run(runtime.start(config, **asked)) == 0
    assert seen[:2] == [("build", master_key), ("serve", seed, type(None), None)]
    assert found == {
        "config": True,
        "host app": True,
        "loop": True,
        "workers kept out of": True,
        "held": True,
        "news": "task",
    }


def test_a_second_server_on_a_data_directory_in_use_refuses_to_start_saying_why(
    keyed_config, monkeypatch
):
    """The data directory is one server's: a start while it is held (a running server, or a
    restore) refuses, in the words the admin reads at the start."""
    import asyncio

    from moolakata import listener

    monkeypatch.setattr(listener, "run", lambda *a: pytest.fail("the listener started"))
    held = maintenance.lock_data_dir(keyed_config, "a restore")
    try:
        with pytest.raises(RefuseStart) as refused:
            asyncio.run(runtime.start(keyed_config))
    finally:
        held.close()
    assert str(refused.value) == (
        f"{keyed_config.data_dir} is in use by a running MoolaKata; "
        "only one server may use a data directory"
    )


@pytest.mark.parametrize(("mode", "scheme"), [("tls", "https"), ("proxy", "http")])
def test_the_start_names_the_address_the_server_is_reached_at(
    config, monkeypatch, caplog, mode, scheme
):
    """S13.3: the start's "listening on" line is the address an admin reads to reach the
    server: https in `tls` mode, where it serves TLS itself, and http behind a proxy."""
    import asyncio
    import dataclasses
    import logging

    from moolakata import listener, sandbox

    async def serve(app, config, on_stop, host_app):
        pass

    config = dataclasses.replace(config, mode=mode, host="10.0.0.5", port=37373)
    monkeypatch.setattr(sandbox, "not_dumpable", lambda: None)  # never this test process's
    monkeypatch.setattr(listener, "run", serve)
    caplog.set_level(logging.INFO, "moolakata")
    assert asyncio.run(runtime.start(config)) == 0
    assert f"listening on {scheme}://10.0.0.5:37373: uninitialized" in caplog.text

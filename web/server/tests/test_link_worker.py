"""A linked copy's worker (requirements S11.10): its sandbox's refusals, the window
reverse-proxied to it, the copy migrated forward by the release's own revisions, which release
can run and why not, consent once per link, fetching ahead, and the registry-only pulls of a
copy that can't take data (S11.10.4, S11.9.5.4)."""

import datetime as dt
import json

import pytest
from conftest import BUILD, put_release
from copyview import copy_engine
from sqlalchemy import insert
from test_copies import setup  # noqa: F401 - the fixture

from moolakata import clock
from moolakata import words as msg
from moolakata.links import copydb, workers
from moolakata.links.copy import handoff
from moolakata.releases import catalog, this_arch
from moolakata.sandbox import landlock_abi
from moolakata.store.entities.links import Link


def _words(admin, link_id) -> str:
    return " ".join(admin.post(f"/ui/api/settings/links/{link_id}/copy-key").json()["words"])


def _unlocked(server, setup):  # noqa: F811
    link_id, admin, jane, john = setup
    r = jane.post(f"/ui/api/linked/{link_id}/unlock", json={"words": _words(admin, link_id)})
    assert r.status_code == 200, r.text
    return link_id, admin, jane, john


def _jane_id(jane) -> str:
    return jane.get("/ui/api/session").json()["user"]["id"]


def _set(server, link_id, **values) -> None:
    with server.db.tx(unscoped="test") as s:
        row = s.get(Link, link_id)
        for k, v in values.items():
            setattr(row, k, v)


def _link(server, link_id) -> Link:
    with server.db.read(unscoped="test") as s:
        return s.get(Link, link_id)


# --- the sandbox ---------------------------------------------------------------------------------


def _copy_folders(tmp_path) -> dict:
    """A copy's three folders, as `copy.made` lays them out."""
    copy = tmp_path / "copy"
    for d in ("handoff/inbox", "handoff/files", "worker", "server/aside"):
        (copy / d).mkdir(parents=True)
    return {"worker": copy / "worker", "handoff": copy / "handoff"}


@pytest.mark.skipif(this_arch() is None, reason="no release is built for this machine")
def test_the_worker_has_no_socket_no_signal_and_no_folder_but_its_copys(server, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    w = workers.Worker(workers.command(server, server.version), {"L": _copy_folders(tmp_path)})
    try:
        out = w.job("selftest", path=str(other))
        assert w.state["seccomp"] is True
        assert out["network"] is False, "no network socket"
        assert out["local"] is False and out["pair"] is False, "no local socket either"
        assert out["signal"] is False, "no signal to the server"
        if landlock_abi() >= 1:
            assert w.state["landlock"] is True
            assert out["readable"] is False, "nothing on disk but its copy folders"
        assert w.job("no-such")["error"].startswith("no such job")
    finally:
        w.stop()


@pytest.mark.skipif(this_arch() is None, reason="no release is built for this machine")
@pytest.mark.skipif(landlock_abi() < 1, reason="the kernel has no Landlock")
def test_the_worker_reads_the_handoff_owns_its_folder_and_never_reaches_the_servers(
    server, tmp_path
):
    """S11.9.1, S11.10.1: the worker reads its copy's hand-off and nothing more of it; in its
    own folder it makes, writes and removes files and folders as its release needs; this
    server's own folder beside them it can neither read nor change."""
    folders = _copy_folders(tmp_path)
    copy = folders["worker"].parent
    own, handoff, mine = folders["worker"], folders["handoff"], copy / "server"
    staged, blob, aside = handoff / "inbox" / "1.mkc", handoff / "files" / "b.mkr", mine / "x"
    journal = own / "shared.db-wal"
    for f in (staged, blob, aside, journal):
        f.write_bytes(b"x")
    w = workers.Worker(workers.command(server, server.version), {"L": folders})
    try:
        out = w.job(
            "selftest",
            path=str(mine),
            make=[
                str(own / "cache"),
                str(handoff / "inbox" / "x"),
                str(mine / "y"),
                str(copy / "z"),
            ],
            remove=[str(journal), str(staged), str(blob), str(aside)],
            write=[str(staged), str(blob), str(aside)],
            read=[str(staged), str(blob), str(aside)],
            mkdir=[str(own / "release"), str(handoff / "x"), str(mine / "x2")],
        )
        assert w.state["landlock"] is True
        assert out["made"] == {
            str(own / "cache"): True,
            str(handoff / "inbox" / "x"): False,
            str(mine / "y"): False,
            str(copy / "z"): False,
        }
        assert out["removed"] == {
            str(journal): True,
            str(staged): False,
            str(blob): False,
            str(aside): False,
        }
        assert out["written"] == {str(staged): False, str(blob): False, str(aside): False}
        assert out["read"] == {str(staged): True, str(blob): True, str(aside): False}
        assert out["folder"] == {
            str(own / "release"): True,
            str(handoff / "x"): False,
            str(mine / "x2"): False,
        }
        assert out["readable"] is False, "this server's own folder unread"
        assert staged.exists() and blob.exists() and aside.exists() and not journal.exists()
    finally:
        w.stop()


def test_a_worker_that_wont_start_says_so(server, tmp_path):
    w = workers.Worker(["/nonexistent/python"], {})
    assert w.job("selftest") == {"error": "the worker could not start"}


# --- the window, reverse-proxied ---------------------------------------------------------------


def _shared(server, link_id, viewer: str) -> None:
    """An item and its row in the copy, as an applied change leaves them."""
    with copy_engine(server, link_id).begin() as conn:
        conn.execute(
            insert(copydb.Item).values(
                id="Acct_x",
                kind="account",
                name="Joint checking",
                ownerName="Candace Doe",
                viewers=json.dumps([viewer]),
                version=1,
                asOf="2026-12-22T10:00:00+00:00",
            )
        )
        conn.execute(
            insert(copydb.Doc).values(
                itemId="Acct_x", path="", viewer=viewer, body='{"balance": 1234.50}'
            )
        )
        conn.execute(
            insert(copydb.Doc).values(
                itemId="Acct_x", path="/accounts/Acct_x", viewer=viewer, body='{"n": 1.10}'
            )
        )


def test_the_window_is_drawn_by_the_worker_for_the_person_it_names(server, setup):  # noqa: F811
    link_id, _, jane, john = _unlocked(server, setup)
    _shared(server, link_id, _jane_id(jane))
    r = jane.get(f"/ui/api/linked/{link_id}/items")
    assert r.status_code == 200, r.text
    (item,) = r.json()["items"]
    assert item["name"] == "Joint checking"
    assert '"balance":1234.50' in r.text.replace(" ", ""), "exact numbers kept through it"
    doc = jane.get(f"/ui/api/linked/{link_id}/doc", params={"path": "/accounts/Acct_x"})
    assert doc.status_code == 200 and doc.text == '{"n": 1.10}', "the path and query as sent"
    assert jane.get(f"/ui/api/linked/{link_id}/doc", params={"path": "/x"}).status_code == 404
    assert jane.get(f"/ui/api/linked/{link_id}/files").json()["items"] == []
    w = workers.workers(server).by_release[workers.worker_key(server.version)]
    assert link_id in w.opened and w.proc.poll() is None, "its worker, running"
    assert john.get(f"/ui/api/linked/{link_id}/items").status_code == 404, "named people only"


def test_a_shared_budgets_screens_are_worked_out_in_the_worker(server, setup):  # noqa: F811
    """S7.3.10, S11.3.1.2: a budget's screens aren't documents of the copy; the worker works
    them out from its rows and totals, here its recurring series as its source listed them."""
    link_id, _, jane, _ = _unlocked(server, setup)
    viewer = _jane_id(jane)
    with copy_engine(server, link_id).begin() as conn:
        conn.execute(
            insert(copydb.Item).values(
                id="Bdgt_x",
                kind="budget",
                name="Household",
                ownerName="Candace Doe",
                viewers=json.dumps([viewer]),
                version=1,
                asOf="2026-12-22T10:00:00+00:00",
            )
        )
        conn.execute(
            insert(copydb.Totals).values(
                itemId="Bdgt_x", viewer=viewer, key="recurring", figures='[{"amount": 12.10}]'
            )
        )
    path = {"path": "/budgets/Bdgt_x/recurring"}
    doc = jane.get(f"/ui/api/linked/{link_id}/doc", params=path)
    assert doc.status_code == 404, "this server's records name her for it not yet (S11.9.7)"
    from moolakata import ids
    from moolakata.store.entities.links import LinkedItem

    with server.db.tx(unscoped="test") as s:
        s.add(
            LinkedItem(
                id=ids.new_id("LItem"), linkId=link_id, remoteId="Bdgt_x", kind="budget",
                ownerName="Candace Doe", sharedAt=clock.now(), viewers=json.dumps([viewer]),
                createdAt=clock.now(),
            )
        )  # fmt: skip
    doc = jane.get(f"/ui/api/linked/{link_id}/doc", params=path)
    assert doc.status_code == 200, doc.text
    assert doc.text == '[{"amount":12.10}]', "exact numbers kept through it"
    month = jane.get(f"/ui/api/linked/{link_id}/doc", params={"path": "/budgets/Bdgt_x/month"})
    assert month.status_code == 404, "no plan has arrived for it yet"


def test_locking_the_copy_closes_it_in_its_worker_and_stops_the_worker(server, setup):  # noqa: F811
    link_id, _, jane, _ = _unlocked(server, setup)
    assert jane.get(f"/ui/api/linked/{link_id}/items").status_code == 200
    w = workers.workers(server).by_release[workers.worker_key(server.version)]
    proc = w.proc
    jane.post(f"/ui/api/linked/{link_id}/lock")
    assert workers.worker_key(server.version) not in workers.workers(server).by_release
    assert proc.wait(10) is not None, "it stops once none of its copies is open"
    assert jane.get(f"/ui/api/linked/{link_id}/items").status_code == 423


def test_a_copy_whose_release_cant_run_says_whats_missing(server, setup):  # noqa: F811
    link_id, _, jane, _ = _unlocked(server, setup)
    _downloads(server, False)
    _set(server, link_id, peerVersion="1.6.0", peerBuild=BUILD)
    r = jane.get(f"/ui/api/linked/{link_id}/items")
    assert r.status_code == 409, r.text
    assert r.json()["code"] == "cant-show"
    assert OFF in r.text
    st = jane.get(f"/ui/api/linked/{link_id}").json()
    assert (st["release"], st["releaseMark"]) == ("1.6.0", "missing")
    assert st["releaseMissing"] == OFF


def test_a_worker_answer_in_no_shape_is_refused(server, setup, monkeypatch):  # noqa: F811
    link_id, _, jane, _ = _unlocked(server, setup)

    def answers(status, body):
        monkeypatch.setattr(workers, "forward", lambda *a, **k: (status, [], iter([body])))

    answers(200, b'{"not": "a list"}')
    r = jane.get(f"/ui/api/linked/{link_id}/items")
    assert r.status_code == 503 and r.json()["code"] == "window-answer-unread"
    answers(200, b"[not json")
    r = jane.get(f"/ui/api/linked/{link_id}/files")
    assert r.status_code == 503 and r.json()["code"] == "window-answer-unread", (
        "nor one that is not JSON"
    )
    # #157: a worker's refusal answers in this server's own codes, its own code only when this
    # server declares it, and its words only as `shown` keeps them.
    answers(423, b'{"code": "copy-locked", "detail": "x"}')
    got = jane.get(f"/ui/api/linked/{link_id}/files")
    assert (got.status_code, got.json()["code"]) == (423, "copy-locked")
    answers(404, b'{"code": "made-up", "detail": "<b>gone</b>"}')
    got = jane.get(f"/ui/api/linked/{link_id}/doc?path=/x")
    assert (got.status_code, got.json()["code"], got.json()["detail"]) == (
        404,
        "window-answer-unread",
        "gone",
    )
    answers(418, b"not json")
    got = jane.get(f"/ui/api/linked/{link_id}/files/F1")
    assert (got.status_code, got.json()["code"]) == (418, "window-answer-unread")


# --- migrating the copy forward ------------------------------------------------------------------


def test_a_worker_migrates_the_copy_forward_and_refuses_a_later_one(server, setup):  # noqa: F811
    # S11.9.11: the worker that opens the copy, for a view or an apply, brings it to its
    # release's revision with that release's own; one a later release wrote it refuses.
    link_id, *_ = _unlocked(server, setup)
    with copy_engine(server, link_id).begin() as conn:
        conn.exec_driver_sql('DELETE FROM "Revision"')  # as an earlier release left it
    w = workers.opened(server, _link(server, link_id))
    assert link_id in w.opened
    with copy_engine(server, link_id).begin() as conn:
        n = conn.exec_driver_sql('SELECT max(n) FROM "Revision"').scalar()
        assert n == len(copydb.REVISIONS), "the release's own revisions applied"
        conn.exec_driver_sql('INSERT INTO "Revision" (n) VALUES (99)')  # a later release's
    assert workers.opened(server, _link(server, link_id)) is w, "open already: as it is"
    workers.workers(server).closed(link_id)
    with pytest.raises(workers.WindowError) as e:
        workers.opened(server, _link(server, link_id))
    assert (e.value.status, e.value.code) == (409, "copy-later")


def test_opening_the_copy_in_its_worker_waits_for_a_release_and_an_unlock(server, setup):  # noqa: F811
    link_id, *_ = setup
    with pytest.raises(workers.WindowError) as e:
        workers.opened(server, _link(server, link_id))
    assert (e.value.status, e.value.code) == (423, "copy-locked")
    _set(server, link_id, peerVersion="1.6.0", peerBuild=BUILD)
    with pytest.raises(workers.WindowError) as e:
        workers.opened(server, _link(server, link_id))
    assert e.value.code == "cant-show"
    assert _said(e.value.said) == (
        "notice.release-downloading", {"peer": DOE, "version": "1.6.0"}
    )


# --- which release can run, and taking data --------------------------------------------------


@pytest.fixture
def dated(server):
    clock.fix(dt.datetime(2026, 12, 23, 9, 0, tzinfo=dt.UTC))
    yield server.config.data_dir
    clock.fix(None)


# The linked server as its notices name it (S11.10.4): a list of one entry.
DOE = [msg.entry("entry.name", name="doe-parents")]


def _said(x) -> tuple:
    """A notice by its code and the values it names, this server's architecture left out."""
    return (x.code, {k: v for k, v in x.values.items() if k != "arch"})


def _old(month: int, year: int) -> dict:
    """The values of the notice asking a source on a release dated `month` of `year` to update
    (S11.10.5)."""
    when = msg.entry("entry.month", month=month, year=year, now="no")
    return {"peer": DOE, "version": "1.6.0", "when": [when]}


OFF = msg.text("notice.release-downloads-off", {"peer": DOE, "version": "1.6.0"})


def _date(data_dir, version, published):
    catalog._keep_date(data_dir, version, published)


def _downloads(server, on: bool) -> None:
    """Download the releases linked servers need, turned on or off (S11.10.2.1)."""
    from moolakata import settings
    from moolakata.ids import SYSTEM

    with server.db.tx(unscoped="test") as s:
        settings.put(s, "linkDownloads", on, SYSTEM)


def test_a_copys_release_runs_only_when_it_may(server, setup, dated):  # noqa: F811
    link_id, *_ = setup
    look = lambda: workers.release(server, _link(server, link_id))  # noqa: E731
    assert look().state == workers.READY, "no release named yet: nothing to draw"
    _set(server, link_id, peerVersion=server.version, peerBuild=server.build)
    assert look().state == workers.READY, "this server's own"
    _set(server, link_id, peerVersion=server.version, peerBuild=None)
    assert look().state == workers.NO_BUILD, "its version, but nothing says it is its build"
    _set(server, link_id, peerVersion="0.1.5-dev", peerBuild=BUILD)
    assert look().state == workers.UNPUBLISHED
    _set(server, link_id, peerVersion="1.6.0", peerBuild=BUILD)
    _downloads(server, False)
    assert look().state == workers.DOWNLOADS_OFF
    assert _said(look().missing("doe-parents")) == (
        "notice.release-downloads-off", {"peer": DOE, "version": "1.6.0"}
    )
    _downloads(server, True)
    assert look().state == workers.DOWNLOADING
    catalog.fetches(dated).failed["1.6.0"] = msg.entry("reason.attest-missing")
    assert _said(look().missing("doe-parents")) == (
        "notice.release-failed",
        {
            "peer": DOE,
            "version": "1.6.0",
            "known": "yes",
            "why": [msg.entry("reason.attest-missing")],
        },
    )
    catalog.fetches(dated).failed.clear()
    catalog._keep_date(dated, "1.6.0", dt.datetime(2026, 6, 1, tzinfo=dt.UTC), "c" * 64)
    assert look().state == workers.OTHER_BUILD, "the published build is known, and another"
    (dated / "releases" / "published.json").unlink()
    _date(dated, "1.6.0", None)
    assert look().state == workers.UNPUBLISHED, "GitHub has no such release"
    _date(dated, "1.6.0", dt.datetime(2025, 3, 1, tzinfo=dt.UTC))
    assert look().state == workers.DOWNLOADING, "however old, a published release is fetched"
    assert _said(look().notice("doe-parents")) == ("notice.release-old", _old(3, 2025))
    _date(dated, "1.6.0", dt.datetime(2025, 12, 23, tzinfo=dt.UTC))
    assert look().notice("doe-parents") is None, "twelve months to the day"


def _admin(server) -> str:
    from sqlalchemy import select

    from moolakata.store.entities.users import User

    with server.db.read(unscoped="test") as s:
        return s.scalars(select(User.id).where(User.username == "admin")).first()


def _install(server, version, published: str) -> str:
    return put_release(server, version, published=dt.datetime.fromisoformat(published))


def test_an_old_release_is_still_drawn_with_its_notice(server, setup, dated):  # noqa: F811
    link_id, *_ = setup
    _set(server, link_id, peerVersion="1.6.0", peerBuild=BUILD)
    entry = _install(server, "1.6.0", "2026-01-10T00:00:00+00:00")
    look = lambda: workers.release(server, _link(server, link_id))  # noqa: E731
    assert look().state == workers.READY, "no consent needed for what is here"
    assert look().notice("doe-parents") is None
    assert workers.command(server, "1.6.0", entry)[1:3] == ["-I", "-S"], "its own alone"
    clock.fix(dt.datetime(2027, 1, 11, 9, 0, tzinfo=dt.UTC))
    assert look().state == workers.READY, "counted back from today, and still drawn"
    assert _said(look().notice("doe-parents")) == ("notice.release-old", _old(1, 2026))
    assert workers.command(server, "1.7.0", "Rels_none") is None
    _set(server, link_id, peerBuild="c" * 64)
    assert look().state == workers.OTHER_BUILD, "another build of it: only an upload draws it"


def test_an_old_releases_notice_shows_in_settings_and_its_window(server, setup):  # noqa: F811
    link_id, admin, jane, _ = setup
    _set(server, link_id, peerVersion="1.6.0", peerBuild=BUILD)
    _install(server, "1.6.0", "2024-03-10T00:00:00+00:00")
    notice = msg.text("notice.release-old", _old(3, 2024))
    copy = admin.get("/ui/api/settings/links").json()["links"][0]["linkedCopy"]
    assert (copy["releaseState"], copy["releaseNotice"]) == ("ready", notice)
    st = jane.get(f"/ui/api/linked/{link_id}").json()
    assert (st["releaseMissing"], st["releaseNotice"]) == (None, notice)


def test_a_copy_that_cant_take_data_pulls_the_registry_alone(server, setup):  # noqa: F811
    # S11.9.5.4, S11.10.4: only an inbox at its cap takes no data, a copy with no worker yet
    # taking everything until then; at the cap the sync state says what applying it needs.
    link_id, admin, jane, _ = setup
    link = lambda: _link(server, link_id)  # noqa: E731
    _set(server, link_id, peerVersion="1.6.0", peerBuild=BUILD)
    assert workers.blocked(server, link()) is None, "no copy yet: the registry alone anyway"
    r = admin.post(f"/ui/api/settings/links/{link_id}/copy-key")
    assert r.status_code == 200, r.text
    words = " ".join(r.json()["words"])
    assert workers.blocked(server, link()) is None, "no worker yet: it takes everything"
    _set(server, link_id, peerVersion=server.version, peerBuild=server.build)
    assert workers.blocked(server, link()) is None
    inbox = handoff(server.config.data_dir, link_id, "inbox")
    inbox.mkdir(parents=True, exist_ok=True)
    for n in range(workers.MAX_CHANGES):
        (inbox / f"{n:010d}.mkc").write_bytes(b"")
    unlock = {"locked": "yes", "missing": "no", "step": []}
    assert _said(workers.blocked(server, link())) == ("notice.inbox-full", unlock)
    settings = admin.get("/ui/api/settings/links").json()["links"][0]["linkedCopy"]
    assert settings["inboxFull"] == msg.text("notice.inbox-full", unlock)
    jane.post(f"/ui/api/linked/{link_id}/unlock", json={"words": words})
    assert workers.blocked(server, link()) is None, "unlocked, its inbox is applied"


def test_a_full_inbox_asks_for_the_registry_alone_and_no_worker_yet_for_everything(
    server,
    setup,  # noqa: F811
    monkeypatch,
):
    from moolakata.links import manage

    link_id, admin, _, _ = setup
    _words(admin, link_id)
    _set(server, link_id, peerVersion="1.6.0", peerBuild=BUILD)
    sent = {}

    def call(srv, lid, path, body, **kw):
        sent[path] = body
        raise manage.LinkError("unreachable", said="no answer")

    monkeypatch.setattr(manage, "call", call)
    with pytest.raises(manage.LinkError):
        manage._exchange(server, link_id)
    assert "registryOnly" not in sent["/link/v1/exchange"], "no worker yet: everything (S11.10.4)"
    _set(server, link_id, peerVersion=server.version, peerBuild=server.build)
    inbox = handoff(server.config.data_dir, link_id, "inbox")
    inbox.mkdir(parents=True, exist_ok=True)
    for n in range(workers.MAX_CHANGES):
        (inbox / f"{n:010d}.mkc").write_bytes(b"")
    with pytest.raises(manage.LinkError):
        manage._exchange(server, link_id)
    assert sent["/link/v1/exchange"]["registryOnly"] is True, "waiting for an unlock"


# --- downloads, and fetching ahead --------------------------------------------------------------


def test_downloads_are_on_by_default_and_turning_them_on_fetches_at_once(
    server,
    setup,  # noqa: F811
    monkeypatch,
):
    """S11.10.2.1: one setting for every link, on by default; turned on again, each copy's
    missing release is fetched at once, and Courier, not the server, reaches GitHub."""
    link_id, admin, _, _ = setup
    asked = []
    monkeypatch.setattr(
        catalog, "fetch_soon", lambda srv, v, done=None, build=None: asked.append(v) or True
    )
    _set(server, link_id, peerVersion="1.6.0", peerBuild=BUILD)
    values = admin.get("/ui/api/settings").json()["values"]
    assert values["linkDownloads"] is True
    from edits import save_settings

    assert save_settings(admin, {"linkDownloads": False}).status_code == 200
    copy = admin.get("/ui/api/settings/links").json()["links"][0]
    assert copy["linkedCopy"]["releaseState"] == workers.DOWNLOADS_OFF
    assert copy["release"]["mark"] == "missing"
    assert admin.get("/ui/api/settings/courier").json()["hosts"] == [], "nothing to reach"
    assert asked == [], "turned off: nothing fetched"
    assert save_settings(admin, {"linkDownloads": True}).status_code == 200
    assert asked == ["1.6.0"], "fetched at once"
    assert "github.com" not in server.guard.snapshot()[0], "Courier reaches GitHub, not the server"
    hosts = admin.get("/ui/api/settings/courier").json()["hosts"]
    assert {h["host"] for h in hosts} >= {"api.github.com", "github.com"}, "listed as Courier's"
    assert {h["section"] for h in hosts} == {"links"}


def test_a_release_is_fetched_ahead_only_when_it_may_be(server, setup, monkeypatch):  # noqa: F811
    link_id, *_ = setup
    asked = []
    monkeypatch.setattr(
        catalog, "fetch_soon", lambda srv, v, done=None, build=None: asked.append(v) or True
    )
    ahead = lambda: workers.ahead(server, _link(server, link_id))  # noqa: E731
    _set(server, link_id, peerVersion="1.6.0", peerBuild=BUILD)
    _downloads(server, False)
    assert ahead() is False, "downloads off"
    _downloads(server, True)
    assert ahead() is True and asked == ["1.6.0"]
    put_release(server, "1.6.0", published=clock.now())
    assert ahead() is False, "its build is here"
    # This server's own release is its version and its build (S11.10.2.4), at a release's
    # version or a -dev one: set here, so the test reads the same whatever web/VERSION says.
    for own in ("1.5.0", "1.5.1-dev"):
        monkeypatch.setattr(server, "version", own)
        _set(server, link_id, peerVersion=own, peerBuild=server.build)
        assert ahead() is False, f"{own}: this server's own release"
    monkeypatch.setattr(server, "version", "1.5.0")
    _set(server, link_id, peerVersion="1.5.0", peerBuild=BUILD)
    assert ahead() is True and asked[-1] == "1.5.0", "this server's version, another build"
    for version in ("1.7.0-dev", None):
        _set(server, link_id, peerVersion=version)
        assert ahead() is False
    _set(server, link_id, peerVersion="1.7.0", peerBuild=BUILD, state="ended")
    assert ahead() is False

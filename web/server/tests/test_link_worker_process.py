"""A linked copy's worker process, run in this one with its sandbox stood in for (requirements
S11.10.1, S11.9.11): its loop answers each job by its id, opens a copy under the key it is
handed and migrates it forward, refuses a copy a later release wrote, serves the window's
routes for the person named, and closes a copy overwriting its key; and the server's side of
the pipe, its workers and the window's refusals."""

import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import insert, select

from moolakata import sandbox
from moolakata.links import copydb, worker, workers
from moolakata.store.db import HeldKey, make_engine

KEY = bytes(range(32))


def _copy(folder: Path, viewer: str = "User_jane") -> None:
    folder.mkdir(parents=True, exist_ok=True)
    engine = make_engine(folder / "shared.db", HeldKey(KEY))
    copydb.upgrade(engine)
    with engine.begin() as conn:
        conn.execute(
            insert(copydb.Item).values(
                id="Acct_x", kind="account", name="Joint", ownerName="Candace Doe",
                viewers=json.dumps([viewer]), version=1, asOf="2026-12-22T10:00:00+00:00",
            )
        )  # fmt: skip
    engine.dispose()


def _frames(*jobs: dict) -> bytes:
    out = b""
    for job in jobs:
        data = json.dumps(job).encode()
        out += len(data).to_bytes(4, "big") + data
    return out


def _answers(raw: bytes) -> list[dict]:
    f, out = io.BytesIO(raw), []
    while (frame := worker.read_frame(f, 1 << 26)) is not None:
        out.append(json.loads(frame))
    return out


def _run(monkeypatch, *jobs: dict) -> list[dict]:
    stdin, stdout = io.BytesIO(_frames(*jobs)), io.BytesIO()
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=stdin))
    monkeypatch.setattr(sys, "stdout", SimpleNamespace(buffer=stdout))
    locked = []
    monkeypatch.setattr(
        worker, "_lock_down", lambda folders, ui: locked.append(folders) or {"x": 1}
    )
    assert worker.main() == 0
    return _answers(stdout.getvalue()), locked


def test_the_loop_opens_migrates_serves_and_closes_a_copy(monkeypatch, tmp_path):
    copy = tmp_path / "copy"
    _copy(copy)
    key = f"x'{KEY.hex()}'"
    got, locked = _run(
        monkeypatch,
        {"folders": {"L": str(copy)}},
        {"id": 1, "op": "open", "link": "L", "key": key},
        {"id": 2, "op": "http", "method": "GET", "path": "/ui/api/linked/L/items",
         "headers": [["mk-viewer", "User_jane"]]},
        {"id": 3, "op": "http", "method": "GET", "path": "/ui/api/linked/L/items",
         "headers": [["mk-viewer", "User_john"]]},
        {"id": 4, "op": "http", "method": "GET", "path": "/ui/api/linked/L/doc",
         "query": "path=/x", "headers": [["mk-viewer", "User_jane"]]},
        {"id": 5, "op": "close", "link": "L"},
        {"id": 6, "op": "http", "method": "GET", "path": "/ui/api/linked/L/files",
         "headers": [["mk-viewer", "User_jane"]]},
        {"id": 7, "op": "open", "link": "M", "key": key},
        {"id": 8, "op": "open", "link": "L", "key": "no key"},
        {"id": 9, "op": "selftest"},
        {"id": 10, "op": "nothing"},
        {"id": 11, "op": "http", "method": "GET", "path": "/ui/api/linked/L/doc",
         "headers": [["mk-viewer", "User_jane"]]},
    )  # fmt: skip
    assert locked == [[copy]], "the sandbox holds its copy folders, and only them"
    hello, *answers = got
    assert hello == {"ready": True, "sandbox": {"x": 1}}
    by = {a["id"]: a for a in answers}
    assert by[1]["revision"] == len(copydb.REVISIONS)
    import base64

    jane = json.loads(base64.b64decode(by[2]["body"]))
    assert [i["name"] for i in jane] == ["Joint"]
    assert json.loads(base64.b64decode(by[3]["body"])) == [], "only the person it names"
    assert by[4]["status"] == 404
    assert by[5] == {"closed": True, "id": 5}
    assert by[6]["status"] == 423, "closed: locked to its window"
    assert by[7]["error"] == "no such copy here"
    assert by[8]["error"] == "no key"
    assert set(by[9]) >= {"network", "local", "pair", "signal", "readable"}
    assert by[10]["error"].startswith("no such job")
    assert by[11]["status"] == 422, "a required query missing answers as its route does"


def _part(n: int, **body) -> dict:
    """One opened change, as the server hands it to the worker to apply (S11.9.5.3)."""
    since = n - 1 if n > 1 else None
    return {"change": {"upTo": n, "from": since, "asOf": "2026-12-22T10:00:00+00:00", **body}}


def test_the_loop_applies_the_inbox_in_one_transaction_and_places_late_receipts(
    monkeypatch, tmp_path
):
    """S11.9.5.3, S11.10.1: how far the copy has come, for the server's order check; an apply's
    batches written in one transaction the last commits, from the copy as the server read it
    and recorded at the server's time; a late receipt placed in its row; an apply under way
    given up when the copy closes, and one from where the copy no longer is refused."""
    copy = tmp_path / "copy"
    _copy(copy)
    key = f"x'{KEY.hex()}'"
    item = {"id": "Acct_y", "kind": "account", "ownerName": "Jo", "version": 1}
    receipt = {"id": "F1", "itemId": "Acct_y", "sha256": "a" * 64, "length": 3}
    at = "2026-12-24T09:00:00+00:00"
    got, _ = _run(
        monkeypatch,
        {"folders": {"L": str(copy)}},
        {"id": 1, "op": "applied", "link": "L"},
        {"id": 2, "op": "open", "link": "L", "key": key},
        {"id": 3, "op": "applied", "link": "L"},
        {"id": 4, "op": "apply", "link": "L", "after": None, "last": False, "appliedAt": at,
         "changes": [_part(1, items=[item], files=[receipt])]},
        {"id": 5, "op": "applied", "link": "L"},
        {"id": 6, "op": "apply", "link": "L", "last": True, "appliedAt": at,
         "changes": [_part(2, cursor={"at": 1}), {**_part(2), "registryOnly": True}]},
        {"id": 7, "op": "applied", "link": "L"},
        {"id": 8, "op": "place", "link": "L",
         "files": {"F1": {"fileName": "f.mkr", "contentType": "image/png"}, "F9": {
             "fileName": "x.mkr", "contentType": "image/png"}}},
        {"id": 9, "op": "http", "method": "GET", "path": "/ui/api/linked/L/files/F1",
         "headers": [["mk-viewer", "User_jane"]]},
        {"id": 10, "op": "apply", "link": "L", "after": None, "last": True, "changes": []},
        {"id": 11, "op": "apply", "link": "L", "after": 2, "last": False,
         "changes": [_part(3, items=[{**item, "id": "Acct_z"}])]},
        {"id": 12, "op": "close", "link": "L"},
        {"id": 13, "op": "open", "link": "L", "key": key},
        {"id": 14, "op": "applied", "link": "L"},
        {"id": 15, "op": "http", "method": "GET", "path": "/ui/api/linked/L/items",
         "headers": [["mk-viewer", "Jo"]]},
    )  # fmt: skip
    by = {a["id"]: a for a in got[1:]}
    assert by[1]["error"] == "the worker failed (LookupError)", "not open: nothing to read"
    assert by[3] == {"done": 0, "last": None, "id": 3}
    assert by[4] == {"applied": 1, "id": 4}
    assert by[5] == {"done": 0, "last": None, "id": 5}, "not committed until its last batch"
    assert by[6] == {"applied": 2, "id": 6}
    last = {"n": 2, "upTo": 2, "since": 1, "more": True}
    assert by[7] == {"done": 1, "last": last, "id": 7}, "removals alone record nothing"
    assert by[8] == {"placed": 1, "id": 8}, "only a row there takes one"
    import base64

    row = json.loads(base64.b64decode(by[9]["body"]))
    assert by[9]["status"] == 404, "Acct_y names nobody: not shared with jane"
    assert row["code"] == "not-shared"
    assert by[10]["error"] == "the worker failed (LookupError)", "the copy moved on"
    assert by[11] == {"applied": 1, "id": 11}
    assert by[12] == {"closed": True, "id": 12}
    assert by[14]["last"]["n"] == 2, "closed mid-apply: none of it kept"
    engine = make_engine(copy / "shared.db", HeldKey(KEY))
    with engine.connect() as conn:
        files = conn.execute(select(copydb.File.c.fileName, copydb.File.c.contentType)).all()
        when = conn.execute(select(copydb.Applied.c.appliedAt)).scalars().all()
    engine.dispose()
    assert files == [("f.mkr", "image/png")] and when == [at, at]


def test_a_receipts_row_is_answered_to_the_person_its_item_names(monkeypatch, tmp_path):
    """S11.5.1: one receipt's row, as the list has it, for the name it is shown under; only to
    the person its item names."""
    import base64

    copy = tmp_path / "copy"
    _copy(copy)
    engine = make_engine(copy / "shared.db", HeldKey(KEY))
    with engine.begin() as conn:
        conn.execute(
            insert(copydb.File).values(
                id="F1", itemId="Acct_x", fileName="f.mkr", contentType="image/png", length=3,
                sha256="a" * 64, meta='{"fileName": "lunch.png"}',
            )
        )  # fmt: skip
    engine.dispose()

    def ask(n: int, who: str) -> dict:
        path = "/ui/api/linked/L/files/F1"
        return {"id": n, "op": "http", "method": "GET", "path": path,
                "headers": [["mk-viewer", who]]}  # fmt: skip

    got, _ = _run(
        monkeypatch,
        {"folders": {"L": str(copy)}},
        ask(1, "User_jane"),
        {"id": 2, "op": "open", "link": "L", "key": f"x'{KEY.hex()}'"},
        ask(3, "User_jane"),
        ask(4, "User_john"),
    )
    by = {a["id"]: a for a in got[1:]}
    assert by[1]["status"] == 423, "locked"
    row = json.loads(base64.b64decode(by[3]["body"]))
    assert (row["meta"]["fileName"], row["arrived"]) == ("lunch.png", True)
    assert by[4]["status"] == 404


def test_a_copy_a_later_release_wrote_is_refused_and_left_as_it_is(monkeypatch, tmp_path):
    copy = tmp_path / "copy"
    _copy(copy)
    engine = make_engine(copy / "shared.db", HeldKey(KEY))
    with engine.begin() as conn:
        conn.exec_driver_sql('INSERT INTO "Revision" (n) VALUES (99)')
    engine.dispose()
    got, _ = _run(
        monkeypatch,
        {"folders": {"L": str(copy)}},
        {"id": 1, "op": "open", "link": "L", "key": f"x'{KEY.hex()}'"},
    )
    assert got[1] == {"error": "later", "revision": 99, "id": 1}


def test_a_job_that_fails_is_said_by_its_kind(monkeypatch, tmp_path):
    copies = worker.Copies({"L": tmp_path / "missing" / "dir"}, SimpleNamespace(state=None))
    out = worker.handle(copies, None, {"op": "open", "link": "L", "key": f"x'{KEY.hex()}'"})
    assert out["error"].startswith("the worker failed (")


def test_a_worker_with_nothing_sent_ends(monkeypatch):
    got, locked = _run(monkeypatch)
    assert got == [] and locked == []


def test_the_lock_down_gives_up_sockets_files_and_dumps(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setattr(sandbox, "not_dumpable", lambda: True)
    monkeypatch.setattr(sandbox, "no_network", lambda: True)
    monkeypatch.setattr(
        sandbox,
        "read_only",
        lambda roots, writable, filed: seen.update(w=writable, f=filed) or False,
    )
    assert worker._lock_down([tmp_path]) == {"seccomp": True, "landlock": False, "core": True}
    # Its copies' folders alone: their databases' journals made and removed there (S11.10.1).
    assert (seen["w"], seen["f"]) == ([Path("/dev")], [tmp_path])


# --- the server's side ---------------------------------------------------------------------------


class Fake:
    """A worker's answers, without a process."""

    def __init__(self, answers):
        self.answers, self.opened, self.sent = list(answers), set(), []

    def job(self, op, **params):
        self.sent.append((op, params))
        return self.answers.pop(0)


def _server(tmp_path, version="1.0.0"):
    held = HeldKey(KEY)
    return SimpleNamespace(
        version=version,
        config=SimpleNamespace(data_dir=tmp_path),
        copies=SimpleNamespace(
            get=lambda link_id, for_person=True: SimpleNamespace(db_key=held), released=[]
        ),
    )


LINK = SimpleNamespace(id="Link_1", peerVersion=None, copyPublicKey="k", state="active")


@pytest.mark.parametrize(
    "answers,status,code",
    [
        ([{"error": "later", "revision": 9}], 409, "copy-later"),
        ([{"error": "boom"}], 503, "worker"),
        ([{"revision": 1}, {"error": "the worker stopped"}], 503, "worker"),
        ([{"revision": 1}, {"status": "x", "headers": []}], 503, "worker"),
    ],
)
def test_the_window_refuses_what_its_worker_couldnt_do(
    tmp_path, monkeypatch, answers, status, code
):
    srv = _server(tmp_path)
    fake = Fake(answers)
    monkeypatch.setattr(workers.Workers, "get", lambda self, srv, v, lid: fake)
    with pytest.raises(workers.WindowError) as e:
        workers.forward(srv, LINK, "User_jane", "GET", "/ui/api/linked/Link_1/items", "")
    assert (e.value.status, e.value.code) == (status, code)


def test_the_window_passes_the_path_query_and_person_and_keeps_two_headers(tmp_path, monkeypatch):
    import base64

    srv = _server(tmp_path)
    fake = Fake(
        [
            {"revision": 1},
            {
                "status": 200,
                "headers": [["content-type", "application/json"], ["set-cookie", "x"]],
                "body": base64.b64encode(b"[]").decode(),
            },
        ]
    )
    monkeypatch.setattr(workers.Workers, "get", lambda self, srv, v, lid: fake)
    out = workers.forward(srv, LINK, "User_jane", "GET", "/ui/api/linked/Link_1/doc", "path=/a")
    assert out == (200, [("content-type", "application/json")], b"[]")
    op, params = fake.sent[1]
    assert op == "http" and params["query"] == "path=/a"
    assert ["mk-viewer", "User_jane"] in params["headers"]
    assert fake.sent[0][1]["key"] == f"x'{KEY.hex()}'", "the database key handed at the open"


def test_the_window_waits_for_an_unlock_and_for_its_release(tmp_path, monkeypatch):
    srv = _server(tmp_path)
    srv.copies.get = lambda link_id, for_person=True: None
    with pytest.raises(workers.WindowError) as e:
        workers.forward(srv, LINK, "u", "GET", "/", "")
    assert e.value.status == 423
    srv = _server(tmp_path)
    monkeypatch.setattr(workers.Workers, "get", lambda self, srv, v, lid: None)
    with pytest.raises(workers.WindowError) as e:
        workers.forward(srv, LINK, "u", "GET", "/", "")
    assert e.value.code == "cant-show"
    gone = _server(tmp_path)
    gone.copies.get = lambda link_id, for_person=True: SimpleNamespace(db_key=_released())
    monkeypatch.setattr(workers.Workers, "get", lambda self, srv, v, lid: Fake([]))
    with pytest.raises(workers.WindowError) as e:
        workers.forward(gone, LINK, "u", "GET", "/", "")
    assert e.value.status == 423, "its key overwritten since"


def _released() -> HeldKey:
    k = HeldKey(KEY)
    k.release()
    return k


def test_a_worker_is_started_again_for_a_new_copy_and_stops_with_its_last(tmp_path, monkeypatch):
    srv = _server(tmp_path)
    started = []
    monkeypatch.setattr(workers.Worker, "stop", lambda self: started.append(("stop", self)))
    pool = workers.Workers()
    a = pool.get(srv, srv.version, "Link_1")
    assert pool.get(srv, srv.version, "Link_1") is a, "the same worker for the same copy"
    b = pool.get(srv, srv.version, "Link_2")
    assert b is not a and set(b.folders) == {"Link_1", "Link_2"}
    assert ("stop", a) in started, "its sandbox's folders are fixed at start"
    b.opened = {"Link_1"}
    monkeypatch.setattr(workers.Worker, "job", lambda self, op, **k: {"closed": True})
    pool.closed("Link_3")
    assert srv.version in pool.by_release, "a copy it never opened"
    pool.closed("Link_1")
    assert srv.version not in pool.by_release and ("stop", b) in started
    pool.get(srv, srv.version, "Link_1")
    pool.stop_all()
    assert pool.by_release == {}
    assert pool.get(srv, "9.9.9", "Link_1") is None, "a release not here"


def test_the_server_learns_of_each_copy_locked(tmp_path):
    srv = _server(tmp_path)
    pool = workers.workers(srv)
    assert workers.workers(srv) is pool
    assert srv.copies.released == [pool.closed]


def test_an_answer_out_of_turn_stops_the_worker(monkeypatch):
    w = workers.Worker(["x"], {})
    w.proc = SimpleNamespace(poll=lambda: None)
    monkeypatch.setattr(w, "_send", lambda data, deadline: None)
    monkeypatch.setattr(w, "_recv", lambda deadline: {"id": 99})
    stopped = []
    monkeypatch.setattr(w, "stop", lambda: stopped.append(1))
    assert w.job("selftest") == {"error": "the worker answered out of turn"}
    assert stopped
    monkeypatch.setattr(w, "_recv", lambda deadline: (_ for _ in ()).throw(EOFError()))
    w.proc = SimpleNamespace(poll=lambda: None)
    assert w.job("selftest") == {"error": "the worker stopped"}


def test_an_inbox_at_its_cap_by_size(tmp_path, monkeypatch):
    from moolakata.links import copy as lcopy

    monkeypatch.setattr(workers, "MAX_BYTES", 10)
    d = lcopy.folder(tmp_path, "Link_1") / "inbox"
    d.mkdir(parents=True)
    (d / "0000000001.mks").write_bytes(b"x" * 9)
    assert not workers.at_cap(tmp_path, "Link_1")
    (d / "0000000002.mks").write_bytes(b"x")
    assert workers.at_cap(tmp_path, "Link_1")


def test_a_date_that_isnt_one_is_none():
    assert workers._when(None) is None and workers._when("x") is None


@pytest.mark.skipif(workers.this_arch() is None, reason="no release is built for this machine")
def test_an_installed_release_whose_record_doesnt_read_is_drawn_with_no_date(tmp_path):
    """S11.10.4, S11.10.5: a release here runs whatever its install record says; one that
    doesn't read gives no date, so no notice that it is old."""
    from moolakata.releases import catalog

    srv = _server(tmp_path)
    d = catalog.folder(tmp_path, "1.6.0", workers.this_arch())
    d.mkdir(parents=True)
    (d / "installed.json").write_text("{not json")
    link = SimpleNamespace(peerVersion="1.6.0", downloadsAllowedAt=None)
    got = workers.release_of(srv, link)
    assert (got.state, got.published, got.notice("doe-parents")) == (workers.READY, None, None)


def test_a_worker_that_starts_but_isnt_ready_is_stopped(tmp_path):
    """S11.10.1: a worker is used only once it says it is ready; one that answers otherwise is
    stopped, and its job says it couldn't start."""
    said = json.dumps({"ready": False}).encode()
    script = (
        "import sys; sys.stdin.buffer.read(4); "
        f"sys.stdout.buffer.write(({len(said)}).to_bytes(4, 'big') + {said!r}); "
        "sys.stdout.buffer.flush()"
    )
    w = workers.Worker([sys.executable, "-I", "-c", script], {})
    try:
        with pytest.raises(OSError, match="the worker didn't start"):
            w._start()  # its answer came, and it wasn't ready
        w.stop()
        assert w.job("selftest") == {"error": "the worker couldn't start"}
        assert w.proc is None or w.proc.poll() is not None
    finally:
        w.stop()


def test_opening_a_copy_waits_for_a_worker_of_its_release(tmp_path, monkeypatch):
    """S11.9.11, S11.10.4: a copy is opened, and migrated, by its release's own worker; with
    none to be had for it, nothing is done, and it says its release is on its way."""
    srv = _server(tmp_path)
    monkeypatch.setattr(workers.Workers, "get", lambda self, srv, v, lid: None)
    with pytest.raises(workers.WindowError) as e:
        workers.opened(srv, LINK)
    assert (e.value.code, e.value.message) == ("cant-show", "downloading it")


# --- the window's routes, in the worker ---------------------------------------------------------


def test_the_windows_routes_wait_for_the_copy_and_answer_for_the_person_named(tmp_path):
    """S11.10.1, S12.10.3: before its copy is opened the window is locked; then its documents
    are as the source wrote them for the person named, and its files are those of the items
    shared with them, each saying whether it has arrived."""
    from fastapi.testclient import TestClient

    from moolakata.links import window

    api = window.app()
    c = TestClient(api)
    jane = {"mk-viewer": "User_jane"}
    paths = ("items", "doc?path=/accounts/Acct_x", "files")
    for p in paths:
        r = c.get(f"/ui/api/linked/L/{p}", headers=jane)
        assert (r.status_code, r.json()["code"]) == (423, "copy-locked")
    copy = tmp_path / "copy"
    _copy(copy)
    engine = make_engine(copy / "shared.db", HeldKey(KEY))
    file = {"contentType": "image/png", "length": 3, "sha256": "x", "thumbnail": None}
    with engine.begin() as conn:
        conn.execute(
            insert(copydb.Doc).values(
                itemId="Acct_x", path="/accounts/Acct_x", viewer="User_jane", body='{"n": 1.10}'
            )
        )
        conn.execute(
            insert(copydb.File),
            [
                {"id": "Rcpt_a", "itemId": "Acct_x", "fileName": "", "meta": '{"payee": "Shop"}',
                 **file},
                {"id": "Rcpt_b", "itemId": "Acct_y", "fileName": "f.mkr", "meta": "{}", **file},
            ],
        )  # fmt: skip
    api.state.copies["L"] = engine
    try:
        r = c.get("/ui/api/linked/L/doc", params={"path": "/accounts/Acct_x"}, headers=jane)
        assert (r.status_code, r.text) == (200, '{"n": 1.10}'), "exact, as its source wrote it"
        r = c.get("/ui/api/linked/L/doc", params={"path": "/budgets/Bdgt_x/month"}, headers=jane)
        assert (r.status_code, r.json()["code"]) == (404, "not-shared")
        (f,) = c.get("/ui/api/linked/L/files", headers=jane).json()
        assert (f["id"], f["arrived"], f["meta"]) == ("Rcpt_a", False, {"payee": "Shop"})
        john = c.get("/ui/api/linked/L/files", headers={"mk-viewer": "User_john"}).json()
        assert john == [], "only what is shared with the person named"
    finally:
        engine.dispose()


# --- the worker's own edges ----------------------------------------------------------------------


def test_a_folder_the_worker_cant_read_is_said_so(tmp_path):
    """S9.8.4.2: its self-test says whether it read the folder it was asked to."""
    assert worker.selftest({"path": str(tmp_path)})["readable"] is True
    assert worker.selftest({"path": str(tmp_path / "missing")})["readable"] is False
    assert worker.selftest({})["readable"] is False


def test_the_self_test_says_by_path_what_it_could_make_remove_and_write(tmp_path):
    """S11.10.1: by path, whether a file could be made (and is gone again), removed or opened to
    write; each one that couldn't is said so, unsandboxed here as in the sandbox."""
    there, gone = tmp_path / "there", tmp_path / "gone"
    there.write_text("x")
    made, taken = tmp_path / "made", tmp_path / "taken"
    taken.write_text("x")
    out = worker.selftest(
        {
            "make": [str(made), str(there)],
            "remove": [str(taken), str(gone)],
            "write": [str(there), str(gone)],
        }
    )
    assert out["made"] == {str(made): True, str(there): False}  # O_EXCL: there already
    assert not made.exists()  # made, then removed again
    assert out["removed"] == {str(taken): True, str(gone): False}
    assert not taken.exists()
    assert out["written"] == {str(there): True, str(gone): False}
    assert worker.selftest({})["made"] == {}


def test_a_request_hands_its_body_to_the_route_once(monkeypatch):
    """S11.10.1: a request reaches the window's routes whole: its body once, then the end of
    the request."""
    import asyncio
    import base64

    async def echo(scope, receive, send):
        first, then = await receive(), await receive()
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": first["body"] + then["type"].encode()})

    job = {"method": "POST", "path": "/x", "body": base64.b64encode(b"hello ").decode()}
    out = asyncio.run(worker._asgi(echo, job))
    assert base64.b64decode(out["body"]) == b"hello http.disconnect"


def test_a_copy_still_open_when_the_pipe_ends_is_closed(monkeypatch, tmp_path):
    """S11.9.4.2: the worker's end closes every copy it has open, overwriting its key."""
    copy = tmp_path / "copy"
    _copy(copy)
    closed = []
    real = worker.Copies.close

    def close(self, link_id):
        out = real(self, link_id)
        closed.append((link_id, out["closed"]))
        return out

    monkeypatch.setattr(worker.Copies, "close", close)
    got, _ = _run(
        monkeypatch,
        {"folders": {"L": str(copy)}},
        {"id": 1, "op": "open", "link": "L", "key": f"x'{KEY.hex()}'"},
    )
    assert got[1]["revision"] == len(copydb.REVISIONS)
    assert closed[-1] == ("L", True), "the copy it had open, closed at the end"


def test_the_worker_runs_as_its_own_program(monkeypatch):
    """S11.10.1: started as a program, the worker's loop runs and its end is the program's."""
    import runpy

    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO()))
    monkeypatch.setattr(sys, "stdout", SimpleNamespace(buffer=io.BytesIO()))
    monkeypatch.delitem(sys.modules, "moolakata.links.worker")  # run afresh, as a program is
    with pytest.raises(SystemExit) as e:
        runpy.run_module("moolakata.links.worker", run_name="__main__")
    assert e.value.code == 0

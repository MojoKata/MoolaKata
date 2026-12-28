"""A linked copy's worker process, run in this one with its sandbox stood in for (requirements
S11.10.1, S11.9.11): its loop answers each job by its id, opens a copy under the keys it is
handed and migrates it forward, refuses a copy a later release wrote, applies the changes staged
in its hand-off, a change a job, places the files staged for it, serves the window's routes and
the copy's own files for the person named, a long answer a piece at a time, and closes a copy
overwriting its keys; and the server's side of the pipe, its workers, its guard and the
window's refusals."""

import base64
import hashlib
import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from sqlalchemy import insert, select

from moolakata import sandbox
from moolakata.links import changes, copydb, sealed, worker, workers
from moolakata.store.db import HeldKey, make_engine

KEY = bytes(range(32))
PRIVATE = bytes(range(32, 64))
PUBLIC = X25519PrivateKey.from_private_bytes(PRIVATE).public_key().public_bytes_raw()
WAY = "src>here"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40


def _folders(copy: Path) -> dict[str, Path]:
    for d in ("worker", "handoff/inbox", "handoff/files", "server"):
        (copy / d).mkdir(parents=True, exist_ok=True)
    return {"worker": copy / "worker", "handoff": copy / "handoff"}


def _copy(copy: Path, viewer: str = "User_jane") -> dict[str, Path]:
    """A copy's folders, its database holding one item, as a first apply leaves it."""
    folders = _folders(copy)
    engine = make_engine(folders["worker"] / "shared.db", HeldKey(KEY))
    copydb.upgrade(engine)
    with engine.begin() as conn:
        conn.execute(
            insert(copydb.Item).values(
                id="Acct_x", kind="account", name="Joint", ownerName="Candace Doe",
                viewers=json.dumps([viewer]), version=1, asOf="2026-12-22T10:00:00+00:00",
            )
        )  # fmt: skip
    engine.dispose()
    return folders


def _start(copy: Path) -> dict:
    """The first frame, naming the copy's own folder and its hand-off."""
    return {"folders": {"L": {"worker": str(copy / "worker"), "handoff": str(copy / "handoff")}}}


OPEN = {"op": "open", "link": "L", "key": f"x'{KEY.hex()}'", "private": PRIVATE.hex(), "way": WAY}


def _stage(copy: Path, n: int, signature: str | None = None, **body) -> str:
    """A change staged in the hand-off as this server stages it: as it came, sealed to the
    copy; reaching `n` from the one before it."""
    since = n - 1 if n > 1 else None
    part = {"upTo": n, "from": since, "asOf": "2026-12-22T10:00:00+00:00", **body}
    change = {**changes.seal_part(part, PUBLIC, WAY), "signature": signature or f"sig{n}"}
    name = f"{n:010d}"
    changes.keep(copy / "handoff" / "inbox", "L", name, change, PUBLIC)
    return name + changes.STAGED


def _blob(copy: Path, fid: str, data: bytes) -> str:
    """A file staged in the hand-off as its source sealed it, under the name its id gives."""
    name = sealed.staged_name(fid)
    sha = hashlib.sha256(data).hexdigest()
    sealed.write(
        copy / "handoff" / "files" / name,
        sealed.seal_file(PUBLIC, WAY, fid, sha, b"s" * 32, [data]),
    )
    return name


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


def _body(answer: dict):
    return json.loads(base64.b64decode(answer["body"]))


def test_the_loop_opens_migrates_serves_and_closes_a_copy(monkeypatch, tmp_path):
    copy = tmp_path / "copy"
    folders = _copy(copy)
    got, locked = _run(
        monkeypatch,
        _start(copy),
        {"id": 1, **OPEN},
        {"id": 2, "op": "http", "method": "GET", "path": "/ui/api/linked/L/items",
         "headers": [["mk-viewer", "User_jane"]]},
        {"id": 3, "op": "http", "method": "GET", "path": "/ui/api/linked/L/items",
         "headers": [["mk-viewer", "User_john"]]},
        {"id": 4, "op": "http", "method": "GET", "path": "/ui/api/linked/L/doc",
         "query": "path=/x", "headers": [["mk-viewer", "User_jane"]]},
        {"id": 5, "op": "close", "link": "L"},
        {"id": 6, "op": "http", "method": "GET", "path": "/ui/api/linked/L/files",
         "headers": [["mk-viewer", "User_jane"]]},
        {"id": 7, **OPEN, "link": "M"},
        {"id": 8, **OPEN, "key": "no key"},
        {"id": 9, **OPEN, "private": "zz"},
        {"id": 10, **OPEN, "private": "00"},
        {"id": 11, **OPEN, "way": ""},
        {"id": 12, "op": "selftest"},
        {"id": 13, "op": "nothing"},
        {"id": 14, "op": "http", "method": "GET", "path": "/ui/api/linked/L/doc",
         "headers": [["mk-viewer", "User_jane"]]},
    )  # fmt: skip
    assert locked == [{"L": folders}], "the sandbox holds its copy's folders, and only them"
    hello, *answers = got
    assert hello == {"ready": True, "sandbox": {"x": 1}}
    by = {a["id"]: a for a in answers}
    assert by[1]["revision"] == len(copydb.REVISIONS)
    assert [i["name"] for i in _body(by[2])] == ["Joint"]
    assert _body(by[3]) == [], "only the person it names"
    assert by[4]["status"] == 404
    assert by[5] == {"closed": True, "id": 5}
    assert by[6]["status"] == 423, "closed: locked to its window"
    assert by[7]["error"] == "no such copy here"
    assert by[8]["error"] == by[9]["error"] == by[10]["error"] == by[11]["error"] == "no key"
    assert {"network", "local", "pair", "signal", "readable", "read", "folder"} <= set(by[12])
    assert by[13]["error"].startswith("no such job")
    assert by[14]["status"] == 422, "a required query missing answers as its route does"


def test_the_loop_applies_each_staged_change_in_order_and_takes_none_twice(monkeypatch, tmp_path):
    """S11.9.5.3: each staged change opened with the copy's key, checked against the last one
    applied, and written with its record in one transaction, at the server's time for it; one
    the copy applied before, by its signature, taken as applied; one that doesn't follow
    refused, naming it; a name that isn't a staged change's opened at all."""
    copy = tmp_path / "copy"
    _copy(copy)
    item = {"id": "Acct_y", "kind": "account", "name": "Savings", "ownerName": "Jo", "version": 1}
    one = _stage(copy, 1, items=[item], full=True)
    two = _stage(copy, 2, cursor={"at": 1})
    three = _stage(copy, 4)
    at = "2026-12-24T09:00:00+00:00"
    got, _ = _run(
        monkeypatch,
        _start(copy),
        {"id": 1, "op": "applied", "link": "L"},
        {"id": 2, **OPEN},
        {"id": 3, "op": "apply", "link": "L", "change": one, "files": {}, "appliedAt": at},
        {"id": 4, "op": "apply", "link": "L", "change": one, "files": {}},
        {"id": 5, "op": "apply", "link": "L", "change": two, "files": {}, "appliedAt": at},
        {"id": 6, "op": "applied", "link": "L"},
        {"id": 7, "op": "apply", "link": "L", "change": three, "files": {}},
        {"id": 8, "op": "apply", "link": "L", "change": "../server/x.mkc", "files": {}},
        {"id": 9, "op": "apply", "link": "L", "change": "0000000009.mkc", "files": {}},
    )  # fmt: skip
    by = {a["id"]: a for a in got[1:]}
    assert by[1]["error"] == "the worker failed (LookupError)", "not open: nothing to read"
    assert by[3] == {"applied": one, "id": 3}
    assert by[4] == {"applied": one, "id": 4}, "applied before: taken as applied"
    assert by[5] == {"applied": two, "id": 5}
    assert by[6]["done"] == 1 and by[6]["last"]["more"] is True
    assert by[7]["refused"] == three and by[7]["why"].startswith(
        "Change 4 does not follow the last one applied (1)"
    )
    assert by[8] == {"error": "no such change", "id": 8}
    assert by[9] == {
        "refused": "0000000009.mkc",
        "why": "The change waiting next cannot be opened (FileNotFoundError).",
        "id": 9,
    }
    engine = make_engine(copy / "worker" / "shared.db", HeldKey(KEY))
    with engine.connect() as conn:
        when = conn.execute(select(copydb.Applied.c.appliedAt)).scalars().all()
        names = conn.execute(select(copydb.Item.c.name)).scalars().all()
    engine.dispose()
    assert when == [at, at] and names == ["Savings"], "everything replaced, then followed"


def test_the_loop_types_files_from_their_blobs_and_serves_them_a_piece_at_a_time(
    monkeypatch, tmp_path
):
    """S11.9.6.4, S11.9.6.5: a file staged with its change is typed from its bytes once its
    whole opens as the change signed it; one staged after it is placed; one that doesn't open
    as signed is named for the server to fetch again. Served to the person its item names,
    from its blob through decryption, inline under its own name, a piece at a time."""
    monkeypatch.setattr(worker, "PIECE", 64 * 1024)
    copy = tmp_path / "copy"
    _copy(copy)
    big = PNG + bytes(200_000)
    sha = hashlib.sha256(big).hexdigest()
    files = [
        {"id": "F1", "itemId": "Acct_x", "sha256": sha, "length": len(big)},
        {"id": "F2", "itemId": "Acct_x", "sha256": "0" * 64, "length": 3},
        {"id": "F3", "itemId": "Acct_x", "sha256": sha, "length": len(big)},
    ]
    fetch = [{"id": "F1", "name": "lunch.png", "sealedLength": 1, "sealedSha256": "a" * 64}]
    one = _stage(copy, 1, files=files, fetch=fetch, full=True,
                 items=[{"id": "Acct_x", "kind": "account", "ownerName": "Jo", "version": 1,
                         "viewers": ["User_jane"]}])  # fmt: skip
    b1, b2, b3 = _blob(copy, "F1", big), _blob(copy, "F2", b"not it"), _blob(copy, "F3", big)
    path = "/ui/api/linked/L/files/F1"
    got, _ = _run(
        monkeypatch,
        _start(copy),
        {"id": 1, **OPEN},
        {"id": 2, "op": "apply", "link": "L", "change": one, "files": {"F1": b1, "F2": b2}},
        {"id": 3, "op": "place", "link": "L", "files": {"F1": b1, "F2": b2, "F3": b3}},
        {"id": 4, "op": "http", "method": "GET", "path": path,
         "headers": [["mk-viewer", "User_jane"]]},
        {"id": 5, "op": "next", "stream": 1},
        {"id": 6, "op": "next", "stream": 1},
        {"id": 7, "op": "next", "stream": 1},
        {"id": 8, "op": "next", "stream": 1},
        {"id": 9, "op": "http", "method": "GET", "path": path,
         "headers": [["mk-viewer", "User_jane"]]},
        {"id": 10, "op": "cancel", "stream": 2},
        {"id": 11, "op": "next", "stream": 2},
        {"id": 12, "op": "http", "method": "GET", "path": path,
         "headers": [["mk-viewer", "User_john"]]},
        {"id": 13, "op": "place", "link": "L", "files": {"F3": b3}},
        {"id": 14, "op": "http", "method": "GET", "path": path,
         "headers": [["mk-viewer", "User_jane"]]},
        {"id": 15, "op": "place", "link": "L", "files": {"F1": "../x", "F3": b3}},
    )  # fmt: skip
    by = {a["id"]: a for a in got[1:]}
    assert by[2] == {"applied": one, "id": 2}
    assert by[3] == {
        "placed": 1,
        "bad": {"F2": "File F2 is not the file its change signed."},
        "id": 3,
    }, "F3 placed now; F1 placed with its change; F2 not as signed"
    first = by[4]
    assert first["status"] == 200 and first["more"] == 1
    headers = dict(first["headers"])
    assert headers["content-type"] == "image/png"
    assert headers["content-disposition"] == "inline; filename*=UTF-8''lunch.png"
    pieces = [base64.b64decode(first["body"])]
    for n in (5, 6, 7):
        pieces.append(base64.b64decode(by[n]["body"]))
    assert "more" not in by[7] and b"".join(pieces) == big
    assert by[8] == {"error": "no such answer", "id": 8}
    assert by[10] == {"cancelled": True, "id": 10} and by[11]["error"] == "no such answer"
    assert by[12]["status"] == 404, "only to the person its item names"
    assert by[13]["placed"] == 0, "F1's blob dropped: not arrived again"
    assert by[14]["status"] == 404 and _body(by[14])["code"] == "not-arrived"
    assert by[15]["placed"] == 0, "a blob not named as the server names them is not opened"


def test_a_file_whose_bytes_differ_from_its_type_or_hash_is_not_served(monkeypatch, tmp_path):
    """S11.9.6.5: a file is served only as the type found when it was placed, and its last
    piece goes only once its hash checks: one changed since is cut off."""
    from fastapi.testclient import TestClient

    from moolakata.links import window

    api = window.app()
    copy = tmp_path / "copy"
    folders = _copy(copy)
    blob, other = _blob(copy, "F1", PNG), _blob(copy, "F2", PNG)
    copies = worker.Copies({"L": folders}, api)
    assert copies.open("L", f"x'{KEY.hex()}'", PRIVATE.hex(), WAY)["from"] >= 1
    rows = [
        {
            "id": "F1",
            "fileName": blob,
            "contentType": "image/jpeg",
            "sha256": hashlib.sha256(PNG).hexdigest(),
        },
        {"id": "F2", "fileName": other, "contentType": "image/png", "sha256": "0" * 64},
    ]
    with api.state.copies["L"].begin() as conn:
        for r in rows:
            conn.execute(
                insert(copydb.File).values(
                    itemId="Acct_x", length=48, thumbnail=None, meta="{}", **r
                )
            )
    c = TestClient(api, raise_server_exceptions=False)
    jane = {"mk-viewer": "User_jane"}
    r = c.get("/ui/api/linked/L/files/F1", headers=jane)
    assert (r.status_code, r.json()["code"]) == (415, "file-type")
    # Checked whole before any of it goes (S11.9.6.5): nothing of the file reaches the
    # browser, only why.
    r = c.get("/ui/api/linked/L/files/F2", headers=jane)
    assert (r.status_code, r.json()["code"]) == (500, "file-unreadable")
    assert PNG[:8] not in r.content
    copies.close("L")


def test_a_file_whose_later_piece_does_not_open_shows_nothing_of_it(tmp_path):
    """S11.9.6.5: a staged blob changed after its first chunk (cut, or a byte flipped) opens its
    first piece and fails on a later one; read whole before any of it goes, it shows nothing,
    only why."""
    from fastapi.testclient import TestClient

    from moolakata.links import window

    api = window.app()
    copy = tmp_path / "copy"
    folders = _copy(copy)
    data = PNG + b"x" * (sealed.CHUNK * 2)
    blob = _blob(copy, "F1", data)
    path = copy / "handoff" / "files" / blob
    raw = bytearray(path.read_bytes())
    raw[sealed.HEADER + sealed.CHUNK + sealed.TAG + 10] ^= 1  # in the second chunk
    path.write_bytes(bytes(raw))
    copies = worker.Copies({"L": folders}, api)
    assert copies.open("L", f"x'{KEY.hex()}'", PRIVATE.hex(), WAY)["from"] >= 1
    row = {"id": "F1", "fileName": blob, "contentType": "image/png",
           "sha256": hashlib.sha256(data).hexdigest()}  # fmt: skip
    with api.state.copies["L"].begin() as conn:
        conn.execute(
            insert(copydb.File).values(
                itemId="Acct_x", length=len(data), thumbnail=None, meta="{}", **row
            )
        )
    c = TestClient(api, raise_server_exceptions=False)
    r = c.get("/ui/api/linked/L/files/F1", headers={"mk-viewer": "User_jane"})
    assert (r.status_code, r.json()["code"]) == (500, "file-unreadable")
    assert PNG[:8] not in r.content
    copies.close("L")


def test_a_copy_a_later_release_wrote_is_refused_and_left_as_it_is(monkeypatch, tmp_path):
    copy = tmp_path / "copy"
    _copy(copy)
    engine = make_engine(copy / "worker" / "shared.db", HeldKey(KEY))
    with engine.begin() as conn:
        conn.exec_driver_sql('INSERT INTO "Revision" (n) VALUES (99)')
    engine.dispose()
    got, _ = _run(monkeypatch, _start(copy), {"id": 1, **OPEN})
    assert got[1] == {"error": "later", "revision": 99, "id": 1}


def test_a_job_that_fails_is_said_by_its_kind(monkeypatch, tmp_path):
    where = {"worker": tmp_path / "missing" / "dir", "handoff": tmp_path / "h"}
    copies = worker.Copies({"L": where}, SimpleNamespace(state=None))
    out = worker.handle(copies, None, {**OPEN})
    assert out["error"].startswith("the worker failed (")


def test_a_worker_with_nothing_sent_ends(monkeypatch):
    got, locked = _run(monkeypatch)
    assert got == [] and locked == []


def test_a_first_frame_naming_no_folders_of_a_copy_names_none(monkeypatch):
    _, locked = _run(monkeypatch, {"folders": {"L": "old", "M": {"worker": "w"}}})
    assert locked == [{}]


def test_the_lock_down_gives_up_sockets_files_and_dumps(monkeypatch, tmp_path):
    """S11.10.1: the hand-off read only, the worker's own folder its own, nothing else of the
    copy."""
    seen = {}
    monkeypatch.setattr(sandbox, "not_dumpable", lambda: True)
    monkeypatch.setattr(sandbox, "no_network", lambda: True)
    monkeypatch.setattr(
        sandbox,
        "read_only",
        lambda roots, writable, owned: seen.update(r=roots, w=writable, o=owned) or False,
    )
    folders = {"L": {"worker": tmp_path / "w", "handoff": tmp_path / "h"}}
    assert worker._lock_down(folders) == {"seccomp": True, "landlock": False, "core": True}
    assert (seen["w"], seen["o"]) == ([Path("/dev")], [tmp_path / "w"])
    assert tmp_path / "h" in seen["r"] and tmp_path / "w" not in seen["r"]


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
            get=lambda link_id, for_person=True: SimpleNamespace(
                db_key=held, key=bytearray(b"k" * 16)
            ),
            released=[],
        ),
    )


LINK = SimpleNamespace(id="Link_1", peerVersion=None, copyPublicKey="k", state="active")


@pytest.fixture
def way(monkeypatch):
    monkeypatch.setattr(workers, "way_of", lambda srv, link: WAY)


@pytest.mark.parametrize(
    "answers,status,code",
    [
        ([{"error": "boom"}], 503, "worker"),
        ([{"revision": 1}, {"error": "the worker stopped"}], 503, "worker"),
        ([{"revision": 1}, {"status": "x", "headers": []}], 503, "worker"),
    ],
)
def test_the_window_refuses_what_its_worker_couldnt_do(
    tmp_path, monkeypatch, way, answers, status, code
):
    srv = _server(tmp_path)
    fake = Fake(answers)
    monkeypatch.setattr(workers.Workers, "get", lambda self, srv, v, lid, dev=False: fake)
    with pytest.raises(workers.WindowError) as e:
        workers.forward(srv, LINK, "User_jane", "GET", "/ui/api/linked/Link_1/items", "")
    assert (e.value.status, e.value.code) == (status, code)


def test_a_copy_a_later_release_wrote_starts_over_and_asks_for_everything(
    tmp_path, monkeypatch, way
):
    """S11.9.11, S11.10.1: a copy its worker refuses as written by a later release than its
    source now runs: its worker's folder is deleted whole and everything asked for."""
    srv = _server(tmp_path)
    monkeypatch.setattr(
        workers.Workers, "get", lambda self, srv, v, lid, dev=False: Fake([{"error": "later"}])
    )
    started = []
    monkeypatch.setattr(workers, "start_over", lambda srv, link_id: started.append(link_id))
    with pytest.raises(workers.WindowError) as e:
        workers.forward(srv, LINK, "User_jane", "GET", "/", "")
    assert (e.value.status, e.value.code) == (409, "copy-later")
    assert e.value.message == (
        "The copy was written by a later release than its source now runs: it is pulled "
        "again in full."
    )
    assert started == [], "a read of the window writes nothing (#1008): its exchange starts over"
    assert workers.started_over(srv, "Link_9") is False, "another copy: nothing to start over"
    assert workers.started_over(srv, "Link_1") is True and started == ["Link_1"]
    assert workers.started_over(srv, "Link_1") is False, "started over once"


def test_the_window_passes_the_path_query_and_person_and_the_headers_it_allows(
    tmp_path, monkeypatch, way
):
    srv = _server(tmp_path)
    fake = Fake(
        [
            {"revision": 1},
            {
                "status": 200,
                "headers": [
                    ["content-type", "application/json"],
                    ["set-cookie", "x"],
                    ["content-disposition", "inline"],
                ],
                "body": base64.b64encode(b"[]").decode(),
            },
        ]
    )
    monkeypatch.setattr(workers.Workers, "get", lambda self, srv, v, lid, dev=False: fake)
    status, headers, pieces = workers.forward(
        srv, LINK, "User_jane", "GET", "/ui/api/linked/Link_1/doc", "path=/a"
    )
    assert (status, headers, list(pieces)) == (
        200,
        [("content-type", "application/json"), ("content-disposition", "inline")],
        [b"[]"],
    )
    op, params = fake.sent[1]
    assert op == "http" and params["query"] == "path=/a"
    assert ["mk-viewer", "User_jane"] in params["headers"]
    opened = fake.sent[0][1]
    assert opened["key"] == f"x'{KEY.hex()}'", "the database key handed at the open"
    from moolakata.links.copy import private_raw

    assert opened["private"] == private_raw(b"k" * 16).hex() and opened["way"] == WAY


def test_a_long_answer_is_asked_for_a_piece_at_a_time_and_given_up_when_dropped(
    tmp_path, monkeypatch, way
):
    """S11.10.1: a long answer comes a piece at a time; a reader that stops part-way has the
    rest cancelled in the worker, and a worker that fails part-way cuts the answer off."""
    srv = _server(tmp_path)

    def piece(body: bytes, more=None) -> dict:
        out = {"status": 200, "headers": [], "body": base64.b64encode(body).decode()}
        return out | ({"more": more} if more is not None else {})

    fake = Fake([{"revision": 1}, piece(b"a", 7), piece(b"b", 7), piece(b"c")])
    monkeypatch.setattr(workers.Workers, "get", lambda self, srv, v, lid, dev=False: fake)
    _, _, pieces = workers.forward(srv, LINK, "u", "GET", "/", "")
    assert b"".join(pieces) == b"abc"
    assert [op for op, _ in fake.sent] == ["open", "http", "next", "next"]
    fake.answers = [piece(b"a", 8), piece(b"b", 8), {"cancelled": True}]
    fake.opened = {"Link_1"}
    _, _, pieces = workers.forward(srv, LINK, "u", "GET", "/", "")
    assert next(pieces) == b"a" and next(pieces) == b"b"
    pieces.close()
    assert fake.sent[-1] == ("cancel", {"stream": 8})
    fake.answers = [piece(b"a", 9), {"error": "the worker stopped"}, {"cancelled": False}]
    _, _, pieces = workers.forward(srv, LINK, "u", "GET", "/", "")
    with pytest.raises(OSError, match="the worker stopped part-way"):
        b"".join(pieces)


@pytest.mark.parametrize(
    ("headers", "want"),
    [
        (
            [("content-type", "application/json"), ("content-disposition", "attachment")],
            [("content-type", "application/json"), ("X-Content-Type-Options", "nosniff")],
        ),
        (
            [
                ("content-type", "image/png"),
                ("content-disposition", "inline; filename*=UTF-8''a.png"),
            ],
            [
                ("content-type", "image/png"),
                ("X-Content-Type-Options", "nosniff"),
                ("Content-Disposition", "inline; filename*=UTF-8''a.png"),
                ("Content-Security-Policy", "sandbox"),
            ],
        ),
        (
            [("content-type", "application/pdf"), ("cache-control", "private, no-store")],
            [
                ("content-type", "application/pdf"),
                ("cache-control", "private, no-store"),
                ("X-Content-Type-Options", "nosniff"),
                ("Content-Disposition", "inline"),
                ("Content-Security-Policy", "sandbox"),
            ],
        ),
        (
            [
                ("content-type", "text/html; charset=utf-8"),
                ("content-disposition", "inline; filename*=UTF-8''x.html"),
            ],
            [
                ("content-type", "text/html; charset=utf-8"),
                ("X-Content-Type-Options", "nosniff"),
                ("Content-Disposition", "attachment; filename*=UTF-8''x.html"),
                ("Content-Security-Policy", "sandbox"),
            ],
        ),
        (
            [
                ("content-type", "image/svg+xml"),
                ("content-disposition", 'inline; filename="a\r\nb"'),
            ],
            [
                ("content-type", "image/svg+xml"),
                ("X-Content-Type-Options", "nosniff"),
                ("Content-Disposition", "attachment"),
                ("Content-Security-Policy", "sandbox"),
            ],
        ),
        (
            [("set-cookie", "a=b")],
            [
                ("X-Content-Type-Options", "nosniff"),
                ("Content-Disposition", "attachment"),
                ("Content-Security-Policy", "sandbox"),
            ],
        ),
    ],
    ids=["json", "png", "pdf", "html", "svg", "none"],
)
def test_the_guard_passes_only_its_headers_and_shows_only_images_and_pdf_in_the_page(headers, want):
    """S12.10.3, S13.7.7: on the way back only the headers this server allows pass, every
    answer `nosniff`; a file (anything but JSON) gets a sandbox for its page, and is shown in
    the page only as an image or a PDF, any other a download, under its own name when the
    worker gave one this server reads."""
    assert workers.guarded(headers) == want


def test_the_window_waits_for_an_unlock_and_for_its_release(tmp_path, monkeypatch, way):
    srv = _server(tmp_path)
    srv.copies.get = lambda link_id, for_person=True: None
    with pytest.raises(workers.WindowError) as e:
        workers.forward(srv, LINK, "u", "GET", "/", "")
    assert e.value.status == 423
    srv = _server(tmp_path)
    monkeypatch.setattr(workers.Workers, "get", lambda self, srv, v, lid, dev=False: None)
    with pytest.raises(workers.WindowError) as e:
        workers.forward(srv, LINK, "u", "GET", "/", "")
    assert e.value.code == "cant-show"
    gone = _server(tmp_path)
    gone.copies.get = lambda link_id, for_person=True: SimpleNamespace(
        db_key=_released(), key=bytearray(16)
    )
    monkeypatch.setattr(workers.Workers, "get", lambda self, srv, v, lid, dev=False: Fake([]))
    with pytest.raises(workers.WindowError) as e:
        workers.forward(gone, LINK, "u", "GET", "/", "")
    assert e.value.status == 423, "its key overwritten since"


def _released() -> HeldKey:
    k = HeldKey(KEY)
    k.release()
    return k


def test_a_worker_is_started_again_for_a_new_copy_and_stops_with_its_last(tmp_path, monkeypatch):
    from moolakata.links import copy as lcopy

    srv = _server(tmp_path)
    started = []
    monkeypatch.setattr(workers.Worker, "stop", lambda self: started.append(("stop", self)))
    pool = workers.Workers()
    a = pool.get(srv, srv.version, "Link_1")
    assert a.folders["Link_1"] == lcopy.folders(tmp_path, "Link_1")
    assert pool.get(srv, srv.version, "Link_1") is a, "the same worker for the same copy"
    b = pool.get(srv, srv.version, "Link_2")
    assert b is not a and set(b.folders) == {"Link_1", "Link_2"}
    assert ("stop", a) in started, "its sandbox's folders are fixed at start"
    monkeypatch.setitem(lcopy.NAMES, "Link_1", "elsewhere")
    c = pool.get(srv, srv.version, "Link_1")
    assert c is not b and ("stop", b) in started, "its folders made again: started again"
    c.opened = {"Link_1"}
    monkeypatch.setattr(workers.Worker, "job", lambda self, op, **k: {"closed": True})
    pool.closed("Link_3")
    assert srv.version in pool.by_release, "a copy it never opened"
    pool.closed("Link_1")
    assert srv.version not in pool.by_release and ("stop", c) in started
    d = pool.get(srv, srv.version, "Link_1")
    pool.forget("Link_9")
    assert pool.by_release == {srv.version: d}, "a copy it does not reach"
    pool.forget("Link_1")
    assert pool.by_release == {} and ("stop", d) in started
    pool.get(srv, srv.version, "Link_1")
    pool.stop_all()
    assert pool.by_release == {}
    assert pool.get(srv, "9.9.9", "Link_1") is None, "a release not here"


def test_the_server_learns_of_each_copy_locked(tmp_path):
    srv = _server(tmp_path)
    pool = workers.workers(srv)
    assert workers.workers(srv) is pool
    assert srv.copies.released == [pool.closed]


def test_an_answer_out_of_turn_stops_the_worker_and_one_that_never_comes_is_a_death(monkeypatch):
    w = workers.Worker(["x"], {})
    w.proc = SimpleNamespace(poll=lambda: None)
    monkeypatch.setattr(w, "_send", lambda data, deadline: None)
    monkeypatch.setattr(w, "_recv", lambda deadline: {"id": 99})
    stopped = []
    monkeypatch.setattr(w, "stop", lambda: stopped.append(1))
    assert w.job("selftest") == {"error": "the worker answered out of turn"}
    assert stopped
    for fault in (EOFError(), MemoryError(), TimeoutError()):
        monkeypatch.setattr(w, "_recv", lambda deadline, f=fault: (_ for _ in ()).throw(f))
        w.proc = SimpleNamespace(poll=lambda: None)
        assert w.job("selftest") == {"error": "the worker stopped", "died": True}


def test_the_worker_folders_named_at_start_are_its_copys_own_and_handoff(tmp_path, monkeypatch):
    """S11.10.1: the start-up frame names, for each copy, its own folder and its hand-off."""
    sent = []
    w = workers.Worker(["x"], {"L": {"worker": tmp_path / "w", "handoff": tmp_path / "h"}})
    monkeypatch.setattr(workers.subprocess, "Popen", lambda *a, **k: SimpleNamespace())
    monkeypatch.setattr(w, "_send", lambda data, deadline: sent.append(data))
    monkeypatch.setattr(w, "_recv", lambda deadline: {"ready": True, "sandbox": {}})
    w._start()
    first = json.loads(sent[0][4:])
    assert first["folders"] == {
        "L": {"worker": str(tmp_path / "w"), "handoff": str(tmp_path / "h")}
    }


def test_an_inbox_at_its_cap_by_size(tmp_path, monkeypatch):
    from moolakata.links import copy as lcopy

    monkeypatch.setattr(workers, "MAX_BYTES", 10)
    d = lcopy.handoff(tmp_path, "Link_1", "inbox")
    d.mkdir(parents=True)
    (d / "0000000001.mkc").write_bytes(b"x" * 9)
    assert not workers.at_cap(tmp_path, "Link_1")
    (d / "0000000002.mkc").write_bytes(b"x")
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
    link = SimpleNamespace(id="Link_1", peerVersion="1.6.0", downloadsAllowedAt=None)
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
        with pytest.raises(OSError, match="the worker did not start"):
            w._start()  # its answer came, and it wasn't ready
        w.stop()
        assert w.job("selftest") == {"error": "the worker could not start"}
        assert w.proc is None or w.proc.poll() is not None
    finally:
        w.stop()


def test_opening_a_copy_waits_for_a_worker_of_its_release(tmp_path, monkeypatch):
    """S11.9.11, S11.10.4: a copy is opened, and migrated, by its release's own worker; with
    none to be had for it, nothing is done, and it says its release is on its way."""
    srv = _server(tmp_path)
    monkeypatch.setattr(workers.Workers, "get", lambda self, srv, v, lid, dev=False: None)
    with pytest.raises(workers.WindowError) as e:
        workers.opened(srv, LINK)
    assert (e.value.code, e.value.message) == ("cant-show", "downloading it")


def test_a_workers_own_code_is_kept_only_when_this_server_declares_it():
    """#157, S13.8.3: a worker's refusal answers in this server's own codes."""
    assert workers.own_code("copy-locked") == "copy-locked"
    assert workers.own_code("not-arrived") == "not-arrived"
    assert workers.own_code("made-up") == "worker"
    assert workers.own_code(None) == "worker"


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
    paths = ("items", "doc?path=/accounts/Acct_x", "files", "files/Rcpt_a")
    for p in paths:
        r = c.get(f"/ui/api/linked/L/{p}", headers=jane)
        assert (r.status_code, r.json()["code"]) == (423, "copy-locked")
    copy = tmp_path / "copy"
    _copy(copy)
    engine = make_engine(copy / "worker" / "shared.db", HeldKey(KEY))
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
                {"id": "Rcpt_c", "itemId": "Acct_x", "fileName": "a" * 24 + ".mkr", "meta": "{}",
                 **file},
            ],
        )  # fmt: skip
    api.state.copies["L"] = engine
    try:
        r = c.get("/ui/api/linked/L/doc", params={"path": "/accounts/Acct_x"}, headers=jane)
        assert (r.status_code, r.text) == (200, '{"n": 1.10}'), "exact, as its source wrote it"
        r = c.get("/ui/api/linked/L/doc", params={"path": "/budgets/Bdgt_x/month"}, headers=jane)
        assert (r.status_code, r.json()["code"]) == (404, "not-shared")
        got = c.get("/ui/api/linked/L/files", headers=jane).json()
        assert [(f["id"], f["arrived"]) for f in got] == [("Rcpt_a", False), ("Rcpt_c", True)]
        assert got[0]["meta"] == {"payee": "Shop"}
        john = c.get("/ui/api/linked/L/files", headers={"mk-viewer": "User_john"}).json()
        assert john == [], "only what is shared with the person named"
        r = c.get("/ui/api/linked/L/files/Rcpt_b", headers=jane)
        assert (r.status_code, r.json()["code"]) == (404, "not-shared")
        r = c.get("/ui/api/linked/L/files/Rcpt_a", headers=jane)
        assert (r.status_code, r.json()["code"]) == (404, "not-arrived")
        r = c.get("/ui/api/linked/L/files/Rcpt_c", headers=jane)
        assert (r.status_code, r.json()["code"]) == (404, "not-arrived"), "no keys to open it"
        api.state.files["L"] = lambda blob, fid: iter(())
        r = c.get("/ui/api/linked/L/files/Rcpt_c", headers=jane)
        assert (r.status_code, r.json()["code"]) == (415, "file-type"), "empty: no type"

        def unreadable(blob, fid):
            raise sealed.SealError("x")
            yield b""

        api.state.files["L"] = unreadable
        r = c.get("/ui/api/linked/L/files/Rcpt_c", headers=jane)
        assert (r.status_code, r.json()["code"]) == (500, "file-unreadable")
    finally:
        engine.dispose()


# --- the worker's own edges ----------------------------------------------------------------------


def test_a_folder_the_worker_cant_read_is_said_so(tmp_path):
    """S9.8.4.2: its self-test says whether it read the folder it was asked to."""
    assert worker.selftest({"path": str(tmp_path)})["readable"] is True
    assert worker.selftest({"path": str(tmp_path / "missing")})["readable"] is False
    assert worker.selftest({})["readable"] is False


def test_the_self_test_says_by_path_what_it_could_make_remove_write_read_and_fold(tmp_path):
    """S11.10.1: by path, whether a file could be made (and is gone again), removed, opened to
    write or read, or a folder made (and gone again); each one that couldn't is said so,
    unsandboxed here as in the sandbox."""
    there, gone = tmp_path / "there", tmp_path / "gone"
    there.write_text("x")
    made, taken = tmp_path / "made", tmp_path / "taken"
    taken.write_text("x")
    out = worker.selftest(
        {
            "make": [str(made), str(there)],
            "remove": [str(taken), str(gone)],
            "write": [str(there), str(gone)],
            "read": [str(there), str(gone)],
            "mkdir": [str(tmp_path / "d"), str(there)],
        }
    )
    assert out["made"] == {str(made): True, str(there): False}  # O_EXCL: there already
    assert not made.exists()  # made, then removed again
    assert out["removed"] == {str(taken): True, str(gone): False}
    assert not taken.exists()
    assert out["written"] == {str(there): True, str(gone): False}
    assert out["read"] == {str(there): True, str(gone): False}
    assert out["folder"] == {str(tmp_path / "d"): True, str(there): False}
    assert not (tmp_path / "d").exists()
    assert worker.selftest({})["made"] == {}


def test_a_request_hands_its_body_to_the_route_once(monkeypatch):
    """S11.10.1: a request reaches the window's routes whole, its body once; the answer is
    taken whole when it ends within a piece."""
    import asyncio

    async def echo(scope, receive, send):
        first = await receive()
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": first["body"]})

    loop = asyncio.new_event_loop()
    try:
        streams = worker.Streams(loop)
        job = {"method": "POST", "path": "/x", "body": base64.b64encode(b"hello").decode()}
        out = streams.start(echo, job)
        assert base64.b64decode(out["body"]) == b"hello" and "more" not in out
        assert streams.open == {}
    finally:
        loop.close()


def test_an_app_that_fails_part_way_cuts_its_answer_off_and_too_many_wait_for_none(monkeypatch):
    """S11.10.1: a route that fails after its first piece fails the next; past STREAMS
    answers waiting, the oldest is given up."""
    import asyncio

    async def failing(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"x" * 10, "more_body": True})
        raise RuntimeError("part-way")

    monkeypatch.setattr(worker, "PIECE", 5)
    monkeypatch.setattr(worker, "STREAMS", 1)
    loop = asyncio.new_event_loop()
    try:
        streams = worker.Streams(loop)
        first = streams.start(failing, {})
        assert first["more"] == 1
        with pytest.raises(RuntimeError, match="part-way"):
            streams.next(1)
        assert streams.start(failing, {})["more"] == 2
        assert streams.start(failing, {})["more"] == 3
        assert list(streams.open) == [3], "the oldest given up"
        assert streams.cancel(99) == {"cancelled": False}
    finally:
        loop.close()


def test_a_copy_still_open_when_the_pipe_ends_is_closed(monkeypatch, tmp_path):
    """S11.9.4.2: the worker's end closes every copy it has open, overwriting its keys."""
    copy = tmp_path / "copy"
    _copy(copy)
    closed = []
    real = worker.Copies.close

    def close(self, link_id):
        private = self.privates.get(link_id)
        out = real(self, link_id)
        closed.append((link_id, out["closed"], private is None or bytes(private) == bytes(32)))
        return out

    monkeypatch.setattr(worker.Copies, "close", close)
    got, _ = _run(monkeypatch, _start(copy), {"id": 1, **OPEN})
    assert got[1]["revision"] == len(copydb.REVISIONS)
    assert closed[-1] == ("L", True, True), "closed at the end, its private key overwritten"


def test_the_worker_runs_as_its_own_program(monkeypatch):
    """S11.10.1: started as a program, the worker's loop runs and its end is the program's."""
    import runpy

    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO()))
    monkeypatch.setattr(sys, "stdout", SimpleNamespace(buffer=io.BytesIO()))
    monkeypatch.delitem(sys.modules, "moolakata.links.worker")  # run afresh, as a program is
    with pytest.raises(SystemExit) as e:
        runpy.run_module("moolakata.links.worker", run_name="__main__")
    assert e.value.code == 0


# --- a copy's worker, in this process: what it refuses, and its edges ---------------------------


def _opened_copies(tmp_path):
    """A copy opened in a worker's `Copies`, in this process, with the window's app."""
    from moolakata.links import window

    api = window.app()
    copy = tmp_path / "copy"
    folders = _copy(copy)
    copies = worker.Copies({"L": folders}, api)
    assert "revision" in copies.open("L", f"x'{KEY.hex()}'", PRIVATE.hex(), WAY)
    return copy, copies, api


def _stage_raw(copy: Path, n: int, change: dict) -> str:
    """A change staged as it came, whatever it holds."""
    name = f"{n:010d}"
    changes.keep(copy / "handoff" / "inbox", "L", name, change, PUBLIC)
    return name + changes.STAGED


def test_the_worker_refuses_a_change_it_cannot_open_or_write_naming_it(tmp_path):
    """S11.9.5.3: the worker refuses a staged change with no sealed part holding more than a
    paused link takes, one sealed to another copy, one that opens to no change, and one it
    cannot write, naming the change and the item it was writing; the copy stays as it was."""
    from moolakata.links import keys

    copy, copies, _ = _opened_copies(tmp_path)
    at = "2026-12-22T10:00:00+00:00"
    more = _stage_raw(copy, 1, {"upTo": 1, "asOf": at, "removed": [], "rows": [], "signature": "a"})
    other = X25519PrivateKey.generate().public_key().public_bytes_raw()
    elsewhere = {
        **changes.seal_part({"upTo": 2, "from": None, "full": True, "asOf": at}, other, WAY),
        "signature": "b",
    }
    raw = b"".join(sealed.seal(PUBLIC, sealed.CHANGE, WAY, "3", [b"not a change"]))
    garbled = {"upTo": 3, "from": None, "full": True, "asOf": at, "sealed": keys.b64(raw)}
    item = {"id": "Acct_y", "kind": "account", "name": "Savings", "ownerName": "Jo"}
    huge = {**item, "version": 10**30}  # whole, and past what the copy's column holds
    said = [
        copies.apply("L", name, {})
        for name in (
            more,
            _stage_raw(copy, 2, elsewhere),
            _stage_raw(copy, 3, {**garbled, "signature": "c"}),
            _stage(copy, 4, items=[huge], full=True),
        )
    ]
    assert [x["why"] for x in said] == [
        "Change 1 holds more than removals and narrowings: a paused link takes only those.",
        "Change 2 does not open with this copy's key: it was sealed to another copy, or changed "
        "on its way.",
        "Change 3 does not hold a change once opened.",
        "Change 4 cannot be written into the copy at Savings (OverflowError).",
    ]
    assert copies.applied("L") == {"done": 0, "last": None}, "nothing of any of them written"
    copies.close("L")


def test_a_change_that_fails_before_any_item_is_named_by_itself_alone(tmp_path):
    """S11.9.5.3: a failure before the worker writes an item names the change alone."""
    from moolakata.links import copyapply

    _, copies, api = _opened_copies(tmp_path)
    with api.state.copies["L"].begin() as conn, pytest.raises(changes.ChangeError) as e:
        copyapply.written(conn, {"change": {"upTo": "x"}, "files": {}}, None)
    assert str(e.value) == "Change x cannot be written into the copy (ValueError)."
    copies.close("L")


def test_the_window_bounds_what_it_shows_by_the_items_the_server_names(tmp_path):
    """S11.9.7: the server in front names the items the person may see (`mk-items`); one it
    sends that does not read names none, and one it does not send leaves the copy's own."""
    from fastapi.testclient import TestClient

    _, copies, api = _opened_copies(tmp_path)
    c = TestClient(api)

    def listed(**headers):
        got = c.get("/ui/api/linked/L/items", headers={"mk-viewer": "User_jane", **headers})
        return [i["id"] for i in got.json()]

    assert listed() == ["Acct_x"]
    assert listed(**{"mk-items": '["Acct_x"]'}) == ["Acct_x"]
    assert listed(**{"mk-items": '["Acct_y"]'}) == []
    assert listed(**{"mk-items": "not json"}) == [], "none at all when it does not read"
    assert listed(**{"mk-items": '{"Acct_x": 1}'}) == [], "nor when it is no list"
    copies.close("L")


def test_an_iphone_photo_is_shown_as_jpeg_or_refused_when_it_cannot_be(tmp_path, monkeypatch):
    """S9.4, S11.9.6.5: the worker shows an iPhone photo as JPEG, as a local one is; one that
    cannot be turned is refused."""
    from fastapi.testclient import TestClient

    from moolakata import receipts

    copy, copies, api = _opened_copies(tmp_path)
    heic = b"\x00\x00\x00\x18ftypheic\x00\x00" + b"h" * 100
    blob = _blob(copy, "F1", heic)
    with api.state.copies["L"].begin() as conn:
        conn.execute(
            insert(copydb.File).values(
                id="F1", itemId="Acct_x", fileName=blob, contentType="image/heic", length=114,
                sha256=hashlib.sha256(heic).hexdigest(), thumbnail=None, meta="{}",
            )
        )  # fmt: skip
    seen = []
    monkeypatch.setattr(receipts, "as_jpeg", lambda data: seen.append(data) or b"\xff\xd8jpeg")
    c = TestClient(api)
    jane = {"mk-viewer": "User_jane"}
    got = c.get("/ui/api/linked/L/files/F1", headers=jane)
    assert (got.status_code, got.headers["content-type"], got.content) == (
        200,
        "image/jpeg",
        b"\xff\xd8jpeg",
    )
    assert seen == [heic]

    def unreadable(data):
        raise ValueError("not a photo")

    monkeypatch.setattr(receipts, "as_jpeg", unreadable)
    got = c.get("/ui/api/linked/L/files/F1", headers=jane)
    assert (got.status_code, got.json()["detail"]) == (415, "That photo cannot be shown.")
    copies.close("L")


def test_the_worker_opens_only_a_blob_named_as_the_server_names_them(tmp_path):
    """S11.9.1, S11.10.1: the worker opens a staged file only under the name its id gives (not
    another file's, a path or anything not text), and takes a list of staged files only as
    one."""
    _, copies, _ = _opened_copies(tmp_path)
    one = sealed.staged_name("F1")
    assert copies.opened("L", "../server/x.mkr", "F1") is None
    assert copies.opened("L", sealed.staged_name("F2"), "F1") is None, "another file's name"
    assert copies.opened("M", one, "F1") is None, "a copy it has not open"
    assert worker._blobs([one]) == {} and worker._blobs(None) == {}
    sent = {"F1": one, "F2": one, "F3": "../x.mkr", "F4": 7, "F5": sealed.staged_name("F5")}
    assert worker._blobs(sent) == {"F1": one, "F5": sealed.staged_name("F5")}
    copies.close("L")


def test_an_answer_that_ends_with_no_body_is_taken_as_ended(monkeypatch):
    """S11.10.1: an app that starts its answer and returns without a body ends it."""
    import asyncio

    async def silent(scope, receive, send):
        await send({"type": "http.response.start", "status": 204, "headers": []})

    loop = asyncio.new_event_loop()
    try:
        out = worker.Streams(loop).start(silent, {})
        assert (out["status"], out["body"], "more" in out) == (204, "", False)
    finally:
        loop.close()

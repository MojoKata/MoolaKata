"""A linked copy's worker (requirements S11.10.1): the source's own release, run apart from
this server, drawing and integrating the copies of every link whose source runs it. Run as
`python -I -m moolakata.links.worker` for this server's own release, or from a release
installed from its bundle with that release's packages alone on its path (`workers.command`),
with no environment and no file descriptor but its two pipes.

Before it reads a copy it gives up what it doesn't need, as the document reader does (S9.8.4.2):
every socket (a seccomp filter: it talks only over its pipes), every file but the system's,
its own release's, its copies' hand-off folders, which it only reads, and its copies' own
folders, where it may do anything (Landlock, where the kernel has it: the server's own folder
beside them is out of its reach), signals to any process but itself, and core dumps.

It answers framed JSON, as the reader does (`documents.worker`): the first frame names, by link,
its copies' own folders and hand-off folders (`folders`: `worker` and `handoff`) and its
release's pages (`pages`: their folder, read only, and its version), and each after it is one
job with its `id`:
- `open`: a copy opened under the database key the server hands it at the unlock, with the
  copy's private key and the direction its changes and files are sealed for (S11.9.3.1), and
  migrated forward with this release's own revisions of the copy's schema (S11.9.11);
  refused (`later`) for a copy at a later revision than this release knows;
- `close`: the copy's connections closed and its keys overwritten (S11.9.4.2);
- `applied`: how far the copy has come;
- `apply`: one staged change, by its name in the inbox, opened, checked and written in one
  transaction (S11.9.5.3), with the files staged so far (`files`: by id, the blob's name);
  answered `applied`, or `refused` with the reason, naming the change and the item or file;
- `place`: the files as staged now, each newly staged one typed and checked, any dropped not
  arrived again; answered with how many arrived and those that didn't open as signed (`bad`);
- `http`: a request for the linked window, its page, its files and the copy's own files among
  them, answered by this release's own routes (`window.app`), which the server reverse-proxies
  to the person viewing; a long answer comes a piece at a time (`more`, then `next` for each
  piece after, or `cancel`);
- `selftest`: what the sandbox allows, for the tests."""

import asyncio
import base64
import json
import os
import re
import socket
import sys
from pathlib import Path

from .. import exactjson
from ..documents.worker import read_frame, write_frame

MAX_FRAME = 64 * 1024 * 1024
# How much of an answer's body one frame carries: a tuning value no requirement names, well
# under the frame.
PIECE = 1024 * 1024  # pragma: no mutate
# How many long answers may wait for their next piece at once; the oldest is given up past it.
STREAMS = 8  # pragma: no mutate
STAGED = re.compile(r"[0-9]{10}\.mkc")


class Copies:
    """The copies this worker has open: each one's engine and held keys, by link."""

    def __init__(self, folders: dict[str, dict[str, Path]], api) -> None:
        self.folders = folders
        self.api = api
        self.keys: dict[str, object] = {}
        self.privates: dict[str, bytearray] = {}
        self.ways: dict[str, str] = {}

    def open(self, link_id: str, key_text: str, private_hex: str, way: str) -> dict:
        from ..store.db import HeldKey, make_engine
        from . import copydb
        from .copy import DB_FILE

        where = self.folders.get(link_id)
        if where is None:
            return {"error": "no such copy here"}
        if not key_text.startswith("x'") or not key_text.endswith("'"):
            return {"error": "no key"}
        try:
            private = bytearray(bytes.fromhex(private_hex))
        except ValueError:
            return {"error": "no key"}
        if len(private) != 32 or not way:
            return {"error": "no key"}
        self.close(link_id)
        key = HeldKey(bytes.fromhex(key_text[2:-1]))
        path = where["worker"] / DB_FILE
        # Its own file, made 0600 before SQLite opens it, so its journals are made the same
        # (S14.2).
        os.close(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600))
        engine = make_engine(path, key)
        with engine.connect() as conn:
            copydb.Revision.create(conn, checkfirst=True)
            have = conn.exec_driver_sql('SELECT max(n) FROM "Revision"').scalar() or 0
            conn.commit()
        if have > len(copydb.REVISIONS):
            # Written by a later release: this one can't read it (S11.9.11).
            engine.dispose()
            key.release()
            _wipe(private)
            return {"error": "later", "revision": have}
        revision = copydb.upgrade(engine)
        self.api.state.copies[link_id] = engine
        self.api.state.files[link_id] = lambda blob, fid, _l=link_id: self.opened(_l, blob, fid)
        self.keys[link_id] = key
        self.privates[link_id] = private
        self.ways[link_id] = way
        return {"revision": revision, "from": have}

    def _engine(self, link_id: str):
        engine = self.api.state.copies.get(link_id)
        if engine is None:
            raise LookupError("the copy is not open")
        return engine

    def _private(self, link_id: str):
        from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

        return X25519PrivateKey.from_private_bytes(bytes(self.privates[link_id]))

    def opened(self, link_id: str, blob: str, file_id: str):
        """A staged file's plain bytes, chunk by chunk, each checked as it opens; None for a
        blob not named by its id (S11.9.1)."""
        from . import sealed

        if (
            link_id not in self.privates
            or not sealed.FILE_ID.fullmatch(file_id or "")
            or blob != sealed.staged_name(file_id)
        ):
            return None
        path = self.folders[link_id]["handoff"] / "files" / blob
        f = open(path, "rb")  # noqa: SIM115 - closed when its chunks end

        def chunks():
            try:
                yield from sealed.open_sealed(
                    self._private(link_id), sealed.FILE, self.ways[link_id], file_id, f
                )
            finally:
                f.close()

        return chunks()

    def applied(self, link_id: str) -> dict:
        from . import copyapply

        # A read, which waits on no apply under way.
        with self._engine(link_id).execution_options(mk_mode="read").connect() as conn:
            return copyapply.applied(conn)

    def apply(self, link_id: str, name: str, files: dict, at=None) -> dict:
        """One staged change (S11.9.5.3): opened, checked and written in one transaction, which
        a refusal or a stop rolls back whole."""
        from . import copyapply
        from .changes import ChangeError

        if not STAGED.fullmatch(name):
            return {"error": "no such change"}
        where = self.folders[link_id]
        try:
            with self._engine(link_id).begin() as conn:
                copyapply.apply_staged(
                    conn,
                    self._private(link_id),
                    self.ways[link_id],
                    link_id,
                    where["handoff"] / "inbox" / name,
                    _blobs(files),
                    where["handoff"] / "files",
                    at if isinstance(at, str) else None,
                )
        except ChangeError as e:
            return {"refused": name, "why": str(e)}
        except LookupError:
            raise
        except Exception:  # its kind is no reason a peer may read (S13.7.9)
            return {
                "refused": name,
                "why": str(ChangeError("change-unopened")),
            }
        return {"applied": name}

    def place(self, link_id: str, files: dict) -> dict:
        from . import copyapply

        where = self.folders[link_id]
        with self._engine(link_id).begin() as conn:
            return copyapply.place(
                conn,
                self._private(link_id),
                self.ways[link_id],
                _blobs(files),
                where["handoff"] / "files",
            )

    def close(self, link_id: str) -> dict:
        engine = self.api.state.copies.pop(link_id, None)
        self.api.state.files.pop(link_id, None)
        if engine is not None:
            engine.dispose()
        key = self.keys.pop(link_id, None)
        if key is not None:
            key.release()
        private = self.privates.pop(link_id, None)
        if private is not None:
            _wipe(private)
        self.ways.pop(link_id, None)
        return {"closed": engine is not None}


def _wipe(raw: bytearray) -> None:
    for i in range(len(raw)):
        raw[i] = 0


def _blobs(files) -> dict[str, str]:
    """The staged files the server says have arrived: by id, the blob's name, which is its id
    itself (S11.9.1), so no other file of the folder is opened in its place."""
    from .sealed import FILE_ID

    if not isinstance(files, dict):
        return {}
    return {
        k: v
        for k, v in files.items()
        if isinstance(k, str) and FILE_ID.fullmatch(k) and v == k + ".mkr"
    }


class Streams:
    """The window's answers under way, each its app's task and the messages it has sent, by
    the number the server asks for its next piece with."""

    def __init__(self, loop) -> None:
        self.loop = loop
        self.open: dict[int, tuple] = {}
        self.n = 0

    def start(self, api, job: dict) -> dict:
        queue: asyncio.Queue = asyncio.Queue()
        task = self.loop.create_task(_run(api, job, queue))
        out = self.loop.run_until_complete(_take(queue, True))
        return self._answer(out, task, queue)

    def next(self, sid) -> dict:
        got = self.open.pop(sid, None)
        if got is None:
            return {"error": "no such answer"}
        task, queue = got
        out = self.loop.run_until_complete(_take(queue, False))
        return self._answer(out, task, queue, sid)

    def cancel(self, sid) -> dict:
        got = self.open.pop(sid, None)
        if got is not None:
            got[0].cancel()
            self.loop.run_until_complete(asyncio.gather(got[0], return_exceptions=True))
        return {"cancelled": got is not None}

    def _answer(self, out: dict, task, queue, sid=None) -> dict:
        body = base64.b64encode(out.pop("body")).decode()
        if out.pop("done"):
            self.loop.run_until_complete(asyncio.gather(task, return_exceptions=True))
            return {**out, "body": body}
        if sid is None:
            self.n += 1
            sid = self.n
        self.open[sid] = (task, queue)
        while len(self.open) > STREAMS:
            self.cancel(next(iter(self.open)))
        return {**out, "body": body, "more": sid}


async def _run(api, job: dict, queue) -> None:
    """One request through the window's routes, each message it sends queued."""
    body = base64.b64decode(job.get("body") or "")
    path = str(job.get("path") or "/")
    headers = [
        (str(k).lower().encode("latin-1"), str(v).encode("latin-1"))
        for k, v in job.get("headers") or []
    ]
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": str(job.get("method") or "GET"),
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": str(job.get("query") or "").encode("latin-1"),
        "root_path": "",
        "headers": headers,
        "client": ("worker", 0),
        "server": ("worker", 0),
    }
    sent = False

    async def receive():
        nonlocal sent
        if sent:
            await asyncio.Event().wait()  # no disconnect until the answer is taken
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        await queue.put(message)

    try:
        await api(scope, receive, send)
    except Exception as e:
        await queue.put(e)
    await queue.put(None)


async def _take(queue, first: bool) -> dict:
    """The answer's start, when it is the first piece, and its body up to PIECE bytes, or to
    its end (`done`). An app that fails part-way raises, so the answer is cut off."""
    out: dict = {"body": b"", "done": False}
    if first:
        out |= {"status": 500, "headers": []}
    while True:
        m = await queue.get()
        if m is None:
            out["done"] = True
            return out
        if isinstance(m, Exception):
            raise m
        if m["type"] == "http.response.start":
            out["status"] = m["status"]
            out["headers"] = [
                [k.decode("latin-1"), v.decode("latin-1")] for k, v in m.get("headers", [])
            ]
        elif m["type"] == "http.response.body":
            out["body"] += m.get("body", b"")
            if not m.get("more_body"):
                out["done"] = True
                return out
            if len(out["body"]) >= PIECE:
                return out


def selftest(job: dict) -> dict:
    """What the sandbox allows: a network socket, a local one, a socket pair, a signal to the
    server, reading a folder outside its own (S9.8.4.2), and, by path, making a file
    (`make`, removed again once made), removing one (`remove`), opening one to write
    (`write`), reading one (`read`) and making a folder (`mkdir`, removed again) (S11.10.1)."""

    def allowed(fn) -> bool:
        try:
            fn()
        except OSError:
            return False
        return True

    def made(path: str) -> None:
        os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        os.unlink(path)

    def written(path: str) -> None:
        os.close(os.open(path, os.O_WRONLY))

    def read(path: str) -> None:
        os.close(os.open(path, os.O_RDONLY))

    def folder(path: str) -> None:
        os.mkdir(path)
        os.rmdir(path)

    readable = False
    if job.get("path"):
        readable = allowed(lambda: os.listdir(job["path"]))
    return {
        "network": allowed(lambda: socket.socket(socket.AF_INET, socket.SOCK_STREAM).close()),
        "local": allowed(lambda: socket.socket(socket.AF_UNIX, socket.SOCK_STREAM).close()),
        "pair": allowed(lambda: [x.close() for x in socket.socketpair()]),
        "signal": allowed(lambda: os.kill(os.getppid(), 0)),
        "readable": readable,
        "made": {p: allowed(lambda p=p: made(p)) for p in job.get("make") or []},
        "removed": {p: allowed(lambda p=p: os.unlink(p)) for p in job.get("remove") or []},
        "written": {p: allowed(lambda p=p: written(p)) for p in job.get("write") or []},
        "read": {p: allowed(lambda p=p: read(p)) for p in job.get("read") or []},
        "folder": {p: allowed(lambda p=p: folder(p)) for p in job.get("mkdir") or []},
    }


def _lock_down(folders: dict[str, dict[str, Path]], ui: Path | None = None) -> dict:
    from .. import sandbox

    dumpable = sandbox.not_dumpable()
    roots = {Path(p) for p in ("/usr", "/lib", "/lib64", "/bin", "/etc", "/proc", "/sys")}
    roots |= {Path(p) for p in (sys.prefix, sys.base_prefix, sys.exec_prefix)}
    roots |= {Path(p) for p in sys.path if p and Path(p).exists()}
    if ui is not None and ui.is_dir():
        roots.add(ui)  # its release's pages, read only (S11.10.1)
    # Each copy's hand-off, read only: the server writes it. Each copy's own folder, where it
    # makes, writes and removes anything. Nothing else of a copy, the server's own folder, is
    # in reach (S11.10.1).
    roots |= {f["handoff"] for f in folders.values()}
    owned = sorted(f["worker"] for f in folders.values())
    files = sandbox.read_only(sorted(roots), [Path("/dev")], owned=owned)
    network = sandbox.no_network()
    return {"seccomp": network, "landlock": files, "core": dumpable}


def handle(copies: Copies, streams: Streams, job: dict) -> dict:
    op = job.get("op")
    try:
        if op == "open":
            return copies.open(
                str(job.get("link")),
                str(job.get("key") or ""),
                str(job.get("private") or ""),
                str(job.get("way") or ""),
            )
        if op == "close":
            return copies.close(str(job.get("link")))
        if op == "applied":
            return copies.applied(str(job.get("link")))
        if op == "apply":
            return copies.apply(
                str(job.get("link")), str(job.get("change")), job.get("files"), job.get("appliedAt")
            )
        if op == "place":
            return copies.place(str(job.get("link")), job.get("files"))
        if op == "http":
            return streams.start(copies.api, job)
        if op == "next":
            return streams.next(job.get("stream"))
        if op == "cancel":
            return streams.cancel(job.get("stream"))
        if op == "selftest":
            return selftest(job)
    except Exception as e:  # a copy that won't open, a route that fails: said by kind
        return {"error": f"the worker failed ({type(e).__name__})"}
    return {"error": f"no such job: {op!r}"}


def _preload() -> None:
    """The image libraries an iPhone photo is shown with, loaded while the files they need can
    still be opened, as the document reader loads them (S9.8.4.2)."""
    try:
        from PIL import Image

        Image.init()
        import pi_heif

        pi_heif.register_heif_opener()
    except ImportError:  # pragma: no cover - always installed
        pass


def _folders(start: dict) -> dict[str, dict[str, Path]]:
    out = {}
    for k, v in (start.get("folders") or {}).items():
        if isinstance(v, dict) and v.get("worker") and v.get("handoff"):
            out[str(k)] = {"worker": Path(v["worker"]), "handoff": Path(v["handoff"])}
    return out


def main() -> int:
    stdin, stdout = sys.stdin.buffer, sys.stdout.buffer
    # Nothing it runs may write to the pipe the server reads its answers from.
    sys.stdout = sys.stderr
    first = read_frame(stdin, MAX_FRAME)
    if first is None:
        return 0
    start = json.loads(first)
    folders = _folders(start)
    pages = start.get("pages") if isinstance(start.get("pages"), dict) else {}
    from . import window

    api = window.app(pages)
    copies = Copies(folders, api)
    _preload()
    # The event loop is made before the sandbox, which refuses the socket pair it wakes on.
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    streams = Streams(loop)
    state = _lock_down(folders, api.state.ui)
    write_frame(stdout, json.dumps({"ready": True, "sandbox": state}).encode())
    while (frame := read_frame(stdin, MAX_FRAME)) is not None:
        # Exact numbers, as the changes it applies carry them (S13.8.2).
        job = exactjson.loads(frame)
        out = handle(copies, streams, job)
        out["id"] = job.get("id")
        write_frame(stdout, json.dumps(out).encode())
    for link_id in list(copies.keys):
        copies.close(link_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""A linked copy's worker (requirements S11.10.1): the source's own release, run apart from
this server, drawing the copies of every link whose source runs it. Run as `python -I -m
moolakata.links.worker` for this server's own release, or from a release installed from its
bundle with that release's packages alone on its path (`workers.command`), with no environment
and no file descriptor but its two pipes.

Before it reads a copy it gives up what it doesn't need, as the receipt reader does (S9.8.4.2):
every socket (a seccomp filter: it talks only over its pipes), every file but the system's,
its own release's and its copies' databases (Landlock, where the kernel has it: each copy's
database in a folder of its own, the only one it makes and removes files in, its journals, so
the copy's receipts and inbox beside it are out of its reach), signals to any process but
itself, and core dumps.

It answers framed JSON, as the reader does (`receipts.worker`): the first frame names its
copies' database folders (`folders`, by link) and its release's pages (`pages`: their folder,
read only, and its version), and each after it is one job with its `id`:
- `open`: a copy opened under the database key the server hands it at the unlock (S11.9.3.1),
  and migrated forward with this release's own revisions of the copy's schema (S11.9.11);
  refused for a copy at a later revision than this release knows;
- `close`: the copy's connections closed and its key overwritten (S11.9.4.2), and an apply
  under way given up;
- `applied`: how far the copy has come, which the server checks each change against
  (`copyapply.applied`);
- `apply`: the inbox's changes as the server checked and opened them, in order, a batch a job:
  written into the copy and recorded applied in one transaction, which the batch marked `last`
  commits and which starts only if the copy is where the server read it (`after`, the number of
  the last change applied), each change recorded applied at the server's time for it
  (`appliedAt`); a batch that fails gives the whole apply up (S11.9.5.3);
- `place`: receipts that arrived after their change, by the name and type the server placed
  them under;
- `http`: a request for the linked window, its page and files among them, answered by this
  release's own routes (`window.app`), which the server reverse-proxies to the person viewing;
- `selftest`: what the sandbox allows, for the tests."""

import asyncio
import base64
import json
import os
import socket
import sys
from pathlib import Path

from .. import exactjson
from ..receipts.worker import read_frame, write_frame

MAX_FRAME = 64 * 1024 * 1024


class Copies:
    """The copies this worker has open: each one's engine and held key, by link."""

    def __init__(self, folders: dict[str, Path], api) -> None:
        self.folders = folders
        self.api = api
        self.keys: dict[str, object] = {}
        # An apply under way, by link: its connection, in the transaction its batches share.
        self.applying: dict[str, object] = {}

    def open(self, link_id: str, key_text: str) -> dict:
        from ..store.db import HeldKey, make_engine
        from . import copydb
        from .copy import DB_FILE

        folder = self.folders.get(link_id)
        if folder is None:
            return {"error": "no such copy here"}
        if not key_text.startswith("x'") or not key_text.endswith("'"):
            return {"error": "no key"}
        self.close(link_id)
        key = HeldKey(bytes.fromhex(key_text[2:-1]))
        engine = make_engine(folder / DB_FILE, key)
        with engine.connect() as conn:
            copydb.Revision.create(conn, checkfirst=True)
            have = conn.exec_driver_sql('SELECT max(n) FROM "Revision"').scalar() or 0
            conn.commit()
        if have > len(copydb.REVISIONS):
            # Written by a later release: this one can't read it (S11.9.11).
            engine.dispose()
            key.release()
            return {"error": "later", "revision": have}
        revision = copydb.upgrade(engine)
        self.api.state.copies[link_id] = engine
        self.keys[link_id] = key
        return {"revision": revision, "from": have}

    def _engine(self, link_id: str):
        engine = self.api.state.copies.get(link_id)
        if engine is None:
            raise LookupError("the copy isn't open")
        return engine

    def applied(self, link_id: str) -> dict:
        from . import copyapply

        # A read, which waits on no apply under way.
        with self._engine(link_id).execution_options(mk_mode="read").connect() as conn:
            return copyapply.applied(conn)

    def apply(self, link_id: str, job: dict) -> dict:
        """One batch of an apply (S11.9.5.3): the first opens its transaction, once the copy is
        found where the server read it; the last commits it; one that fails rolls it all back."""
        from . import copyapply

        conn = self.applying.get(link_id)
        try:
            if conn is None:
                conn = self._engine(link_id).connect()
                self.applying[link_id] = conn
                conn.begin()
                if copyapply.newest(conn) != job.get("after"):
                    raise LookupError("the copy moved on since it was read")
            n = copyapply.write(conn, list(job.get("changes") or []), job.get("appliedAt"))
            if job.get("last"):
                conn.commit()
                self._end(link_id)
            return {"applied": n}
        except Exception:
            self._end(link_id)
            raise

    def _end(self, link_id: str) -> None:
        """An apply's connection closed: what it hasn't committed is rolled back."""
        conn = self.applying.pop(link_id, None)
        if conn is not None:
            conn.close()

    def place(self, link_id: str, files: dict) -> dict:
        from . import copyapply

        with self._engine(link_id).begin() as conn:
            return {"placed": copyapply.place(conn, files)}

    def close(self, link_id: str) -> dict:
        self._end(link_id)
        engine = self.api.state.copies.pop(link_id, None)
        if engine is not None:
            engine.dispose()
        key = self.keys.pop(link_id, None)
        if key is not None:
            key.release()
        return {"closed": engine is not None}


async def _asgi(api, job: dict) -> dict:
    """One request through the window's routes, its whole answer collected."""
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
            return {"type": "http.disconnect"}
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    out = {"status": 500, "headers": [], "body": b""}

    async def send(message):
        if message["type"] == "http.response.start":
            out["status"] = message["status"]
            out["headers"] = [
                [k.decode("latin-1"), v.decode("latin-1")] for k, v in message.get("headers", [])
            ]
        elif message["type"] == "http.response.body":
            out["body"] += message.get("body", b"")

    await api(scope, receive, send)
    return {
        "status": out["status"],
        "headers": out["headers"],
        "body": base64.b64encode(out["body"]).decode(),
    }


def selftest(job: dict) -> dict:
    """What the sandbox allows: a network socket, a local one, a socket pair, a signal to the
    server, reading a folder outside its own (S9.8.4.2), and, by path, making a file
    (`make`, removed again once made), removing one (`remove`) and opening one to write
    (`write`) (S11.10.1)."""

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
    }


def _lock_down(folders: list[Path], ui: Path | None = None) -> dict:
    from .. import sandbox

    dumpable = sandbox.not_dumpable()
    roots = {Path(p) for p in ("/usr", "/lib", "/lib64", "/bin", "/etc", "/proc", "/sys")}
    roots |= {Path(p) for p in (sys.prefix, sys.base_prefix, sys.exec_prefix)}
    roots |= {Path(p) for p in sys.path if p and Path(p).exists()}
    if ui is not None and ui.is_dir():
        roots.add(ui)  # its release's pages, read only (S11.10.1)
    # Its copies' database folders alone: their databases written, and their journals made
    # and removed, as the copy's database is the worker's alone; nothing else of a copy, its
    # receipts and inbox, is in reach (S11.10.1).
    files = sandbox.read_only(sorted(roots), [Path("/dev")], filed=folders)
    network = sandbox.no_network()
    return {"seccomp": network, "landlock": files, "core": dumpable}


def handle(copies: Copies, loop, job: dict) -> dict:
    op = job.get("op")
    try:
        if op == "open":
            return copies.open(str(job.get("link")), str(job.get("key") or ""))
        if op == "close":
            return copies.close(str(job.get("link")))
        if op == "applied":
            return copies.applied(str(job.get("link")))
        if op == "apply":
            return copies.apply(str(job.get("link")), job)
        if op == "place":
            return copies.place(str(job.get("link")), dict(job.get("files") or {}))
        if op == "http":
            return loop.run_until_complete(_asgi(copies.api, job))
        if op == "selftest":
            return selftest(job)
    except Exception as e:  # a copy that won't open, a route that fails: said by kind
        return {"error": f"the worker failed ({type(e).__name__})"}
    return {"error": f"no such job: {op!r}"}


def main() -> int:
    stdin, stdout = sys.stdin.buffer, sys.stdout.buffer
    # Nothing it runs may write to the pipe the server reads its answers from.
    sys.stdout = sys.stderr
    first = read_frame(stdin, MAX_FRAME)
    if first is None:
        return 0
    start = json.loads(first)
    folders = {str(k): Path(v) for k, v in (start.get("folders") or {}).items()}
    pages = start.get("pages") if isinstance(start.get("pages"), dict) else {}
    from . import window

    api = window.app(pages)
    copies = Copies(folders, api)
    # The event loop is made before the sandbox, which refuses the socket pair it wakes on.
    loop = asyncio.new_event_loop()
    state = _lock_down(list(folders.values()), api.state.ui)
    write_frame(stdout, json.dumps({"ready": True, "sandbox": state}).encode())
    while (frame := read_frame(stdin, MAX_FRAME)) is not None:
        # Exact numbers, as the changes it applies carry them (S13.8.2).
        job = exactjson.loads(frame)
        out = handle(copies, loop, job)
        out["id"] = job.get("id")
        write_frame(stdout, json.dumps(out).encode())
    for link_id in list(copies.keys):
        copies.close(link_id)  # an apply under way is rolled back
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

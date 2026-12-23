"""A linked copy's worker (requirements S11.10.1): the source's own release, run apart from
this server, drawing the copies of every link whose source runs it. Run as `python -I -m
moolakata.links.worker` for this server's own release, or from a release installed from its
bundle with that release's packages alone on its path (`workers.command`), with no environment
and no file descriptor but its two pipes.

Before it reads a copy it gives up what it doesn't need, as the receipt reader does (S9.8.4.2):
every socket (a seccomp filter: it talks only over its pipes), every file but the system's,
its own release's and its links' copy folders (Landlock, where the kernel has it), signals to
any process but itself, and core dumps.

It answers framed JSON, as the reader does (`receipts.worker`): the first frame names its copy
folders and its release's pages (`pages`: their folder, read only, and its version), and each
after it is one job with its `id`:
- `open`: a copy opened under the database key the server hands it at the unlock (S11.9.3.1),
  and migrated forward with this release's own revisions of the copy's schema (S11.9.11);
  refused for a copy at a later revision than this release knows;
- `close`: the copy's connections closed and its key overwritten (S11.9.4.2);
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

from ..receipts.worker import read_frame, write_frame

MAX_FRAME = 64 * 1024 * 1024


class Copies:
    """The copies this worker has open: each one's engine and held key, by link."""

    def __init__(self, folders: dict[str, Path], api) -> None:
        self.folders = folders
        self.api = api
        self.keys: dict[str, object] = {}

    def open(self, link_id: str, key_text: str) -> dict:
        from ..store.db import HeldKey, make_engine
        from . import copydb

        folder = self.folders.get(link_id)
        if folder is None:
            return {"error": "no such copy here"}
        if not key_text.startswith("x'") or not key_text.endswith("'"):
            return {"error": "no key"}
        self.close(link_id)
        key = HeldKey(bytes.fromhex(key_text[2:-1]))
        engine = make_engine(folder / "shared.db", key)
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

    def close(self, link_id: str) -> dict:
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
    server, and reading a folder outside its own (S9.8.4.2)."""

    def allowed(fn) -> bool:
        try:
            fn()
        except OSError:
            return False
        return True

    readable = False
    if job.get("path"):
        readable = allowed(lambda: os.listdir(job["path"]))
    return {
        "network": allowed(lambda: socket.socket(socket.AF_INET, socket.SOCK_STREAM).close()),
        "local": allowed(lambda: socket.socket(socket.AF_UNIX, socket.SOCK_STREAM).close()),
        "pair": allowed(lambda: [x.close() for x in socket.socketpair()]),
        "signal": allowed(lambda: os.kill(os.getppid(), 0)),
        "readable": readable,
    }


def _lock_down(folders: list[Path], ui: Path | None = None) -> dict:
    from .. import sandbox

    dumpable = sandbox.not_dumpable()
    roots = {Path(p) for p in ("/usr", "/lib", "/lib64", "/bin", "/etc", "/proc", "/sys")}
    roots |= {Path(p) for p in (sys.prefix, sys.base_prefix, sys.exec_prefix)}
    roots |= {Path(p) for p in sys.path if p and Path(p).exists()}
    if ui is not None and ui.is_dir():
        roots.add(ui)  # its release's pages, read only (S11.10.1)
    files = sandbox.read_only(sorted(roots), [Path("/dev"), *folders])
    network = sandbox.no_network()
    return {"seccomp": network, "landlock": files, "core": dumpable}


def handle(copies: Copies, loop, job: dict) -> dict:
    op = job.get("op")
    try:
        if op == "open":
            return copies.open(str(job.get("link")), str(job.get("key") or ""))
        if op == "close":
            return copies.close(str(job.get("link")))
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
        job = json.loads(frame)
        out = handle(copies, loop, job)
        out["id"] = job.get("id")
        write_frame(stdout, json.dumps(out).encode())
    for link_id in list(copies.keys):
        copies.close(link_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

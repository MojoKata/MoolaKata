"""The admin's way in on Courier's host (requirements S19.3.1, S19.4.2, S19.5.5): a Unix socket
inside the container, mode 0600 on a tmpfs, where `moolakata-courier status`, `lock` and `unpair`
reach the running Courier. It listens on no network port."""

import json
import os
import socket
import threading
from pathlib import Path

from . import texts
from .core import Courier


def serve(courier: Courier, path: Path) -> socket.socket:
    path.unlink(missing_ok=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.bind(str(path))
    os.chmod(path, 0o600)
    s.listen(4)

    def loop() -> None:
        while True:
            try:
                conn, _ = s.accept()
            except OSError:
                return  # closed: Courier is stopping
            with conn:
                try:
                    asked = _recv(conn)
                except OSError:
                    continue
                if not asked:
                    continue  # a look whether Courier runs (`running`), asking nothing
                try:
                    answer = handle(courier, json.loads(asked))
                except Exception as e:
                    answer = {"error": f"{type(e).__name__}: {e}"}
                try:
                    conn.sendall(json.dumps(answer).encode() + b"\n")
                except OSError:
                    continue  # the command went before its answer: the next is still served

    threading.Thread(target=loop, name="courier-socket", daemon=True).start()
    return s


def _recv(conn) -> bytes:
    buf = b""
    while not buf.endswith(b"\n"):
        piece = conn.recv(65536)
        if not piece:
            break
        buf += piece
    return buf


def handle(courier: Courier, request: dict) -> dict:
    what = request.get("command")
    if what == "status":
        return courier.status()
    if what == "lock":
        courier.lock()
        return {"ok": True, "locked": True}
    if what == "unpair":
        return {"ok": True, "unpaired": courier.unpair()}
    return {"error": f"no command {what!r}"}


def ask(path: Path, request: dict) -> dict:
    """The command line's side: one request, one answer."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as c:
        try:
            c.connect(str(path))
        except OSError:
            raise SystemExit(texts.text("courier-not-running", {"path": str(path)})) from None
        # A request the service drops (it could not read it, or it went down) closes the
        # connection with no answer: the asker's write refused, the connection reset, or
        # nothing read. The command line says so in its own words (S17.3.11), not a traceback.
        try:
            c.sendall(json.dumps(request).encode() + b"\n")
            answer = json.loads(_recv(c))
        except (OSError, ValueError):
            raise SystemExit(texts.text("courier-answer-missing")) from None
        return answer


def running(path: Path) -> bool:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as c:
        try:
            c.connect(str(path))
        except OSError:
            return False
    return True

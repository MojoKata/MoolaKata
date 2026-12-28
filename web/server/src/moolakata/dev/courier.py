"""Dev mode's MoolaKata Courier (requirements S19.10.2, S17.7): a Courier from the checkout,
run beside the dev server as a process of its own on the loopback, its data beside the server's
(`web/.dev/courier`), paired at the server's start through the folder the two share, as an
install beside each other is (S19.5.2), so the screens and every later change's tests have one.
Its mail is written to the server's mail folder, never sent (S19.10.2). The server stops it as
it stops."""

import dataclasses
import json
import logging
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

from .. import ids, paths, settings

log = logging.getLogger("moolakata.dev")

COURIER = paths.ROOT / "courier"
# How long its start may take: a tuning value, generous for a busy machine.
START_SECONDS = 20.0


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _ask(path: Path, request: dict) -> dict:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as c:
        c.settimeout(START_SECONDS)
        c.connect(str(path))
        c.sendall(json.dumps(request).encode() + b"\n")
        buf = b""
        while not buf.endswith(b"\n"):
            piece = c.recv(65536)
            if not piece:
                break
            buf += piece
    return json.loads(buf)


def _dies_with_its_parent() -> None:
    """Linux: Courier ends when the dev server does, even one killed outright."""
    try:
        import ctypes

        ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGTERM)  # PR_SET_PDEATHSIG
    except OSError, AttributeError:
        pass


def _until(check) -> bool:
    end = time.monotonic() + START_SECONDS
    while time.monotonic() < end:
        try:
            if check():
                return True
        except OSError:
            pass
        time.sleep(0.1)
    return False


def start(server) -> None:
    """Courier started, and paired and confirmed unless it already is; a Courier that does not
    come up is logged, and the server runs without one, as one with no Courier does (S19.10.3)."""
    if not (COURIER / "moolakata_courier").is_dir():
        log.info("dev: no courier/ in this checkout: running without MoolaKata Courier")
        return
    try:
        _start(server)
    except Exception:
        log.exception("dev: MoolaKata Courier did not start; running without it")


def _start(server) -> None:
    from ..courier import manage
    from ..ui.prices import apply_egress

    data = server.config.data_dir.parent / "courier"
    sock = server.config.data_dir.parent / "courier.sock"
    # The folder the two share, as an install beside each other has (S19.5.2): the server
    # leaves its code there, and the pairing is confirmed with no one comparing fingerprints.
    shared = server.config.data_dir.parent / "courier-pairing"
    shared.mkdir(mode=0o700, parents=True, exist_ok=True)
    server.config = dataclasses.replace(server.config, pairing_dir=shared)
    port = _free_port()
    env = {
        **os.environ,
        "PYTHONPATH": str(COURIER),
        "MOOLAKATA_COURIER_DATA": str(data),
        "MOOLAKATA_COURIER_PAIRING": str(shared),
        "MOOLAKATA_COURIER_SOCKET": str(sock),
        "MOOLAKATA_COURIER_PORT": str(port),
        "MOOLAKATA_COURIER_HOST": "127.0.0.1",
        # Its mail goes to the server's mail folder, as dev mode's does, and none is sent.
        "MOOLAKATA_COURIER_MAIL_DIR": str(server.config.mail_dir),
        # Its providers answer from the canned feeds, so dev mode calls no price source
        # (S19.10.2).
        "MOOLAKATA_COURIER_CANNED": "1",
    }
    sock.unlink(missing_ok=True)
    # This interpreter, Courier's own module; its death signal set before anything runs.
    server.courier_process = subprocess.Popen(
        [sys.executable, "-m", "moolakata_courier.main", "serve"],
        env=env,
        cwd=str(COURIER),
        preexec_fn=_dies_with_its_parent,
    )
    if not _until(sock.exists):
        raise RuntimeError("Courier's socket did not appear")
    with server.db.tx(unscoped="dev mode: Courier's address") as s:
        settings.put(s, "courierAddress", f"https://127.0.0.1:{port}", ids.SYSTEM)
    apply_egress(server)
    state = _ask(sock, {"command": "status"})
    with server.db.read(unscoped="dev mode: Courier") as s:
        row = manage.paired(s)
        confirmed = row is not None and row.confirmedAt is not None
    if state.get("state") == "paired" and confirmed:
        manage.check(server)
        log.info("dev: MoolaKata Courier on port %s, unlocked", port)
        _ready(server)
        return
    if row is not None:
        manage.unpair(server, ids.SYSTEM)
    manage.pair_code(server, ids.SYSTEM)

    def answered() -> bool:
        try:
            return manage.poll_pairing(server)
        except manage.CourierError:
            return False

    if not _until(answered):
        raise RuntimeError("Courier did not answer its pairing code")
    apply_egress(server)
    with server.db.read(unscoped="dev mode: Courier") as s:
        row = manage.paired(s)
        confirmed = row is not None and row.confirmedAt is not None
    if not confirmed:
        raise RuntimeError("Courier did not take its store key")
    log.info("dev: MoolaKata Courier on port %s, paired and confirmed", port)
    _ready(server)


def _ready(server) -> None:
    """The jobs that waited for Courier run once it answers: the wallets are read at once, as
    a server started with one reads them (S1.6.2.5), not an hour later."""
    server.tasks.run_now("bitcoin")


def stop(server) -> None:
    """The dev server's Courier stopped with it, by its own process's id."""
    proc = getattr(server, "courier_process", None)
    if proc is None:
        return
    server.courier_process = None
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(5)

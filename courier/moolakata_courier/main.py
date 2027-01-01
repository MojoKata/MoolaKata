"""`moolakata-courier` (requirements S19.3.1, S19.4.2, S19.5): `serve` runs Courier; the rest talk
to the running Courier over its socket: `status`, `lock` and `unpair`; `reset` clears the volume
of a Courier that is not running. It is paired from the folder it shares with the server beside
it, or on its page (S19.5.2), never by a command. docs/operations.md lists them."""

import argparse
import json
import logging
import os
import signal
import sys
import threading
import time
from pathlib import Path

from . import VERSION, sock, texts, tlscert

RENEW_SECONDS = 86400  # the certificate is looked at daily (S19.3.1)
LOOK_SECONDS = 2  # the folder shared with the server is looked at this often (S19.5.2)


def data_dir() -> Path:
    return Path(os.environ.get("MOOLAKATA_COURIER_DATA", "/var/lib/moolakata-courier"))


def pairing_dir() -> Path | None:
    """The folder it shares with the server beside it, read only, where the server leaves a
    pairing code (S19.5.2): None when it is not there, as for a Courier installed on its own."""
    folder = Path(os.environ.get("MOOLAKATA_COURIER_PAIRING", "/var/lib/moolakata-pairing"))
    return folder if folder.is_dir() else None


def socket_path() -> Path:
    return Path(os.environ.get("MOOLAKATA_COURIER_SOCKET", "/run/moolakata-courier/sock"))


def port() -> int:
    return int(os.environ.get("MOOLAKATA_COURIER_PORT", "37376"))


def host() -> str:
    """The address it listens on: every one of its container's by default, which the compose
    files give only the `courier` network and Courier's own route out (S19.3.2)."""
    return os.environ.get("MOOLAKATA_COURIER_HOST", "0.0.0.0")  # noqa: S104 - its container's


def cmd_serve(args) -> int:
    from .core import Courier
    from .listener import Listener

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    # The HTTP client logs each address it asks, which carries symbols and, for some sources,
    # a key: Courier's log names a call's job, host and outcome only (S19.7, S19.6.4).
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
    try:
        names = tlscert.names_from()
    except ValueError as e:
        said = texts.text(
            "start-host-name-invalid", {"variable": tlscert.NAMES_ENV, "name": str(e)}
        )
        print(said, file=sys.stderr)
        return 78
    data = data_dir()
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    courier = Courier(data, names=names)
    courier.canned = os.environ.get("MOOLAKATA_COURIER_CANNED") == "1"
    tlscert.renew(courier.tls, names=names)
    listener = Listener(courier, host(), port())
    listener.ensure()
    unix = sock.serve(courier, socket_path())
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    folder = pairing_dir()
    logging.getLogger("moolakata.courier").info(
        "Courier %s: %s, locked until the server unlocks it; %s",
        VERSION,
        courier.state(),
        # What it does, never a guess at how it was installed: the folder is looked in whether or
        # not a server beside it shares it, and taking a code is logged when one is taken (S19.5.2).
        f"it looks for a pairing code in {folder} and serves its page"
        if folder is not None
        else "it serves its page for pairing",
    )
    renewed = time.monotonic()
    while True:
        courier.look(pairing_dir())
        if time.monotonic() - renewed >= RENEW_SECONDS:
            renewed = time.monotonic()
            if tlscert.renew(courier.tls, names=names):
                listener.reload()
        if stop.wait(LOOK_SECONDS):
            break
    unix.close()
    listener.stop()
    courier.lock()
    return 0


def _say(answer: dict) -> int:
    if "error" in answer:
        print(texts.text("command-failed", {"why": answer["error"]}), file=sys.stderr)
        return 1
    return 0


def cmd_status(args) -> int:
    answer = sock.ask(socket_path(), {"command": "status"})
    if _say(answer):
        return 1
    # One write, its line breaks in it (print writes its end apart, and unbuffered that is a
    # write of its own): a reader that stops at the line it wants never breaks the pipe.
    if args.json:
        # Its fields as the socket answers them, for a script to read (the release's smoke run):
        # the words below are the table's and change with it (S17.3.11).
        sys.stdout.write(json.dumps(answer, sort_keys=True) + "\n")
        return 0
    head = {
        "version": answer["version"],
        "protocol": answer["protocol"],
        "state": answer["state"],
        "locked": "yes" if answer["locked"] else "no",
    }
    lines = [texts.text("command.status-line", head)]
    if answer.get("fingerprint"):
        fingerprint = {"fingerprint": answer["fingerprint"]}
        lines.append("  " + texts.text("command.status-fingerprint", fingerprint))
    if answer.get("server"):
        lines.append("  " + texts.text("command.status-server", {"server": answer["server"]}))
    if answer.get("wrongKey"):
        lines.append("  " + texts.text("status-key-wrong"))
    for name, last in sorted(answer.get("jobs", {}).items()):
        said = {"job": name, "outcome": last["outcome"], "at": last["at"]}
        lines.append("  " + texts.text("command.status-job", said))
    sys.stdout.write("\n".join(lines) + "\n")
    return 0


def cmd_lock(args) -> int:
    answer = sock.ask(socket_path(), {"command": "lock"})
    if _say(answer):
        return 1
    print(texts.text("command.locked"))
    return 0


def cmd_unpair(args) -> int:
    answer = sock.ask(socket_path(), {"command": "unpair"})
    if _say(answer):
        return 1
    print(texts.text("command.unpaired" if answer["unpaired"] else "command-not-paired"))
    return 0


def cmd_reset(args) -> int:
    """A Courier that does not start: its volume cleared as Unpair would, while it is stopped."""
    if sock.running(socket_path()):
        print(texts.text("reset-busy"), file=sys.stderr)
        return 1
    data = data_dir()
    for name in ("store.db", "store.db-wal", "store.db-shm", "store.db-journal", "pairing.json"):
        (data / name).unlink(missing_ok=True)
    tlscert.forget(data / "tls")
    print(texts.text("command.reset", {"data": str(data)}))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="moolakata-courier", description="Courier")
    ap.add_argument("--version", action="version", version=VERSION)
    sub = ap.add_subparsers(dest="command", required=True)
    runs = {
        "serve": (cmd_serve, "command.help-serve"),
        "status": (cmd_status, "command.help-status"),
        "lock": (cmd_lock, "command.help-lock"),
        "unpair": (cmd_unpair, "command.help-unpair"),
        "reset": (cmd_reset, "command.help-reset"),
    }
    for name, (run, about) in runs.items():
        one = sub.add_parser(name, help=texts.text(about))
        one.set_defaults(run=run)
        if name == "status":
            one.add_argument("--json", action="store_true", help=texts.text("command.help-json"))
    args = ap.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())

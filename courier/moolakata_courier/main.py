"""`moolakata-courier` (requirements S19.3.1, S19.4.2, S19.5): `serve` runs Courier; the rest talk
to the running Courier over its socket: `status`, `lock` and `unpair`; `reset` clears the volume
of a Courier that is not running. It is paired from the folder it shares with the server beside
it, or on its page (S19.5.2), never by a command. docs/operations.md lists them."""

import argparse
import logging
import os
import signal
import sys
import threading
import time
from pathlib import Path

from . import VERSION, sock, tlscert

RENEW_SECONDS = 86400  # the certificate is looked at daily (S19.3.1)
LOOK_SECONDS = 2  # the folder shared with the server is looked at this often (S19.5.2)


def data_dir() -> Path:
    return Path(os.environ.get("MOOLAKATA_COURIER_DATA", "/var/lib/moolakata-courier"))


def pairing_dir() -> Path | None:
    """The folder it shares with the server beside it, read only, where the server leaves a
    pairing code (S19.5.2): None when it is not there, as for a Courier installed on its own."""
    folder = Path(os.environ.get("MOOLAKATA_COURIER_PAIRING", "/var/lib/moolakata-pairing"))
    return folder if folder.is_dir() else None


def shared(folder: Path | None) -> bool:
    """Whether the pairing folder is one shared with a server beside it (S19.5.2): named for it
    (`MOOLAKATA_COURIER_PAIRING`, as dev mode does) or a volume mounted there. The image makes
    the folder itself, so a Courier installed on its own has it too, empty and its own."""
    if folder is None:
        return False
    return "MOOLAKATA_COURIER_PAIRING" in os.environ or os.path.ismount(folder)


def socket_path() -> Path:
    return Path(os.environ.get("MOOLAKATA_COURIER_SOCKET", "/run/moolakata-courier/sock"))


def port() -> int:
    return int(os.environ.get("MOOLAKATA_COURIER_PORT", "37376"))


def mail_dir() -> Path | None:
    """Dev mode's mail folder, the server's own (S19.10.2): set, Courier writes each email there
    and sends nothing. Never set in the compose files."""
    named = os.environ.get("MOOLAKATA_COURIER_MAIL_DIR")
    return Path(named) if named else None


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
        print(f"refusing to start: {e}", file=sys.stderr)
        return 78
    data = data_dir()
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    courier = Courier(data, mail_dir=mail_dir(), names=names)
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
        f"it looks for a code from the server beside it in {folder}"
        if shared(folder)
        else "it is paired on its page: no folder is shared with a server beside it",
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
        print(f"refused: {answer['error']}", file=sys.stderr)
        return 1
    return 0


def cmd_status(args) -> int:
    answer = sock.ask(socket_path(), {"command": "status"})
    if _say(answer):
        return 1
    state = answer["state"]
    lock = "locked" if answer["locked"] else "unlocked"
    print(f"Courier {answer['version']} (protocol {answer['protocol']}): {state}, {lock}")
    if answer.get("fingerprint"):
        print(f"  fingerprint: {answer['fingerprint']}")
    if answer.get("server"):
        print(f"  server:      {answer['server']}")
    if answer.get("wrongKey"):
        print("  the server's key opens no store here: unpair, and pair it again")
    for name, last in sorted(answer.get("jobs", {}).items()):
        print(f"  {name}: {last['outcome']} at {last['at']}")
    return 0


def cmd_lock(args) -> int:
    answer = sock.ask(socket_path(), {"command": "lock"})
    if _say(answer):
        return 1
    print("Locked: the server unlocks it again at its next status call, within a minute.")
    return 0


def cmd_unpair(args) -> int:
    answer = sock.ask(socket_path(), {"command": "unpair"})
    if _say(answer):
        return 1
    print("Unpaired: the store, its credentials, the keys and the pairing are deleted."
          if answer["unpaired"] else "Courier was not paired.")  # fmt: skip
    return 0


def cmd_reset(args) -> int:
    """A Courier that does not start: its volume cleared as Unpair would, while it is stopped."""
    if sock.running(socket_path()):
        print("refused: Courier is running: use `moolakata-courier unpair`", file=sys.stderr)
        return 1
    data = data_dir()
    for name in ("store.db", "store.db-wal", "store.db-shm", "store.db-journal", "pairing.json"):
        (data / name).unlink(missing_ok=True)
    tlscert.forget(data / "tls")
    print(f"Cleared {data}: start Courier, then in Settings › Courier unpair it and pair it again.")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="moolakata-courier", description="Courier")
    ap.add_argument("--version", action="version", version=VERSION)
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("serve", help="run Courier").set_defaults(run=cmd_serve)
    sub.add_parser("status", help="its state, and each job's last call").set_defaults(
        run=cmd_status
    )
    sub.add_parser("lock", help="lock its store at once").set_defaults(run=cmd_lock)
    sub.add_parser("unpair", help="delete its store, keys and pairing").set_defaults(run=cmd_unpair)
    sub.add_parser("reset", help="clear the volume of a Courier that is stopped").set_defaults(
        run=cmd_reset
    )
    args = ap.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())

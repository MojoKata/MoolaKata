"""`moolakata-connector` (requirements S18.3, S18.4, S18.7.2, S18.11): `serve` runs the
connector and its page; `init` makes the vault and its words on a terminal, the other way to
the page's welcome; the rest talk to the running connector over its socket: `unlock`, `lock`,
`status`, `pair <code>`, `unpair`, `connect <connection id>`, `reset`."""

import argparse
import contextlib
import getpass
import io
import json
import logging
import os
import secrets
import signal
import sys
from pathlib import Path

from . import VERSION, sock, texts, words
from .vault import NAME, Vault, VaultError

DATA = Path(os.environ.get("MOOLAKATA_CONNECTOR_DATA", "/var/lib/moolakata-connector"))
SOCKET = Path(os.environ.get("MOOLAKATA_CONNECTOR_SOCKET", "/run/moolakata-connector/sock"))


def sheet(phrase: list[str], fingerprint: str) -> str:
    """The words as the terminal shows them, once: the table's sheet, a word a row."""
    rows = "\n".join(f"  {i:>2}. {w}" for i, w in enumerate(phrase, 1))
    return texts.text("command.sheet", {"fingerprint": fingerprint, "rows": rows})


def confirm_three(phrase: list[str], ask=input, say=print) -> bool:
    for _ in range(3):
        picks = sorted(secrets.SystemRandom().sample(range(12), 3))
        ok = all(
            (t := ask(texts.text("command.ask-word", {"n": i + 1})).strip().lower()) == phrase[i]
            or (len(t) >= 4 and phrase[i].startswith(t))
            for i in picks
        )
        if ok:
            return True
        say(texts.text("command.words-wrong"))
    return False


def open_tty() -> io.TextIOWrapper:
    """The controlling terminal, to read and write, opened as getpass opens it: a terminal
    can't seek, and open("/dev/tty", "r+") asks for a file that can."""
    fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)
    return io.TextIOWrapper(io.FileIO(fd, "w+"), encoding="utf-8")


class Terminal:
    """The words go to the terminal, never standard output, so no log keeps them (S18.3.1);
    without one, `init` and `reset` refuse."""

    def __init__(self) -> None:
        try:
            self.f = open_tty()  # held for the run
        except OSError:
            raise SystemExit(texts.text("words-terminal-only")) from None

    def say(self, text: str = "") -> None:
        self.f.write(text + "\n")
        self.f.flush()

    def ask(self, prompt: str) -> str:
        self.f.write(prompt)
        self.f.flush()
        return self.f.readline()


def cmd_init(args, tty=None) -> int:
    """The key is made in memory and the vault written only once three of its words come back
    (S18.3.1): a terminal closed meanwhile leaves no vault whose words nobody kept."""
    from .vault import fingerprint

    t = tty or Terminal()
    DATA.mkdir(parents=True, exist_ok=True)
    v = Vault(DATA / NAME)
    if v.exists():
        _refused("vault-exists", path=str(v.path))
        return 78
    key = secrets.token_bytes(16)
    phrase = words.to_words(key)
    t.say(sheet(phrase, fingerprint(key)))
    t.say("\n" + texts.text("command.type-back-three"))
    if not confirm_three(phrase, ask=t.ask, say=t.say):
        _refused("vault-make-unconfirmed")
        return 78
    try:
        v.create(key)
    except VaultError as e:
        print(e, file=sys.stderr)
        return 78
    print(texts.text("command.vault-made", {"fingerprint": v.fingerprint()}))
    return 0


def cmd_reset(args, tty=None) -> int:
    """Lost words (S18.3.4): new words made here and shown on the terminal, three typed back,
    then handed to the running connector, which replaces the vault and unpairs."""
    from .vault import fingerprint

    t = tty or Terminal()
    t.say(texts.text("command.reset-warning"))
    if t.ask(texts.text("command.ask-reset")).strip() != "RESET":
        _refused("reset-not-typed")
        return 1
    key = secrets.token_bytes(16)
    phrase = words.to_words(key)
    t.say(sheet(phrase, fingerprint(key)))
    t.say("\n" + texts.text("command.type-back-three"))
    if not confirm_three(phrase, ask=t.ask, say=t.say):
        _refused("vault-reset-unconfirmed")
        return 1
    out = _ask({"command": "reset", "words": " ".join(phrase)})
    print(texts.text("command.vault-remade", {"fingerprint": out["fingerprint"]}))
    if not out.get("told"):
        print(texts.text("server-not-told"), file=sys.stderr)
    return 0


def cmd_unpair(args) -> int:
    """Forget the paired server and the credentials held for it (S18.4.4). A locked vault needs
    its words to be cleared now; without them it is cleared at its next unlock."""
    request: dict = {"command": "unpair"}
    if _ask({"command": "status"}).get("locked"):
        phrase = getpass.getpass(texts.text("command.ask-words-unpair"))
        if phrase.strip():
            request["words"] = phrase
    out = _ask(request)
    print(texts.text("command.unpaired", {"cleared": "yes" if out.get("cleared") else "no"}))
    return 0


def cmd_serve(args) -> int:
    from . import page
    from .core import Core

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    DATA.mkdir(parents=True, exist_ok=True)
    try:
        settings = page.Settings.from_env()
    except ValueError as e:
        _refused("start-refused", why=str(e))
        return 78
    core = Core(DATA)
    core.page = settings.address
    sock.serve(core, SOCKET)
    try:
        page.serve(core, settings, DATA)
    except page.Unreadable as e:
        _refused("start-refused", why=str(e))
        return 78
    except OSError as e:
        _refused("start-page-unlistened", port=settings.port, why=str(e))
        return 78
    where = settings.address or f"port {settings.port}"
    if not core.vault.exists():
        logging.info("Connector %s: no vault yet; its page makes one, %s", VERSION, where)
    else:
        logging.info(
            "Connector %s: locked, %s; its page is %s",
            VERSION,
            "paired" if core.pairing else "not paired",
            where,
        )
    signal.signal(signal.SIGTERM, lambda *_: core.stop())  # docker stop: a clean exit
    with contextlib.suppress(KeyboardInterrupt):
        core.run_forever()
    logging.info("stopped")
    return 0


def _refused(code: str, **values) -> None:
    """A command's refusal, in the table's words (S17.3.11)."""
    print(texts.text(code, values), file=sys.stderr)


def _ask(request: dict) -> dict:
    out = sock.ask(SOCKET, request)
    if "error" in out:
        print(out["error"], file=sys.stderr)
        raise SystemExit(1)
    return out


def cmd_unlock(args) -> int:
    phrase = getpass.getpass(texts.text("command.ask-words"))
    try:
        words.from_words(phrase)
    except words.PhraseError as e:
        print(e, file=sys.stderr)
        return 1
    _ask({"command": "unlock", "words": phrase})
    print(texts.text("command.vault-unlocked"))
    return 0


def cmd_status(args) -> int:
    out = _ask({"command": "status"})
    if getattr(args, "json", False):
        # Its fields as the socket answers them, for a script to read (the release's smoke run):
        # the lines below are the table's words and change with it (S17.3.11).
        sys.stdout.write(json.dumps(out, sort_keys=True, default=str) + "\n")
        return 0
    # One write, its line breaks in it (print writes its end apart, and unbuffered that is a
    # write of its own): a reader that stops at the line it wants never breaks the pipe.
    lines = [
        texts.text("command.status-field", {"field": k, "value": str(v)}) for k, v in out.items()
    ]
    sys.stdout.write("\n".join(lines) + "\n")
    return 0


def cmd_lock(args) -> int:
    _ask({"command": "lock"})
    print(texts.text("command.vault-locked"))
    return 0


def cmd_pair(args) -> int:
    """Needs the vault unlocked: the sealing key the pairing makes goes into it (S18.4.5)."""
    out = _ask({"command": "pair", "code": args.code})
    print(texts.text("command.paired", {"fingerprint": out["fingerprint"]}))
    print(texts.text("command.paired-compare"))
    return 0


def cmd_connect(args) -> int:
    """Credentials typed here, never through MoolaKata (S18.7.2): the host they go to is shown
    first, and they are filed only once the admin confirms it."""
    where = _ask({"command": "goes-to", "id": args.id})
    hosts = where["host"] or ", ".join(where["hosts"]) or "none"
    print(texts.text("command.credentials-go-to", {**where, "hosts": hosts}))
    if input(texts.text("command.ask-own-host")).strip().lower() not in ("y", "yes"):
        print(texts.text("command.nothing-filed"))
        return 1
    creds = {}
    print(texts.text("command.credentials-for", {"id": args.id}))
    while True:
        name = input(texts.text("command.ask-field")).strip()
        if not name:
            break
        creds[name] = getpass.getpass(texts.text("command.ask-value", {"name": name}))
        # A blank credential is refused at its field, never filed as one (R3.11).
        if not creds[name].strip():
            _refused("credential-blank", name=name)
            return 1
    if not creds:
        _refused("credentials-missing")
        return 1
    _ask({"command": "connect", "id": args.id, "credentials": creds, "host": where["host"]})
    print(texts.text("command.credentials-filed", {"hosts": hosts}))
    return 0


# Each command: its help, by its code of the table, what it runs, and its one argument.
COMMANDS = {
    "serve": ("command.help-serve", lambda: cmd_serve, None),
    "init": ("command.help-init", lambda: cmd_init, None),
    "unlock": ("command.help-unlock", lambda: cmd_unlock, None),
    "lock": ("command.help-lock", lambda: cmd_lock, None),
    "status": ("command.help-status", lambda: cmd_status, None),
    "unpair": ("command.help-unpair", lambda: cmd_unpair, None),
    "reset": ("command.help-reset", lambda: cmd_reset, None),
    "pair": ("command.help-pair", lambda: cmd_pair, "code"),
    "connect": ("command.help-connect", lambda: cmd_connect, "id"),
}


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="moolakata-connector", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="command")
    for name, (about, func, arg) in COMMANDS.items():
        cmd = sub.add_parser(name, help=texts.text(about))
        if arg:
            cmd.add_argument(arg)
        if name == "status":
            cmd.add_argument("--json", action="store_true", help=texts.text("command.help-json"))
        cmd.set_defaults(func=func())
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    return getattr(args, "func", cmd_serve)(args)


if __name__ == "__main__":
    sys.exit(main())

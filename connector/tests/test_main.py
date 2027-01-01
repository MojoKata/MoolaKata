"""The command line (requirements S18.3, S18.4, S18.7.2, S18.11.1): `init` and `reset` on a
terminal, the rest handing their words to the running connector over its socket, each refusal
with its words and exit code; `serve` starting the connector and its page, or refusing to with
the reason. Against a real MoolaKata where a command reaches it."""

import json
import os
import re
import signal
import socket
import subprocess
import sys
from pathlib import Path

import pytest
from moolakata_connector import client, keys, main, page, sock, texts, words
from moolakata_connector.core import ConnectionState, Core
from moolakata_connector.vault import fingerprint
from test_end_to_end import BANK, Wired
from test_page import reserved_port

from moolakata.dev.waits import eventually

PACKAGE_ROOT = Path(__file__).resolve().parents[1]


class Typist:
    """A terminal, and the person at it: they type back the words the last sheet showed (or
    wrong ones), and `answers` to anything else, in turn."""

    def __init__(self, *answers: str, wrong: bool = False, meanwhile=None):
        self.shown: list[str] = []
        self.answers = list(answers)
        self.wrong = wrong
        self.meanwhile = meanwhile  # run at the first word asked: what happens while they type

    def say(self, text: str = "") -> None:
        self.shown.append(text)

    def sheet(self) -> dict[int, str]:
        text = next(x for x in reversed(self.shown) if "vault words" in x)
        return {int(n): w for n, w in re.findall(r"^\s*(\d+)\. (\w+)$", text, re.M)}

    @property
    def phrase(self) -> str:
        return " ".join(self.sheet()[n] for n in range(1, 13))

    def ask(self, prompt: str) -> str:
        if prompt.startswith("word "):
            if self.meanwhile:
                self.meanwhile()
                self.meanwhile = None
            if self.wrong:
                return "wrong\n"
            # Four letters are enough, as on the page.
            return self.sheet()[int(prompt.split()[1].rstrip(":"))][:4].upper() + "\n"
        return self.answers.pop(0)


def typing(monkeypatch, *lines: str, secret: tuple[str, ...] = ()) -> list[str]:
    """What the admin types: `lines` at each prompt that echoes, `secret` at each that doesn't.
    Returns the prompts shown, in order."""
    lines_left, secret_left, prompts = list(lines), list(secret), []

    def said(prompt=""):
        prompts.append(prompt)
        return lines_left.pop(0)

    def hidden(prompt=""):
        prompts.append(prompt)
        return secret_left.pop(0)

    monkeypatch.setattr("builtins.input", said)
    monkeypatch.setattr(main.getpass, "getpass", hidden)
    return prompts


@pytest.fixture
def at(tmp_path, monkeypatch):
    """The connector's volume and socket, where the command line looks for them."""
    monkeypatch.setattr(main, "DATA", tmp_path / "data")
    monkeypatch.setattr(main, "SOCKET", tmp_path / "sock")
    return tmp_path / "data"


@pytest.fixture
def running(at):
    """A running connector, listening on its socket; not paired."""
    core = Core(at, transport=client.Transport(client.Egress()))
    sock.serve(core, main.SOCKET)
    return core


def another_phrase(core) -> str:
    """A valid phrase that isn't this vault's."""
    for n in range(256):
        key = bytes([n]) * 16
        if fingerprint(key) != core.vault.fingerprint():
            return " ".join(words.to_words(key))
    raise AssertionError("unreachable")


def test_unlock_lock_and_status_go_to_the_running_connector(running, monkeypatch, capsys):
    core = running
    phrase = " ".join(core.vault.create())
    core.lock()
    prompts = typing(monkeypatch, secret=("abandon ability", another_phrase(core), phrase))
    # The words are checked before they go anywhere: a slip is named here, exit 1.
    assert main.main(["unlock"]) == 1
    phrase_count = texts.text("phrase-count-invalid", {"n": 2})
    assert capsys.readouterr().err == phrase_count + "\n"
    assert prompts == ["the vault's 12 words: "], "asked without echo"
    # A valid phrase that isn't this vault's: the connector refuses it.
    with pytest.raises(SystemExit) as e:
        main.main(["unlock"])
    assert e.value.code == 1 and core.vault.locked
    other = texts.text("words-vault-other")
    assert capsys.readouterr().err == other + "\n"
    assert main.main(["unlock"]) == 0 and not core.vault.locked
    assert capsys.readouterr().out == texts.text("result.vault-unlocked") + "\n"
    # Status: one line a field (S18.3.2), what the health check reads.
    assert main.main(["status"]) == 0
    shown = dict(line.split(": ", 1) for line in capsys.readouterr().out.splitlines())
    assert (shown["locked"], shown["paired"], shown["vault"]) == (
        "False",
        "False",
        core.vault.fingerprint(),
    )
    # Its fields for a script, the release's smoke run: read by their names, never its words,
    # which are the table's (S17.3.11).
    assert main.main(["status", "--json"]) == 0
    fields = json.loads(capsys.readouterr().out)
    assert (fields["locked"], fields["paired"], fields["vault"]) == (
        False,
        False,
        core.vault.fingerprint(),
    )
    assert main.main(["lock"]) == 0 and core.vault.locked
    assert capsys.readouterr().out == texts.text("result.vault-locked") + "\n"
    assert main.main(["status", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["locked"] is True


def test_a_command_with_no_connector_running_says_so(at):
    with pytest.raises(SystemExit) as e:
        main.main(["status"])
    assert str(e.value) == texts.text("connector-not-running", {"path": str(main.SOCKET)})


def test_a_command_whose_request_is_dropped_says_so_in_words(tmp_path):
    """S17.3.11: a request the connector closes with no answer is said in the command line's
    words, never a traceback: whether the close reset the connection or ended it."""
    import threading

    path = tmp_path / "s"
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(path))
    listener.listen(1)

    def drop():
        conn, _ = listener.accept()
        conn.close()

    t = threading.Thread(target=drop, daemon=True)
    t.start()
    try:
        with pytest.raises(SystemExit) as e:
            sock.ask(path, {"command": "status"})
        assert str(e.value) == texts.text("connector-answer-missing")
    finally:
        t.join(5)
        listener.close()


def test_init_refuses_a_vault_already_there_or_made_meanwhile(running, capsys):
    core = running
    core.vault.create()
    held = core.vault.path.read_bytes()
    assert main.cmd_init(None, tty=Typist()) == 78
    said = texts.text("vault-exists", {"path": str(core.vault.path)})
    assert capsys.readouterr().err == said + "\n"
    # Made on its page while the words were on this terminal: the one made first is kept.
    core.vault.path.unlink()
    tty = Typist(meanwhile=lambda: core.made(bytes(range(16))))
    assert main.cmd_init(None, tty=tty) == 78
    said = texts.text("vault-exists", {"path": str(core.vault.path)})
    assert capsys.readouterr().err == said + "\n"
    assert core.vault.fingerprint() == fingerprint(bytes(range(16)))
    assert core.vault.path.read_bytes() != held


def test_init_without_a_terminal_refuses_and_makes_nothing(tmp_path):
    # S18.3.1: the words go to a terminal only; run as `python -m`, in a session of its own,
    # with none to open.
    data = tmp_path / "data"
    r = subprocess.run(
        [sys.executable, "-m", "moolakata_connector.main", "init"],
        capture_output=True,
        text=True,
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        timeout=60,
        env={**os.environ, "PYTHONPATH": str(PACKAGE_ROOT), "MOOLAKATA_CONNECTOR_DATA": str(data)},
    )
    assert r.returncode == 1
    assert r.stderr == texts.text("words-terminal-only") + "\n"
    assert r.stdout == "" and not (data / "vault.db").exists()


def test_reset_on_the_host_asks_twice_and_says_when_moolakata_wasnt_told(running, capsys):
    core = running
    core.vault.create()
    core.lock()
    held = core.vault.fingerprint()
    # RESET not typed, then the words not typed back: nothing changes either time.
    tty = Typist("reset\n")
    assert main.cmd_reset(None, tty=tty) == 1
    assert capsys.readouterr().err == texts.text("reset-not-typed") + "\n"
    assert not any("vault words" in x for x in tty.shown), "no words made"
    assert main.cmd_reset(None, tty=Typist("RESET\n", wrong=True)) == 1
    assert capsys.readouterr().err == texts.text("vault-reset-unconfirmed") + "\n"
    assert core.vault.fingerprint() == held and core.vault.locked
    # Not paired: the vault is made under the words shown, and MoolaKata couldn't be told.
    tty = Typist("  RESET \n")
    assert main.cmd_reset(None, tty=tty) == 0
    made = fingerprint(words.from_words(tty.phrase))
    out = capsys.readouterr()
    assert out.out == texts.text("result.vault-remade", {"fingerprint": made}) + "\n"
    assert out.err == texts.text("server-not-told") + "\n"
    assert core.vault.fingerprint() == made and not core.vault.locked
    # The words stay on the tty (S18.3.1): the line printed is the result's alone, above, and the
    # sheet reaches neither stream. (A word of it may be one the result says, "again" by chance.)
    assert tty.phrase not in out.out + out.err, "the words stay on the tty"


def test_connect_shows_where_the_credentials_go_before_any_is_typed(running, monkeypatch, capsys):
    # S18.7.2: the host first, the credentials only once the admin confirms it, filed bound to
    # that host; a driver of fixed hosts names them, and one this connector lacks names none.
    core = running
    core.vault.create()
    core.connections = {
        "Conn_1": ConnectionState(
            "Conn_1", "ofx-direct", "CU", {"url": "https://OFX.cu.example/ofx"}, []
        ),
        "Conn_2": ConnectionState("Conn_2", "schwab", "Jane's Schwab", {"appKey": "k"}, []),
        "Conn_3": ConnectionState("Conn_3", "gone", "Old one", {}, []),
    }
    prompts = typing(monkeypatch, "N")
    assert main.main(["connect", "Conn_1"]) == 1
    assert capsys.readouterr().out == (
        "CU (ofx-direct): its credentials go to ofx.cu.example only\n"
        + texts.text("result.credentials-unfiled")
        + "\n"
    )
    assert prompts == ["Is that the institution's own host? [y/N] "]
    assert core.vault.get("Conn_1") is None
    prompts = typing(monkeypatch, " Yes ", "username", " password ", "", secret=("jane", "pw"))
    assert main.main(["connect", "Conn_1"]) == 0
    assert capsys.readouterr().out.splitlines()[-2:] == [
        "Credentials for Conn_1 (an empty name ends them)",
        texts.text("result.credentials-filed", {"hosts": "ofx.cu.example"}),
    ]
    assert prompts[1:] == ["field: ", "username: ", "field: ", "password: ", "field: "]
    assert core.vault.get("Conn_1") == {"username": "jane", "password": "pw"}
    assert core.vault.host("Conn_1") == "ofx.cu.example"
    assert core.connections["Conn_1"].message == texts.text("connection.credentials-received")
    # A blank credential, or none at all, is refused and nothing is filed (R3.11).
    for lines, secret, why in (
        (
            ("y", "username", "password"),
            ("jane", " "),
            texts.text("credential-blank", {"name": "password"}),
        ),
        (("y", ""), (), texts.text("credentials-missing")),
    ):
        typing(monkeypatch, *lines, secret=secret)
        assert main.main(["connect", "Conn_1"]) == 1
        assert capsys.readouterr().err == why + "\n"
        assert core.vault.get("Conn_1") == {"username": "jane", "password": "pw"}
    typing(monkeypatch, "y", "appSecret", "", secret=("s",))
    assert main.main(["connect", "Conn_2"]) == 0
    assert capsys.readouterr().out.splitlines()[0] == (
        "Jane's Schwab (schwab): its credentials go to api.schwabapi.com only"
    )
    assert core.vault.get("Conn_2") == {"appSecret": "s"} and core.vault.host("Conn_2") is None
    typing(monkeypatch, "n")
    assert main.main(["connect", "Conn_3"]) == 1
    assert capsys.readouterr().out.startswith("Old one (gone): its credentials go to no host only")
    # A Connection the connector hasn't heard of, and nothing paired to ask: refused.
    with pytest.raises(SystemExit) as e:
        main.main(["connect", "Conn_9"])
    assert e.value.code == 1
    assert capsys.readouterr().err == texts.text("connection-unheard") + "\n"


def test_pair_connect_unpair_and_reset_against_moolakata(money, at, monkeypatch, capsys):
    from server_conftest import make_user, sign_in

    from moolakata import ids

    server, admin, app = money
    core = Core(at, transport=None)
    core.transport = Wired(app, core.egress)
    sock.serve(core, main.SOCKET)
    # Made on the terminal, then unlocked over the socket.
    tty = Typist()
    assert main.cmd_init(None, tty=tty) == 0
    phrase = tty.phrase
    made = texts.text("result.vault-made", {"fingerprint": core.vault.fingerprint()})
    assert capsys.readouterr().out == made + "\n"
    code = admin.post("/ui/api/settings/connector/pairings").json()["code"]
    # Locked, `pair` is refused: the sealing key goes into the vault (S18.4.2).
    with pytest.raises(SystemExit):
        main.main(["pair", code])
    locked = texts.text("pairing-vault-locked")
    assert capsys.readouterr().err == locked + "\n"
    typing(monkeypatch, secret=(phrase,))
    assert main.main(["unlock"]) == 0
    assert main.main(["pair", code]) == 0
    view = admin.get("/ui/api/settings/connector").json()
    assert capsys.readouterr().out.splitlines()[-2:] == [
        texts.text("result.connector-paired", {"fingerprint": view["fingerprint"]}),
        "Compare it with what your server shows under Settings › Connector",
    ]
    # The code is used: MoolaKata's refusal, in its words.
    with pytest.raises(SystemExit):
        main.main(["pair", code])
    assert capsys.readouterr().err.endswith(")\n")  # the server's refusal, in its words
    assert admin.post("/ui/api/settings/connector/confirm").status_code == 200

    # Jane's Connection, which `connect` learns of by reporting first (S18.7.2).
    make_user(server, "jane")
    c = sign_in(server, "jane")
    settings = {"url": f"https://{BANK}/ofx", "org": "CU", "fid": "1",
                "accountType": "CHECKING", "accountId": "4417"}  # fmt: skip
    fields = {"driver": "ofx-direct", "label": "Credit union", "settings": settings}
    cid = ids.new_id("Conn")
    made = {"op": "create", "entity": "Conn", "id": cid, "fields": fields}
    assert c.post("/ui/api/save", json={"ops": [made]}).status_code == 200
    assert core.connections == {}
    typing(monkeypatch, "y", "username", "password", "", secret=("jane", "pw"))
    assert main.main(["connect", cid]) == 0
    assert f"Credit union (ofx-direct): its credentials go to {BANK} only" in (
        capsys.readouterr().out
    )
    assert core.vault.get(cid) == {"username": "jane", "password": "pw"}

    # Unpaired from the host while locked, with the words: cleared now, MoolaKata told.
    assert main.main(["lock"]) == 0
    # Another vault's words: refused, and nothing is forgotten.
    typing(monkeypatch, secret=(another_phrase(core),))
    with pytest.raises(SystemExit):
        main.main(["unpair"])
    assert "not this vault's" in capsys.readouterr().err and core.pairing is not None
    typing(monkeypatch, secret=(phrase,))
    assert main.main(["unpair"]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == (
        texts.text("result.connector-unpaired", {"cleared": "yes"})
    )
    assert admin.get("/ui/api/settings/connector").json()["state"] == "none"
    assert core.pairing is None and core.vault.locked
    core.unlock(phrase)
    assert core.vault.ids() == [] and core.vault.action_key() is None

    # Paired again, then unpaired locked without the words: they go at the next unlock.
    code = admin.post("/ui/api/settings/connector/pairings").json()["code"]
    assert main.main(["pair", code]) == 0
    assert main.main(["lock"]) == 0
    prompts = typing(monkeypatch, secret=("  ",))
    assert main.main(["unpair"]) == 0
    assert prompts == [
        "the vault's 12 words, to delete its credentials now (Enter: at the next unlock): "
    ]
    assert capsys.readouterr().out.splitlines()[-1] == (
        texts.text("result.connector-unpaired", {"cleared": "no"})
    )
    typing(monkeypatch, secret=(phrase,))
    assert main.main(["unlock"]) == 0
    assert core.vault.action_key() is None

    # Paired a third time, and reset on the host: MoolaKata is told, so nothing is said of it.
    code = admin.post("/ui/api/settings/connector/pairings").json()["code"]
    assert main.main(["pair", code]) == 0
    capsys.readouterr()
    assert main.cmd_reset(None, tty=Typist("RESET\n")) == 0
    out = capsys.readouterr()
    assert out.out.startswith("Made ") and out.err == ""
    assert admin.get("/ui/api/settings/connector").json()["state"] == "none"
    # Unlocked, `unpair` asks for no words; not paired, MoolaKata has nothing to be told.
    prompts = typing(monkeypatch)
    assert main.main(["unpair"]) == 0 and prompts == []


@pytest.fixture
def serving(at, monkeypatch):
    """`serve` as the image runs it, in this thread; stopped as `docker stop` stops it, once its
    socket answers. Yields what it logged and the page it served."""
    served = []
    real = page.serve

    def serve(core, settings, data):
        served.append(real(core, settings, data))
        return served[-1]

    def on(signum, handler):
        assert signum == signal.SIGTERM
        # docker stop, once the socket answers: the handler the connector set stops it.
        eventually(lambda: main.SOCKET.exists(), what="the socket")
        assert "locked" in sock.ask(main.SOCKET, {"command": "status"})
        handler(signum, None)

    monkeypatch.setattr(page, "serve", serve)
    monkeypatch.setattr(main.signal, "signal", on)
    yield served
    for s in served:
        s.shutdown()
        s.server_close()


@pytest.mark.parametrize(
    ("vault", "paired", "names", "address"),
    [
        (False, False, "127.0.0.1", "https://127.0.0.1:{port}"),
        (True, False, "", None),
        (True, True, " connector.lan , ", "https://connector.lan:{port}"),
    ],
)
def test_serve_starts_locked_with_its_page_at_its_address(
    at, serving, monkeypatch, vault, paired, names, address
):
    # What it logs as it starts and stops is for a person, held to no words (S17.3.11): the
    # state it starts in is what the test reads.
    port = reserved_port()
    monkeypatch.setenv("MOOLAKATA_CONNECTOR_PORT", str(port))
    monkeypatch.setenv("MOOLAKATA_CONNECTOR_NAMES", names)
    at.mkdir(parents=True)
    if vault:
        Core(at).vault.create()
    if paired:
        # Paired with a server it never reaches here: loopback is refused before any call.
        _, public = keys.new_sealing_key()
        _, action = keys.new_action_key()
        keys.save(at / "pairing.json", keys.make("https://127.0.0.1:9", "f" * 64, action, public))
    assert main.main(["serve"]) == 0
    assert len(serving) == 1 and serving[0].server_address[1] == port
    core = serving[0].RequestHandlerClass.page.core
    assert core.page == (address.format(port=port) if address else None)
    assert core.vault.exists() is vault and (core.pairing is not None) is paired
    assert (at / "tls" / "cert.pem").exists()


def test_serve_refuses_to_start_with_the_reason(at, monkeypatch, capsys):
    # A certificate named without its key: refused before anything starts; the default command.
    monkeypatch.setenv("MOOLAKATA_CONNECTOR_TLS_CERT", "/run/secrets/cert.pem")
    monkeypatch.delenv("MOOLAKATA_CONNECTOR_TLS_KEY", raising=False)
    assert main.main([]) == 78
    pair = texts.text("tls-pair-missing")
    assert capsys.readouterr().err == texts.text("start-refused", {"why": pair}) + "\n"
    assert not main.SOCKET.exists()
    # Its page's port taken by something else.
    monkeypatch.delenv("MOOLAKATA_CONNECTOR_TLS_CERT")
    with socket.socket() as held:
        held.bind(("", 0))
        held.listen(1)
        port = held.getsockname()[1]
        monkeypatch.setenv("MOOLAKATA_CONNECTOR_PORT", str(port))
        assert main.main(["serve"]) == 78
    err = capsys.readouterr().err
    assert err.startswith(f"Connector not started: its page cannot listen on {port} (")


def test_serve_refuses_a_certificate_or_key_it_cant_read(at, tmp_path, monkeypatch, capsys):
    # S18.11.1: the pair named to it, missing, unreadable, not PEM, or not a pair, is named at
    # the start, never as the page's port.
    (tmp_path / "own").mkdir()
    (tmp_path / "other").mkdir()
    cert, key = page.certificate(tmp_path / "own", page.Settings())
    other_cert, other_key = page.certificate(tmp_path / "other", page.Settings())
    junk = tmp_path / "junk.pem"
    junk.write_text("not PEM")
    hidden = tmp_path / "hidden.pem"
    hidden.write_bytes(key.read_bytes())
    hidden.chmod(0)
    gone = tmp_path / "gone.pem"
    monkeypatch.setenv("MOOLAKATA_CONNECTOR_PORT", str(reserved_port()))
    start = "Connector not started: "
    cases = [
        (gone, key, f"{start}its certificate cannot be read ({gone}: No such file or directory)"),
        (junk, key, f"{start}its certificate cannot be read ({junk}: "),
        (cert, gone, f"{start}its key cannot be read ({gone}: No such file or directory)"),
        (cert, junk, f"{start}its key cannot be read ({junk}: "),
        (
            cert,
            other_key,
            f"{start}its key {other_key} is not its certificate's (KEY_VALUES_MISMATCH)",
        ),
    ]
    if os.geteuid() != 0:  # root reads whatever the mode says
        cases.append((cert, hidden, f"{start}its key cannot be read ({hidden}: Permission denied)"))
    for c, k, said in cases:
        monkeypatch.setenv("MOOLAKATA_CONNECTOR_TLS_CERT", str(c))
        monkeypatch.setenv("MOOLAKATA_CONNECTOR_TLS_KEY", str(k))
        assert main.main(["serve"]) == 78, said
        err = capsys.readouterr().err
        assert err.startswith("Connector not started: " + said), (said, err)
        assert err.count("\n") == 1 and "cannot listen" not in err
    assert other_cert.exists()


def test_every_command_is_listed_with_what_it_does(capsys):
    with pytest.raises(SystemExit):
        main.main(["--help"])
    shown = capsys.readouterr().out
    for name, (about, _, _) in main.COMMANDS.items():
        assert re.search(rf"^\s+{name}\s+{re.escape(about)}$", shown, re.M), name
    assert main.parser().parse_args(["pair", "mkp1.x"]).code == "mkp1.x"
    assert main.parser().parse_args(["connect", "Conn_1"]).id == "Conn_1"
    assert json.dumps(main.parser().parse_args([]).command) == "null", "serve, by default"


@pytest.mark.parametrize("args", [["status"], ["status", "--json"]])
def test_status_read_by_a_reader_that_stops_early_breaks_no_pipe(running, args):
    """The release's smoke run reads status under pipefail, in an image that writes unbuffered:
    a reader that stops at the first line it wants must not fail the command, so status is one
    write, its line breaks in it."""
    import os
    import subprocess
    import sys

    env = {**os.environ, "PYTHONUNBUFFERED": "1", "MOOLAKATA_CONNECTOR_SOCKET": str(main.SOCKET),
           "PYTHONPATH": str(Path(main.__file__).parents[1])}  # fmt: skip
    command = [sys.executable, "-m", "moolakata_connector.main", *args]
    for _ in range(20):
        # This interpreter, on the test's own code.
        p = subprocess.Popen(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)  # noqa: S603
        assert p.stdout.read(1)  # the first byte, then the reader is gone
        p.stdout.close()
        assert p.wait(timeout=60) == 0, p.stderr.read().decode()

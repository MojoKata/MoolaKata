"""The connector's core (requirements S18.1–S18.5): the vault and its words, the keys, signed
calls, sealed credentials, the egress allowlist, the socket's commands, and S18.1.2 (no
import from MoolaKata, each driver's size listed with its color)."""

import ast
import inspect
import json
import re
import time
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from moolakata_connector import client, keys, sealed, signing, sock, texts, vault, words
from moolakata_connector.drivers import registry

from moolakata.dev.waits import idle

PACKAGE = Path(__file__).resolve().parents[1] / "moolakata_connector"


def test_words_round_trip_and_catch_a_wrong_word():
    key = bytes(range(16))
    w = words.to_words(key)
    assert len(w) == 12 and words.from_words(" ".join(w)) == key
    assert words.from_words([x[:4] for x in w]) == key, "the first four letters are enough"
    with pytest.raises(words.PhraseError) as e:
        words.from_words([*w[:-1], "zzzz"])
    assert (e.value.code, e.value.values) == ("phrase-word-unknown", {"n": 12, "word": "zzzz"})
    assert str(e.value) == texts.text("phrase-word-unknown", {"n": 12, "word": "zzzz"})
    with pytest.raises(words.PhraseError) as e:
        words.from_words([*w[:-1], words.wordlist()[(words.wordlist().index(w[-1]) + 1) % 2048]])
    assert e.value.code == "phrase-checksum-mismatch"


def test_the_vault_opens_only_with_its_words_and_makes_no_one_wait(tmp_path):
    v = vault.Vault(tmp_path / "vault.db")
    phrase = " ".join(v.create())
    fp = v.fingerprint()
    v.put("Conn_1", {"username": "jane", "password": "pw"})
    v.lock()
    assert v.locked
    with pytest.raises(vault.VaultError, match="locked"):
        v.get("Conn_1")
    other = " ".join(words.to_words(b"\x01" * 16))
    with pytest.raises(vault.VaultError, match="not this vault's"):
        v.unlock(other)
    with pytest.raises(vault.VaultError, match="12 words"):
        v.unlock("just three words")
    v.unlock(phrase)
    assert v.get("Conn_1") == {"username": "jane", "password": "pw"} and v.ids() == ["Conn_1"]
    v.delete("Conn_1")
    assert v.ids() == []
    assert fp == v.fingerprint() and len(fp) == 16
    # The file holds no credential in clear, and its fingerprint is beside it (S18.3.1).
    v.put("Conn_2", {"password": "hunter2-secret"})
    assert b"hunter2" not in (tmp_path / "vault.db").read_bytes()
    assert (tmp_path / "vault.id").read_text() == fp + "\n"
    # Wrong words make no one wait (S18.3.3): the right ones open it at once after any.
    v.lock()
    for _ in range(20):
        with pytest.raises(vault.VaultError):
            v.unlock(other)
    v.unlock(phrase)
    assert not v.locked
    # Reset: a new vault, new words, the old credentials gone.
    new = " ".join(v.reset())
    assert new != phrase and v.ids() == []


def test_keys_are_made_at_pairing_the_sealing_key_in_the_vault_and_forgotten(tmp_path):
    assert keys.load(tmp_path / "pairing.json") is None
    private, public = keys.new_sealing_key()
    action, action_public = keys.new_action_key()
    p = keys.make("https://money.lan", "f" * 64, action_public, public)
    assert keys.load(tmp_path / "pairing.json") is None, "nothing written until it is taken"
    keys.save(tmp_path / "pairing.json", p)
    assert not (tmp_path / "pairing.json.tmp").exists()
    again = keys.load(tmp_path / "pairing.json")
    assert again.status_public == p.status_public and again.address == "https://money.lan"
    assert again.sealing_public == public and again.action_public == action_public
    assert keys.short(p.fingerprint).count(" ") == 3
    assert p.fingerprint == keys.fingerprint(action_public), "the fingerprint is the action key's"
    # The pairing file holds the public halves only (S18.4.5) and the status key: nothing in it
    # opens a box or signs more than "locked" (S18.4.2).
    text = (tmp_path / "pairing.json").read_text()
    assert keys.b64(private) not in text and "sealingPublic" in text and '"sealing"' not in text
    assert keys.b64(action) not in text and "actionPublic" in text
    v = vault.Vault(tmp_path / "vault.db")
    v.create()
    assert v.sealing_key() is None and v.action_key() is None
    v.keep_keys(private, action)
    assert v.sealing_key() == private and private not in (tmp_path / "vault.db").read_bytes()
    assert v.action_key() == action and action not in (tmp_path / "vault.db").read_bytes()
    keys.forget(tmp_path / "pairing.json")
    assert keys.load(tmp_path / "pairing.json") is None


def test_credentials_are_bound_to_the_host_they_were_filed_for(tmp_path):
    v = vault.Vault(tmp_path / "vault.db")
    v.create()
    v.put("Conn_1", {"username": "jane", "password": "pw"}, "ofx.cu.example")
    v.put("Conn_2", {"appSecret": "s"})
    assert v.host("Conn_1") == "ofx.cu.example" and v.host("Conn_2") is None
    assert v.get("Conn_1") == {"username": "jane", "password": "pw"} and v.host("Conn_9") is None


def test_signed_calls_and_checked_answers():
    k = Ed25519PrivateKey.generate()
    headers, nonce = signing.sign(k, "POST", "/connector/v2/report", b"{}", "a" * 64)
    assert set(headers) == {"MK-Conn-Key", "MK-Conn-Time", "MK-Conn-Nonce", "MK-Conn-Signature"}
    msg = "\n".join(
        [
            "MK-CONN-1",
            "POST",
            "/connector/v2/report",
            signing.body_hash(b"{}"),
            headers["MK-Conn-Time"],
            nonce,
            "a" * 64,
        ]
    ).encode()
    k.public_key().verify(keys.unb64(headers["MK-Conn-Signature"]), msg)
    server = Ed25519PrivateKey.generate()
    t = str(int(time.time()))
    me, call = "c" * 64, signing.body_hash(b"{}")
    answer = "\n".join(
        ["MK-CONN-1-ANSWER", "200", signing.body_hash(b"ok"), t, nonce, me, call]
    ).encode()
    good = {"MK-Conn-Time": t, "MK-Conn-Signature": keys.b64(server.sign(answer))}
    pub = server.public_key().public_bytes_raw()
    signing.verify_answer(pub, 200, b"ok", nonce, good, me, call)
    with pytest.raises(signing.Refused, match="is not signed by the server"):
        signing.verify_answer(
            Ed25519PrivateKey.generate().public_key().public_bytes_raw(),
            200,
            b"ok",
            nonce,
            good,
            me,
            call,
        )
    # An answer to another caller, or to another request, is refused (protocol §3.3).
    for who, what in (("d" * 64, call), (me, signing.body_hash(b'{"x":1}'))):
        with pytest.raises(signing.Refused, match="is not signed by the server"):
            signing.verify_answer(pub, 200, b"ok", nonce, good, who, what)
    with pytest.raises(signing.Refused, match="was not signed"):
        signing.verify_answer(pub, 200, b"ok", nonce, {}, me, call)


def test_a_box_sealed_to_the_sealing_key_opens_for_its_connection_only():
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    sealing = X25519PrivateKey.generate()
    once = X25519PrivateKey.generate()
    shared = once.exchange(
        X25519PublicKey.from_public_bytes(sealing.public_key().public_bytes_raw())
    )
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=b"Conn_9", info=sealed.LABEL).derive(
        shared
    )
    nonce = b"\x02" * 12
    box = keys.b64(
        once.public_key().public_bytes_raw()
        + nonce
        + AESGCM(key).encrypt(nonce, b'{"password": "pw"}', None)
    )
    assert sealed.open_box(box, sealing, "Conn_9") == {"password": "pw"}
    with pytest.raises(Exception):  # noqa: B017 - another Connection: another key
        sealed.open_box(box, sealing, "Conn_8")


def test_the_egress_allowlist_refuses_every_other_host():
    e = client.Egress()
    e.allow("money.lan", "api.schwabapi.com")
    e.check("MONEY.lan")
    with pytest.raises(client.EgressRefused):
        e.check("evil.example")
    t = client.Transport(e)
    with pytest.raises(client.EgressRefused):
        t.request("GET", "https://evil.example/x", {}, b"")


def test_every_driver_declares_its_hosts_and_needs():
    for name, d in registry().items():
        assert d.name == name
        assert isinstance(d.hosts, tuple) and isinstance(d.needs, tuple)
        assert d.interval >= 60


def _code_lines(path: Path) -> int:
    """Lines of code: not blank, not a comment, not a docstring."""
    text = path.read_text()
    tree = ast.parse(text)
    doc_lines = set()
    for node in ast.walk(tree):
        kinds = ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
        first = node.body[0] if isinstance(node, kinds) and node.body else None
        if (
            isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str)
        ):
            doc_lines |= set(range(first.lineno, first.end_lineno + 1))
    return sum(
        1
        for n, line in enumerate(text.splitlines(), 1)
        if line.strip() and not line.strip().startswith("#") and n not in doc_lines
    )


def _color(lines: int) -> str:
    return "🟢" if lines < 1000 else "🟡" if lines < 2000 else "🔴"


def test_each_drivers_size_is_listed_with_its_color_and_nothing_imports_moolakata():
    """S18.1.2: each driver's lines of code and color as the connector protocol's table of
    drivers lists them (§6), whatever the size; no limit on the core; no import from
    MoolaKata."""
    doc = (PACKAGE.parents[1] / "docs" / "connector" / "protocol.md").read_text()
    table = doc.split("## 6. Drivers", 1)[1].split("\n## ", 1)[0]
    listed = dict(re.findall(r"^\| `([a-z-]+)` \|.*\| (\S+ [\d,]+) \|$", table, re.M))
    drivers = registry()
    for name, driver in drivers.items():
        lines = _code_lines(Path(inspect.getfile(type(driver))))
        size = f"{_color(lines)} {lines:,}"
        assert listed.get(name) == size, f"connector/protocol.md §6: {name}'s size is {size}"
    assert set(listed) == set(drivers), "the table of drivers lists one that is not a driver"
    for p in PACKAGE.rglob("*.py"):
        assert not re.search(r"^\s*(from|import)\s+moolakata\b", p.read_text(), re.M), p


def test_the_cores_two_wheels_are_pinned_as_the_server_locks_them():
    """S18.1.2: the core's dependencies are `cryptography` and `sqlcipher3`; the image's lock
    pins each, and what comes with them, at the version the server's lock holds and only by
    hashes of wheels that lock names, so the two images carry the same SQLCipher."""
    import tomllib

    root = PACKAGE.parents[1]
    project = tomllib.loads((root / "connector" / "pyproject.toml").read_text())["project"]
    wanted = dict(d.split("==") for d in project["dependencies"])
    assert set(wanted) == {"cryptography", "sqlcipher3"}
    text = (root / "connector" / "requirements.txt").read_text()
    pinned = {
        m["name"]: (m["version"], set(re.findall(r"--hash=sha256:([0-9a-f]{64})", m["hashes"])))
        for m in re.finditer(
            r"^(?P<name>[a-z0-9-]+)==(?P<version>\S+)(?P<hashes>(?: \\\n\s+--hash=\S+)+)$",
            text,
            re.M,
        )
    }
    assert len(pinned) == len(re.findall(r"^[a-z]", text, re.M)), "an entry not read"
    assert {k: v[0] for k, v in pinned.items() if k in wanted} == wanted
    lock = tomllib.loads((root / "web" / "server" / "uv.lock").read_text())["package"]
    locked = {p["name"]: p for p in lock}
    for name, (version, hashes) in pinned.items():
        assert locked[name]["version"] == version, name
        wheels = {w["hash"].removeprefix("sha256:") for w in locked[name]["wheels"]}
        assert hashes and hashes <= wheels, f"{name}: a hash the server's lock does not hold"


def test_the_socket_commands_talk_to_the_running_connector(tmp_path):
    from moolakata_connector.core import ConnectionState, Core

    core = Core(tmp_path, transport=client.Transport(client.Egress()))
    phrase = " ".join(core.vault.create())
    core.vault.lock()
    path = tmp_path / "sock"
    sock.serve(core, path)
    assert sock.ask(path, {"command": "status"})["locked"] is True
    assert "error" in sock.ask(path, {"command": "unlock", "words": "bad words"})
    # Pairing needs the vault open: the sealing key goes into it.
    refused = sock.ask(path, {"command": "pair", "code": "x"})["error"]
    assert refused == texts.text("pairing-vault-locked")
    assert sock.ask(path, {"command": "unlock", "words": phrase})["locked"] is False
    # Credentials typed here are filed for a Connection the connector knows, bound to the
    # host its settings name (S18.7.3); an unknown one is refused.
    out = sock.ask(path, {"command": "goes-to", "id": "Conn_1"})
    assert out["error"] == texts.text("connection-unheard")
    core.connections["Conn_1"] = ConnectionState(
        "Conn_1", "ofx-direct", "CU", {"url": "https://ofx.cu.example/x"}, []
    )
    # The host is shown first, and the credentials filed only for the host confirmed (S18.7.2).
    where = sock.ask(path, {"command": "goes-to", "id": "Conn_1"})
    assert (where["label"], where["host"]) == ("CU", "ofx.cu.example")
    creds = {"command": "connect", "id": "Conn_1", "credentials": {"a": "b"}}
    assert sock.ask(path, creds)["error"] == texts.text("host-unconfirmed")
    refused = sock.ask(path, {**creds, "host": "ofx.elsewhere.example"})["error"]
    assert refused.startswith("Credentials not filed: ")
    assert core.vault.get("Conn_1") is None
    assert sock.ask(path, {**creds, "host": "ofx.cu.example"})["ok"]
    assert core.vault.get("Conn_1") == {"a": "b"} and core.vault.host("Conn_1") == "ofx.cu.example"
    assert sock.ask(path, {"command": "lock"})["locked"] is True
    # Reset (S18.3.4): the words come from the command line, never back over the socket;
    # the vault is made under them and the connector unpaired.
    from moolakata_connector import words
    from moolakata_connector.vault import fingerprint

    key = bytes(range(16))
    out = sock.ask(path, {"command": "reset", "words": " ".join(words.to_words(key))})
    assert out == {"ok": True, "fingerprint": fingerprint(key), "told": False}
    assert (tmp_path / "vault.id").read_text() == fingerprint(key) + "\n"
    assert core.vault.get("Conn_1") is None and core.pairing is None
    assert "error" in sock.ask(path, {"command": "reset", "words": "not twelve words"})
    assert "error" in sock.ask(path, {"command": "nothing"})


def test_a_changed_server_address_sends_nothing_and_asks_for_the_credentials_again(tmp_path):
    """S18.7.3: the host a credential was filed for is the only one it is ever sent to."""
    from moolakata_connector.core import ConnectionState, Core
    from moolakata_connector.drivers.ofx_direct import OfxDirect

    sent = []

    class Watching(client.Transport):
        def request(self, method, url, headers, body, pins=None):
            sent.append(url)
            return client.Answer(200, {}, b"<SONRS><CODE>0</SONRS><ACCTID>1204")

    core = Core(tmp_path, transport=Watching(client.Egress()), drivers={"ofx-direct": OfxDirect()})
    core.vault.create()
    c = core.connections["Conn_1"] = ConnectionState(
        "Conn_1", "ofx-direct", "CU", {"url": "https://ofx.cu.example/ofx", "accountId": "1204"}, []
    )
    core.vault.put("Conn_1", {"username": "jane", "password": "pw"}, "ofx.cu.example")
    core._run(c)
    assert sent == ["https://ofx.cu.example/ofx"] and c.state == "ok"
    # MoolaKata's next answer names another server: the password never goes there.
    c.settings = {**c.settings, "url": "https://evil.example/ofx"}
    core._run(c)
    assert sent == ["https://ofx.cu.example/ofx"]
    assert (c.state, c.message_code, c.message_values) == (
        "needs-sign-in",
        "connection.credentials-host-changed",
        {"was": "ofx.cu.example", "now": "evil.example"},
    )
    assert core.vault.get("Conn_1") is None, "the old credentials are gone with their binding"


def test_a_driver_run_reaches_its_own_hosts_and_no_other(tmp_path):
    # Each run is held to its driver's declared hosts; another driver's, or MoolaKata's,
    # is refused (S18.1.2).
    from urllib.parse import urlsplit

    from moolakata_connector.core import ConnectionState, Core
    from moolakata_connector.drivers import Driver, Result
    from moolakata_connector.drivers.schwab import Schwab

    asked = []

    class Checking(client.Transport):
        def request(self, method, url, headers, body, pins=None):
            host = urlsplit(url).hostname or ""
            self.egress.check(host)
            asked.append(host)
            return client.Answer(200, {}, b"{}")

    class Greedy(Driver):
        name = "greedy"
        label = "Greedy"
        hosts = ("own.example",)

        def run(self, settings, credentials, accounts, transport):
            transport.request("GET", "https://own.example/statement", {}, b"")
            transport.request("GET", settings["then"], {}, b"")
            return Result("ok")

    core = Core(
        tmp_path,
        transport=Checking(client.Egress()),
        drivers={"greedy": Greedy(), "schwab": Schwab()},
    )
    core.egress.allow("money.lan")
    core.vault.create()
    for then in ("https://api.schwabapi.com/x", "https://money.lan/connector/v2/files"):
        c = ConnectionState("Conn_1", "greedy", "Own", {"then": then}, [])
        core._run(c)
        assert c.state == "failing" and c.message_code == "connection.host-not-reached", c.message
    assert asked == ["own.example", "own.example"]
    for d in core.drivers.values():
        own = client.Egress()
        own.allow(*d.hosts_for({}))
        for other in core.drivers.values():
            for host in set(other.hosts) - set(d.hosts):
                with pytest.raises(client.EgressRefused):
                    own.check(host)


def test_moolakata_down_at_start_is_waited_for_with_a_growing_wait(tmp_path):
    # The connector starts, its socket can open and it can be unlocked, while MoolaKata
    # is down; each failed try waits longer, up to the report's five minutes.
    from moolakata_connector import core as core_mod
    from moolakata_connector.core import Core

    class Down(client.Transport):
        def request(self, method, url, headers, body, pins=None):
            raise ConnectionRefusedError("refused")

    data = tmp_path / "data"
    data.mkdir()
    _, public = keys.new_sealing_key()
    _, action = keys.new_action_key()
    keys.save(data / "pairing.json", keys.make("https://money.lan", "f" * 64, action, public))
    core = Core(data, transport=Down(client.Egress()))  # no hello yet: nothing raised
    assert core.pairing is not None and core.server is None
    with pytest.raises(client.ServerError) as e:
        core.tick()
    assert e.value.code == "server-unreachable"
    waits = []
    for _ in range(7):
        try:
            core.tick()
        except Exception:
            core.retry = min(max(core.retry * 2, core_mod.RETRY_FIRST), core_mod.REPORT_SECONDS)
        waits.append(core.next_wait())
    assert waits == [15, 30, 60, 120, 240, 300, 300]
    assert core.status()["reachable"] is False


def test_a_waiting_sign_in_is_reported_every_15_seconds_for_10_minutes(tmp_path):
    # 11b: so an address pasted back is exchanged at once (S18.5).
    import time

    from moolakata_connector.core import ConnectionState, Core

    core = Core(tmp_path, transport=client.Transport(client.Egress()))
    assert core.next_wait() == 300
    c = core.connections["Conn_1"] = ConnectionState("Conn_1", "schwab", "Schwab", {}, [])
    c.sign_in, c.sign_in_at = "https://api.schwabapi.com/v1/oauth/authorize", time.time()
    assert core.next_wait() == 15
    c.sign_in_at = time.time() - 601
    assert core.next_wait() == 300


@pytest.mark.parametrize("first", [None, "unlock"])
def test_init_and_reset_show_the_words_on_the_terminal_only(tmp_path, monkeypatch, capsys, first):
    # The words go to the terminal, never standard output, so no log keeps them (S18.3.1). Run
    # too with a key whose first word is one the line naming the vault says itself ("unlock").
    import re

    from moolakata_connector import main, words

    if first:
        at = words.wordlist().index(first)
        key = ((at << 117) | 0x1234_5678_9ABC_DEF0_1234_5678_9ABC).to_bytes(16, "big")
        assert words.to_words(key)[0] == first
        monkeypatch.setattr(main.secrets, "token_bytes", lambda n: key)

    shown = []

    def typed_back():
        sheet = next(x for x in reversed(shown) if "vault words" in x)
        return {int(n): w for n, w in re.findall(r"^\s*(\d+)\. (\w+)$", sheet, re.M)}

    class Tty:
        def say(self, text=""):
            shown.append(text)

        def ask(self, prompt):
            if prompt.startswith("word "):
                return typed_back()[int(prompt.split()[1].rstrip(":"))] + "\n"
            return "RESET\n"

    monkeypatch.setattr(main, "DATA", tmp_path)
    # No vault exists while the words are on screen, and none if they never come back.
    seen = []

    class Gone(Tty):
        def ask(self, prompt):
            seen.append((tmp_path / "vault.db").exists())
            return "wrong\n"

    assert main.cmd_init(None, tty=Gone()) == 78
    assert seen and not any(seen) and not (tmp_path / "vault.db").exists()
    shown.clear()
    assert main.cmd_init(None, tty=Tty()) == 0
    out = capsys.readouterr().out
    phrase = list(typed_back().values())
    assert len(phrase) == 12 and "Made " in out
    # The fixed line's own words may be phrase words too ("unlock" is one of the 2,048): none
    # but those, and none of the phrase's anywhere else.
    rest = re.sub(r"Made [0-9a-f ]+: start the connector, then unlock it with the words", "", out)
    assert rest != out, "the line naming the vault"
    assert not any(w in rest.split() for w in phrase), "stdout names the vault, never a word"


ON_A_TERMINAL = """
import os, sys
os.close(os.open(os.ttyname(0), os.O_RDWR))  # the pty becomes this session's terminal
from moolakata_connector.main import Terminal
t = Terminal()
t.say("the words")
sys.stdout.write(t.ask("word 3: ").strip() + "\\n")
"""


def test_the_terminal_opens_on_a_real_one():
    """`init` and `reset` reach the words' terminal on a real one: a terminal can't seek, so
    it is opened as getpass opens it, never as a file to read and write."""
    import os
    import pty
    import select
    import subprocess
    import sys

    leader, follower = pty.openpty()
    child = subprocess.Popen(  # noqa: S603 - this interpreter, on the test's own code
        [sys.executable, "-c", ON_A_TERMINAL],
        stdin=follower,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
        env={**os.environ, "PYTHONPATH": str(PACKAGE.parent)},
    )
    os.close(follower)
    shown = b""
    deadline = time.monotonic() + 30
    while b"word 3: " not in shown:
        ready, _, _ = select.select([leader], [], [], max(0, deadline - time.monotonic()))
        assert ready, f"no prompt on the terminal: {shown!r}"
        try:
            chunk = os.read(leader, 1024)
        except OSError:  # the terminal closed: the command ended before it asked
            chunk = b""
        if not chunk:
            child.wait(timeout=30)
            pytest.fail(f"it ended before it asked: {child.stderr.read().decode()}")
        shown += chunk
    os.write(leader, b"abandon\n")
    out, err = child.communicate(timeout=30)
    os.close(leader)
    assert child.returncode == 0, err.decode()
    assert b"the words" in shown
    assert out == b"abandon\n", "the answer came back from the terminal, and only it"


def test_an_address_the_connector_never_calls_is_refused(monkeypatch):
    # Loopback, link-local (cloud metadata) and multicast, as MoolaKata's guard (S13.5).
    import socket as socket_mod

    def resolving(ip):
        family = socket_mod.AF_INET6 if ":" in ip else socket_mod.AF_INET
        return lambda *a, **k: [(family, socket_mod.SOCK_STREAM, 6, "", (ip, 443))]

    # Each of MoolaKata's metadata addresses; reserved too.
    for ip in (
        "169.254.169.254",
        "100.100.100.200",
        "127.0.0.1",
        "224.0.0.1",
        "240.0.0.1",
        "0.0.0.0",  # noqa: S104
    ):
        monkeypatch.setattr(socket_mod, "getaddrinfo", resolving(ip))
        with pytest.raises(client.EgressRefused, match=r"resolves to"):
            client.vetted("api.example", 443)
    # IPv4 alone is reached (S13.5): a host answering IPv6 alone is refused, saying so.
    for ip in ("fd00:ec2::254", "::ffff:169.254.169.254", "2606:4700::1111", "fe80::1%eth0"):
        monkeypatch.setattr(socket_mod, "getaddrinfo", resolving(ip))
        with pytest.raises(client.EgressRefused, match=r"has no IPv4 address, and only IPv4"):
            client.vetted("api.example", 443)
    monkeypatch.setattr(socket_mod, "getaddrinfo", resolving("192.168.1.20"))
    assert client.vetted("money.lan", 443) == ["192.168.1.20"], "a household's own server is fine"


def test_a_host_answering_ipv6_first_is_reached_at_each_ipv4_address_in_turn(monkeypatch):
    """S13.5: the IPv6 answers are dropped; each IPv4 address is checked and tried in turn
    until one connects, the last refusal the call's when none does."""
    import socket as socket_mod

    found = {"api.example": ["2606:4700::1111", "93.184.216.34", "93.184.216.35", "93.184.216.34"],
             "down.example": ["93.184.216.34", "93.184.216.36"]}  # fmt: skip

    def resolve(host, port, type=0):
        return [(socket_mod.AF_INET6 if ":" in ip else socket_mod.AF_INET, type, 6, "", (ip, port))
                for ip in found[host]]  # fmt: skip

    tried = []

    def create(addr, timeout):
        tried.append(addr)
        if addr[0] != "93.184.216.35":
            raise ConnectionRefusedError(f"refused at {addr[0]}")
        return "socket"

    monkeypatch.setattr(socket_mod, "getaddrinfo", resolve)
    monkeypatch.setattr(socket_mod, "create_connection", create)
    assert client.vetted("api.example", 443) == ["93.184.216.34", "93.184.216.35"]
    assert client.connect("api.example", 443, 60) == "socket"
    assert tried == [("93.184.216.34", 443), ("93.184.216.35", 443)]
    with pytest.raises(ConnectionRefusedError, match=r"refused at 93\.184\.216\.36"):
        client.connect("down.example", 443, 60)


def test_a_signed_not_paired_forgets_the_credentials_and_the_sealing_key(tmp_path):
    # MoolaKata unpaired after a lost host; the connector keeps nothing for it (S18.4.4).
    from moolakata_connector.core import Core

    class Gone:
        def call(self, path, data=None, **kw):
            raise client.ServerError("not-paired", "This server has no pairing with you.")

    data = tmp_path / "data"
    data.mkdir()
    _, public = keys.new_sealing_key()
    _, action = keys.new_action_key()
    keys.save(data / "pairing.json", keys.make("https://money.lan", "f" * 64, action, public))
    core = Core(data, transport=client.Transport(client.Egress()))
    core.vault.create()
    core.vault.keep_keys(b"\x07" * 32, b"\x08" * 32)
    core.vault.put("Conn_1", {"password": "pw"}, "ofx.cu.example")
    core.server = Gone()
    with pytest.raises(client.ServerError):
        core.tick()
    assert core.vault.ids() == [] and core.vault.sealing_key() is None
    assert core.vault.action_key() is None
    assert core.pairing is None and not (data / "pairing.json").exists()


def test_a_box_older_than_the_credential_held_is_refused(tmp_path):
    # The time sealed into each box; an older one handed over again changes nothing.
    import json as json_mod

    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    from moolakata_connector.core import ConnectionState, Core

    taken = []

    class Server:
        def call(self, path, data=None, **kw):
            taken.append((path, data))
            return {}

    core = Core(tmp_path, transport=client.Transport(client.Egress()))
    core.vault.create()
    private = X25519PrivateKey.generate()
    core.vault.keep_keys(
        private.private_bytes_raw(), Ed25519PrivateKey.generate().private_bytes_raw()
    )
    core.server = Server()
    c = core.connections["Conn_1"] = ConnectionState("Conn_1", "schwab", "Schwab", {}, [])
    public = private.public_key().public_bytes_raw()

    def box(at, host=None):
        sent = {"credentials": {"appSecret": f"s{at}"}, "host": host, "sealedAt": at}
        return _seal(json_mod.dumps(sent).encode(), public, "Conn_1")

    core._collect(c, box(2000), "t2")
    assert core.vault.get("Conn_1") == {"appSecret": "s2000"} and taken[-1][1] == {"sealedAt": "t2"}
    core._collect(c, box(1000), "t1")
    assert (
        core.vault.get("Conn_1") == {"appSecret": "s2000"}
        and c.message_code == "connection.box-older"
    )
    core._collect(c, box(3000, host="evil.example"), "t3")
    assert core.vault.get("Conn_1") == {"appSecret": "s2000"}
    assert c.message_code == "connection.box-server-other"
    assert len(taken) == 1, "MoolaKata is not told a refused box was taken"
    # The box filed but whose `taken` failed comes back with the same time: it is
    # acknowledged again, nothing else changes, and a failing call stops nothing.
    failing = [True]

    class Flaky:
        def call(self, path, data=None, **kw):
            if failing[0]:
                raise client.ServerError("locked", "the server is locked", 503)
            taken.append((path, data))
            return {}

    core.server = Flaky()
    core._collect(c, box(4000), "t4")
    assert core.vault.get("Conn_1") == {"appSecret": "s4000"} and c.state == "ok"
    assert len(taken) == 1
    failing[0] = False
    core._collect(c, box(4000), "t4")
    assert taken[-1][1] == {"sealedAt": "t4"} and c.state == "ok" and len(taken) == 2
    assert core.vault.get("Conn_1") == {"appSecret": "s4000"}


def _seal(plain: bytes, public: bytes, connection_id: str) -> str:
    """A sealed box as a browser makes one (docs/connector/protocol.md §4.3)."""
    import os

    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    once = X25519PrivateKey.generate()
    shared = once.exchange(X25519PublicKey.from_public_bytes(public))
    key = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=connection_id.encode(),
        info=b"moolakata connector credential",
    ).derive(shared)
    nonce = os.urandom(12)
    out = once.public_key().public_bytes_raw() + nonce + AESGCM(key).encrypt(nonce, plain, None)
    return keys.b64(out)


def test_pair_shows_the_fingerprint_it_works_out_and_refuses_an_answer_naming_another(
    tmp_path, monkeypatch
):
    # The two sides' fingerprints are two workings; the connector never shows the
    # one MoolaKata's answer names (S18.4.2).
    from moolakata_connector import core as core_mod
    from moolakata_connector.core import Core

    server = Ed25519PrivateKey.generate().public_key().public_bytes_raw()
    code = "mkp1." + keys.b64(
        json.dumps({"a": "https://money.lan", "f": keys.fingerprint(server), "c": "s"}).encode()
    )
    named = {}

    def answered(self, path, data=None, **kw):
        own = keys.fingerprint(self.pairing.action_public)
        return {"connectorFingerprint": named["fp"] or own}

    monkeypatch.setattr(core_mod.client, "hello", lambda *a, **k: {"key": keys.b64(server)})
    monkeypatch.setattr(core_mod.client.Server, "call", answered)
    core = Core(tmp_path, transport=client.Transport(client.Egress()))
    core.vault.create()
    named["fp"] = "0" * 64
    with pytest.raises(client.ServerError, match="another connector's key"):
        core.pair(code)
    assert core.pairing is None and not (tmp_path / "pairing.json").exists()
    named["fp"] = None
    shown = core.pair(code)
    assert shown == keys.short(core.pairing.fingerprint)


def test_status_answers_while_a_round_holds_the_loop(tmp_path):
    # A run or a post may take minutes; `status`, the health check and the page
    # answer at once all the same (S18.3.2).
    import threading

    from moolakata_connector.core import ConnectionState, Core

    core = Core(tmp_path, transport=client.Transport(client.Egress()))
    core.vault.create()
    core.connections["Conn_1"] = ConnectionState("Conn_1", "schwab", "Schwab", {}, [], "ok")
    held, done = threading.Event(), threading.Event()

    def a_long_round():
        with core._lock:
            held.set()
            done.wait(10)

    t = threading.Thread(target=a_long_round)
    t.start()
    held.wait(5)
    answered = []
    asker = threading.Thread(target=lambda: answered.append(core.status()))
    asker.start()
    asker.join(2)
    done.set()
    t.join()
    assert answered, "status waited for the round"
    assert answered[0]["connections"]["Conn_1"]["state"] == "ok"


def _tls_server(tmp_path, answer):
    """A local HTTPS server on its own certificate, answering each connection with `answer`
    (a function of the socket); returns its port and the certificate key's pin."""
    import contextlib
    import socket as socket_mod
    import ssl
    import threading

    from cryptography import x509 as x509_mod
    from cryptography.hazmat.primitives.serialization import Encoding
    from moolakata_connector import page

    tmp_path.mkdir(parents=True)
    cert, key = page.certificate(tmp_path, page.Settings(names=("127.0.0.1",)))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    listener = socket_mod.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(4)

    def serve():
        while True:
            try:
                raw, _ = listener.accept()
            except OSError:
                return
            # A client that refuses the certificate, or hangs up, ends its own connection only.
            with contextlib.suppress(OSError), ctx.wrap_socket(raw, server_side=True) as s:
                s.recv(65536)
                answer(s)

    threading.Thread(target=serve, daemon=True).start()
    der = x509_mod.load_pem_x509_certificate(cert.read_bytes()).public_bytes(Encoding.DER)
    return listener, client.key_fingerprint(der)


def test_a_call_ends_at_its_deadline_however_slowly_the_answer_trickles(tmp_path, monkeypatch):
    # The 60 seconds bound the whole call, not each read (S18.2.2).
    monkeypatch.setattr(client, "LOOPBACK_OK", True)
    monkeypatch.setattr(client, "DEADLINE", 0.5)

    def trickle(s):
        s.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n")
        for _ in range(100):
            s.sendall(b"x")
            idle(0.2, why="a slow peer, under test: each byte comes inside the socket's timeout")

    def prompt(s):
        s.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")

    for answer, ok in ((prompt, True), (trickle, False)):
        listener, pin = _tls_server(tmp_path / answer.__name__, answer)
        port = listener.getsockname()[1]
        e = client.Egress()
        e.allow("127.0.0.1")
        start = time.monotonic()
        try:
            if ok:
                r = client.Transport(e).request(
                    "GET", f"https://127.0.0.1:{port}/", {}, b"", pins=frozenset([pin])
                )
                assert r.body == b"ok"
            else:
                with pytest.raises(TimeoutError) as got:
                    client.Transport(e).request(
                        "GET", f"https://127.0.0.1:{port}/", {}, b"", pins=frozenset([pin])
                    )
                assert (got.value.code, got.value.values) == (
                    "connection.answer-too-slow",
                    {"host": "127.0.0.1", "limit": 0.5},
                )
                assert time.monotonic() - start < 5
        finally:
            listener.close()


def test_locked_it_reports_with_its_status_key_and_says_nothing_else(tmp_path):
    # S18.4.2: the status key, beside the vault, signs a report that says *locked*;
    # every other call is the action key's, which only the open vault holds.
    from moolakata_connector.core import Core

    sent = []

    class Watching:
        def call(self, path, data=None, *, key, **kw):
            sent.append((path, data, key.public_key().public_bytes_raw()))
            return {"connections": [], "removed": []}

    data = tmp_path / "data"
    data.mkdir()
    sealing, public = keys.new_sealing_key()
    action, action_public = keys.new_action_key()
    pairing = keys.make("https://money.lan", "f" * 64, action_public, public)
    keys.save(data / "pairing.json", pairing)
    core = Core(data, transport=client.Transport(client.Egress()))
    phrase = " ".join(core.vault.create())
    core.vault.keep_keys(sealing, action)
    core.page = "https://connector.lan:37374"
    core.server = Watching()
    core.tick()
    assert sent[-1][2] == action_public and sent[-1][1]["page"] == core.page
    core.lock()
    core.tick()
    assert sent[-1] == ("/connector/v2/report", {"locked": True}, pairing.status_public)
    with pytest.raises(vault.VaultError, match="locked"):
        core._action()
    # What a copy of the volume holds signs no more than that: the action key isn't in it.
    held = (data / "pairing.json").read_text()
    assert keys.b64(action) not in held and action.hex() not in held
    core.unlock(phrase)
    core.tick()
    assert sent[-1][2] == action_public


def test_a_call_names_its_body_hash_and_an_unsigned_answer_is_read_only_for_three_refusals():
    # Protocol §3.1, §7: MoolaKata's refusals before it reads a call are unsigned;
    # the connector acts on `locked`, `uploads-in-flight` and `too-large` and on nothing else.
    import hashlib

    from moolakata_connector.drivers import File  # noqa: F401 - the shape posts carry

    seen = []

    class Answering(client.Transport):
        def __init__(self, status, body):
            super().__init__(client.Egress())
            self.status, self.body = status, body

        def request(self, method, url, headers, body, pins=None):
            seen.append((headers, body))
            return client.Answer(self.status, {"Retry-After": "30"}, self.body)

    _, public = keys.new_sealing_key()
    _, action = keys.new_action_key()
    pairing = keys.make("https://money.lan", "f" * 64, action, public)
    key = Ed25519PrivateKey.generate()
    cases = [
        (503, {"code": "locked", "detail": "the server is locked"}, "locked"),
        (429, {"code": "uploads-in-flight", "detail": "busy"}, "uploads-in-flight"),
        (413, {"code": "too-large", "detail": "big"}, "too-large"),
        (500, {"code": "server-error"}, "answer-unsigned"),
        (403, {"code": "connection.file-refused"}, "answer-unsigned"),
        (503, {"code": "connection.file-refused"}, "answer-unsigned"),
    ]
    for status, body, code in cases:
        server = client.Server(pairing, Answering(status, json.dumps(body).encode()), b"k" * 32)
        with pytest.raises(client.ServerError) as e:
            server.call("/connector/v2/report", {"locked": False}, key=key)
        assert (e.value.code, e.value.signed) == (code, False), (status, body)
        headers, sent = seen[-1]
        assert headers["MK-Conn-Body-SHA256"] == hashlib.sha256(sent).hexdigest()
    assert e.value.status == 503


def test_each_file_is_posted_on_its_own_and_the_report_always_follows(tmp_path):
    # S18.8: a file MoolaKata can't take now waits; one it refuses is dropped
    # and named; neither stops the next file, the next Connection, or the after-run report.
    from moolakata_connector.core import ConnectionState, Core
    from moolakata_connector.drivers import Driver, File, Result

    outcomes = {
        "a.ofx": client.ServerError("connection.file-refused", "not a statement"),
        "b.ofx": ConnectionResetError("dropped"),
        "c.ofx": client.ServerError("locked", "locked", 503, signed=False),
        "d.ofx": client.ServerError("uploads-in-flight", "busy", 429, signed=False),
        "e.ofx": client.ServerError("too-large", "big", 413, signed=False),
        "f.ofx": {"imported": {"added": 3}},
    }
    calls = []

    class Server:
        def call(self, path, data=None, body=None, ctype=None, *, key):
            calls.append(path)
            if path.endswith("/sign-in"):
                raise client.ServerError("limit", "slow down")
            if path.endswith("/files"):
                name = re.search(rb'filename="([^"]+)"', body).group(1).decode()
                out = outcomes[name]
                if isinstance(out, Exception):
                    raise out
                return out
            listed = [{"id": c, "driver": "fetching", "label": c} for c in core.connections]
            return {"connections": listed, "removed": []}

    class Fetching(Driver):
        name, needs = "fetching", ()

        def run(self, settings, credentials, accounts, http):
            files = [File("Acct_1", n, b"OFX", "ofx") for n in outcomes]
            return Result(
                "ok", "connection.statements", {"n": 6}, files=files, sign_in="https://x.example/s"
            )

    core = Core(tmp_path, transport=client.Transport(client.Egress()),
                drivers={"fetching": Fetching()})  # fmt: skip
    core.vault.create()
    core.vault.keep_keys(b"\x01" * 32, Ed25519PrivateKey.generate().private_bytes_raw())
    _, public = keys.new_sealing_key()
    _, action = keys.new_action_key()
    core.pairing = keys.make("https://money.lan", "f" * 64, action, public)
    core.server = Server()
    first = core.connections["Conn_1"] = ConnectionState("Conn_1", "fetching", "One", {}, [])
    second = core.connections["Conn_2"] = ConnectionState("Conn_2", "fetching", "Two", {}, [])
    core.tick()
    for c in (first, second):
        assert [f.name for f in c.backlog] == ["b.ofx", "c.ofx", "d.ofx"]
        assert (c.state, c.message_code, c.message_values["name"]) == (
            "failing",
            "connection.file-refused",
            "e.ofx",
        )
        assert c.last_added == 3
    assert calls.count("/connector/v2/report") == 2, "the after-run report went"
    assert sum(p.endswith("/files") for p in calls) == 12
    # More than ten waiting: the oldest go, named.
    first.backlog = [File("Acct_1", f"old{n}.ofx", b"", "ofx") for n in range(9)] + first.backlog
    first.state = "ok"
    first.last_run = None
    del outcomes["a.ofx"]
    core.connections.pop("Conn_2")
    core._run(first)
    assert (len(first.backlog), first.message_code) == (10, "connection.files-dropped")
    assert first.message_values["names"].startswith("old0.ofx")


def test_unpaired_while_locked_the_vault_is_cleared_at_its_next_unlock(tmp_path):
    # S18.4.4: a locked vault can't be changed, so a mark beside it has the next unlock
    # delete what it held for the unpaired server; the host's `unpair` takes the words to do it
    # at once; a signed `not-paired` while locked marks it too.
    from moolakata_connector.core import FORGET, Core

    told = []

    class Server:
        def call(self, path, data=None, *, key, **kw):
            told.append((path, key.public_key().public_bytes_raw()))
            if path.endswith("/report"):
                raise client.ServerError("not-paired", "This server has no pairing with you.")
            return {"state": "ended"}

    def paired_core(name):
        data = tmp_path / name
        data.mkdir()
        sealing, public = keys.new_sealing_key()
        action, action_public = keys.new_action_key()
        keys.save(
            data / "pairing.json", keys.make("https://money.lan", "f" * 64, action_public, public)
        )
        core = Core(data, transport=client.Transport(client.Egress()))
        phrase = " ".join(core.vault.create())
        core.vault.keep_keys(sealing, action)
        core.vault.put("Conn_1", {"password": "pw"}, "ofx.cu.example")
        core.server = Server()
        core.lock()
        return core, phrase, data

    core, phrase, data = paired_core("plain")
    status = core.pairing.status_public
    assert core.unpair() is False
    assert told[-1] == ("/connector/v2/unpaired", status), "locked, with the status key"
    assert (data / FORGET).exists() and core.pairing is None
    core.unlock(phrase)
    assert core.vault.ids() == [] and core.vault.sealing_key() is None
    assert core.vault.action_key() is None and not (data / FORGET).exists()

    core, phrase, data = paired_core("words")
    assert core.unpair(phrase) is True and core.vault.locked
    assert not (data / FORGET).exists()
    core.unlock(phrase)
    assert core.vault.ids() == [] and core.vault.action_key() is None

    core, phrase, data = paired_core("refused")
    with pytest.raises(client.ServerError):
        core.tick()
    assert (data / FORGET).exists() and core.pairing is None
    core.unlock(phrase)
    assert core.vault.ids() == []


def test_reset_tells_moolakata_with_the_status_key(tmp_path):
    # S18.3.4: lost words leave only the status key, which may say `unpaired`.
    from moolakata_connector.core import Core

    told = []

    class Server:
        def call(self, path, data=None, *, key, **kw):
            told.append((path, key.public_key().public_bytes_raw()))
            return {"state": "ended"}

    data = tmp_path / "data"
    data.mkdir()
    _, public = keys.new_sealing_key()
    _, action_public = keys.new_action_key()
    pairing = keys.make("https://money.lan", "f" * 64, action_public, public)
    keys.save(data / "pairing.json", pairing)
    core = Core(data, transport=client.Transport(client.Egress()))
    core.vault.create()
    core.lock()
    core.server = Server()
    fp, was_told = core.reset(" ".join(words.to_words(bytes(range(16)))))
    assert was_told and told == [("/connector/v2/unpaired", pairing.status_public)]
    assert core.pairing is None and fp == vault.fingerprint(bytes(range(16)))


DAMAGED = texts.text(vault.DAMAGED)


def test_a_vault_file_missing_damaged_or_changed_is_said_and_status_still_answers(tmp_path):
    # S18.3.1, S18.3.2: `status` answers whatever the files hold; unlocking names what is
    # wrong with them, never opening a database changed since it was written.
    from moolakata_connector.core import Core

    core = Core(tmp_path, transport=client.Transport(client.Egress()))
    path = tmp_path / "sock"
    sock.serve(core, path)
    key = bytes(range(16))
    phrase = " ".join(words.to_words(key))
    out = sock.ask(path, {"command": "unlock", "words": phrase})
    assert out == {"error": texts.text("vault-missing")}
    db, ident = tmp_path / "vault.db", tmp_path / "vault.id"
    # The fingerprint beside it missing, or not one, says so; the database is not tried.
    db.write_bytes(b"anything")
    for held in (None, b"", b"not hex here at all", b"0123", b"\xff\xfe", b"ABCDEF0123456789"):
        if held is None:
            ident.unlink(missing_ok=True)
        else:
            ident.write_bytes(held)
        st = sock.ask(path, {"command": "status"})
        assert st["vault"] is None and st["locked"] is True, held
        out = sock.ask(path, {"command": "unlock", "words": phrase})
        assert out == {"error": texts.text("fingerprint-unread", {"path": str(ident)})}, held
    # The words are the fingerprint's, but the database is not one they open.
    ident.write_text(vault.fingerprint(key) + "\n")
    for held in (b"", b"not a database", bytes(4096)):
        db.write_bytes(held)
        assert sock.ask(path, {"command": "status"})["vault"] == vault.fingerprint(key)
        out = sock.ask(path, {"command": "unlock", "words": phrase})
        assert out == {"error": DAMAGED}, held
        assert core.vault.locked
    # A real vault with one byte changed on any page, its first or a later one, is told at
    # the unlock, never at its first use.
    for n in (100, -100):
        db.unlink()
        ident.unlink()
        v = vault.Vault(db)
        v.create(key)
        v.put("Conn_1", {"password": "x" * 5000})  # a second page
        v.lock()
        data = bytearray(db.read_bytes())
        assert len(data) > 4096
        data[n] ^= 1
        db.write_bytes(bytes(data))
        out = sock.ask(path, {"command": "unlock", "words": phrase})
        assert out == {"error": DAMAGED}, n
        assert core.vault.locked
    # Locking twice is locking; deleting what isn't held writes nothing.
    v.lock()
    v.lock()
    assert v.locked
    v.reset()
    before = db.read_bytes()
    v.delete("Conn_9")
    assert db.read_bytes() == before


def test_a_copy_of_the_volume_without_the_words_opens_nothing(tmp_path):
    """S18.2.4.4, S18.4.5: the vault, copied, is an encrypted database whose key no file
    holds: not SQLite to anything without its key, closed to any other words, and the
    credentials, the action key and the sealing key read nowhere in it."""
    import shutil
    import sqlite3

    import sqlcipher3

    key = bytes(range(16))
    v = vault.Vault(tmp_path / "vault.db")
    v.create(key)
    v.put("Conn_1", {"username": "jane", "password": "hunter2-secret"}, "ofx.cu.example")
    sealing, action = b"S" * 32, b"A" * 32
    v.keep_keys(sealing, action)
    v.lock()
    copy = tmp_path / "copy"
    copy.mkdir()
    for name in ("vault.db", "vault.id"):
        shutil.copy2(tmp_path / name, copy / name)
    data = (copy / "vault.db").read_bytes()
    assert not data.startswith(b"SQLite format 3"), "no page of it is in the clear"
    for clear in (b"hunter2", b"jane", b"ofx.cu.example", sealing, action, b"credential"):
        assert clear not in data, clear
    # Nothing else in the volume holds the key: its fingerprint is a hash of it.
    assert (copy / "vault.id").read_text().strip() == vault.fingerprint(key)
    assert key.hex() not in (copy / "vault.id").read_text()
    with pytest.raises(sqlite3.DatabaseError, match="not a database"):
        sqlite3.connect(copy / "vault.db").execute("SELECT * FROM sqlite_master").fetchall()
    # SQLCipher with no key, a password, the words' own bits, or another vault's key.
    for given in (None, "the words", f"x'{key.hex() * 2}'", f"x'{vault.raw_key(b'1' * 16).hex()}'"):
        db = sqlcipher3.connect(str(copy / "vault.db"))
        if given:
            db.execute(f'PRAGMA key = "{given}"')
        with pytest.raises(sqlcipher3.DatabaseError, match="not a database"):
            db.execute("SELECT count(*) FROM sqlite_master").fetchone()
        db.close()
    other = vault.Vault(copy / "vault.db")
    assert other.locked and other.fingerprint() == vault.fingerprint(key)
    with pytest.raises(vault.VaultError, match="not this vault's"):
        other.unlock(" ".join(words.to_words(b"\x01" * 16)))
    with pytest.raises(vault.VaultError, match=texts.text("vault-locked")):
        other.action_key()
    # Only the words open it: the key is HKDF-SHA256 of their 128 bits, given raw (S18.3.1).
    db = sqlcipher3.connect(str(copy / "vault.db"))
    db.execute(f"PRAGMA key = \"x'{vault.raw_key(key).hex()}'\"")
    assert db.execute("SELECT connectionId, host FROM ConnectionCredential").fetchall() == [
        ("Conn_1", "ofx.cu.example")
    ]
    db.close()
    other.unlock(" ".join(words.to_words(key)))
    assert other.get("Conn_1") == {"username": "jane", "password": "hunter2-secret"}
    assert other.action_key() == action


def test_the_vault_key_is_hkdf_of_the_words_given_raw():
    # S18.3.1: HKDF-SHA256 of the words' 128 bits, labeled, and a fingerprint that is a hash.
    import hashlib

    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    key = bytes(range(16))
    want = HKDF(
        algorithm=hashes.SHA256(), length=32, salt=None, info=b"moolakata connector vault key"
    ).derive(key)
    assert vault.raw_key(key) == want and len(want) == 32
    fp = hashlib.sha256(b"moolakata connector vault" + key).hexdigest()[:16]
    assert vault.fingerprint(key) == fp


def test_the_vault_is_made_whole_with_its_own_mode_and_its_schema_numbered(tmp_path):
    """S18.2.1, S18.3.1: made under another name and moved into place, mode 0600, its
    migrations numbered in it; one made by an older connector is carried forward at its
    unlock, and one made by a newer connector is refused, unchanged."""
    import sqlcipher3

    key = bytes(range(16))
    v = vault.Vault(tmp_path / "vault.db")
    v.create(key)
    for name in ("vault.db", "vault.id"):
        assert oct((tmp_path / name).stat().st_mode & 0o777) == "0o600", name
    assert sorted(p.name for p in tmp_path.iterdir()) == ["vault.db", "vault.id"]
    with pytest.raises(vault.VaultError, match="already exists"):
        v.create()
    v.lock()

    def schema(n: int | None = None, sql: str = "") -> int:
        db = sqlcipher3.connect(str(tmp_path / "vault.db"), isolation_level=None)
        db.execute(f"PRAGMA key = \"x'{vault.raw_key(key).hex()}'\"")
        db.executescript(sql)
        if n is not None:
            db.execute(f"PRAGMA user_version = {n}")
        got = db.execute("PRAGMA user_version").fetchone()[0]
        db.close()
        return got

    assert schema() == len(vault.MIGRATIONS)
    # An older connector's: none of its migrations run yet.
    schema(0, "DROP TABLE ConnectionCredential; DROP TABLE PairingKey;")
    phrase = " ".join(words.to_words(key))
    v.unlock(phrase)
    assert schema() == len(vault.MIGRATIONS) and v.ids() == []
    v.put("Conn_1", {"a": "b"})
    v.lock()
    newer = len(vault.MIGRATIONS) + 1
    schema(newer)
    with pytest.raises(vault.VaultError, match="made by a newer connector") as e:
        v.unlock(phrase)
    assert e.value.kind == "newer" and v.locked and schema() == newer
    schema(len(vault.MIGRATIONS))
    v.unlock(phrase)
    assert v.get("Conn_1") == {"a": "b"}
    # A database left half made (its maker stopped) is made again, never opened.
    v.lock()
    (tmp_path / "vault.db").unlink()
    (tmp_path / "vault.db.new").write_bytes(b"left over")
    v.create(key)
    assert not (tmp_path / "vault.db.new").exists() and v.ids() == []


def test_a_change_to_the_vault_is_one_transaction_and_threads_take_turns(tmp_path):
    """S18.3.1: a change writes only its own rows, all or nothing; the loop, its page and the
    socket share the one open database."""
    import threading

    v = vault.Vault(tmp_path / "vault.db")
    v.create()
    v.put("Conn_1", {"a": "b"}, "h.example", at=5)
    with pytest.raises(TypeError):
        v.put("Conn_1", {"a": object()})
    assert v.get("Conn_1") == {"a": "b"} and v.sealed_at("Conn_1") == 5
    # Filed again without a time, the time the owner sealed them stays (S18.7.1).
    v.put("Conn_1", {"a": "c"}, "h.example")
    assert v.get("Conn_1") == {"a": "c"} and v.sealed_at("Conn_1") == 5
    v.put("Conn_1", {"a": "d"}, None, at=9)
    assert (v.host("Conn_1"), v.sealed_at("Conn_1")) == (None, 9)
    assert v.sealed_at("Conn_9") == 0 and v.get("Conn_9") is None
    v.keep_keys(b"s" * 32, b"a" * 32)
    v.keep_keys(b"", b"")
    assert v.sealing_key() is None and v.action_key() is None

    def file(n: int) -> None:
        for i in range(20):
            v.put(f"Conn_{n}_{i}", {"i": i})

    threads = [threading.Thread(target=file, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert len(v.ids()) == 81


def test_the_socket_takes_one_request_a_connection_and_answers_whatever_it_is(tmp_path):
    # S18.3.2: a socket left from the last run is replaced; a request that isn't one, or
    # that ends without its newline, still gets an answer.
    import socket as socket_mod

    from moolakata_connector.core import Core

    core = Core(tmp_path, transport=client.Transport(client.Egress()))
    path = tmp_path / "sock"
    path.write_text("left from the last run")
    sock.serve(core, path)
    assert oct(path.stat().st_mode & 0o777) == "0o600"

    def raw(data: bytes) -> dict:
        with socket_mod.socket(socket_mod.AF_UNIX, socket_mod.SOCK_STREAM) as c:
            c.connect(str(path))
            c.sendall(data)
            c.shutdown(socket_mod.SHUT_WR)
            return json.loads(c.makefile().readline())

    assert raw(b'{"command": "status"}')["locked"] is True, "no newline: the end is the end"
    assert raw(b"not json\n")["error"].startswith("JSONDecodeError: ")
    assert raw(b"[1, 2]\n") == {"error": "AttributeError: 'list' object has no attribute 'get'"}
    assert raw(b'{"command": "goes-to"}\n') == {"error": "KeyError: 'id'"}


def test_the_word_list_is_the_one_shipped_and_a_phrase_is_128_bits(tmp_path, monkeypatch):
    changed = tmp_path / "words.txt"
    changed.write_bytes(words.WORDS_FILE.read_bytes().replace(b"abandon", b"abandom"))
    monkeypatch.setattr(words, "WORDS_FILE", changed)
    words.wordlist.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="the shipped BIP39 word list has been changed"):
            words.wordlist()
    finally:
        monkeypatch.undo()
        words.wordlist.cache_clear()
    assert len(words.wordlist()) == 2048
    for key in (b"", b"\x00" * 15, b"\x00" * 17):
        with pytest.raises(ValueError, match="a phrase holds exactly 128 bits"):
            words.to_words(key)

"""The connector's rounds (requirements S18.3.2, S18.4, S18.5, S18.7, S18.8; protocol §1.2,
§3, §4): attaching after a restart to the server paired with and no other, the loop that never
dies on a bad round, what an answer adds and removes, a box that doesn't open, a lock that
lands mid-round, a driver's run that fails or asks for a sign-in, and the certificate keys a
pairing follows. Against a MoolaKata that signs its answers as the protocol says."""

import json
import logging
import re
import time
from urllib.parse import urlsplit

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from moolakata_connector import VERSION, client, keys, signing, texts
from moolakata_connector.core import FORGET, ConnectionState, Core
from moolakata_connector.drivers import Driver, File, Result

ADDRESS = "https://money.lan"


class MoolaKata(client.Transport):
    """MoolaKata's side of the wire: `hello` with its link key, and every other call answered
    by `answer(path, data)` with (status, body), signed back to that caller and that call
    (protocol §3.3). `cert` is the certificate key each answer comes over."""

    def __init__(self, answer=None, cert=None):
        super().__init__(client.Egress())
        self.link = Ed25519PrivateKey.generate()
        self.public = self.link.public_key().public_bytes_raw()
        self.fp = keys.fingerprint(self.public)
        self.answer = answer or (lambda path, data: (200, {}))
        self.hello = lambda: (200, {"key": keys.b64(self.public)})
        self.cert = cert
        self.ctype = "application/json"  # what every answer is sent as (protocol §1.4)
        self.version = VERSION  # the release each answer names (protocol §5)
        self.calls: list[tuple[str, object, bytes]] = []  # path, what it carried, its key
        self.hellos = 0

    def request(self, method, url, headers, body, pins=None):
        path = urlsplit(url).path
        if path.endswith("/hello"):
            self.hellos += 1
            status, out = self.hello()
            typed = {"content-type": self.ctype}
            return client.Answer(status, typed, json.dumps(out).encode(), self.cert)
        caller = keys.unb64(headers["MK-Conn-Key"])
        assert headers["MK-Version"] == VERSION, "every call names its release"
        json_body = headers["Content-Type"] == "application/json"
        self.calls.append((path, json.loads(body) if json_body else body, caller))
        status, out = self.answer(path, self.calls[-1][1])
        raw = json.dumps(out).encode()
        t = str(int(time.time()))
        signed = signing._lines(
            "MK-CONN-1-ANSWER",
            status,
            signing.body_hash(raw),
            t,
            headers["MK-Conn-Nonce"],
            keys.fingerprint(caller),
            headers["MK-Conn-Body-SHA256"],
        )
        sig = keys.b64(self.link.sign(signed))
        signed_by = {
            "MK-Conn-Time": t,
            "MK-Conn-Signature": sig,
            "Content-Type": self.ctype,
            "MK-Version": self.version,
        }
        return client.Answer(status, signed_by, raw, self.cert)

    def paths(self) -> list[str]:
        return [p for p, _, _ in self.calls]


def paired(data, moola, *, cert=None, drivers=None) -> tuple[Core, str]:
    """A connector paired with `moola` before a restart: unlocked, not yet attached."""
    data.mkdir(parents=True, exist_ok=True)
    sealing, sealing_public = keys.new_sealing_key()
    action, action_public = keys.new_action_key()
    pairing = keys.make(ADDRESS, moola.fp, action_public, sealing_public, cert)
    keys.save(data / "pairing.json", pairing)
    core = Core(data, transport=moola, drivers=drivers)
    phrase = " ".join(core.vault.create())
    core.vault.keep_keys(sealing, action)
    return core, phrase


def test_after_a_restart_it_attaches_to_the_server_paired_with_and_no_other(tmp_path):
    moola = MoolaKata(lambda path, data: (200, {"connections": []}))
    core, _ = paired(tmp_path, moola)
    core.lock()
    assert core.server is None, "nothing is called before the loop runs"
    core.tick()
    assert core.server is not None and moola.hellos == 1
    assert moola.calls == [("/connector/report", {"locked": True}, core.pairing.status_public)]
    core.tick()
    assert moola.hellos == 1, "attached once"
    # Restarted, and the address answers with another key: nothing is sent (S18.4.2).
    other = Ed25519PrivateKey.generate().public_key().public_bytes_raw()
    moola.hello = lambda: (200, {"key": keys.b64(other)})
    again = Core(tmp_path, transport=moola)
    with pytest.raises(client.ServerError) as e:
        again.tick()
    assert (e.value.code, str(e.value)) == ("fingerprint-mismatch", texts.text("server-key-other"))
    assert again.server is None and len(moola.calls) == 2
    # Something else at the address, or nothing there: waited for, never a reason to stop.
    moola.hello = lambda: (404, {"detail": "Not Found"})
    with pytest.raises(
        client.ServerError, match="does not answer as a server the connector pairs with"
    ):
        again.tick()

    def down():
        raise ConnectionRefusedError(111, "Connection refused")

    moola.hello = down
    with pytest.raises(client.ServerError) as e:
        again.tick()
    said = {"address": ADDRESS, "kind": "ConnectionRefusedError"}
    assert (e.value.code, str(e.value)) == ("server-unreachable", texts.text("server-silent", said))
    # Not paired at all: a round does nothing.
    lone = Core(tmp_path / "lone", transport=moola)
    lone.tick()
    assert lone.server is None and len(moola.calls) == 2 and lone.last_report is None


def test_the_loop_waits_longer_after_each_bad_round_and_never_dies(tmp_path, caplog):
    # S18.3.2: MoolaKata down or refusing is a state reported and retried, growing from 15
    # seconds to the report's 5 minutes, and the wait ends when a round goes through.
    outcomes = [
        (503, {"code": "locked"}),  # signed, MoolaKata locked
        (500, {"code": "server-error", "message": "it failed there"}),
        (500, {"code": "server-error", "message": "it failed there"}),
        (200, {"connections": []}),
    ]
    core = None
    seen = []

    def answer(path, data):
        seen.append((core.retry, core.next_wait(), core.status()["lastError"]))
        if len(seen) == len(outcomes):
            core.stop()
        core._wake.set()  # the wait ends at once: what is waited for is the next round
        return outcomes[len(seen) - 1]

    moola = MoolaKata(answer)
    core, _ = paired(tmp_path, moola)
    caplog.set_level(logging.WARNING, logger="connector")
    core.run_forever()
    assert [s[:2] for s in seen] == [(0, 300), (15, 15), (30, 30), (60, 60)]
    assert seen[1][2] == "ServerError: " + texts.text("server-refused", {"status": 503})
    assert seen[2][2] == "ServerError: it failed there"
    assert core.retry == 0 and core.last_error is None and core.next_wait() == 300
    assert (
        "report failed, trying again in 15s: " + texts.text("server-refused", {"status": 503})
        in caplog.text
    )
    st = core.status()
    assert st["reachable"] and st["retryIn"] is None and st["lastReport"]


@pytest.mark.parametrize(("theirs", "newer"), [("0.0.1", "connector"), ("99.0.0-dev", "server")])
def test_moolakata_of_another_release_is_answered_no_further(tmp_path, theirs, newer):
    """S18.4.3, protocol §5: the connector speaks only to its own release: a signed answer
    naming another, a refusal of its own call included, is refused naming both and which to
    update, the pairing kept; a `-dev` build is its version's."""
    moola = MoolaKata()
    core, _ = paired(tmp_path, moola)
    moola.version = theirs
    with pytest.raises(client.ServerError) as e:
        core.tick()
    said = {"server": theirs, "connector": VERSION, "newer": newer}
    assert (e.value.code, e.value.message) == (
        "version-other",
        texts.text("server-version-other", said),
    )
    assert core.pairing is not None
    moola.version = VERSION.removesuffix("-dev") + "-dev"
    core.tick()


def test_a_signed_refusal_other_than_not_paired_keeps_the_pairing(tmp_path):
    moola = MoolaKata(lambda path, data: (403, {"code": "key-refused", "message": "no"}))
    core, _ = paired(tmp_path, moola)
    core.vault.put("Conn_1", {"password": "pw"}, "ofx.cu.example")
    with pytest.raises(client.ServerError) as e:
        core.tick()
    assert (e.value.code, e.value.status) == ("key-refused", 403)
    assert core.pairing is not None and core.vault.ids() == ["Conn_1"]
    assert (tmp_path / "pairing.json").exists()


def test_a_pairing_whose_vault_lost_its_action_key_reports_nothing_and_says_pair_again(tmp_path):
    # The vault made again beside an old pairing: its keys aren't in it (S18.4.5).
    moola = MoolaKata()
    core, _ = paired(tmp_path, moola)
    core.vault.path.unlink()
    core.vault.create()
    with pytest.raises(Exception, match=re.escape(texts.text("pairing-no-action-key"))):
        core.tick()
    assert moola.calls == []


def test_what_an_answer_adds_changes_and_removes(tmp_path):
    # S18.5, S18.6.4: each live Connection with its settings and accounts; a removed one's
    # credentials deleted; one no longer listed forgotten.
    live = [
        {
            "id": "Conn_1",
            "driver": "ofx-direct",
            "label": "CU",
            "settings": {"url": "https://ofx.cu.example/ofx"},
            "accounts": [{"id": "Acct_1", "syncAccount": "Checking ••4417", "formats": ["ofx"]}],
        },
        {"id": "Conn_2", "driver": "unknown-driver", "label": "Later", "settings": {}},
    ]
    answers = {"connections": live, "removed": [], "confirmed": False}
    moola = MoolaKata(lambda path, data: (200, answers))
    core, _ = paired(tmp_path, moola, drivers={"other": Driver()})
    core.tick()
    one = core.connections["Conn_1"]
    assert (one.driver, one.label, one.settings) == ("ofx-direct", "CU", live[0]["settings"])
    assert [(a.id, a.last4, a.formats) for a in one.accounts] == [("Acct_1", "4417", ["ofx"])]
    assert core.connections["Conn_2"].accounts == [] and core.confirmed is False
    # A driver this connector doesn't have is never run, and says nothing new.
    assert core.connections["Conn_2"].state == "new" and core.connections["Conn_2"].last_run is None
    # Renamed, with no settings sent: the label follows, the settings are kept.
    live[0] = {**live[0], "label": "Credit union", "settings": None, "accounts": None}
    core.vault.put("Conn_2", {"password": "pw"})
    core.vault.put("Conn_3", {"password": "pw"})
    core.connections["Conn_4"] = ConnectionState("Conn_4", "other", "Gone", {}, [])
    answers.update(connections=[live[0]], removed=["Conn_2"], confirmed=True)
    core.tick()
    assert set(core.connections) == {"Conn_1"} and core.confirmed is True
    assert one.label == "Credit union" and one.settings == {"url": "https://ofx.cu.example/ofx"}
    assert one.accounts == []
    assert core.vault.ids() == ["Conn_3"], "the removed one's credentials are deleted"
    assert [p for p in moola.paths()] == ["/connector/report"] * 2


def test_a_lock_that_lands_mid_round_collects_runs_and_posts_nothing(tmp_path):
    # The vault locked from its page or the host while the report is out: the answer's box
    # waits, no run starts, and a file fetched before waits for the next unlock (S18.4.5).
    from test_core import _seal

    ran = []

    class Fetching(Driver):
        name, needs, hosts = "fetching", ("token",), ()

        def run(self, settings, credentials, accounts, http):
            ran.append(credentials)
            return Result("ok", "connection.statements", {"n": 1})

    core = None
    answer_with = {}

    def answer(path, data):
        core.lock()
        return 200, answer_with

    moola = MoolaKata(answer)
    core, phrase = paired(tmp_path, moola, drivers={"fetching": Fetching()})
    core.vault.put("Conn_1", {"token": "t"})
    public = keys.unb64(keys.b64(core.pairing.sealing_public))
    box = _seal(
        json.dumps({"credentials": {"token": "new"}, "sealedAt": 5}).encode(), public, "Conn_1"
    )
    answer_with.update(
        connections=[
            {
                "id": "Conn_1",
                "driver": "fetching",
                "label": "One",
                "settings": {},
                "sealed": {"ciphertext": box, "sealedAt": "2026-11-28T10:00:00+00:00"},
            }
        ],
        removed=["Conn_9"],
    )
    c = core.connections["Conn_1"] = ConnectionState("Conn_1", "fetching", "One", {}, [], "ok")
    c.backlog = [File("Acct_1", "old.ofx", b"OFX", "ofx")]
    core.tick()
    assert core.vault.locked and ran == []
    assert [f.name for f in c.backlog] == ["old.ofx"]
    said = {"n": 1, "why": "unposted", "kind": "VaultError", "said": texts.text("vault-locked")}
    assert (c.message_code, c.message_values) == ("connection.files-waiting", said)
    assert moola.paths() == ["/connector/report"], "nothing taken, posted or reported after"
    core.unlock(phrase)
    assert core.vault.get("Conn_1") == {"token": "t"}, "the box waits for an unlocked report"


def test_an_answer_not_sent_as_json_is_refused_as_not_moolakatas(tmp_path):
    """Protocol §1.4: MoolaKata's answers are `application/json`, its parameters and case
    aside; one of any other type, or of none, is no answer of MoolaKata's: a hello, or a
    signed answer, whatever its body reads as."""
    moola = MoolaKata(lambda path, data: (200, {"connections": []}))
    core, _ = paired(tmp_path, moola)
    server = client.Server(core.pairing, moola, moola.public)
    key = Ed25519PrivateKey.generate()
    for ctype in ("application/json", "Application/JSON; charset=utf-8"):
        moola.ctype = ctype
        assert client.hello(moola, ADDRESS)["key"] == keys.b64(moola.public)
        assert server.call("/connector/report", {}, key=key) == {"connections": []}
    for ctype in ("text/html", "application/problem+json", ""):
        moola.ctype = ctype
        with pytest.raises(client.ServerError) as e:
            client.hello(moola, ADDRESS)
        assert (e.value.code, str(e.value)) == (
            "server-not-moolakata",
            texts.text("server-not-ours", {"address": ADDRESS}),
        )
        with pytest.raises(client.ServerError) as e:
            server.call("/connector/report", {}, key=key)
        assert (e.value.code, str(e.value), e.value.status) == (
            "server-not-moolakata",
            texts.text("server-not-json", {"address": ADDRESS}),
            200,
        )


def test_a_box_that_doesnt_open_here_is_named_and_files_nothing(tmp_path):
    # S18.7.1: sealed to another connector's key, cut short, or not a credential at all.
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    from test_core import _seal

    moola = MoolaKata()
    core, _ = paired(tmp_path, moola)
    core.server = client.Server(core.pairing, moola, moola.public)
    c = ConnectionState("Conn_1", "schwab", "Schwab", {}, [])
    other = X25519PrivateKey.generate().public_key().public_bytes_raw()
    mine = core.pairing.sealing_public
    for box in (
        _seal(b'{"credentials": {}, "sealedAt": 1}', other, "Conn_1"),
        _seal(b'{"credentials": {}, "sealedAt": 1}', mine, "Conn_2"),
        keys.b64(b"short"),
        _seal(b'["a", "list"]', mine, "Conn_1"),
        _seal(b"not json", mine, "Conn_1"),
    ):
        c.state = None
        c.report(None)
        core._collect(c, box, "t")
        assert (c.state, c.message_code) == ("failing", "connection.box-connector-other")
    assert core.vault.ids() == [] and moola.calls == []


def test_a_run_that_fails_asks_for_a_sign_in_or_keeps_new_credentials(tmp_path, caplog):
    # S18.5, S18.7.1: a driver that raises is failing with the reason; one with no
    # credentials yet reports where its owner signs in, once per address; a run that
    # refreshed a token keeps it, bound to the host held.
    told = []

    class Asking(Driver):
        name, needs, hosts = "asking", ("token",), ("bank.example",)
        outcome = None

        def sign_in(self, settings):
            return settings.get("signIn")

        def run(self, settings, credentials, accounts, http):
            if isinstance(self.outcome, Exception):
                raise self.outcome
            return self.outcome

    def answer(path, data):
        told.append((path, data))
        if path.endswith("/sign-in") and len(told) == 1:
            return 503, {"code": "locked"}
        return 200, {}

    asking = Asking()
    moola = MoolaKata(answer)
    core, _ = paired(tmp_path, moola, drivers={"asking": asking})
    core.server = client.Server(core.pairing, moola, moola.public)
    c = ConnectionState("Conn_1", "asking", "Bank", {"signIn": "https://bank.example/s"}, [])
    caplog.set_level(logging.WARNING, logger="connector")
    core._run(c)
    assert (c.state, c.message_code, c.sign_in) == (
        "new",
        "connection.credentials-waited",
        "https://bank.example/s",
    )
    assert "The server was not told of a sign-in; the report carries it" in caplog.text
    core._run(c)
    assert len(told) == 1, "the same address is not told twice"
    # No sign-in address either: just waiting.
    quiet = ConnectionState("Conn_2", "asking", "Bank", {}, [])
    core._run(quiet)
    assert (quiet.state, quiet.sign_in) == ("new", None) and len(told) == 1
    core.vault.put("Conn_1", {"token": "t"})
    asking.outcome = KeyError("accounts")
    core._run(c)
    said = {"kind": "KeyError", "why": "'accounts'"}
    assert (c.state, c.message_code, c.message_values) == (
        "failing",
        "connection.driver-failed",
        said,
    )
    asking.outcome = Result("ok", "connection.statements", {"n": 1}, credentials={"token": "fresh"})
    core._run(c)
    assert c.state == "ok" and core.vault.get("Conn_1") == {"token": "fresh"}
    assert core.vault.host("Conn_1") is None and c.sign_in is None


def test_unpair_and_reset_reach_moolakata_after_a_restart_or_say_they_couldnt(tmp_path, caplog):
    # S18.4.4, S18.3.4: told with the right key, attaching first when the loop hasn't yet; a
    # MoolaKata out of reach is logged, and the connector's side is done all the same.
    moola = MoolaKata()
    core, phrase = paired(tmp_path / "a", moola)
    core.vault.put("Conn_1", {"password": "pw"}, "ofx.cu.example")
    status_key = core.pairing.status_public
    assert core.unpair() is True
    assert moola.calls[-1][0] == "/connector/unpaired" and moola.hellos == 1
    assert moola.calls[-1][2] != status_key, "unlocked: the action key's"
    assert core.vault.ids() == [] and core.pairing is None

    core, phrase = paired(tmp_path / "b", moola)
    status_key = core.pairing.status_public
    _, told = core.reset(phrase)
    assert told and moola.calls[-1][2] == status_key and moola.hellos == 2

    def down():
        raise ConnectionRefusedError(111, "Connection refused")

    moola.hello = down
    caplog.set_level(logging.WARNING, logger="connector")
    core, phrase = paired(tmp_path / "c", moola)
    assert core.unpair() is True and core.pairing is None
    assert "the server was not told of the unpairing: [Errno 111] Connection refused" in caplog.text
    core, phrase = paired(tmp_path / "d", moola)
    _, told = core.reset(phrase)
    assert not told and core.pairing is None
    assert "The server was not told of the reset: [Errno 111] Connection refused" in caplog.text
    # Paired, but its vault gone from the volume: nothing to mark for the next unlock.
    core, _ = paired(tmp_path / "e", moola)
    core.vault.path.unlink()
    core.lock()
    assert core.unpair() is False and not (tmp_path / "e" / FORGET).exists()


def test_pairing_again_replaces_the_credentials_held_for_the_server_before(tmp_path):
    moola = MoolaKata()
    code = "mkp1." + keys.b64(json.dumps({"a": ADDRESS, "f": moola.fp, "c": "s"}).encode())

    def answer(path, data):
        if path.endswith("/pair"):
            fp = keys.fingerprint(moola.calls[-1][2])
            return 200, {"connectorFingerprint": fp}
        return 200, {}

    moola.answer = answer
    core = Core(tmp_path, transport=moola)
    core.vault.create()
    core.vault.put("Conn_1", {"password": "pw"}, "ofx.cu.example")
    core.connections["Conn_1"] = ConnectionState("Conn_1", "ofx-direct", "CU", {}, [])
    shown = core.pair(code)
    assert shown == keys.short(core.pairing.fingerprint)
    assert core.vault.ids() == [] and core.connections == {}
    assert core.vault.action_key() and core.vault.sealing_key()
    # The pairing call answered with a bad signature: refused in the pairing's words.
    moola.answer = lambda path, data: (200, {})
    real = moola.link
    moola.link = Ed25519PrivateKey.generate()
    held = (tmp_path / "pairing.json").read_bytes()
    with pytest.raises(client.ServerError) as e:
        core.pair(code)
    assert e.value.code == "bad-signature"
    assert (tmp_path / "pairing.json").read_bytes() == held, "the working pairing is kept"
    moola.link = real


def test_the_pairing_follows_the_certificate_keys_moolakata_announces(tmp_path):
    # Protocol §1.2: a pinned certificate of MoolaKata's own; the next key announced in a
    # signed answer is pinned beside it, and once in use replaces it.
    answered = {}
    moola = MoolaKata(lambda path, data: (200, answered), cert="a" * 64)
    core, _ = paired(tmp_path, moola, cert="a" * 64)
    assert core.pairing.pins() == frozenset({"a" * 64})
    core.tick()
    assert core.pairing.cert_next is None, "no announcement, nothing changes"
    answered["certificate"] = "b" * 64
    core.tick()
    saved = keys.load(tmp_path / "pairing.json")
    assert (saved.cert, saved.cert_next) == ("a" * 64, "b" * 64)
    assert core.pairing.pins() == frozenset({"a" * 64, "b" * 64})
    core.tick()
    assert keys.load(tmp_path / "pairing.json").cert_next == "b" * 64, "announced once"
    moola.cert = "b" * 64
    core.tick()
    saved = keys.load(tmp_path / "pairing.json")
    assert (saved.cert, saved.cert_next) == ("b" * 64, None)
    assert core.pairing.pins() == frozenset({"b" * 64})
    # A certificate announced after the pairing went (the answer outran an unpair): kept
    # nowhere.
    core.pairing = None
    core._certificate("c" * 64, None)
    assert keys.load(tmp_path / "pairing.json").cert == "b" * 64
    # A public certificate pins nothing, whatever an answer announces.
    plain = MoolaKata(lambda path, data: (200, {"certificate": "d" * 64}))
    core, _ = paired(tmp_path / "public", plain)
    core.tick()
    assert keys.load(tmp_path / "public" / "pairing.json").cert is None

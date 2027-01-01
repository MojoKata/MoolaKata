"""Courier's core (requirements S19.4, S19.5, S19.6, S19.8; docs/courier/protocol.md): its
pairing from a code and the server's HMAC, the signed calls' checks, the store opened only with
the server's key, credentials filed bound to their host, each job's last call, and Unpair."""

import json
import os

import pytest
from calling import Server, b64, seal
from moolakata_courier import VERSION, keys, texts
from moolakata_courier.calls import CALLS, Call, register
from moolakata_courier.core import SEALING_LABEL, Courier


def test_hello_says_only_what_signing_the_pairing_needs(courier):
    status, headers, body = courier.handle("GET", "/courier/hello", {}, b"", "10.0.0.2")
    hello = json.loads(body)
    assert status == 200 and hello["state"] == "unpaired" and hello["key"] is None
    assert hello["version"] == headers["MK-Version"] == VERSION
    server = Server()
    shown = courier.pair(server.code)
    hello = json.loads(courier.handle("GET", "/courier/hello", {}, b"", "")[2])
    assert (
        hello["state"] == "waiting"
        and keys.short(keys.fingerprint(keys.unb64(hello["key"]))) == shown
    )
    assert set(hello) == {"version", "state", "key"}


def test_pairing_takes_the_codes_server_and_its_hmac_and_answers_under_it(courier):
    """S19.5.2: the key must hash to the code's fingerprint and the HMAC check under its secret;
    the answer is signed by the Courier key and carries an HMAC of the same secret."""
    server, stranger = Server(), Server()
    courier.pair(server.code)
    assert (courier.data / "pairing.json").stat().st_mode & 0o777 == 0o600
    status, out, _ = stranger.call(courier, "pair", {}, with_code=True)
    assert (status, out["code"]) == (403, "code-server-other")
    status, out, _ = server.call(courier, "pair", {})  # no HMAC
    assert (status, out["code"]) == (403, "code-secret-missing")
    status, out, headers = server.call(courier, "pair", {"version": "0.2.0"}, with_code=True)
    assert status == 200 and out["key"] == keys.b64(courier.pairing.public)
    assert out["certificate"] == courier.pairing.certificate and len(out["certificate"]) == 64
    # Its HMAC, which the server checks (test_end_to_end.py).
    assert len(headers["MK-Courier-Code"]) == 64
    assert courier.state() == "paired" and courier.pairing.server == server.public
    # An answer the server lost is answered again, until its first unlock.
    assert server.call(courier, "pair", {}, with_code=True)[0] == 200
    assert courier.pair(server.code)  # pairing again starts over
    assert courier.state() == "waiting"


def test_a_pairing_code_must_be_whole():
    assert keys.decode_code("mkc1.!!") is None
    assert keys.decode_code("mkl1.e30") is None
    assert keys.decode_code("mkc1." + b64(b'{"f": "ab", "c": "x"}')) is None
    assert keys.decode_code("mkc1." + b64(b"[1]")) is None
    good = Server().code
    assert keys.decode_code(" ".join([good[:10], good[10:]])) is not None


def test_a_code_the_server_left_in_the_shared_folder_is_taken_once(courier, tmp_path, caplog):
    """S19.5.2: the server beside it leaves a code in the folder they share; Courier takes it
    as its page would, once, and a new one replaces the pairing; one already taken, or text
    that is no code, is passed over, said once."""
    shared = tmp_path / "shared"
    assert courier.look(None) is False and courier.look(shared) is False
    shared.mkdir()
    assert courier.look(shared) is False  # nothing left there
    server = Server()
    (shared / "code").write_text(server.code + "\n")
    assert courier.look(shared) is True and courier.state() == "waiting"
    assert courier.look(shared) is False, "taken once"
    assert server.call(courier, "pair", {}, with_code=True)[0] == 200
    server.call(courier, "unlock", {"key": b64(os.urandom(32)), "make": True})
    # The first unlock drops the code; the same one in the folder is still passed over.
    assert courier.pairing.code is None and courier.look(shared) is False
    assert courier.state() == "paired"
    # Restarted, it reads its pairing back, and still knows the code it took.
    again = Courier(courier.data, guard=courier.guard)
    assert again.look(shared) is False and again.state() == "paired"
    # A new code there replaces the pairing, as the server's Pair asks.
    other = Server()
    (shared / "code").write_text(other.code)
    assert courier.look(shared) is True and courier.state() == "waiting"
    assert not courier.store.path.exists()
    (shared / "code").write_text("not a code")
    with caplog.at_level("WARNING"):
        assert courier.look(shared) is False and courier.look(shared) is False
    assert caplog.text.count("holds no pairing code") == 1
    (shared / "code").write_bytes(b"\xff\xfe")
    assert courier.look(shared) is False
    (shared / "code").write_text("  \n")
    assert courier.look(shared) is False


def test_pair_refuses_text_that_is_no_code(courier):
    with pytest.raises(ValueError, match=r"^code-invalid$"):
        courier.pair("hello")


def test_after_the_pairing_only_the_paired_servers_calls_are_taken(courier):
    server, stranger = Server(), Server()
    json_only = {"content-type": "application/json"}
    status, _, body = courier.handle("POST", "/courier/status", json_only, b"{}", "")
    assert (status, json.loads(body)["code"]) == (403, "not-paired")
    server.paired(courier)
    assert stranger.call(courier, "status")[1]["code"] == "paired-elsewhere"
    status, out, headers = server.call(courier, "status")
    assert status == 200 and out["locked"] is False and out["storeMade"] is True
    assert "MK-Courier-Signature" in headers
    # The server's address is never one a job reaches (S19.3.4).
    from moolakata_courier import egress

    with pytest.raises(egress.Refused, match="server's or Courier's own"):
        courier.guard.check("10.0.0.2", frozenset({"10.0.0.2"}), frozenset({"10.0.0.2"}))


def test_every_check_of_a_signed_call(courier):
    server = Server()
    server.paired(courier)
    path, body = "/courier/status", b"{}"
    h = server.headers(courier, path, body)

    def answer(headers, p=path, b=body, method="POST"):
        status, _, out = courier.handle(method, p, headers, b, "")
        return status, json.loads(out).get("code")

    assert answer({**h, "mk-courier-signature": "AAAA"}) == (403, "bad-signature")
    assert answer({k: v for k, v in h.items() if k != "mk-courier-key"}) == (403, "unsigned")
    assert answer({**h, "mk-courier-nonce": "x"}) == (403, "unsigned")
    old = server.headers(courier, path, body, t=1_000_000)
    assert answer(old) == (403, "clock-skew")
    assert answer(h, b=b'{"x":1}') == (403, "bad-signature")
    assert answer(h)[0] == 200
    assert answer(h) == (403, "replayed")
    assert answer(server.headers(courier, path, body, version=None)) == (
        426,
        "call-version-unnamed",
    )
    v1 = "/courier/" + "v1/status"  # a path of the numbered protocols before it: no call
    assert answer(server.headers(courier, v1, body), p=v1) == (404, "call-unknown")
    plain = {**server.headers(courier, path, body), "content-type": "text/plain"}
    assert answer(plain) == (415, "type-unsupported")
    assert answer(server.headers(courier, path, body), method="GET") == (404, "not-found")
    assert answer({}, p="/elsewhere") == (404, "not-found")
    nope = "/courier/nothing"
    assert answer(server.headers(courier, nope, body), p=nope) == (404, "call-unknown")
    arr = b"[1]"
    assert answer(server.headers(courier, path, arr), b=arr) == (403, "call-not-object")
    bad = b"{"
    assert answer(server.headers(courier, path, bad), b=bad) == (403, "call-not-object")
    status, _out, _ = server.call(courier, "status")
    assert status == 200


@pytest.mark.parametrize(
    ("server_version", "newer"),
    [("0.1.9", "courier"), ("0.10.0", "server"), ("1.0.0-dev", "server")],
)
def test_a_server_of_another_release_is_refused_naming_both(courier, server_version, newer):
    """courier/protocol.md §6, S19.5.4: Courier speaks only to its own release: a call naming
    another is refused, signed, naming both and which to update; a `-dev` build is its
    version's, so it is taken."""
    server = Server()
    server.paired(courier)
    status, out, _ = server.call(courier, "status", version=server_version)
    assert (status, out["code"], out["version"]) == (426, "version-other", VERSION)
    said = {"server": server_version, "courier": VERSION, "newer": newer}
    assert (out["values"], out["message"]) == (said, texts.text("version-other", said))
    assert server.call(courier, "status", version=f"{VERSION}-dev")[0] == 200


def test_the_store_opens_only_with_its_key_and_a_wrong_one_is_said(courier):
    """S19.4.2, S19.4.3: locked at every start; the key made at the confirmation opens the store,
    and a key that opens none is answered `store-key-wrong`, Courier staying locked."""
    server = Server()
    key = server.paired(courier)
    courier.lock()
    status, out, _ = server.call(courier, "credential", {"setting": "smtpPassword"})
    assert (status, out["code"]) == (423, "locked")
    status, out, _ = server.call(courier, "unlock", {"key": b64(os.urandom(32))})
    assert (status, out["code"]) == (403, "store-key-wrong")
    assert server.call(courier, "status")[1]["wrongKey"] is True
    status, out, _ = server.call(courier, "unlock", {"key": "!!"})
    assert out["code"] == "store-key-wrong"
    status, out, _ = server.call(courier, "unlock", {"key": b64(key)})
    assert status == 200 and out["locked"] is False
    sealing = keys.unb64(out["sealingKey"])
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    Ed25519PublicKey.from_public_bytes(courier.pairing.public).verify(
        keys.unb64(out["sealingSignature"]), SEALING_LABEL + sealing
    )
    assert courier.status()["wrongKey"] is False
    # The key handed again while open (the server's next status call): the store opens anew,
    # its sealing key the same.
    status, again, _ = server.call(courier, "unlock", {"key": b64(key)})
    assert status == 200 and again["sealingKey"] == out["sealingKey"]
    assert courier.store.credential("smtpPassword") is None  # the new connection reads
    # A volume whose store is gone opens nothing unless the call makes it.
    courier.store.delete()
    status, out, _ = server.call(courier, "unlock", {"key": b64(key)})
    assert (status, out["code"]) == (403, "store-missing")
    # A new Courier process starts locked, its pairing read back from the volume.
    again = Courier(courier.data)
    assert again.status()["locked"] is True and again.state() == "paired"


@pytest.mark.parametrize(
    "sealed, sent, filed",
    [
        ("2026-12-27T21:00:00Z", "2026-12-27T21:00:00+00:00", True),
        ("2026-12-27T15:00:00-06:00", "2026-12-27T21:00:00+00:00", True),
        ("2026-12-27T21:00:00.000+00:00", "2026-12-27T21:00:00+00:00", True),
        ("2026-12-27T21:00:00", "2026-12-27T21:00:00+00:00", True),  # no offset: UTC
        ("2026-12-27T21:00:01Z", "2026-12-27T21:00:00+00:00", False),
        ("then", "2026-12-27T21:00:00+00:00", False),
    ],
)
def test_a_boxs_time_is_the_calls_as_a_moment_whatever_form_each_writes(
    courier, sealed, sent, filed
):
    """S19.6.2: the browser seals the time as it writes it and the server sends it back as it
    keeps it; the same moment in two forms is the same box, another moment is not."""
    server = Server()
    server.paired(courier)
    sealing = courier.store.sealing().public_key().public_bytes_raw()
    box = seal(sealing, "smtpPassword", "smtp.fastmail.com", "pw", sealed)
    status, out, _ = server.call(
        courier, "credential", {"setting": "smtpPassword", "box": box, "sealedAt": sent}
    )
    if filed:
        assert status == 200 and out["sealedAt"] == sent, out
        assert courier.store.credential("smtpPassword").sealed_at == sent
    else:
        assert out["code"] == "credential-other"


def test_credentials_are_filed_bound_to_their_host_and_never_answered(courier):
    """S19.6.2, S19.6.3: a box opened with the sealing key, filed with its host; one older than
    the credential held is refused, one sealed for another Courier does not open."""
    server = Server()
    server.paired(courier)
    out = server.call(courier, "unlock", {"key": "x"})[1]
    assert out["code"] == "store-key-wrong"
    sealing = courier.store.sealing().public_key().public_bytes_raw()
    at = "2026-12-27T21:00:00+00:00"
    box = seal(sealing, "smtpPassword", "SMTP.fastmail.com", "hunter22", at)
    status, out, _ = server.call(
        courier,
        "credential",
        {"setting": "smtpPassword", "box": box, "sealedAt": at, "by": "User_x"},
    )
    assert status == 200 and out == {
        "setting": "smtpPassword", "host": "smtp.fastmail.com", "sealedAt": at, "filed": True,
    }  # fmt: skip
    held = courier.store.credential("smtpPassword")
    assert (held.host, held.value, held.set_by) == ("smtp.fastmail.com", "hunter22", "User_x")
    assert "hunter22" not in json.dumps(server.call(courier, "status")[1])
    older = "2026-12-26T21:00:00+00:00"
    box = seal(sealing, "smtpPassword", "smtp.fastmail.com", "old", older)
    out = server.call(
        courier, "credential", {"setting": "smtpPassword", "box": box, "sealedAt": older}
    )[1]
    assert out["code"] == "credential-older"
    # Sealed for another setting, another Courier, or not holding what it is sent as.
    box = seal(sealing, "bitcoinPassword", "node.lan", "pw", at)
    out = server.call(
        courier, "credential", {"setting": "smtpPassword", "box": box, "sealedAt": at}
    )[1]
    assert out["code"] == "box-unopened"
    other = seal(os.urandom(32), "smtpPassword", "smtp.fastmail.com", "pw", at)
    out = server.call(
        courier, "credential", {"setting": "smtpPassword", "box": other, "sealedAt": at}
    )[1]
    assert out["code"] == "box-unopened"
    later = "2026-12-28T21:00:00+00:00"
    box = seal(sealing, "smtpPassword", "smtp.fastmail.com", "pw", later)
    out = server.call(
        courier, "credential", {"setting": "smtpPassword", "box": box, "sealedAt": at}
    )[1]
    assert out["code"] == "credential-other"
    for bad in ({"setting": "x y"}, {"setting": "smtpPassword", "box": 3, "sealedAt": at},
                {"setting": "smtpPassword", "box": "abc", "sealedAt": "then"},
                {"setting": "smtpPassword", "box": "abc", "sealedAt": 1766869200},
                {"setting": "smtpPassword", "box": "abc"}):  # fmt: skip
        code = "credential-unnamed" if bad["setting"] == "x y" else "credential-unsealed"
        assert server.call(courier, "credential", bad)[1]["code"] == code
    # A box that opens but holds an empty value is no credential.
    box = seal(sealing, "smtpPassword", "smtp.fastmail.com", "", at)
    out = server.call(
        courier, "credential", {"setting": "smtpPassword", "box": box, "sealedAt": at}
    )[1]
    assert out["code"] == "box-unopened"
    out = server.call(
        courier, "credential", {"setting": "smtpPassword", "box": "abcd", "sealedAt": at}
    )[1]
    assert out["code"] == "box-unopened"
    # A host changed in Settings clears the credential (S19.6.3).
    out = server.call(courier, "credential", {"setting": "smtpPassword", "forget": True})[1]
    assert out == {"setting": "smtpPassword", "forgotten": True}
    assert courier.store.credential("smtpPassword") is None


@pytest.mark.parametrize(
    ("value", "code"),
    [
        ("k" * 7, "price-key-invalid"),
        ("k" * 8, None),
        ("k" * 200, None),
        ("k" * 201, "price-key-invalid"),
        ("k-123 456", "price-key-invalid"),
        ("k-123\n456", "price-key-invalid"),
        ("k-1234\u20035", "price-key-invalid"),  # an em space
    ],
)
def test_a_price_sources_key_is_checked_for_a_keys_shape_when_its_box_is_opened(
    courier, value, code
):
    """S4.2.3, S19.6.2: a key as a source gives one, 8 to 200 characters with no space of any
    kind, the browser's rule, checked again where the box opens; any other setting's value is
    not held to it."""
    server = Server()
    server.paired(courier)
    sealing = courier.store.sealing().public_key().public_bytes_raw()
    at = "2026-12-27T21:00:00+00:00"
    for setting, held_to_it in (("priceKey:tiingo", True), ("smtpPassword", False)):
        box = seal(sealing, setting, "api.tiingo.com", value, at)
        status, out, _ = server.call(
            courier, "credential", {"setting": setting, "box": box, "sealedAt": at}
        )
        if code and held_to_it:
            assert (status, out["code"]) == (403, code), out
            assert (out["code"], out["values"]) == ("price-key-invalid", {})
            # In the words of the browser's own check of a key (S4.2.3).
            assert out["message"] == texts.text("price-key-invalid")
            assert courier.store.credential(setting) is None
        else:
            assert status == 200 and courier.store.credential(setting).value == value


def test_a_jobs_last_call_and_outcome_are_in_the_status(courier):
    """S19.8: each job's last call and outcome; nothing it carried."""
    from moolakata_courier.signing import Refused

    def run(c, call):
        if call.get("fail") == "refuse":
            raise Refused("locked")
        if call.get("fail") == "raise":
            raise RuntimeError("secret-ish detail")
        return {"echo": call.get("say")}

    register(Call("echo", run, job=True, hosts=lambda call: frozenset()))
    try:
        server = Server()
        server.paired(courier)
        assert server.call(courier, "echo", {"say": "hi"})[1] == {"echo": "hi"}
        assert courier.last["echo"]["outcome"] == "ok"
        assert server.call(courier, "echo", {"fail": "refuse"})[1]["code"] == "locked"
        assert server.call(courier, "status")[1]["jobs"]["echo"]["outcome"] == "locked"
        status, out, _ = server.call(courier, "echo", {"fail": "raise"})
        assert (status, out["code"]) == (500, "call-failed") and "secret" not in out["message"]
        assert courier.status()["jobs"]["echo"]["outcome"] == "failed"
        courier.lock()
        assert server.call(courier, "echo", {})[1]["code"] == "locked"
    finally:
        CALLS.pop("echo")


def test_the_registry_refuses_a_second_call_of_a_name_and_a_job_without_hosts():
    with pytest.raises(ValueError, match="already"):
        register(Call("status", lambda c, b: {}))
    with pytest.raises(ValueError, match="already"):
        register(Call("pair", lambda c, b: {}))
    with pytest.raises(ValueError, match="names no hosts"):
        register(Call("loose", lambda c, b: {}, job=True))
    assert "loose" not in CALLS


def test_unpair_answers_then_deletes_the_store_keys_and_pairing(courier):
    server = Server()
    server.paired(courier)
    assert courier.store.path.exists() and (courier.tls / "cert.pem").exists()
    status, out, headers = server.call(courier, "unpair")
    assert status == 200 and out == {"unpaired": True} and "MK-Courier-Signature" in headers
    assert courier.state() == "unpaired" and not courier.store.path.exists()
    # The certificate its page is served with stays (S19.5.5).
    assert (courier.tls / "cert.pem").exists() and not (courier.data / "pairing.json").exists()
    assert courier.unpair() is False
    # The pairing call with nothing waiting.
    courier.pair(server.code)
    server.call(courier, "pair", {}, with_code=True)
    server.call(courier, "unlock", {"key": b64(os.urandom(32)), "make": True})
    assert server.call(courier, "pair", {}, with_code=True)[1]["code"] == "code-used"


def test_the_status_on_the_host_names_the_fingerprints_and_state(courier):
    server = Server()
    assert courier.status()["state"] == "unpaired" and courier.status()["fingerprint"] is None
    shown = courier.pair(server.code)
    st = courier.status()
    assert st["fingerprint"] == shown and st["server"] is None and st["state"] == "waiting"
    server.call(courier, "pair", {}, with_code=True)
    assert courier.status()["server"] == keys.short(server.fp)

"""A job's files as the server reads them from Courier (requirements S19.7.4,
courier/protocol.md §4.7.4): written as they arrive, each held to its limit, and taken only once
the Courier key's signature over every byte checks. A Courier that answers falsely, or an answer
cut off part-way, gives nothing: each is refused by its own code. Courier stands in here for
the network: nothing is reached."""

import hashlib
import json
import time

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from moolakata import tandem
from moolakata.courier import client
from moolakata.courier.client import CourierError, Peer
from moolakata.links import keys, signing

FRAME = client.FRAME
LIMITS = {"attestation": 100, "bundle": 1000}


def frame(data: bytes) -> bytes:
    return len(data).to_bytes(FRAME, "big") + data


class Courier:
    """A stand-in Courier: its key, and what it answers the server's call, naming its release
    as the real one does, the server's own unless `version` (courier/protocol.md §6)."""

    def __init__(self, server):
        self.key = Ed25519PrivateKey.generate()
        self.public = self.key.public_key().public_bytes_raw()
        self.server_fp = keys.own_public(server)[1]
        self.files = {"attestation": b"{}", "bundle": b"b" * 500}
        self.spoil = lambda body: body
        self.sign = True
        self.status, self.refusal = 200, None
        self.t = None
        self.version = tandem.ours()

    def answer(self, request: httpx.Request) -> httpx.Response:
        nonce = request.headers[COUR.h("Nonce")]
        asked = signing.Asked(nonce, self.server_fp, signing.body_hash(request.content))
        t = self.t or str(int(time.time()))
        if self.refusal is not None:
            raw = isinstance(self.refusal, bytes)
            body = self.refusal if raw else json.dumps(self.refusal).encode()
            sig = signing._answer_lines(COUR, self.status, signing.body_hash(body), t, asked)
            headers = {COUR.h("Time"): t, COUR.h("Signature"): keys.b64(self.key.sign(sig))}
            if not self.sign:
                headers = {}
            headers[tandem.HEADER] = self.version
            return httpx.Response(self.status, content=body, headers=headers)
        head = {"files": [{"name": n, "length": len(b)} for n, b in self.files.items()]}
        body = frame(json.dumps(head).encode()) + b"".join(self.files.values())
        text = signing._answer_lines(COUR, 200, signing.body_hash(body), t, asked)
        sig = keys.b64(self.key.sign(text) if self.sign else b"x" * 64)
        body = self.spoil(body + frame(json.dumps({"signature": sig}).encode()))
        headers = {
            "content-type": client.STREAM_TYPE,
            COUR.h("Time"): t,
            tandem.HEADER: self.version,
        }
        return httpx.Response(200, content=iter([body]), headers=headers)


COUR = client.COUR


@pytest.fixture
def courier(server, monkeypatch):
    c = Courier(server)

    def made(guard, max_bytes, pins, use):
        assert use == "courier" and pins == {"pin"}
        return httpx.Client(transport=httpx.MockTransport(c.answer))

    monkeypatch.setattr(client.net, "Client", made)
    return c


def take(server, courier, tmp_path):
    peer = Peer("https://courier:37376", courier.public, "pin")
    return client.files(server, peer, "release", {"version": "1.6.0"}, tmp_path, LIMITS)


def test_a_jobs_files_are_written_as_they_arrive_and_taken_once_signed(server, courier, tmp_path):
    head, sums = take(server, courier, tmp_path)
    assert [f["name"] for f in head["files"]] == ["attestation", "bundle"]
    assert (tmp_path / "bundle").read_bytes() == courier.files["bundle"]
    assert sums["bundle"] == hashlib.sha256(courier.files["bundle"]).hexdigest()


@pytest.mark.parametrize(
    "setup,code",
    [
        (lambda c: setattr(c, "sign", False), "answer-unsigned"),
        (lambda c: setattr(c, "t", "not a time"), "answer-unsigned"),
        (lambda c: setattr(c, "t", "1000"), "answer-unsigned"),
        (lambda c: setattr(c, "spoil", lambda b: b[:FRAME] + b"X" + b[FRAME + 1 :]), None),
        (lambda c: setattr(c, "spoil", lambda b: b + b"more"), "answer-invalid"),
        (lambda c: setattr(c, "spoil", lambda b: b[: len(b) // 2]), "unreachable"),
        # Cut off inside the head, and inside the length before it.
        (lambda c: setattr(c, "spoil", lambda b: b[: FRAME + 3]), "unreachable"),
        (lambda c: setattr(c, "spoil", lambda b: b[: FRAME - 2]), "unreachable"),
        (lambda c: c.files.update(bundle=b"b" * 1001), "answer-invalid"),
        (lambda c: c.files.update(other=b"x"), "answer-invalid"),
        (lambda c: c.files.pop("attestation"), "answer-invalid"),
        (lambda c: setattr(c, "spoil", lambda b: (10**9).to_bytes(FRAME, "big")), "answer-invalid"),
        (lambda c: setattr(c, "spoil", lambda b: frame(b"not json") + b), "answer-invalid"),
        (lambda c: setattr(c, "spoil", lambda b: frame(b'{"files": [7]}') + b), "answer-invalid"),
        (
            lambda c: setattr(
                c, "spoil", lambda b: frame(b'{"files": [{"name": "bundle", "length": -1}]}')
            ),
            "answer-invalid",
        ),
    ],
)
def test_a_false_or_cut_off_answer_gives_nothing(server, courier, tmp_path, setup, code):
    setup(courier)
    with pytest.raises(CourierError) as e:
        take(server, courier, tmp_path)
    if code is not None:
        assert e.value.code == code, e.value.message
    else:
        assert e.value.code in ("answer-invalid", "answer-unsigned", "unreachable")


def test_files_of_another_release_are_refused_only_once_their_signature_checks(
    server, courier, tmp_path
):
    """courier/protocol.md §6, S19.5.4: a job's files from a Courier of another release are
    refused in this server's words, once the signature over every byte checks; unsigned or
    cut off, the answer is refused as that, whatever release it names."""
    courier.version = "0.0.1"
    with pytest.raises(CourierError) as e:
        take(server, courier, tmp_path)
    assert (e.value.code, e.value.values["courier"]) == ("version-other", "0.0.1")
    courier.sign = False
    with pytest.raises(CourierError) as e:
        take(server, courier, tmp_path)
    assert e.value.code == "answer-unsigned"
    courier.sign, courier.spoil = True, lambda b: b[: len(b) // 2]
    with pytest.raises(CourierError) as e:
        take(server, courier, tmp_path)
    assert e.value.code == "unreachable"
    # Its refusal, signed, is said in this server's words too; unsigned, it is not its.
    courier.spoil = lambda body: body
    courier.status, courier.refusal = 426, {"code": "version-other", "message": "Other."}
    with pytest.raises(CourierError) as e:
        take(server, courier, tmp_path)
    assert (e.value.code, e.value.reason) == ("version-other", "courier-version-other")
    courier.sign = False
    with pytest.raises(CourierError) as e:
        take(server, courier, tmp_path)
    assert e.value.code == "answer-unsigned"


def test_a_refusal_is_courier_s_own_once_its_signature_checks(server, courier, tmp_path):
    courier.status, courier.refusal = (
        403,
        {"code": "release-not-published", "message": "Not published."},
    )
    with pytest.raises(CourierError) as e:
        take(server, courier, tmp_path)
    assert (e.value.code, e.value.message) == ("release-not-published", "Not published.")
    courier.sign = False
    with pytest.raises(CourierError) as e:
        take(server, courier, tmp_path)
    assert e.value.code == "answer-unsigned"
    courier.sign, courier.status, courier.refusal = True, 200, {"files": []}
    with pytest.raises(CourierError) as e:
        take(server, courier, tmp_path)
    assert e.value.code == "answer-invalid", "a whole answer is not the files asked for"
    for refusal in ([1, 2], b"not json"):
        courier.status, courier.refusal = 403, refusal
        with pytest.raises(CourierError) as e:
            take(server, courier, tmp_path)
        assert e.value.code == "answer-invalid"


def test_courier_unreached_is_said_so(server, monkeypatch, tmp_path):
    def made(guard, max_bytes, pins, use):
        def refuse(request):
            raise httpx.ConnectError("no route")

        return httpx.Client(transport=httpx.MockTransport(refuse))

    monkeypatch.setattr(client.net, "Client", made)
    peer = Peer("https://courier:37376", b"k" * 32, "pin")
    with pytest.raises(CourierError) as e:
        client.files(server, peer, "release", {}, tmp_path, LIMITS)
    assert e.value.code == "unreachable"

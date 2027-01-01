"""Calling out (requirements S18.2.2, S18.4.2; protocol §1.2, §3.3, §7): TLS verified before
anything is sent, against the system's roots or the certificate key a pairing pinned; every
call bounded by its deadline and an answer by its size; an address that resolves to nothing
refused; an unsigned answer read for its three refusals only, and a signed one's time and
signature checked. Against a local HTTPS server on a certificate of its own."""

import http.client
import json
import socket as socket_mod
import ssl
import time

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from moolakata_connector import client, keys, signing, texts
from test_core import _tls_server

from moolakata.dev.waits import idle


@pytest.fixture
def local(monkeypatch):
    """The local server's address is loopback, which only a dev connector may call."""
    monkeypatch.setattr(client, "LOOPBACK_OK", True)
    e = client.Egress()
    e.allow("127.0.0.1")
    return client.Transport(e)


def serving(tmp_path, answer):
    listener, pin = _tls_server(tmp_path, answer)
    return listener, pin, f"https://127.0.0.1:{listener.getsockname()[1]}"


def ok(s):
    s.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}")


def test_a_certificate_not_pinned_or_not_trusted_is_refused(tmp_path, local, monkeypatch):
    listener, pin, url = serving(tmp_path / "own", ok)
    try:
        assert local.request("GET", url + "/", {}, b"", pins=frozenset([pin])).cert == pin
        # A certificate of its own, but not the key this pairing pinned (protocol §1.2).
        with pytest.raises(client.CertificateRefused) as e:
            local.request("GET", url + "/", {}, b"", pins=frozenset(["0" * 64]))
        assert e.value.fingerprint == pin
        assert str(e.value) == texts.text("certificate-other", {"key": pin[:16]})
        with pytest.raises(client.ServerError) as e:
            client.hello(local, url, frozenset(["0" * 64]))
        assert e.value.code == "certificate-changed"
        pairing = keys.make(url, "f" * 64, b"a" * 32, b"s" * 32, "0" * 64)
        server = client.Server(pairing, local, b"k" * 32)
        with pytest.raises(client.ServerError) as e:
            server.call("/connector/v2/report", {}, key=Ed25519PrivateKey.generate())
        assert e.value.code == "certificate-changed"
        # Nothing pinned: an institution's certificate, checked against the system's roots,
        # and a certificate of its own isn't one they sign.
        with pytest.raises(ssl.SSLCertVerificationError):
            local.request("GET", url + "/", {}, b"")
        # One those roots do sign, for the name called, is taken, and no key pinned.
        cert = str(tmp_path / "own" / "tls" / "cert.pem")
        roots = ssl.create_default_context
        monkeypatch.setattr(client.ssl, "create_default_context", lambda: roots(cafile=cert))
        r = local.request("GET", url + "/?q=1", {}, b"")
        assert (r.status, r.body, r.cert) == (200, b"{}", None)
    finally:
        listener.close()


def test_an_answer_is_bounded_by_its_size_and_its_deadline(tmp_path, local, monkeypatch):
    # S18.2.2: 25 MB at most; 60 seconds for the whole call, an answer read to its end
    # included.
    monkeypatch.setattr(client, "MAX_ANSWER", 10)

    def big(s):
        s.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 11\r\n\r\n" + b"x" * 11)

    listener, pin, url = serving(tmp_path / "big", big)
    try:
        with pytest.raises(client.EgressRefused, match=r"from 127\.0\.0\.1 must be at most"):
            local.request("GET", url + "/", {}, b"", pins=frozenset([pin]))
    finally:
        listener.close()
    monkeypatch.setattr(client, "MAX_ANSWER", 25 * 1024 * 1024)
    monkeypatch.setattr(client, "DEADLINE", 0.5)

    def endless(s):
        # No length: read to the end, which the deadline makes come early.
        s.sendall(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n")
        for _ in range(20):
            s.sendall(b"x")
            idle(0.1, why="a slow peer, under test: each byte comes inside the socket's timeout")

    listener, pin, url = serving(tmp_path / "endless", endless)
    try:
        start = time.monotonic()
        with pytest.raises(TimeoutError) as e:
            local.request("GET", url + "/", {}, b"", pins=frozenset([pin]))
        assert (e.value.code, e.value.values) == (
            "connection.answer-too-slow",
            {"host": "127.0.0.1", "limit": 0.5},
        )
        assert time.monotonic() - start < 1.5
    finally:
        listener.close()


def test_a_deadline_passed_while_connecting_sends_nothing(tmp_path, local, monkeypatch):
    class Passed:
        """A deadline already past when the connection opens."""

        def __init__(self, seconds, then):
            self.then = then

        def start(self):
            self.then()

        def cancel(self):
            pass

    monkeypatch.setattr(client.threading, "Timer", Passed)
    got = []
    listener, pin, url = serving(tmp_path / "late", lambda s: got.append(s.recv(1)))
    try:
        with pytest.raises(TimeoutError, match="took longer than"):
            local.request("GET", url + "/", {}, b"", pins=frozenset([pin]))
    finally:
        listener.close()
    assert not any(got)


def test_an_answer_read_whole_as_the_deadline_passes_is_too_slow(tmp_path, local, monkeypatch):
    """S18.2.2: the deadline bounds the whole call, so an answer whose last byte comes as it
    passes is refused as too slow, though read whole. The deadline passes by the test's hand
    the moment the answer has been read, never racing a timer."""
    held = []

    class Held:
        """The call's deadline, passed only when the test passes it."""

        def __init__(self, seconds, then):
            self.then = then
            held.append(self)

        def start(self):
            pass

        def cancel(self):
            pass

    class ReadAsItPasses(http.client.HTTPResponse):
        def read(self, amt=None):
            out = super().read(amt)
            held[-1].then()
            return out

    monkeypatch.setattr(client.threading, "Timer", Held)
    monkeypatch.setattr(client.http.client.HTTPSConnection, "response_class", ReadAsItPasses)
    listener, pin, url = serving(tmp_path / "as-it-passes", ok)
    try:
        with pytest.raises(TimeoutError) as e:
            local.request("GET", url + "/", {}, b"", pins=frozenset([pin]))
    finally:
        listener.close()
    assert (e.value.code, e.value.values) == (
        "connection.answer-too-slow",
        {"host": "127.0.0.1", "limit": client.DEADLINE},
    )


def test_a_host_that_resolves_to_nothing_is_refused(monkeypatch):
    monkeypatch.setattr(socket_mod, "getaddrinfo", lambda *a, **k: [])
    with pytest.raises(client.EgressRefused, match=r"api\.example does not resolve"):
        client.vetted("api.example", 443)


class Answering(client.Transport):
    def __init__(self, status, body, headers=None):
        super().__init__(client.Egress())
        self.status, self.body, self.headers = status, body, headers or {}

    def request(self, method, url, headers, body, pins=None):
        return client.Answer(self.status, self.headers, self.body)


def test_an_answer_that_isnt_moolakatas_is_read_for_nothing():
    # Protocol §7: unsigned and not one of the three refusals, whatever its body.
    pairing = keys.make("https://money.lan", "f" * 64, b"a" * 32, b"s" * 32)
    key = Ed25519PrivateKey.generate()
    for body in (b"<html>busy</html>", b"[1, 2]", b""):
        server = client.Server(pairing, Answering(502, body), b"k" * 32)
        with pytest.raises(client.ServerError) as e:
            server.call("/connector/v2/report", {}, key=key)
        assert (e.value.code, e.value.message, e.value.signed) == (
            "answer-unsigned",
            texts.text("answer-unsigned", {"status": 502}),
            False,
        )
    # A refusal it acts on, with a wait that isn't a number of seconds: no wait read.
    locked = json.dumps({"code": "locked"}).encode()
    server = client.Server(pairing, Answering(503, locked, {"retry-after": "soon"}), b"k" * 32)
    with pytest.raises(client.ServerError) as e:
        server.call("/connector/v2/report", {}, key=key)
    assert (e.value.code, e.value.message, e.value.retry_after) == ("locked", "locked", 0)
    # A hello that isn't MoolaKata's: not JSON, not an object, no key, or a refusal.
    for status, body in ((200, b"<html>"), (200, b"[]"), (200, b'{"key": 7}'), (403, b"{}")):
        with pytest.raises(client.ServerError) as e:
            client.hello(Answering(status, body), "https://money.lan")
        assert (e.value.code, str(e.value)) == (
            "server-not-moolakata",
            texts.text("server-not-ours", {"address": "https://money.lan"}),
        )


def test_a_signed_answer_names_its_time_and_signs_it():
    # Protocol §3.3: an answer without its time or signature, a minute or more off, or
    # signed by another key, is refused.
    link = Ed25519PrivateKey.generate()
    public = link.public_key().public_bytes_raw()

    def check(headers):
        signing.verify_answer(public, 200, b"{}", "nonce", headers, "fp", "hash")

    now = int(time.time())
    for headers in ({}, {"MK-Conn-Time": "soon", "MK-Conn-Signature": "x"}):
        with pytest.raises(signing.Refused) as e:
            check(headers)
        assert e.value.code == "answer-unsigned"
    for t in (now - 61, now + 61):
        with pytest.raises(signing.Refused) as e:
            check({"MK-Conn-Time": str(t), "MK-Conn-Signature": keys.b64(bytes(64))})
        assert (e.value.code, e.value.message) == ("clock-skew", texts.text("clock-skew"))
    signed = signing._lines("MK-CONN-1-ANSWER", 200, signing.body_hash(b"{}"), now, "nonce",
                            "fp", "hash")  # fmt: skip
    check({"mk-conn-time": str(now), "mk-conn-signature": keys.b64(link.sign(signed))})
    other = Ed25519PrivateKey.generate().sign(signed)
    with pytest.raises(signing.Refused) as e:
        check({"MK-Conn-Time": str(now), "MK-Conn-Signature": keys.b64(other)})
    assert e.value.code == "bad-signature"

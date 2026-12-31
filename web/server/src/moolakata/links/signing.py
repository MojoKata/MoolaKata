"""Signed calls between linked servers (requirements S11.1.3, docs/link-protocol.md).

A request carries four headers: `MK-Link-Key` (the sender's public key), `MK-Link-Time`
(Unix seconds), `MK-Link-Nonce` (16 random bytes) and `MK-Link-Signature`, an Ed25519 signature
over these lines:

    MK-LINK-1
    <method>
    <path, with its query>
    <SHA-256 of the body, hex>
    <time>
    <nonce>
    <the receiver's fingerprint>

The receiver refuses a key it has no link with, a bad signature, a time more than 60 seconds
off its own, and a nonce it has seen in the last two minutes. The answer is signed the same
way (`MK-LINK-1-ANSWER`: the status, the answer's body hash, the time, and the request's nonce,
caller's fingerprint and body hash), so the caller knows who answered, and an answer can't be
handed on to another caller or another request.

The MoolaKata Connector signs its calls the same way under its own scheme (`MK-Conn-*`
headers, `MK-CONN-1` labels; docs/connector/protocol.md §3): the `scheme` argument picks
which."""

import hashlib
import secrets
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from .. import words
from .keys import b64, fingerprint, raw_public, unb64

SKEW = 60  # seconds a call's time may be off
# The shortest and longest nonce taken, as text: bounds no requirement or protocol document
# names (each names 16 random bytes, 22 characters), so tuning.
NONCE_LEAST = 8  # pragma: no mutate
NONCE_MOST = 64  # pragma: no mutate
NONCE_SECONDS = 120


@dataclass(frozen=True)
class Scheme:
    """The header prefix and the signed text's first line of one kind of signed call."""

    header: str  # MK-<header>-Key, -Time, -Nonce, -Signature
    label: str  # the first line: MK-LINK-1, MK-CONN-1

    def h(self, name: str) -> str:
        return f"MK-{self.header}-{name}"

    def lower(self, name: str) -> str:
        return self.h(name).lower()


LINK = Scheme("Link", "MK-LINK-1")
CONN = Scheme("Conn", "MK-CONN-1")


class Refused(Exception):
    """A call that isn't from a linked server, or not now: its code (link-protocol.md §7), and
    its words, made from the table by their own code, `reason` (the code itself unless that
    names several problems), and values (S17.3.11); or words another part made, said as they
    came (`said`, a file's reader's). `retry_after`: the seconds a caller waits before asking
    again, for a refusal that is only for now."""

    def __init__(self, code: str, retry_after: float | None = None, *, reason: str | None = None,
                 said: str | None = None, **values):  # fmt: skip
        self.code = code
        self.reason = reason or code
        self.values = values
        self.said = said
        self.retry_after = retry_after
        super().__init__(self.message)

    @property
    def message(self) -> str:
        if self.said is not None:
            return self.said
        return words.text(self.reason, self.values) if words.known(self.reason) else ""

    def answer(self) -> dict:
        """The refusal as its answer carries it: the code and words, and, made from the table,
        their own code, values and pieces, so the caller says them as they came."""
        out = {"code": self.code, "message": self.message}
        if self.said is None and words.known(self.reason):
            out |= {
                "reason": self.reason,
                "values": words.wire(self.reason, self.values),
                "parts": words.wire_parts(self.reason, self.values),
            }
        return out


def _lines(*parts) -> bytes:
    return "\n".join(str(p) for p in parts).encode()


def body_hash(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


@dataclass(frozen=True)
class Signed:
    headers: dict[str, str]
    nonce: str
    body_hash: str = ""


@dataclass(frozen=True)
class Asked:
    """The call an answer answers: its nonce, its caller's fingerprint and its body's hash."""

    nonce: str
    caller_fp: str
    body_hash: str


def sign_request(
    key: Ed25519PrivateKey,
    method: str,
    path: str,
    body: bytes,
    receiver_fp: str,
    now=None,
    scheme: Scheme = LINK,
) -> Signed:
    return sign_request_digest(key, method, path, body_hash(body), receiver_fp, now, scheme)


def sign_request_digest(
    key: Ed25519PrivateKey,
    method: str,
    path: str,
    digest: str,
    receiver_fp: str,
    now=None,
    scheme: Scheme = LINK,
) -> Signed:
    """A call signed over its body's SHA-256, for a body sent as a stream."""
    t = str(int(now if now is not None else time.time()))
    nonce = b64(secrets.token_bytes(16))
    msg = _lines(scheme.label, method.upper(), path, digest, t, nonce, receiver_fp)
    return Signed(
        {
            scheme.h("Key"): b64(raw_public(key.public_key())),
            scheme.h("Time"): t,
            scheme.h("Nonce"): nonce,
            scheme.h("Signature"): b64(key.sign(msg)),
        },
        nonce,
        digest,
    )


def _answer_lines(scheme: Scheme, status, digest: str, t, asked: Asked) -> bytes:
    return _lines(
        scheme.label + "-ANSWER", status, digest, t, asked.nonce, asked.caller_fp, asked.body_hash
    )


def asked_of(
    headers, body: bytes, scheme: Scheme = LINK, digest: str | None = None
) -> Asked | None:
    """The call a request's headers make, as its answer names it; None without a nonce."""
    nonce = headers.get(scheme.lower("nonce"))
    if not nonce:
        return None
    try:
        caller = fingerprint(unb64(headers.get(scheme.lower("key")) or ""))
    except ValueError:
        caller = ""
    return Asked(nonce, caller, digest or body_hash(body))


def sign_answer(
    key: Ed25519PrivateKey,
    status: int,
    body: bytes,
    asked: Asked,
    now=None,
    digest=None,
    scheme: Scheme = LINK,
) -> dict:
    """`digest` signs a body streamed later, by its SHA-256, rather than bytes in hand."""
    t = str(int(now if now is not None else time.time()))
    msg = _answer_lines(scheme, status, digest or body_hash(body), t, asked)
    return {scheme.h("Time"): t, scheme.h("Signature"): b64(key.sign(msg))}


def verify_answer(
    public: bytes,
    status: int,
    body: bytes,
    asked: Asked,
    headers,
    now=None,
    digest=None,
    scheme: Scheme = LINK,
) -> None:
    who = "link" if scheme is LINK else "server"
    try:
        t = int(headers[scheme.h("Time")])
        sig = unb64(headers[scheme.h("Signature")])
    except KeyError, ValueError:
        raise Refused("answer-unsigned", reason="answer-not-signed", who=who) from None
    if abs((now if now is not None else time.time()) - t) > SKEW:
        raise Refused("clock-skew", reason="answer-clock-off", who=who)
    try:
        Ed25519PublicKey.from_public_bytes(public).verify(
            sig, _answer_lines(scheme, status, digest or body_hash(body), t, asked)
        )
    except InvalidSignature:
        raise Refused("bad-signature", reason="answer-forged", who=who) from None


class Nonces:
    """Nonces seen in the last two minutes, per key: a replay is refused."""

    def __init__(self, clock: Callable[[], float] = time.time):
        self._seen: OrderedDict[tuple[str, str], float] = OrderedDict()
        self._lock = threading.Lock()
        self._clock = clock

    def first(self, key: str, nonce: str) -> bool:
        now = self._clock()
        with self._lock:
            while self._seen and next(iter(self._seen.values())) < now - NONCE_SECONDS:
                self._seen.popitem(last=False)
            if (key, nonce) in self._seen:
                return False
            self._seen[(key, nonce)] = now
            return True


@dataclass(frozen=True)
class Caller:
    public: bytes
    nonce: str


def verify_request(
    headers,
    method: str,
    path: str,
    body: bytes,
    own_fp: str,
    nonces: Nonces,
    now=None,
    scheme: Scheme = LINK,
    digest: str | None = None,
) -> Caller:
    """The verified caller's key, or Refused. Which link (or connector) it belongs to is the
    caller's check. `digest`: a body read as a stream, by its SHA-256."""
    who = "link" if scheme is LINK else "connector"
    try:
        public = unb64(headers[scheme.lower("key")])
        t = int(headers[scheme.lower("time")])
        nonce = headers[scheme.lower("nonce")]
        sig = unb64(headers[scheme.lower("signature")])
    except KeyError, ValueError:
        raise Refused("unsigned", reason="call-not-signed", who=who) from None
    # The nonce's bounds are tuning, as their own marks say.
    nonce_fits = NONCE_LEAST <= len(nonce) <= NONCE_MOST  # pragma: no mutate
    if len(public) != 32 or not nonce_fits:
        raise Refused("unsigned", reason="call-not-signed", who=who)
    if abs((now if now is not None else time.time()) - t) > SKEW:
        raise Refused("clock-skew", reason="call-clock-off")
    msg = _lines(scheme.label, method.upper(), path, digest or body_hash(body), t, nonce, own_fp)
    try:
        Ed25519PublicKey.from_public_bytes(public).verify(sig, msg)
    except InvalidSignature, ValueError:
        raise Refused("bad-signature", reason="call-forged") from None
    if not nonces.first(fingerprint(public), nonce):
        raise Refused("replayed", reason="call-replayed")
    return Caller(public, nonce)

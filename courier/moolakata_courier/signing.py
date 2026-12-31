"""Signed calls from the server and Courier's signed answers (docs/courier/protocol.md §3):
`MK-Courier-*` headers, an Ed25519 signature by the server's link key over the method, path,
body hash, time, nonce and Courier's own fingerprint; each answer signed by the Courier key
over its status and body, naming the call it answers, so the server knows it reached the
Courier it paired with (S19.5.4). The pairing call carries an HMAC under the code's secret too,
and so does its answer, so neither side pairs without the code (S19.5.2)."""

import hashlib
import hmac
import threading
import time
from collections import OrderedDict

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from . import texts
from .keys import b64, fingerprint, unb64

LABEL = "MK-COURIER-1"
SKEW = 60  # seconds a call's time may be off
NONCE_SECONDS = 120
NONCE_LEAST, NONCE_MOST = 8, 64


class Refused(Exception):
    """A call Courier does not take: its code (courier/protocol.md §7), the HTTP status it is
    answered with, and its words, made from Courier's table by the code of the one problem it is,
    its `reason` (the code itself, unless the protocol's code names several), and the values
    (S17.3.11). `extra` holds the answer's other fields (a certificate, the protocols)."""

    def __init__(self, code: str, status: int = 403, /, *, reason: str | None = None,
                 extra: dict | None = None, **values):  # fmt: skip
        self.code = code
        self.reason = reason or code
        self.values = values
        self.status = status
        self.extra = extra or {}
        super().__init__(self.message)

    @property
    def message(self) -> str:
        return texts.text(self.reason, self.values)

    def answer(self) -> dict:
        """The refusal as its answer carries it: the code, the words, their own code, the
        values and the words in pieces, so the server says them as they came."""
        return {
            "code": self.code,
            "message": self.message,
            "reason": self.reason,
            "values": texts.wire(self.values),
            "parts": texts.parts(self.reason, self.values),
            **self.extra,
        }


def _lines(*parts) -> bytes:
    return "\n".join(str(p) for p in parts).encode()


def body_hash(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def h(name: str) -> str:
    """A header's name as read: lower case."""
    return f"mk-courier-{name}"


class Nonces:
    """Nonces seen in the last two minutes, per key: a replay is refused."""

    def __init__(self, clock=time.time):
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


def call_text(method: str, path: str, digest: str, t, nonce: str, receiver_fp: str) -> bytes:
    return _lines(LABEL, method.upper(), path, digest, t, nonce, receiver_fp)


def answer_text(status: int, digest: str, t, nonce: str, caller_fp: str, call_hash: str) -> bytes:
    return _lines(LABEL + "-ANSWER", status, digest, t, nonce, caller_fp, call_hash)


def verify_call(headers: dict, method: str, path: str, body: bytes, own_fp: str, nonces: Nonces,
                now: float | None = None) -> tuple[bytes, str]:  # fmt: skip
    """The calling key and the call's nonce, once its signature checks; which server the key
    belongs to is the caller's check. `headers` are read in lower case."""
    try:
        public = unb64(headers[h("key")])
        t = int(headers[h("time")])
        nonce = headers[h("nonce")]
        sig = unb64(headers[h("signature")])
    except KeyError, ValueError:
        raise Refused("unsigned") from None
    if len(public) != 32 or not NONCE_LEAST <= len(nonce) <= NONCE_MOST:
        raise Refused("unsigned")
    if abs((now if now is not None else time.time()) - t) > SKEW:
        raise Refused("clock-skew")
    try:
        Ed25519PublicKey.from_public_bytes(public).verify(
            sig, call_text(method, path, body_hash(body), t, nonce, own_fp)
        )
    except InvalidSignature, ValueError:
        raise Refused("bad-signature") from None
    if not nonces.first(fingerprint(public), nonce):
        raise Refused("replayed")
    return public, nonce


def sign_answer(key: Ed25519PrivateKey, status: int, body: bytes, nonce: str, caller_fp: str,
                call_hash: str, now: float | None = None) -> dict[str, str]:  # fmt: skip
    t = str(int(now if now is not None else time.time()))
    msg = answer_text(status, body_hash(body), t, nonce, caller_fp, call_hash)
    return {"MK-Courier-Time": t, "MK-Courier-Signature": b64(key.sign(msg))}


def code_mac(hmac_key: bytes, text: bytes) -> str:
    """The pairing's HMAC-SHA256 over a call's or an answer's signed text (S19.5.2)."""
    return hmac.new(hmac_key, text, hashlib.sha256).hexdigest()


def same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())

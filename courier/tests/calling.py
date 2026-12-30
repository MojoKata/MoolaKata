"""A stand-in for the server in Courier's own tests: its link key, and calls signed with it as
docs/courier/protocol.md §3 says, made straight to `Courier.handle`."""

import base64
import json
import os
import time

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from moolakata_courier import keys, signing


def b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


SECRET = "s3cret-s3cret-s3cret-x"  # noqa: S105 - a test code's, made up


def code_for(server: Server, secret: str = SECRET) -> str:
    raw = json.dumps({"f": server.fp, "c": secret}, separators=(",", ":")).encode()
    return "mkc1." + b64(raw)


def seal(sealing_public: bytes, setting: str, host: str, value: str, sealed_at: str) -> str:
    """A box as the browser seals it (S19.6.2)."""
    once = X25519PrivateKey.generate()
    shared = once.exchange(X25519PublicKey.from_public_bytes(sealing_public))
    key = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=setting.encode(),
        info=b"moolakata courier credential",
    ).derive(shared)
    nonce = os.urandom(12)
    plain = json.dumps({"setting": setting, "host": host, "value": value, "sealedAt": sealed_at})
    sealed = AESGCM(key).encrypt(nonce, plain.encode(), None)
    return b64(once.public_key().public_bytes_raw() + nonce + sealed)


class Server:
    def __init__(self, secret: str = SECRET) -> None:
        self.key = Ed25519PrivateKey.generate()
        self.public = self.key.public_key().public_bytes_raw()
        self.fp = keys.fingerprint(self.public)
        self.secret = secret
        self.code = code_for(self, secret)
        self.hmac_key = keys.decode_code(self.code).hmac_key

    def headers(self, courier, path: str, body: bytes, with_code=False, t=None, nonce=None,
                protocol="1", key=None) -> dict:  # fmt: skip
        t = str(int(t if t is not None else time.time()))
        nonce = nonce or b64(os.urandom(16))
        fp = courier.pairing.fingerprint
        text = signing.call_text("POST", path, signing.body_hash(body), t, nonce, fp)
        signer = key or self.key
        out = {
            "mk-courier-key": b64(signer.public_key().public_bytes_raw()),
            "mk-courier-time": t,
            "mk-courier-nonce": nonce,
            "mk-courier-signature": b64(signer.sign(text)),
            "content-type": "application/json",
        }
        if protocol is not None:
            out["mk-courier-protocol"] = protocol
        if with_code:
            out["mk-courier-code"] = signing.code_mac(self.hmac_key, text)
        return out

    def call(self, courier, name: str, obj: dict | None = None, **kw):
        """One call: the status, the answer's JSON, and its headers, the signature checked
        whenever there is one."""
        path = f"/courier/v1/{name}"
        body = json.dumps(obj or {}).encode()
        headers = self.headers(courier, path, body, **kw)
        signer = courier.pairing.public  # an unpairing forgets it
        status, out_headers, out = courier.handle("POST", path, headers, body, "10.0.0.2")
        if "MK-Courier-Signature" in out_headers:
            text = signing.answer_text(
                status,
                signing.body_hash(out),
                out_headers["MK-Courier-Time"],
                headers["mk-courier-nonce"],
                keys.fingerprint(keys.unb64(headers["mk-courier-key"])),
                signing.body_hash(body),
            )
            Ed25519PublicKey.from_public_bytes(signer).verify(
                keys.unb64(out_headers["MK-Courier-Signature"]), text
            )
        return status, json.loads(out), out_headers

    def paired(self, courier, address: str | None = None) -> None:
        """Paired and its store made, as the confirmation leaves it, the pairing naming the
        server's `address` (S19.3.5.1); answers the store key."""
        courier.pair(self.code)
        body = {"address": address} if address else {}
        status, _, _ = self.call(courier, "pair", body, with_code=True)
        assert status == 200
        key = os.urandom(32)
        status, out, _ = self.call(courier, "unlock", {"key": b64(key), "make": True})
        assert status == 200, out
        return key

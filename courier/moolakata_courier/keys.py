"""Courier's pairing (requirements S19.3.1, S19.5): `pairing.json` beside the store, mode 0600,
holding the Courier key's private half (Ed25519, which signs every answer), the server's link
key once the server introduced itself, the code that waits until then, the digest of the last
code taken, the fingerprint of the certificate Courier serves, and the server's address its
emails' links must be at, which the pairing carried (S19.3.5.1). Nothing here opens the
store: its key is the server's, handed over at every unlock and kept in memory only (S19.4)."""

import base64
import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def fingerprint(public: bytes) -> str:
    """A key's fingerprint: the SHA-256 of its raw 32 bytes, in hex (courier/protocol.md §2)."""
    return hashlib.sha256(public).hexdigest()


def short(fp: str) -> str:
    """The form an admin compares: the first 16 hex digits in four groups (S19.5.2)."""
    return " ".join(fp[i : i + 4] for i in range(0, 16, 4))


@dataclass
class Code:
    """A pairing code waiting for its server (S19.5.2): the fingerprint of the server's link
    key, and the key its HMACs are made with, the SHA-256 of the code's secret."""

    server_fp: str
    hmac_key: bytes


@dataclass
class Pairing:
    courier: Ed25519PrivateKey  # the Courier key: signs every answer
    certificate: str  # the SHA-256 of the served certificate's public key, hex
    code: Code | None = None  # waiting for the server's `pair`
    server: bytes | None = None  # the server's link key, once it paired
    store_made: bool = False  # the first unlock made the store (S19.5.3)
    # The SHA-256 of the code it was paired from, so a code the server left in the folder they
    # share is taken once (S19.5.2), and not again after the first unlock drops the code.
    taken: str | None = None
    # The server's address (its public URL, S16.1) as its signed `pair` named it: every link an
    # email carries must be at it, until a new pairing names another (S19.3.5.1). None when the
    # server had none, and then no email carries a link.
    address: str | None = None

    @property
    def public(self) -> bytes:
        return self.courier.public_key().public_bytes_raw()

    @property
    def fingerprint(self) -> str:
        return fingerprint(self.public)

    @property
    def server_fp(self) -> str | None:
        return fingerprint(self.server) if self.server else None


def code_digest(code: str) -> str:
    """A code's SHA-256, its spaces and line breaks dropped, as it is compared once taken."""
    return hashlib.sha256("".join(code.split()).encode()).hexdigest()


def decode_code(code: str) -> Code | None:
    """A pairing code (`mkc1.` and base64url of `{"f": fingerprint, "c": secret}`), or None
    for text that is not one whole."""
    code = "".join(code.split())
    if not code.startswith("mkc1."):
        return None
    try:
        body = json.loads(unb64(code[5:]))
    except ValueError:
        return None
    if not isinstance(body, dict) or not all(isinstance(body.get(k), str) for k in "fc"):
        return None
    fp, secret = body["f"].lower(), body["c"]
    if len(fp) != 64 or any(ch not in "0123456789abcdef" for ch in fp) or len(secret) < 16:
        return None
    return Code(fp, hashlib.sha256(secret.encode()).digest())


def load(path: Path) -> Pairing | None:
    try:
        d = json.loads(path.read_text())
    except FileNotFoundError:
        return None
    code = d.get("code")
    return Pairing(
        Ed25519PrivateKey.from_private_bytes(unb64(d["courier"])),
        d["certificate"],
        Code(code["f"], unb64(code["k"])) if code else None,
        unb64(d["server"]) if d.get("server") else None,
        bool(d.get("storeMade")),
        d.get("taken"),
        d.get("address"),
    )


def save(path: Path, p: Pairing) -> None:
    """Written to a temporary file, synced and renamed over the old one: a crash leaves one
    pairing or the other, never half of one."""
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(
            {
                "courier": b64(p.courier.private_bytes_raw()),
                "certificate": p.certificate,
                "code": {"f": p.code.server_fp, "k": b64(p.code.hmac_key)} if p.code else None,
                "server": b64(p.server) if p.server else None,
                "storeMade": p.store_made,
                "taken": p.taken,
                "address": p.address,
            },
            f,
        )
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)

"""Encrypted files in a linked copy (requirements S11.9.6): its files (documents and documents) and
inbox changes, sealed to the copy's public key so they can be written while the copy is locked,
in one streaming format.

Header: `MKR1`, the one-time X25519 public key (32 bytes), a random salt (32), a nonce prefix (7)
and the chunk size (4, big-endian). Key: HKDF-SHA256 over the X25519 exchange between the
one-time key and the copy's key, with the salt, under a label naming the kind of file. Chunks:
each chunk of up to 64 KiB is sealed with AES-256-GCM, its nonce the prefix, a 4-byte counter and
a last-chunk flag, and its associated data naming the link, the file and the chunk's number. A
chunk reordered, dropped or cut off, or a file renamed onto another, fails to open. This is the
AES-GCM-HKDF streaming construction, built on `cryptography`.

Each field a key is derived from, and the associated data, is length-prefixed (4 bytes,
big-endian), so no two lists of fields read as the same bytes.

A file a source sends is sealed the same way each time it is asked for (`seal_file`): its
one-time key, salt and nonce prefix are derived from a sealing secret of the source's (derived
from its link key for this alone, `sealing_secret`), the copy's key, the direction, the file's
id and the SHA-256 of its plain bytes, so the sealed SHA-256 the change's registry names
(link-protocol.md §4.4) is that of every copy of it sent. The bytes are checked against that
SHA-256 before anything is sealed, so only the same plain bytes are ever sealed under the same
key and nonces, and nothing more is learned than that the same file was sent again, which its id
says already. A one-time key or a copy key of low order, whose exchange is all zeros, is a
SealError, never a key."""

import hashlib
import os
import re
import secrets
import struct
from collections.abc import Iterable, Iterator
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from ..keys.files import open_private, private_folder

MAGIC = b"MKR1"
CHUNK = 64 * 1024
TAG = 16
HEADER = len(MAGIC) + 32 + 32 + 7 + 4
FILE = b"moolakata link file"
CHANGE = b"moolakata link change"
# A change's registry and the names its documents were kept under, waiting in a locked copy's
# inbox beside the change (S11.9.1): sealed too, so the folder names no one.
ENTRY = b"moolakata link inbox entry"


# What a sealed file is read in at a time as it is hashed, sent or kept: a size no
# requirement names (they say only that a file is never whole in memory), so tuning.
READ = 64 * 1024  # pragma: no mutate


def random_name(suffix: str = "") -> str:
    """A sealed file's name, random so it says nothing of what it holds (S11.9.1)."""
    # 12 random bytes: a length no requirement names (they say only "random").
    name = secrets.token_hex(12)  # pragma: no mutate
    return name + suffix


# A file's id as a name on disk: letters, digits, `_` and `-`, never a dot or a slash, so it
# names a file in its folder and nothing outside it. Ids are a prefix, `_` and 26 digits
# (schema.md §2); 64 leaves room and no more.
FILE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


def staged_name(file_id: str) -> str:
    """A fetched file's name in the hand-off's `files/` (S11.9.1): its file id itself, so the
    file is found by its id with no name kept for it, and a name on disk leads to its record.
    An id that is not safe as a name is a SealError (a registry with one is refused before it
    is read, `changes.required`)."""
    if not isinstance(file_id, str) or not FILE_ID.fullmatch(file_id):
        raise SealError("a file id that is not a name a file can have")
    return file_id + ".mkr"


def sealed_size(plain: int) -> int:
    """How long a sealed file of `plain` bytes is: the header, and a tag for each chunk, the
    last of which is never full (an empty one follows a whole last chunk)."""
    return HEADER + (plain // CHUNK + 1) * TAG + plain


def max_document() -> int:
    """The longest a document crosses a link as (link-protocol.md §1.4): the largest document
    Settings allows, sealed. A `deliver` body and a `file` answer are bounded by it."""
    from ..settings import FILE_MAX_MB

    return sealed_size(FILE_MAX_MB * 1024 * 1024)


class SealError(Exception):
    """A sealed file that does not open: tampered with, cut off, or not this copy's; or bytes
    that are not the content they are sealed as."""


def fields(*parts: bytes) -> bytes:
    """Fields joined so they read back one way: each its length (4 bytes, big-endian), then its
    bytes."""
    return b"".join(struct.pack(">I", len(x)) + x for x in parts)


def _exchange(private: X25519PrivateKey, public: bytes) -> bytes:
    """The X25519 exchange with a public key as sent: one that is not 32 bytes, or of low
    order (its exchange all zeros, which the library refuses), is a SealError."""
    try:
        return private.exchange(X25519PublicKey.from_public_bytes(public))
    except ValueError:
        raise SealError("a key that is not a usable X25519 public key") from None


def usable_public(public: bytes) -> bool:
    """Whether a copy key sent by a peer can be sealed to: a trial exchange with a key made
    for it."""
    try:
        _exchange(X25519PrivateKey.generate(), public)
    except SealError:
        return False
    return True


def _key(shared: bytes, salt: bytes, label: bytes) -> AESGCM:
    k = HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=label).derive(shared)
    return AESGCM(k)


def _nonce(prefix: bytes, n: int, last: bool) -> bytes:
    return prefix + struct.pack(">I", n) + (b"\x01" if last else b"\x00")


def _aad(link_id: str, name: str, n: int) -> bytes:
    return fields(link_id.encode(), name.encode(), struct.pack(">I", n))


def _chunks(data: Iterable[bytes]) -> Iterator[bytes]:
    """The input as 64 KiB pieces, whatever sizes it arrives in."""
    buf = b""
    for piece in data:
        buf += piece
        while len(buf) >= CHUNK:
            yield buf[:CHUNK]
            buf = buf[CHUNK:]
    yield buf


def seal(
    public: bytes,
    label: bytes,
    link_id: str,
    name: str,
    data: Iterable[bytes],
    seed: bytes | None = None,
) -> Iterator[bytes]:
    """The sealed file, piece by piece: the header, then each chunk. `seed`: the one-time key,
    salt and nonce prefix derived from it (`seal_file`), else random."""
    if seed is None:
        eph = X25519PrivateKey.generate()
        salt, prefix = secrets.token_bytes(32), secrets.token_bytes(7)
    else:
        made = HKDF(algorithm=hashes.SHA256(), length=71, salt=None, info=SEEDED).derive(seed)
        eph = X25519PrivateKey.from_private_bytes(made[:32])
        salt, prefix = made[32:64], made[64:71]
    aead = _key(_exchange(eph, public), salt, label)
    yield (
        MAGIC
        + eph.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        + salt
        + prefix
        + struct.pack(">I", CHUNK)
    )
    it = _chunks(data)
    n, cur = 0, next(it)
    for nxt in it:
        yield aead.encrypt(_nonce(prefix, n, False), cur, _aad(link_id, name, n))
        n, cur = n + 1, nxt
    yield aead.encrypt(_nonce(prefix, n, True), cur, _aad(link_id, name, n))


SEEDED = b"moolakata link file seal"
SECRET = b"moolakata link file seal secret"


def sealing_secret(link_private: bytes) -> bytes:
    """The source's secret its files' sealing is derived from: its own, derived from its
    link key's private bytes, so the signing key is never itself a key's input elsewhere."""
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=SECRET).derive(link_private)


def seed_of(secret: bytes, public: bytes, way: str, file_id: str, sha256: str) -> bytes:
    """What a file's sealing is derived from: the source's sealing secret, the copy's key it is
    sealed to, the direction, the file's id and the SHA-256 of its plain bytes, each field
    length-prefixed. Another file, another copy or another content is sealed under other
    keys."""
    info = fields(SEEDED, public, way.encode(), file_id.encode(), sha256.encode())
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info).derive(secret)


def seal_file(
    public: bytes, way: str, file_id: str, sha256: str, secret: bytes, data: Iterable[bytes]
) -> Iterator[bytes]:
    """A file a source sends, sealed to the copy's key the same way each time (`seed_of`).
    Its bytes are read whole first (a document is at most 25 MB) and checked against the
    SHA-256 its sealing is derived from: other bytes are a SealError, and nothing is sealed,
    so two contents are never sealed under one key and its nonces."""
    plain = b"".join(data)
    if hashlib.sha256(plain).hexdigest() != sha256:
        raise SealError("the file's bytes are not the content it is sealed as")
    return seal(public, FILE, way, file_id, [plain], seed_of(secret, public, way, file_id, sha256))


def open_sealed(
    private: X25519PrivateKey, label: bytes, link_id: str, name: str, f
) -> Iterator[bytes]:
    """The plain bytes, chunk by chunk, each checked before it is given out. A file cut off
    after a whole chunk is caught at its end: no chunk carried the last flag."""
    head = f.read(HEADER)
    if len(head) != HEADER or head[:4] != MAGIC:
        raise SealError("not a sealed file")
    salt, prefix = head[36:68], head[68:75]
    (size,) = struct.unpack(">I", head[75:79])
    if size != CHUNK:
        raise SealError("an unknown chunk size")
    aead = _key(_exchange(private, head[4:36]), salt, label)
    n = 0
    block = f.read(CHUNK + TAG)
    while True:
        nxt = f.read(CHUNK + TAG) if len(block) == CHUNK + TAG else b""
        last = not nxt
        try:
            plain = aead.decrypt(_nonce(prefix, n, last), block, _aad(link_id, name, n))
        except InvalidTag:
            raise SealError("a chunk fails its check: the file was changed or cut off") from None
        yield plain
        if last:
            return
        n, block = n + 1, nxt


def write(path: Path, pieces: Iterable[bytes]) -> None:
    """Written under a temporary name, synced to disk and renamed (S11.9.6.6), 0600 in a 0700
    folder, one found looser set back, as documents are (S14.2)."""
    private_folder(path.parent)
    tmp = path.with_name(path.name + ".tmp")
    with os.fdopen(open_private(tmp), "wb") as f:
        for p in pieces:
            f.write(p)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)

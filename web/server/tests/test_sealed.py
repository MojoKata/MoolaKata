"""Sealed files and the inbox (requirements S11.9.5, S11.9.6): streamed, chunked AES-256-GCM to
the copy's key, refusing any change to a file; changes applied in order once unlocked, each
signature checked."""

import hashlib
import io
import json
import os
import re
import struct

import kept_words as kept
import pytest
from copyview import copy_engine
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from sqlalchemy import select
from test_copies import setup  # noqa: F401

from moolakata import clock
from moolakata import words as table
from moolakata.links import changes, copydb, sealed, workers
from moolakata.links import copy as lcopy
from moolakata.links.keys import b64
from moolakata.store.entities.links import Link


def keypair():
    priv = lcopy.private_key(os.urandom(16))
    pub = priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return priv, pub


def roundtrip(priv, pub, data: bytes, name="r1", link="Link_x", open_name=None, open_link=None):
    blob = b"".join(sealed.seal(pub, sealed.FILE, link, name, [data]))
    out = b"".join(
        sealed.open_sealed(
            priv, sealed.FILE, open_link or link, open_name or name, io.BytesIO(blob)
        )
    )
    return blob, out


@pytest.mark.parametrize("size", [0, 10, sealed.CHUNK, sealed.CHUNK * 3 + 17])
def test_a_file_seals_and_opens_whatever_its_size(size):
    priv, pub = keypair()
    data = os.urandom(size)
    blob, out = roundtrip(priv, pub, data)
    assert out == data and blob[:4] == b"MKR1"
    chunks = size // sealed.CHUNK + 1
    assert len(blob) == sealed.HEADER + size + chunks * sealed.TAG


def test_a_changed_cut_reordered_or_renamed_file_fails():
    priv, pub = keypair()
    data = os.urandom(sealed.CHUNK * 2 + 5)
    blob, _ = roundtrip(priv, pub, data)

    def opens(b, name="r1", link="Link_x", key=priv):
        try:
            b"".join(sealed.open_sealed(key, sealed.FILE, link, name, io.BytesIO(b)))
            return True
        except sealed.SealError:
            return False

    assert opens(blob)
    flipped = bytearray(blob)
    flipped[sealed.HEADER + 100] ^= 1
    assert not opens(bytes(flipped))
    one = sealed.CHUNK + sealed.TAG
    assert not opens(blob[: sealed.HEADER + one]), "cut after a whole chunk"
    assert not opens(blob[: sealed.HEADER + 2 * one]), "the last chunk dropped"
    first, second = blob[sealed.HEADER : sealed.HEADER + one], blob[sealed.HEADER + one :][:one]
    swapped = blob[: sealed.HEADER] + second + first + blob[sealed.HEADER + 2 * one :]
    assert not opens(swapped)
    assert not opens(blob, name="r2"), "copied onto another document"
    assert not opens(blob, link="Link_y")
    assert not opens(blob, key=keypair()[0]), "not this copy's"
    assert not opens(b"MKR0" + blob[4:])


def signed_change(key, seq, server, link_id, **body):
    """A change as a peer sends it: its registry in the open, the rest sealed to this copy's
    key for the peer-to-here direction, and signed by the peer (link-protocol.md §4.4)."""
    from moolakata.links.keys import direction, fingerprint, public_of, unb64

    # A change reaching `seq`, from the one before it (link-protocol.md §4.4).
    since = seq - 1 if isinstance(seq, int) and not isinstance(seq, bool) else None
    part = {"upTo": seq, "from": since, "asOf": clock.now().isoformat(), **body}
    with server.db.tx(unscoped="test") as s:  # this server's link key is made on first use
        link = s.get(Link, link_id)
        way = direction(
            fingerprint(unb64(link.peerKey)), fingerprint(public_of(s, server.keys.secrets))
        )
        copy_key = unb64(link.copyPublicKey)
    return changes.sign(key, changes.seal_part(part, copy_key, way))


def test_changes_wait_in_the_inbox_and_apply_in_order_once_unlocked(server, setup):  # noqa: F811
    link_id, admin, jane, _ = setup
    peer = Ed25519PrivateKey.generate()
    with server.db.tx(unscoped="test") as s:
        s.get(Link, link_id).peerKey = b64(
            peer.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        )
    words = admin.post(f"/ui/api/settings/links/{link_id}/copy-key").json()["words"]
    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    item = {"id": "Acct_1", "kind": "account", "name": "Mom's IRA", "ownerName": "Candace"}
    changes.enqueue(
        server,
        link_id,
        signed_change(
            peer,
            1,
            server,
            link_id,
            full=True,
            items=[{**item, "viewers": [jane_id], "version": 1}],
        ),
    )
    changes.enqueue(
        server,
        link_id,
        signed_change(
            peer,
            2,
            server,
            link_id,
            items=[{**item, "name": "Mom's Roth IRA", "viewers": [jane_id], "version": 2}],
            docs=[
                {
                    "itemId": "Acct_1",
                    "path": "/accounts/Acct_1",
                    "viewer": jane_id,
                    "body": {"balance": "412880.00"},
                }
            ],
        ),
    )
    inbox = changes.waiting(server.config.data_dir, link_id)
    assert [p.name for p in inbox] == ["0000000001.mkc", "0000000002.mkc"]
    assert all(b"Roth" not in p.read_bytes() for p in inbox), "sealed: no names on disk"
    with server.db.read(unscoped="test") as s:
        assert s.get(Link, link_id).inboxAsOf is not None
    r = jane.post(f"/ui/api/linked/{link_id}/unlock", json={"words": " ".join(words)})
    assert r.status_code == 200
    assert changes.waiting(server.config.data_dir, link_id) == []
    with copy_engine(server, link_id).connect() as conn:
        rows = conn.execute(select(copydb.Item.c.name, copydb.Item.c.version)).all()
        assert rows == [("Mom's Roth IRA", 2)]
        doc = conn.execute(select(copydb.Doc.c.body)).scalar_one()
        assert json.loads(doc)["balance"] == "412880.00"
    # While it stays unlocked, a new change applies as it arrives.
    changes.enqueue(server, link_id, signed_change(peer, 3, server, link_id, removed=["Acct_1"]))
    with copy_engine(server, link_id).connect() as conn:
        assert conn.execute(select(copydb.Item.c.id)).all() == []


def _modes(top) -> dict[str, int]:
    """Every folder and file under `top`, and `top`, with its mode."""
    import stat

    return {
        str(p.relative_to(top.parent)): stat.S_IMODE(p.stat().st_mode)
        for p in [top, *top.rglob("*")]
    }


def _loosen(top) -> None:
    for p in [top, *top.rglob("*")]:
        os.chmod(p, 0o755 if p.is_dir() else 0o644)


def _private(modes: dict[str, int]) -> dict[str, int]:
    """What isn't as S14.2 has it: a folder 0700, a file 0600."""
    return {k: m for k, m in modes.items() if m not in (0o700, 0o600)}


def test_a_copys_files_are_0600_in_0700_folders(server, setup, tmp_path):  # noqa: F811
    """S14.2: a linked copy's files are the server's own as documents are, 0600 in folders of
    0700 (its hand-off and its inbox, its worker's folder and database, this server's own), set
    when written, and a folder made looser (by an image or a restore) set back at the next
    write into it."""
    from moolakata.links import receive

    link_id, admin, jane, _ = setup
    peer = Ed25519PrivateKey.generate()
    with server.db.tx(unscoped="test") as s:
        s.get(Link, link_id).peerKey = b64(
            peer.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        )
    words = admin.post(f"/ui/api/settings/links/{link_id}/copy-key").json()["words"]
    top = server.config.data_dir / "links"
    made = _modes(top)
    names = {k.split("/", 2)[-1] for k in made if k.count("/") >= 2}
    assert {"handoff", "handoff/inbox", "handoff/files", "worker", "server"} <= names
    assert _private(made) == {}
    _loosen(top)
    changes.enqueue(server, link_id, signed_change(peer, 1, server, link_id, items=[]))
    receive.keep_delivered(server, link_id, [b"sealed by the peer"])
    kept = _modes(top)
    assert any("/inbox/" in k for k in kept) and any("/incoming/" in k for k in kept)
    assert _private({k: m for k, m in kept.items() if "inbox" in k or "incoming" in k}) == {}
    assert kept["links"] == 0o700, "the folders above it too"
    _loosen(top)
    r = jane.post(f"/ui/api/linked/{link_id}/unlock", json={"words": " ".join(words)})
    assert r.status_code == 200
    with copy_engine(server, link_id).connect() as conn:
        conn.execute(select(copydb.Item.c.id)).all()
    opened = _modes(top)
    assert any(k.endswith("worker/shared.db") for k in opened)
    assert _private({k: m for k, m in opened.items() if "worker/" in k}) == {}
    # What is sent the peer waits in links-out, sealed by the same write.
    out = tmp_path / "out" / "a.mkr"
    sealed.write(out, [b"x"])
    assert _private(_modes(out.parent)) == {}


def test_a_change_sealed_to_another_copy_is_set_aside_by_its_worker(server, setup):  # noqa: F811
    """S11.9.5.3: the worker opens each staged change; one that doesn't open with this copy's
    key is refused, set aside with those after it in this server's own folder, the link shows
    refusing with the worker's reason, and everything is asked for."""
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

    link_id, admin, jane, _ = setup
    peer = Ed25519PrivateKey.generate()
    with server.db.tx(unscoped="test") as s:
        s.get(Link, link_id).peerKey = b64(
            peer.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        )
    words = admin.post(f"/ui/api/settings/links/{link_id}/copy-key").json()["words"]
    with server.db.tx(unscoped="test") as s:
        s.get(Link, link_id).needsFull = False
    other = X25519PrivateKey.generate().public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    elsewhere = changes.sign(
        peer,
        changes.seal_part(
            {"upTo": 1, "from": None, "full": True, "asOf": clock.now().isoformat()}, other, "x"
        ),
    )
    changes.enqueue(server, link_id, elsewhere)
    changes.enqueue(server, link_id, signed_change(peer, 2, server, link_id, items=[]))
    jane.post(f"/ui/api/linked/{link_id}/unlock", json={"words": " ".join(words)})
    assert changes.waiting(server.config.data_dir, link_id) == []
    aside = lcopy.server_folder(server.config.data_dir, link_id, "aside")
    assert len(list(aside.glob("*.mkc"))) == 2
    with server.db.read(unscoped="test") as s:
        link = s.get(Link, link_id)
        # The worker's own words, from its release, as they came (S11.9.5.3).
        assert kept.text_of(link, "refusal") == table.text("change-key-other", {"seq": "1"})
        assert link.needsFull and link.refusedRelease is not None and not link.refusedStuck
    with copy_engine(server, link_id).connect() as conn:
        assert conn.execute(select(copydb.Item.c.id)).all() == []


def test_an_inbox_at_its_cap_discards_nothing_and_waits_for_an_unlock(server, setup, monkeypatch):  # noqa: F811
    # S11.9.5.4: at its cap a locked copy keeps what it has, a change already on its way
    # included, and is *waiting for an unlock*: its exchanges ask for the registry alone, so
    # nothing is discarded and the link never asks for everything again.
    link_id, admin, _, _ = setup
    peer = Ed25519PrivateKey.generate()
    admin.post(f"/ui/api/settings/links/{link_id}/copy-key")
    server.copies.release(link_id)
    monkeypatch.setattr(workers, "MAX_CHANGES", 3)
    with server.db.tx(unscoped="test") as s:
        link = s.get(Link, link_id)
        link.peerKey = b64(peer.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))
        link.needsFull = False
    for n in range(1, 3):
        assert changes.enqueue(server, link_id, signed_change(peer, n, server, link_id))
    with server.db.read(unscoped="test") as s:
        assert workers.blocked(server, s.get(Link, link_id)) is None, "below its cap"
    for n in range(3, 5):
        assert changes.enqueue(server, link_id, signed_change(peer, n, server, link_id))
    kept = changes.waiting(server.config.data_dir, link_id)
    assert [p.name for p in kept] == [f"{n:010d}.mkc" for n in range(1, 5)]
    with server.db.read(unscoped="test") as s:
        link = s.get(Link, link_id)
        assert not link.needsFull
        assert workers.blocked(server, link) == "inbox full: waiting for an unlock"


def test_every_label_a_file_is_sealed_under_is_the_one_the_requirements_name():
    """S11.9.6.2: each kind of file, a linked copy's and the household's own documents (S9.2),
    is sealed under the label written for it, so a file can be checked against the text."""
    import re

    from moolakata import paths
    from moolakata.keys import files

    text = (paths.ROOT / "docs/requirements/S11-linked-servers-09-linked-copies.md").read_text()
    item = text[text.index("2. **Key**: HKDF-SHA256") : text.index("3. **Chunks**")]
    named = set(re.findall(r"`(moolakata [a-z ]+)`", re.sub(r"\s+", " ", item)))
    labels = {files.DOCUMENT, *(x.decode() for x in (sealed.FILE, sealed.CHANGE, sealed.ENTRY))}
    assert named == labels


def _opened_by_the_text(priv, label: bytes, link: str, name: str, blob: bytes) -> bytes:
    """A sealed file opened as S11.9.6 writes the format, using nothing of `sealed`: the
    header, the key, and each chunk's nonce and associated data."""
    assert blob[:4] == b"MKR1"
    one_time, salt, prefix = blob[4:36], blob[36:68], blob[68:75]
    assert struct.unpack(">I", blob[75:79]) == (64 * 1024,)
    shared = priv.exchange(X25519PublicKey.from_public_bytes(one_time))
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=label).derive(shared)
    body = blob[79:]
    pieces = [body[i : i + 64 * 1024 + 16] for i in range(0, len(body), 64 * 1024 + 16)] or [b""]
    out = []
    for n, piece in enumerate(pieces):
        flag = b"\x01" if n == len(pieces) - 1 else b"\x00"
        nonce = prefix + n.to_bytes(4, "big") + flag
        aad = b"".join(
            len(x).to_bytes(4, "big") + x
            for x in (link.encode(), name.encode(), n.to_bytes(4, "big"))
        )
        out.append(AESGCM(key).decrypt(nonce, piece, aad))
    return b"".join(out)


@pytest.mark.parametrize("label", [sealed.FILE, sealed.CHANGE, sealed.ENTRY])
def test_a_sealed_file_is_the_format_the_requirements_write(label):
    """S11.9.6: `MKR1`, the one-time key, a 32-byte salt, a 7-byte nonce prefix and the chunk
    size; the key HKDF-SHA256 over the exchange with the salt under the file's label; each
    64 KiB chunk AES-256-GCM, its nonce the prefix, a 4-byte counter and the last-chunk flag.
    So a file is opened from the text alone, whatever sizes its data arrived in."""
    priv, pub = keypair()
    data = os.urandom(sealed.CHUNK * 2 + 300)
    arrived = [data[:40_000], data[40_000:80_000], b"", data[80_000:80_001], data[80_001:]]
    blob = b"".join(sealed.seal(pub, label, "Link_x", "r1", arrived))
    assert _opened_by_the_text(priv, label, "Link_x", "r1", blob) == data
    assert len(blob) == sealed.HEADER + len(data) + 3 * sealed.TAG, "two whole chunks and a part"


def test_a_counter_takes_all_four_bytes():
    """S11.9.6.3: the chunk counter is 4 bytes, read without a sign, so a chunk's nonce is
    the prefix, the counter big-endian and the flag, up to the 2**32nd chunk."""
    prefix = bytes(range(7))
    assert sealed._nonce(prefix, 2**32 - 1, True) == prefix + b"\xff\xff\xff\xff\x01"
    assert sealed._nonce(prefix, 2**31, False) == prefix + b"\x80\x00\x00\x00\x00"
    assert sealed._nonce(prefix, 1, False) == prefix + b"\x00\x00\x00\x01\x00"


def test_a_file_that_doesnt_open_says_why_in_the_words_the_link_shows():
    """S11.9.5.3: a change that doesn't open is set aside and the link's error says why, in
    the words of the file's failure: not a sealed file, an unknown chunk size, or a chunk
    that fails its check."""
    priv, pub = keypair()
    blob, _ = roundtrip(priv, pub, b"a document")

    def why(b: bytes) -> str:
        with pytest.raises(sealed.SealError) as e:
            b"".join(sealed.open_sealed(priv, sealed.FILE, "Link_x", "r1", io.BytesIO(b)))
        return str(e.value)

    assert why(b"MKR0" + blob[4:]) == "not a sealed file"
    assert why(blob[: sealed.HEADER - 1]) == "not a sealed file"
    other = blob[:75] + struct.pack(">I", 32 * 1024) + blob[79:]
    assert why(other) == "an unknown chunk size"
    changed = bytearray(blob)
    changed[-1] ^= 1
    assert why(bytes(changed)) == "a chunk fails its check: the file was changed or cut off"


def test_a_file_is_written_under_a_temporary_name_and_renamed_once_whole(tmp_path):
    """S11.9.6.6: written under the name and `.tmp`, the suffix the documents' sweeper and a
    failed fetch remove, and renamed once whole; every piece is written, whatever its size,
    and the bytes written counted."""
    path = tmp_path / "files" / "a.mkr"
    sealed.write(path, [b"ab", b"", b"cde"])
    assert path.read_bytes() == b"abcde"
    assert [p.name for p in path.parent.iterdir()] == ["a.mkr"]

    def cut_off():
        yield b"half"
        raise OSError("the disk is full")

    again = path.with_name("b.mkr")
    with pytest.raises(OSError):
        sealed.write(again, cut_off())
    assert sorted(p.name for p in path.parent.iterdir()) == ["a.mkr", "b.mkr.tmp"]


def test_a_sealed_files_name_is_random_hex_and_its_suffix_alone():
    # S11.9.1: a sealed file's name is random so it says nothing of what it holds: hex, then
    # only the suffix asked for, none when none is.
    assert re.fullmatch(r"[0-9a-f]+", sealed.random_name())
    assert re.fullmatch(r"[0-9a-f]+\.mkr", sealed.random_name(".mkr"))
    assert sealed.random_name() != sealed.random_name()


def _sealing_of(priv, blob: bytes) -> tuple[bytes, bytes]:
    """A sealed file's key and nonce prefix, read back from its header with the copy's key."""
    eph = X25519PublicKey.from_public_bytes(blob[4:36])
    salt, prefix = blob[36:68], blob[68:75]
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=sealed.FILE).derive(
        priv.exchange(eph)
    )
    return key, prefix


def test_two_contents_under_one_file_id_never_share_a_key_or_a_nonce():
    # S11.9.6: a file is sealed the same way each time only for the same plain bytes; another
    # content under the same id, the same copy and direction has another key and other nonces,
    # so AES-GCM never seals two plaintexts under one key and nonce.
    priv, pub = keypair()
    secret, way, fid = b"s" * 32, "ab" * 8, "Docmt_1"
    one, other = b"first content" * 9000, b"other content" * 9000
    sha = {d: hashlib.sha256(d).hexdigest() for d in (one, other)}

    def sealed_of(data: bytes) -> bytes:
        return b"".join(sealed.seal_file(pub, way, fid, sha[data], secret, [data]))

    a, b = sealed_of(one), sealed_of(other)
    (key_a, prefix_a), (key_b, prefix_b) = _sealing_of(priv, a), _sealing_of(priv, b)
    assert key_a != key_b and prefix_a != prefix_b
    # Each nonce is the prefix, a counter and a flag: with the prefixes apart, none is shared.
    nonces = {d: {prefix + struct.pack(">I", n) + flag for n in range(3) for flag in (b"\0", b"\1")}
              for d, prefix in ((one, prefix_a), (other, prefix_b))}  # fmt: skip
    assert not nonces[one] & nonces[other]
    assert a[4:36] != b[4:36], "another one-time key"
    # The same content under the same id seals to the same bytes, every time it is sent.
    assert sealed_of(one) == a and sealed_of(other) == b
    assert b"".join(sealed.open_sealed(priv, sealed.FILE, way, fid, io.BytesIO(a))) == one


def _fields(*parts: bytes) -> bytes:
    """Fields as S11.9.6 joins them: each its length, 4 bytes big-endian, then its bytes."""
    return b"".join(len(x).to_bytes(4, "big") + x for x in parts)


def test_a_files_sealing_is_derived_as_written_a_known_answer():
    # S11.9.6, link-protocol.md: pinned, so a change to how a file's sealing is derived is
    # seen. The sealing secret from the link key under its own label; the seed from it over
    # the length-prefixed fields (the label, the copy's key, the direction, the file's id, the
    # content's hash); the one-time key, salt and nonce prefix from the seed; the header read
    # back as derived here from the text, and the whole sealed file's SHA-256 for fixed keys,
    # id and content of two chunks.
    priv = lcopy.private_key(bytes(range(16)))
    pub = priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    assert pub.hex() == "9a41cacaf390a6fbc4e61b69674a808ff61bc08852b655791f6c3739ed42f855"
    link_key = bytes(range(32))
    secret = HKDF(
        algorithm=hashes.SHA256(), length=32, salt=None, info=b"moolakata link file seal secret"
    ).derive(link_key)
    assert sealed.sealing_secret(link_key) == secret
    assert secret.hex() == "1810a3619efcc89ebe66df27cc7b182d4e39d539d344b325b1b1e444bacd1439"
    assert secret != link_key
    data = bytes(i % 251 for i in range(70_000))
    way, fid, sha = "ab" * 8, "Rcpt_kat", hashlib.sha256(data).hexdigest()
    out = b"".join(sealed.seal_file(pub, way, fid, sha, secret, [data]))
    label = b"moolakata link file seal"
    info = _fields(label, pub, way.encode(), fid.encode(), sha.encode())
    seed = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info).derive(secret)
    made = HKDF(algorithm=hashes.SHA256(), length=71, salt=None, info=label).derive(seed)
    eph = X25519PrivateKey.from_private_bytes(made[:32]).public_key()
    head = b"MKR1" + eph.public_bytes(Encoding.Raw, PublicFormat.Raw) + made[32:71]
    assert out[:75] == head and out[75:79] == struct.pack(">I", sealed.CHUNK)
    assert (len(out), hashlib.sha256(out).hexdigest()) == (
        70_111,
        "1e14cef821cd200eb39559b95e0dcca4a664811c6fc0ca99ef1c694011830805",
    )


def test_fields_are_length_prefixed_so_no_two_lists_read_as_one():
    # S11.9.6: joined by a separator, ("a\nb", "c") and ("a", "b\nc") would be the same bytes.
    assert sealed.fields(b"a\nb", b"c") != sealed.fields(b"a", b"b\nc")
    assert sealed.fields(b"ab", b"") != sealed.fields(b"a", b"b")
    assert sealed.fields(b"ab", b"c") == b"\0\0\0\x02ab\0\0\0\x01c"
    assert sealed.seed_of(b"s" * 32, b"k" * 32, "a\nb", "c", "0" * 64) != sealed.seed_of(
        b"s" * 32, b"k" * 32, "a", "b\nc", "0" * 64
    )


def test_bytes_not_their_stored_hash_are_never_sealed():
    # S11.9.6: the content is checked whole before any of it is sealed, so other bytes are
    # never sealed under the key and nonces of the content they are named as; nothing comes.
    _, pub = keypair()
    data = b"the file as it is now" * 1000
    stored = hashlib.sha256(b"the file as it was").hexdigest()
    with pytest.raises(sealed.SealError):
        sealed.seal_file(pub, "ab", "Docmt_1", stored, b"s" * 32, [data])
    got = []
    with pytest.raises(sealed.SealError):
        got.extend(sealed.seal_file(pub, "ab", "Docmt_1", stored, b"s" * 32, iter([data])))
    assert got == []


def test_a_document_changed_on_disk_is_never_sealed_for_a_link(monkeypatch):
    # S11.9.6: the source reads a document whole and checks it before sealing (`documents.whole`
    # raises the file's error), so no sealed bytes are made, named or sent.
    from types import SimpleNamespace

    from moolakata import documents
    from moolakata.keys.files import FileError
    from moolakata.links import serve

    def changed(srv, r):
        raise FileError("the document's file is not the one uploaded")

    monkeypatch.setattr(documents, "whole", changed)
    _, pub = keypair()
    r = SimpleNamespace(id="Docmt_1", fileId="f1", sha256="0" * 64)
    with pytest.raises(FileError):
        serve._sealed_of(object(), r, pub, "ab", b"s" * 32)
    serve._DIGESTS.clear()
    entry = {"id": "Docmt_1", "sha256": "0" * 64}
    assert serve.sealed_digest(object(), (pub, "ab", b"s" * 32), entry, {"fileId": "f1"}) is None


def test_the_sealed_digests_are_kept_by_the_sealing_secret_too(monkeypatch):
    # link-protocol.md §4.4: a digest worked out under one secret is never named for another.
    from moolakata import documents
    from moolakata.links import serve

    data = b"a document"
    monkeypatch.setattr(documents, "whole", lambda srv, r: data)
    _, pub = keypair()
    entry, stored = {"id": "Docmt_1", "sha256": hashlib.sha256(data).hexdigest()}, {"fileId": "f"}
    serve._DIGESTS.clear()
    one = serve.sealed_digest(object(), (pub, "ab", b"1" * 32), entry, stored)
    other = serve.sealed_digest(object(), (pub, "ab", b"2" * 32), entry, stored)
    assert one != other and len(serve._DIGESTS) == 2


# Low-order X25519 points: their exchange with any key is all zeros, which the library refuses.
LOW_ORDER = [bytes(32), b"\x01" + bytes(31)]


@pytest.mark.parametrize("bad", LOW_ORDER, ids=["zero", "one"])
def test_a_low_order_key_is_a_seal_error_never_a_value_error(bad):
    # S11.9.6: sealing to such a key, or opening a file whose one-time key is one, is a
    # SealError, which `place` and the window take as a file that does not open.
    with pytest.raises(sealed.SealError):
        b"".join(sealed.seal(bad, sealed.FILE, "L", "r1", [b"x"]))
    priv, pub = keypair()
    blob = bytearray(b"".join(sealed.seal(pub, sealed.FILE, "L", "r1", [b"x"])))
    blob[4:36] = bad
    with pytest.raises(sealed.SealError):
        b"".join(sealed.open_sealed(priv, sealed.FILE, "L", "r1", io.BytesIO(bytes(blob))))
    assert not sealed.usable_public(bad) and sealed.usable_public(pub)


@pytest.mark.parametrize("bad", LOW_ORDER, ids=["zero", "one"])
def test_a_low_order_copy_key_sent_by_a_peer_is_none(bad):
    # S11.9.6: a copy key no file can be sealed to is refused when it is received.
    from moolakata.links import manage

    _, pub = keypair()
    assert manage._copy_key(b64(bad)) is None
    assert manage._copy_key(b64(pub)) == b64(pub)
    assert manage._copy_key(b64(pub[:31])) is None and manage._copy_key(7) is None


def test_a_staged_files_name_is_its_id():
    # S11.9.1: a staged file is named by its id, so a name on disk leads to its record; an id
    # that could name something outside the folder is no name at all.
    fid = "Docmt_01kd8m3v5b0000000000000000"
    assert sealed.staged_name(fid) == fid + ".mkr"
    for bad in ("", "../x", "a/b", "a.b", "x" * 65, None):
        with pytest.raises(sealed.SealError):
            sealed.staged_name(bad)

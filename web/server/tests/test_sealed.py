"""Sealed files and the inbox (requirements S11.9.5, S11.9.6): streamed, chunked AES-256-GCM to
the copy's key, refusing any change to a file; changes applied in order once unlocked, each
signature checked."""

import hashlib
import io
import json
import os
import re
import struct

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
    assert not opens(blob, name="r2"), "copied onto another receipt"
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
    """S14.2: a linked copy's files are the server's own as receipts are, 0600 in folders of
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
        assert link.refusal.startswith("Change 1 does not open with this copy's key")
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
    """S11.9.6.2: each kind of file, a linked copy's and the household's own receipts (S9.2),
    is sealed under the label written for it, so a file can be checked against the text."""
    import re

    from moolakata import paths
    from moolakata.keys import files

    text = (paths.ROOT / "docs/requirements/S11-linked-servers-09-linked-copies.md").read_text()
    item = text[text.index("2. **Key**: HKDF-SHA256") : text.index("3. **Chunks**")]
    named = set(re.findall(r"`(moolakata [a-z ]+)`", re.sub(r"\s+", " ", item)))
    labels = {files.RECEIPT, *(x.decode() for x in (sealed.FILE, sealed.CHANGE, sealed.ENTRY))}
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
        out.append(AESGCM(key).decrypt(nonce, piece, f"{link}\n{name}\n{n}".encode()))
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
    blob, _ = roundtrip(priv, pub, b"a receipt")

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
    """S11.9.6.6: written under the name and `.tmp`, the suffix the receipts' sweeper and a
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
    secret, way, fid = b"s" * 32, "ab" * 8, "Rcpt_1"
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


def test_a_files_sealing_is_derived_as_written_a_known_answer():
    # S11.9.6: pinned, so a change to how a file's sealing is derived (from the source's
    # secret, the copy's key, the direction, the file's id and the hash of its content) is
    # seen: the header read back as the module's docstring derives it, and the whole sealed
    # file's SHA-256 for fixed keys, id and content of two chunks.
    priv = lcopy.private_key(bytes(range(16)))
    pub = priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    assert pub.hex() == "9a41cacaf390a6fbc4e61b69674a808ff61bc08852b655791f6c3739ed42f855"
    data = bytes(i % 251 for i in range(70_000))
    secret, way, fid, sha = b"k" * 32, "ab" * 8, "Rcpt_kat", hashlib.sha256(data).hexdigest()
    out = b"".join(sealed.seal_file(pub, way, fid, sha, secret, [data]))
    info = b"\n".join([b"moolakata link file seal", pub, way.encode(), fid.encode(), sha.encode()])
    seed = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info).derive(secret)
    made = HKDF(
        algorithm=hashes.SHA256(), length=71, salt=None, info=b"moolakata link file seal"
    ).derive(seed)
    eph = X25519PrivateKey.from_private_bytes(made[:32]).public_key()
    head = b"MKR1" + eph.public_bytes(Encoding.Raw, PublicFormat.Raw) + made[32:71]
    assert out[:75] == head and out[75:79] == struct.pack(">I", sealed.CHUNK)
    assert (len(out), hashlib.sha256(out).hexdigest()) == (
        70_111,
        "12e0c0732268d505560ab66d755c2ddfa6bafe6b99adfbd589d09d01d512a106",
    )


def test_a_staged_files_name_is_made_from_its_id_and_says_nothing_of_it():
    # S11.9.1: one id is always one name, another id another, 24 hex digits and the suffix:
    # neither the id nor the time an id carries shows in it.
    fid = "Rcpt_01kd8m3v5b0000000000000000"
    name = sealed.staged_name(fid)
    assert name == sealed.staged_name(fid) and name != sealed.staged_name(fid + "x")
    assert re.fullmatch(r"[0-9a-f]{24}\.mkr", name)
    assert name == hashlib.sha256(fid.encode()).hexdigest()[:24] + ".mkr"
    assert "Rcpt" not in name and "01kd8m3v5b" not in name

"""A change's two parts as they travel and wait (requirements S11.9.1, S11.9.5,
link-protocol.md §4.4): what its signature covers, what is sealed to the copy and what opens
from it, and what the inbox keeps beside it."""

import hashlib

import pytest

from moolakata import exactjson
from moolakata.links import changes, keys, sealed
from moolakata.links.copy import private_key, public_of

COPY_KEY = b"k" * 32
WAY = "aaaa>bbbb"


def _copy_public() -> bytes:
    return keys.unb64(public_of(COPY_KEY))


def test_a_changes_signature_covers_its_registry_and_its_sealed_parts_hash_as_canonical_json():
    # link-protocol.md §4.4: the signature is over the registry and the SHA-256 of `sealed`, as
    # canonical JSON (keys sorted, no spaces), so the peer's own signing reads the same bytes.
    # The keys come unsorted here, and `sealed` sorts ahead of `upTo`.
    change = {"upTo": 2, "asOf": "2024-07-01T00:00:00", "full": False, "signature": "c2ln"}
    assert changes._canonical(change) == b'{"asOf":"2024-07-01T00:00:00","full":false,"upTo":2}'
    digest = hashlib.sha256(b"sealed bytes").hexdigest()
    with_sealed = {**change, "sealed": keys.b64(b"sealed bytes")}
    assert changes._canonical(with_sealed) == (
        b'{"asOf":"2024-07-01T00:00:00","full":false,"sealed":"' + digest.encode() + b'","upTo":2}'
    )
    # So a sealed part swapped after signing fails the check.
    own = changes.Ed25519PrivateKey.generate()
    public = keys.raw_public(own.public_key())
    signed = changes.sign(own, with_sealed)
    changes.verify(public, signed)
    with pytest.raises(changes.ChangeError, match="fails its signature check"):
        changes.verify(public, {**signed, "sealed": keys.b64(b"other bytes")})


def test_without_the_copys_key_a_change_sends_its_registry_alone_and_no_receipts():
    # Nothing can be sealed to a copy that has no key yet, so neither its contents nor the
    # receipts they would bring are sent (S11.4).
    part = {
        "upTo": 1,
        "items": [{"id": "i1", "kind": "account", "name": "Checking"}],
        "files": [{"id": "f1", "itemId": "i1", "sha256": "0" * 64}],
        "docs": [{"itemId": "i1", "path": "p", "viewer": "u1", "body": {}}],
    }
    assert changes.seal_part(part, None, WAY) == {
        "upTo": 1,
        "items": [{"id": "i1", "kind": "account"}],
        "fetch": [],
    }


def test_a_change_sealed_to_the_copy_opens_to_what_was_sent_with_no_name_invented():
    # S11.9.1: the names, documents and files travel sealed; the copy opens them, its items'
    # names put back. An item sent without a name opens with none. The document is over one
    # 64 KiB chunk, so the sealed part opens from several.
    big = {"text": "x" * (sealed.CHUNK + 10)}
    part = {
        "upTo": 3,
        "asOf": "2024-07-01T00:00:00",
        "items": [
            {"id": "i1", "kind": "account", "name": "Checking"},
            {"id": "i2", "kind": "plan"},
        ],
        "docs": [{"itemId": "i1", "path": "p", "viewer": "u1", "body": big}],
        "files": [{"id": "f1", "itemId": "i1", "sha256": "0" * 64}],
        "filesRemoved": ["f0"],
    }
    out = changes.seal_part(part, _copy_public(), WAY)
    registry = {k: v for k, v in out.items() if k != "sealed"}
    assert registry == {
        "upTo": 3,
        "asOf": "2024-07-01T00:00:00",
        "items": [{"id": "i1", "kind": "account"}, {"id": "i2", "kind": "plan"}],
        "fetch": ["f1"],
    }
    opened = changes.open_part(private_key(COPY_KEY), registry, WAY, keys.unb64(out["sealed"]))
    assert opened == {
        **registry,
        "items": [
            {"id": "i1", "kind": "account", "name": "Checking"},
            {"id": "i2", "kind": "plan", "name": ""},
        ],
        "rows": [],
        "totals": [],
        "totalsRemoved": [],
        "docs": [{"itemId": "i1", "path": "p", "viewer": "u1", "body": big}],
        "docsRemoved": [],
        "files": [{"id": "f1", "itemId": "i1", "sha256": "0" * 64}],
        "filesRemoved": ["f0"],
    }


def test_an_item_its_sealed_part_doesnt_name_opens_with_an_empty_name():
    # A peer's sealed part may leave an item out of its names: the item opens with an empty
    # name, never one made up (link-protocol.md §4.4).
    raw = exactjson.dumps({"names": {}}, separators=(",", ":")).encode()
    sealed_part = b"".join(sealed.seal(_copy_public(), sealed.CHANGE, WAY, "4", [raw]))
    change = {"upTo": 4, "items": [{"id": "i1", "kind": "account"}]}
    assert changes.open_part(private_key(COPY_KEY), change, WAY, sealed_part) == {
        "upTo": 4,
        "items": [{"id": "i1", "kind": "account", "name": ""}],
        "rows": [],
        "totals": [],
        "totalsRemoved": [],
        "docs": [],
        "docsRemoved": [],
        "files": [],
        "filesRemoved": [],
    }


def _entry(d, name: str) -> dict:
    with open(d / f"{name}{changes.ENTRY}", "rb") as f:
        return exactjson.loads(
            b"".join(sealed.open_sealed(private_key(COPY_KEY), sealed.ENTRY, "Lnk_1", name, f))
        )


def test_an_inbox_entry_holds_the_registry_and_what_this_side_added_never_the_sealed_part_again(
    tmp_path,
):
    # S11.9.1, S11.9.10: beside the sealed part, kept as it came, its registry and this side's
    # own names, sealed to the copy; the sealed part isn't copied into the entry.
    change = {"upTo": 1, "items": [], "sealed": keys.b64(b"sealed bytes"), "signature": "c2ln"}
    local = {"fileNames": {"f1": "abc"}}
    changes.keep(tmp_path, "Lnk_1", "0000000001", change, local, _copy_public())
    assert _entry(tmp_path, "0000000001") == {
        "change": {"upTo": 1, "items": [], "signature": "c2ln"},
        "local": {"fileNames": {"f1": "abc"}},
    }
    assert (tmp_path / "0000000001.mks").read_bytes() == b"sealed bytes"
    # A paused link's change (link-protocol.md §4.3.6): no sealed part, so an empty one.
    paused = {"upTo": 1, "removed": ["i1"], "signature": "c2ln"}
    changes.keep(tmp_path, "Lnk_1", "0000000002", paused, None, _copy_public())
    assert _entry(tmp_path, "0000000002") == {"change": paused, "local": {}}
    assert (tmp_path / "0000000002.mks").read_bytes() == b""

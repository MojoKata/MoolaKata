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
    with pytest.raises(changes.ChangeError, match="is not signed by the linked server's key"):
        changes.verify(public, {**signed, "sealed": keys.b64(b"other bytes")})


FETCH = {"id": "f1", "name": "IMG_1.png", "sealedLength": 9, "sealedSha256": "a" * 64}


def test_without_the_copys_key_a_change_sends_its_registry_alone_and_no_files():
    # Nothing can be sealed to a copy that has no key yet, so neither its contents nor the
    # files they would bring are sent (S11.4); what it removes is named all the same.
    part = {
        "upTo": 1,
        "items": [{"id": "i1", "kind": "account", "name": "Checking"}],
        "files": [{"id": "f1", "itemId": "i1", "sha256": "0" * 64}],
        "fetch": [FETCH],
        "filesRemoved": ["f0"],
        "docs": [{"itemId": "i1", "path": "p", "viewer": "u1", "body": {}}],
    }
    assert changes.seal_part(part, None, WAY) == {
        "upTo": 1,
        "items": [{"id": "i1", "kind": "account"}],
        "fetch": [],
        "filesRemoved": ["f0"],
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
        "fetch": [FETCH],
        "filesRemoved": ["f0"],
    }
    out = changes.seal_part(part, _copy_public(), WAY)
    registry = {k: v for k, v in out.items() if k != "sealed"}
    # Each file to fetch by its id, name and sealed length and hash, and the files removed,
    # in the registry the receiving server keeps (link-protocol.md §4.4).
    assert registry == {
        "upTo": 3,
        "asOf": "2024-07-01T00:00:00",
        "items": [{"id": "i1", "kind": "account"}, {"id": "i2", "kind": "plan"}],
        "fetch": [FETCH],
        "filesRemoved": ["f0"],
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
    }


def _staged(d, name: str) -> tuple:
    with open(d / f"{name}{changes.STAGED}", "rb") as f:
        data = b"".join(sealed.open_sealed(private_key(COPY_KEY), sealed.ENTRY, "Lnk_1", name, f))
    return changes.unstaged(data)


def test_a_staged_change_is_the_change_as_it_came_sealed_to_the_copy(tmp_path):
    # S11.9.1, S11.9.10, link-protocol.md §4.4.4: a change waits as it came, its registry,
    # its signature and its sealed part's bytes untouched, the whole sealed to the copy's key,
    # so the folder names no one; this server never opens the sealed part.
    change = {"upTo": 1, "items": [], "sealed": keys.b64(b"sealed bytes"), "signature": "c2ln"}
    changes.keep(tmp_path, "Lnk_1", "0000000001", change, _copy_public())
    assert b"c2ln" not in (tmp_path / "0000000001.mkc").read_bytes()
    assert _staged(tmp_path, "0000000001") == (
        {"upTo": 1, "items": [], "signature": "c2ln"},
        b"sealed bytes",
    )
    # A paused link's change (link-protocol.md §4.3.6): no sealed part, and none staged.
    paused = {"upTo": 1, "removed": ["i1"], "signature": "c2ln"}
    changes.keep(tmp_path, "Lnk_1", "0000000002", paused, _copy_public())
    assert _staged(tmp_path, "0000000002") == (paused, None)


@pytest.mark.parametrize(
    "fetch",
    [
        [{**FETCH, "sealedSha256": "A" * 64}],
        [{**FETCH, "sealedSha256": "a" * 63}],
        [{**FETCH, "sealedLength": -1}],
        [{**FETCH, "sealedLength": True}],
        [{k: v for k, v in FETCH.items() if k != "name"}],
        [{**FETCH, "id": ""}],
        [{**FETCH, "id": "../../server/x"}],
        [{**FETCH, "id": "Docmt_1.mkr"}],
        [{**FETCH, "id": "x" * 65}],
        ["f1"],
        "f1",
    ],
    ids=repr,
)
def test_a_file_to_fetch_without_its_sealed_length_and_hash_is_refused(fetch):
    # link-protocol.md §4.4: each file the registry names to fetch carries its id, its name,
    # and the sealed length and SHA-256 the receiving server checks it by; one without is
    # refused whole, before any of it is kept.
    with pytest.raises(changes.ChangeError) as e:
        changes.required({"upTo": 3, "asOf": "2024-07-01T00:00:00", "fetch": fetch})
    assert str(e.value) == (
        "Change 3 names a file to fetch that is not whole: each needs an id that can name a file,"
        " and its sealed length and hash."
    )


def test_a_file_removed_by_no_id_is_refused():
    with pytest.raises(changes.ChangeError) as e:
        changes.required({"upTo": 3, "asOf": "2024-07-01T00:00:00", "filesRemoved": [1]})
    assert str(e.value) == "Change 3 names a file removed by no id."


def test_a_files_name_is_one_line_cut_to_its_bound():
    assert changes.file_name({"name": "a\nb" + "c" * 200}) == "a b" + "c" * 117
    assert changes.file_name({"name": ""}) == "a file"
    assert changes.file_name({}) == "a file"

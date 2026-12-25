"""A pulled change's way into a linked copy's inbox (requirements S11.9.4, S11.9.5): kept only
once the copy has a key and only when there is something to keep, up to the inbox's cap, and
applied as it arrives while the copy is open, which is no person's use of it."""

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from test_copies import setup  # noqa: F401
from test_sealed import signed_change

from moolakata import clock
from moolakata.links import changes, copies, keys
from moolakata.store.entities.links import Link


def _peer(server, link_id) -> Ed25519PrivateKey:
    """The peer's link key, named on the link so its changes' signatures check."""
    peer = Ed25519PrivateKey.generate()
    with server.db.tx(unscoped="test") as s:
        s.get(Link, link_id).peerKey = keys.b64(keys.raw_public(peer.public_key()))
    return peer


def _keyed(server, admin, link_id) -> list[str]:
    """The copy's access key made and the full pull it asks for done, so `needsFull` is
    clear; the copy left locked, so what is kept waits."""
    words = admin.post(f"/ui/api/settings/links/{link_id}/copy-key").json()["words"]
    with server.db.tx(unscoped="test") as s:
        s.get(Link, link_id).needsFull = False
    server.copies.release(link_id)
    return words


def _link(server, link_id) -> tuple:
    with server.db.read(unscoped="test") as s:
        row = s.get(Link, link_id)
        return row.needsFull, row.inboxAsOf


def test_before_the_copy_has_a_key_a_change_is_taken_and_nothing_kept(server, setup):  # noqa: F811
    # S11.9.2.2: nothing can be sealed to a copy without a key, so nothing waits for it; the
    # change is still taken (never an overflow), its registry being in the main database.
    link_id, _, _, _ = setup
    change = {"seq": 1, "asOf": clock.now().isoformat(), "sealed": keys.b64(b"sealed elsewhere")}
    assert changes.enqueue(server, link_id, change) is True
    assert not changes.inbox(server.config.data_dir, link_id).exists()
    assert _link(server, link_id) == (False, None)


def test_with_a_key_only_a_sealed_part_or_a_paused_links_removals_wait(server, setup):  # noqa: F811
    # A change sent before the source had the copy's key carries its registry alone: nothing
    # to keep. A paused link's removals carry no sealed part either, yet wait to be applied to
    # the copy (link-protocol.md §4.3.6), staged as they came, sealed to the copy's key.
    link_id, admin, _, _ = setup
    _keyed(server, admin, link_id)
    at = clock.now().isoformat()
    assert changes.enqueue(server, link_id, {"upTo": 1, "asOf": at, "items": []}) is True
    assert changes.waiting(server.config.data_dir, link_id) == []
    assert _link(server, link_id) == (False, None)
    removals = {"upTo": 1, "asOf": at, "removed": ["Acct_x"]}
    assert changes.enqueue(server, link_id, removals) is True
    (kept,) = changes.waiting(server.config.data_dir, link_id)
    assert kept.name == "0000000001.mkc" and b"Acct_x" not in kept.read_bytes()
    assert _link(server, link_id)[1] is not None


def _staged(server, link_id) -> int:
    return sum(p.stat().st_size for p in changes.waiting(server.config.data_dir, link_id))


def test_an_inbox_at_exactly_its_cap_keeps_every_change(server, setup, monkeypatch):  # noqa: F811
    # S11.9.5.4: the cap is 500 MB of staged changes; here it is set to exactly the two
    # changes staged, so the second brings the inbox to the cap, not past it.
    from moolakata.links import workers

    link_id, admin, _, _ = setup
    peer = _peer(server, link_id)
    _keyed(server, admin, link_id)
    for n in (1, 2):
        assert changes.enqueue(server, link_id, signed_change(peer, n, server, link_id, items=[]))
    kept = changes.waiting(server.config.data_dir, link_id)
    assert [p.name for p in kept] == ["0000000001.mkc", "0000000002.mkc"]
    size = _staged(server, link_id)
    monkeypatch.setattr(workers, "MAX_BYTES", size + 1)
    assert not workers.at_cap(server.config.data_dir, link_id)
    monkeypatch.setattr(workers, "MAX_BYTES", size)
    assert workers.at_cap(server.config.data_dir, link_id)
    needs_full, as_of = _link(server, link_id)
    assert needs_full is False and as_of is not None


def test_an_inbox_past_its_cap_keeps_what_it_has(server, setup, monkeypatch):  # noqa: F811
    # S11.9.5.4: at its cap the server takes no more data for the link and keeps what it has,
    # so nothing is discarded or sent twice: the link never asks for everything again.
    from moolakata.links import workers

    link_id, admin, _, _ = setup
    peer = _peer(server, link_id)
    _keyed(server, admin, link_id)
    changes.enqueue(server, link_id, signed_change(peer, 1, server, link_id, items=[]))
    monkeypatch.setattr(workers, "MAX_BYTES", _staged(server, link_id))
    changes.enqueue(server, link_id, signed_change(peer, 2, server, link_id, items=[]))
    kept = changes.waiting(server.config.data_dir, link_id)
    assert [p.name for p in kept] == ["0000000001.mkc", "0000000002.mkc"]
    assert _link(server, link_id)[0] is False


def test_applying_a_change_to_an_open_copy_is_not_a_use_of_it(server, setup):  # noqa: F811
    # S11.9.4.1: the key is released after an hour unused, and *used* is a read made for a
    # person; background work such as applying a pull doesn't count, so a copy left open
    # while changes arrive still locks an hour after the person's last use.
    link_id, admin, jane, _ = setup
    peer = _peer(server, link_id)
    words = _keyed(server, admin, link_id)
    now = [1000.0]
    server.copies.clock = lambda: now[0]
    r = jane.post(f"/ui/api/linked/{link_id}/unlock", json={"words": " ".join(words)})
    assert r.status_code == 200, r.text
    now[0] += 59 * 60
    assert changes.enqueue(server, link_id, signed_change(peer, 1, server, link_id, items=[]))
    assert changes.waiting(server.config.data_dir, link_id) == [], "applied as it arrived"
    now[0] += 2 * 60
    assert copies.sweep(server) == [link_id]

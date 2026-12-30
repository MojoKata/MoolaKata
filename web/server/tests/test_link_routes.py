"""The /link listener's finder (links/routes.py; requirements S11.1.3, S11.2): which link a
signed call is from, and whether its state allows the call (link-protocol.md §7)."""

import datetime as dt

import pytest

from moolakata import ids
from moolakata.ids import SYSTEM
from moolakata.links import keys, routes, signing
from moolakata.store.entities.links import Link

STATES = ("invited", "requested", "pending", "active", "paused", "ended")

# The states each call is answered in (link-protocol.md §4, §6).
ALLOWED = {
    "ping": {"requested", "pending", "active", "paused"},
    "exchange": {"pending", "active", "paused"},
    "next": {"active"},
    "deliver": {"active", "paused"},
    "file": {"active"},
    "certificate": {"active", "paused"},
    "end": {"requested", "pending", "active", "paused"},
}


def _link(
    srv, peer: bytes, state: str = "active", deleted: bool = False, until: dt.datetime | None = None
) -> str:
    """A link with the peer whose link key is `peer`; `deleted`, one put aside for a new link;
    `until`, the end of its pause."""
    with srv.db.tx(unscoped="test") as s:
        row = Link(
            createdById=SYSTEM,
            id=ids.new_id("Link"),
            state=state,
            role="inviter",
            address="https://peer.test",
            peerKey=keys.b64(peer),
            deletedAt=dt.datetime(2026, 3, 1, tzinfo=dt.UTC) if deleted else None,
            deletedById=SYSTEM if deleted else None,
            pausedUntil=until,
        )
        s.add(row)
        return row.id


def _caller(peer: bytes) -> signing.Caller:
    return signing.Caller(public=peer, nonce="n-1")


def test_a_call_is_found_by_the_callers_own_live_link_and_counts_against_it(server):
    """S11.2: a signed call is from the live link whose peer key signed it; another peer's
    link, and the caller's own link put aside for this one, are not it. Its calls count
    against that link (S13.7.5.4)."""
    _link(server, b"o" * 32)
    _link(server, b"m" * 32, state="ended", deleted=True)
    live = _link(server, b"m" * 32)
    link, counted = routes.link_in("ping")(server, _caller(b"m" * 32))
    assert (link.id, link.state, counted) == (live, "active", live)


@pytest.mark.parametrize("put_aside", [False, True], ids=["stranger", "put-aside"])
def test_a_caller_with_no_live_link_here_is_refused_as_not_linked(server, put_aside):
    """link-protocol.md §7: a key with no link here, though other servers have one, or whose
    only link here was put aside, is refused `not-linked`, with a message for its log."""
    _link(server, b"o" * 32)
    if put_aside:
        _link(server, b"m" * 32, state="ended", deleted=True)
    with pytest.raises(signing.Refused) as e:
        routes.link_in("ping")(server, _caller(b"m" * 32))
    assert (e.value.code, e.value.retry_after) == ("not-linked", None)
    assert isinstance(e.value.message, str) and e.value.message


def test_a_call_the_links_state_doesnt_allow_is_refused_naming_the_state(server):
    """link-protocol.md §7: each call is answered only in the states that allow it; in any
    other the link is refused `link-<state>`."""
    peers = {state: _link(server, state.encode().ljust(32, b"-"), state) for state in STATES}
    got = {}
    for name in ALLOWED:
        find = routes.link_in(name)
        for state in STATES:
            try:
                link, _ = find(server, _caller(state.encode().ljust(32, b"-")))
                got[name, state] = link.id
            except signing.Refused as e:
                got[name, state] = e.code
    assert got == {
        (name, state): peers[state] if state in allowed else f"link-{state}"
        for name, allowed in ALLOWED.items()
        for state in STATES
    }


def test_a_refusal_for_the_links_state_has_words_and_a_pause_says_until_when(server):
    """link-protocol.md §4.3.6, §7: every refusal carries a message; a paused side's says until
    when its pause ends, and says no end where none was set. A link no longer paused says
    none, though a pause the peer ended keeps its end on the row (`answer_end`)."""
    until = dt.datetime(2026, 3, 2, 14, 5, tzinfo=dt.UTC)
    _link(server, b"p" * 32, "paused", until=until)
    _link(server, b"q" * 32, "paused")
    _link(server, b"e" * 32, "ended", until=until)
    _link(server, b"i" * 32, "invited", until=until)

    def refused(peer: bytes, call: str) -> signing.Refused:
        with pytest.raises(signing.Refused) as e:
            routes.link_in(call)(server, _caller(peer))
        return e.value

    paused = refused(b"p" * 32, "next")
    assert paused.code == "link-paused" and "until Mar 2, 14:05 UTC" in paused.message
    for peer, call, code in [
        (b"q" * 32, "next", "link-paused"),
        (b"e" * 32, "ping", "link-ended"),
        (b"i" * 32, "ping", "link-invited"),
    ]:
        e = refused(peer, call)
        assert e.code == code and isinstance(e.message, str) and e.message
        assert "until" not in e.message


def test_documents_delivered_ahead_are_held_by_link_until_their_change_takes_them():
    """§4.3.4: each link's documents delivered before their change are held as their ids and the
    names they were kept under; the change takes them all at once, leaving nothing for that
    link, while another link's stay, their names kept from the sweeper meanwhile."""
    held = routes.Delivered()
    held.put("Link_a", "Docmt_1", "one.mkr")
    held.put("Link_a", "Docmt_2", "two.mkr")
    held.put("Link_b", "Docmt_1", "other.mkr")
    assert held.names("Link_a") == {"one.mkr", "two.mkr"}
    assert held.take("Link_a") == {"Docmt_1": "one.mkr", "Docmt_2": "two.mkr"}
    assert (held.take("Link_a"), held.names("Link_a")) == (None, set())
    assert held.names("Link_b") == {"other.mkr"}

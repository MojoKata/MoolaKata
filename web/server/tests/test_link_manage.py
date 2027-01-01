"""Making and keeping links on their own (links/manage.py; requirements S11.1, S11.3, S11.6), in
process, without a second server: the directory this server sends a peer at every exchange, an
invitation, a signed call's answers as the link keeps them, and certificate keys announced and
accepted (link-protocol.md §4.5). The peer's side of a call is stood in for at `client.call`, the
network's edge: what it answers, refuses, and the pinned certificate key it answers over."""

import datetime as dt
import hashlib
import json
import threading

import kept_words as stored
import pytest
from conftest import make_user, sign_in
from edits import attach, make, saved, share
from sqlalchemy import select

from moolakata import certs, clock, exactjson, ids, people, settings, words
from moolakata.ids import SYSTEM
from moolakata.links import PROTOCOL, changes, client, keys, manage, sealed, serve, signing
from moolakata.links import copy as lcopy
from moolakata.store.entities.core import Activity, Secret
from moolakata.store.entities.education import Person
from moolakata.store.entities.links import Link, LinkedItem, LinkFile
from moolakata.store.entities.users import User

NOW = dt.datetime(2026, 3, 2, 9, 30, tzinfo=dt.UTC)
EARLIER = NOW - dt.timedelta(days=2)
# Certificate keys' fingerprints: the one pinned, the next the peer announced, one it didn't.
PINNED, NEXT, ROGUE = "aa" * 32, "bb" * 32, "cc" * 32


def _both_row_orders(srv) -> list[dict]:
    """The directory read twice: as the database gives unordered rows, then with SQLite's
    `reverse_unordered_selects` on, so an order resting on the rows' own comes out different."""
    out = []
    with srv.db.read(unscoped="test") as s:
        try:
            for reverse in ("OFF", "ON"):
                s.connection().exec_driver_sql(f"PRAGMA reverse_unordered_selects = {reverse}")
                out.append(manage.directory(s))
        finally:
            s.connection().exec_driver_sql("PRAGMA reverse_unordered_selects = OFF")
    return out


def test_a_directory_lists_this_servers_active_users_by_name_each_whole(server):
    """S11.3: the household and this server's own active users, by display name, each with
    the fields the peer shows; a user switched off, or a removed one, is left out, whatever
    session reads it (the exchange reads as the server)."""
    make_user(server, "zed", email="zed@home.lan", sex="female")
    make_user(server, "bea", email="bea@home.lan", sex="male")
    cal = make_user(server, "cal")
    dee = make_user(server, "dee")
    with server.db.tx(unscoped="test") as s:
        s.get(User, cal.id).active = False
        # Nothing removes a user of this server's own; the query states it all the same.
        s.get(User, dee.id).mark_deleted(SYSTEM, clock.now())
        household = manage.household(s)
        users = {u.username: u.id for u in s.scalars(select(User))}
    want = {
        "household": household,
        "users": [
            {
                "id": users["admin"],
                "username": "admin",
                "displayName": "Ada Admin",
                "email": "admin@home.lan",
                "sex": "male",
            },
            {
                "id": users["bea"],
                "username": "bea",
                "displayName": "Bea",
                "email": "bea@home.lan",
                "sex": "male",
            },
            {
                "id": users["zed"],
                "username": "zed",
                "displayName": "Zed",
                "email": "zed@home.lan",
                "sex": "female",
            },
        ],
    }
    assert _both_row_orders(server) == [want, want]


# ---------- a signed call's answers, as the link keeps them (S11.6, link-protocol.md §4.5)


class Peer:
    """The other server, as `client.call` would reach it: `answer(path, data)` gives its
    answer or raises its refusal, and `presents` is the pinned certificate key an answer comes
    over (None: none pinned was presented). Each call made is kept in `calls`."""

    def __init__(self):
        self.calls: list[tuple[str, str, dict | None]] = []
        self.pins: list[frozenset[str] | None] = []  # the certificate keys each call pinned
        self.answer = lambda path, data: {"ok": True}
        self.presents: str | None = None

    def call(self, srv, address, peer_key, path, data=None, pins=None, seen=None):
        self.calls.append((address, path, data))
        self.pins.append(pins)
        out = self.answer(path, data)
        if self.presents and seen is not None:
            seen.append(self.presents)
        return out


@pytest.fixture
def peer(monkeypatch) -> Peer:
    p = Peer()
    monkeypatch.setattr(client, "call", p.call)
    monkeypatch.setattr(clock, "_fixed", NOW)
    return p


def _refusing(error: client.LinkError):
    def answer(path, data):
        raise error

    return answer


def _new_key() -> bytes:
    """A peer's link key, its public half raw."""
    return keys.raw_public(signing.Ed25519PrivateKey.generate().public_key())


def _link(srv, state: str = "active", address: str = "https://peer.test", **fields) -> str:
    fields.setdefault("peerKey", keys.b64(_new_key()))
    with srv.db.tx(unscoped="test") as s:
        row = Link(
            id=ids.new_id("Link"),
            state=state,
            role="inviter",
            address=address,
            **{"createdById": SYSTEM, **fields},
        )
        s.add(row)
        return row.id


def _row(srv, link_id: str) -> Link:
    with srv.db.read(unscoped="test") as s:
        return s.get(Link, link_id)


def _admin(srv) -> str:
    with srv.db.read(unscoped="test") as s:
        return s.scalars(select(User.id).where(User.username == "admin")).one()


def _activity_since(srv, before: set[str]) -> list[tuple]:
    """The activity recorded since `before` (the ids there were): its kind, who did it, what
    it is about, and whether it is for admins."""
    with srv.db.read(unscoped="test") as s:
        return [
            (e.kind, e.actorId, e.subjectKind, e.subjectId, e.forAdmins)
            for e in s.scalars(select(Activity))
            if e.id not in before
        ]


def _activity_ids(srv) -> set[str]:
    with srv.db.read(unscoped="test") as s:
        return set(s.scalars(select(Activity.id)))


def test_a_certificate_key_presented_unannounced_waits_for_an_admin_and_the_link_says_so(
    server, peer
):
    """§4.5: the key is kept for an admin to accept, the link shows the refusal and has failed
    since the first such call; accepted, it is the one pinned, the failure gone, and the
    acceptance is in the admins' activity naming the admin."""
    said = "peer.test presented a certificate key other than the one this link was made with."
    peer.answer = _refusing(client.LinkError("certificate-changed", said=said, offered=ROGUE))
    first = _link(server, peerCert=PINNED, peerCertNext=NEXT)
    again = _link(
        server, peerCert=PINNED, **stored.columns("lastError", "unreachable"), failingSince=EARLIER
    )
    for link_id in (first, again):
        with pytest.raises(client.LinkError) as e:
            manage.call(server, link_id, "/link/v1/ping")
        assert e.value.code == "certificate-changed"
    row = _row(server, first)
    assert (row.peerCert, row.peerCertNext, row.peerCertOffered) == (PINNED, NEXT, ROGUE)
    assert (stored.text_of(row, "lastError"), row.failingSince) == (said, NOW)
    row = _row(server, again)
    assert (row.peerCertOffered, stored.text_of(row, "lastError"), row.failingSince) == (
        ROGUE,
        said,
        EARLIER,
    )

    admin, before = _admin(server), _activity_ids(server)
    manage.accept_certificate(server, first, admin)
    row = _row(server, first)
    assert (row.peerCert, row.peerCertNext, row.peerCertOffered) == (ROGUE, None, None)
    assert (stored.text_of(row, "lastError"), row.failingSince) == (None, None)
    assert _activity_since(server, before) == [
        ("link.certificate-accepted", admin, "link", first, True)
    ]


def test_a_peer_with_no_link_with_this_one_marks_the_link_broken_and_says_what_to_do(server, peer):
    """S11.6: `not-linked` marks a pending, active or paused link broken, never ends it; the
    link says to end it or link again and has failed since the first failure. An ended or new
    link takes no mark, but says so all the same, and the peer's refusal is what the caller
    gets."""
    said = words.text("link-gone-there")
    peer.answer = _refusing(client.LinkError("not-linked", said="no such link"))
    fresh = _link(server)
    failing = _link(server, state="paused", failingSince=EARLIER)
    ended = _link(server, state="ended")
    for link_id in (fresh, failing, ended):
        with pytest.raises(client.LinkError) as e:
            manage.call(server, link_id, "/link/v1/exchange", {})
        assert (e.value.code, e.value.message) == ("not-linked", "no such link")
    got = {
        link_id: (r.state, r.brokenAt, stored.text_of(r, "lastError"), r.failingSince)
        for link_id in (fresh, failing, ended)
        for r in [_row(server, link_id)]
    }
    assert got == {
        fresh: ("active", NOW, said, NOW),
        failing: ("paused", NOW, said, EARLIER),
        ended: ("ended", None, said, NOW),
    }


def test_an_answer_over_the_pinned_certificate_keeps_it_and_one_over_the_announced_pins_it(
    server, peer
):
    """§4.5: the peer's next key, announced, becomes the one pinned at the first answer over
    it; an answer over the pinned key, or over none pinned, changes nothing."""
    alone = _link(server, peerCert=PINNED)
    waiting = _link(server, peerCert=PINNED, peerCertNext=NEXT)
    peer.presents = PINNED
    assert manage.call(server, alone, "/link/v1/ping") == {"ok": True}
    assert manage.call(server, waiting, "/link/v1/ping") == {"ok": True}
    assert (_row(server, alone).peerCert, _row(server, alone).peerCertNext) == (PINNED, None)
    assert (_row(server, waiting).peerCert, _row(server, waiting).peerCertNext) == (PINNED, NEXT)
    peer.presents = None
    manage.call(server, waiting, "/link/v1/ping")
    assert (_row(server, waiting).peerCert, _row(server, waiting).peerCertNext) == (PINNED, NEXT)
    peer.presents = NEXT
    manage.call(server, waiting, "/link/v1/ping")
    assert (_row(server, waiting).peerCert, _row(server, waiting).peerCertNext) == (NEXT, None)


def test_an_announcement_of_no_new_certificate_key_changes_nothing(server):
    """§4.5: only a fingerprint other than the pinned one is kept as the next; anything else
    leaves the link's keys and its failure as they were."""
    alone = _link(
        server, peerCert=PINNED, **stored.columns("lastError", "unreachable"), failingSince=EARLIER
    )
    waiting = _link(server, peerCert=PINNED, peerCertNext=NEXT)
    for link_id in (alone, waiting):
        for said in ("not one", PINNED, None):
            row = _row(server, link_id)
            assert manage.answer_certificate(server, row, {"fingerprint": said}) == {"ok": True}
    row = _row(server, alone)
    assert (row.peerCert, row.peerCertNext, row.peerCertOffered) == (PINNED, None, None)
    assert (stored.text_of(row, "lastError"), row.failingSince) == ("unreachable", EARLIER)
    row = _row(server, waiting)
    assert (row.peerCert, row.peerCertNext, row.peerCertOffered) == (PINNED, NEXT, None)


# ---------- this server's own certificate key, announced (link-protocol.md §4.5)

OWN = "dd" * 32


def test_a_removed_link_is_never_asked_to_hear_a_new_certificate(server, peer, monkeypatch):
    """link-protocol.md §4.5: a removed link is told nothing. Kept as a second guard behind
    the call's own refusal of a removed link: only the links the run asks for show it."""
    monkeypatch.setattr(certs, "own_key_read", lambda srv, use="link": OWN)
    removed = _link(server, address="https://removed.test")
    with server.db.tx(unscoped="test") as s:
        s.get(Link, removed).mark_deleted(SYSTEM, EARLIER)
    asked: list[str] = []
    real = manage.call
    monkeypatch.setattr(
        manage, "call", lambda srv, link_id, *a: asked.append(link_id) or real(srv, link_id, *a)
    )
    assert manage.announce_certificate(server) == 0
    assert asked == []


def test_a_link_ended_answer_to_this_sides_own_end_ends_nothing_more(server, peer):
    """S11.6: this side's `end` answered `link-ended` is its own end echoed, never the peer
    ending the link. Kept as a second guard behind the lifecycle (an ended link takes no new
    end): shown on a link still active, which only a hand-made row is at that call."""
    link_id = _link(server)
    peer.answer = _refusing(
        client.LinkError(
            "link-ended",
            *client.refusal("link-ended", 403)[:1],
            **client.refusal("link-ended", 403)[1],
        )
    )
    with pytest.raises(client.LinkError):
        manage.call(server, link_id, "/link/v1/end")
    assert _row(server, link_id).state == "active"
    with pytest.raises(client.LinkError):
        manage.call(server, link_id, "/link/v1/ping")
    assert _row(server, link_id).state == "ended"


def test_a_new_certificate_is_told_to_each_active_or_paused_link_not_yet_told_it(
    server, peer, monkeypatch
):
    """Each active or paused link that hasn't confirmed this key is told it, signed, and keeps
    that it was; one told it already, a link in any other state, and a removed link are not."""
    monkeypatch.setattr(certs, "own_key_read", lambda srv, use="link": OWN)
    told = {
        "active": _link(server, address="https://active.test"),
        "paused": _link(server, "paused", "https://paused.test", ownCertTold="ee" * 32),
    }
    untold = {
        "told already": _link(server, address="https://told.test", ownCertTold=OWN),
        **{
            state: _link(server, state, f"https://{state}.test")
            for state in ("invited", "requested", "pending", "ended")
        },
    }
    removed = _link(server, address="https://removed.test")
    with server.db.tx(unscoped="test") as s:
        s.get(Link, removed).mark_deleted(SYSTEM, EARLIER)
    assert manage.announce_certificate(server) == 2
    assert sorted(peer.calls) == [
        ("https://active.test", "/link/v1/certificate", {"fingerprint": OWN}),
        ("https://paused.test", "/link/v1/certificate", {"fingerprint": OWN}),
    ]
    assert {k: _row(server, v).ownCertTold for k, v in told.items()} == {
        "active": OWN,
        "paused": OWN,
    }
    assert _row(server, untold["pending"]).ownCertTold is None


def test_a_link_that_cant_be_told_now_keeps_none_of_the_others_from_being_told(
    server, peer, monkeypatch
):
    """The one not reached is told at the next run; the rest are told at this one."""
    monkeypatch.setattr(certs, "own_key_read", lambda srv, use="link": OWN)
    links = [_link(server, address=f"https://peer-{n}.test") for n in range(3)]

    def answer(path, data):
        if len(peer.calls) == 1:
            raise client.LinkError("unreachable", said="https://peer-?.test did not answer.")
        return {"ok": True}

    peer.answer = answer
    assert manage.announce_certificate(server) == 2
    assert len(peer.calls) == 3, "each is called"
    missed = peer.calls[0][0]
    told = {_row(server, i).address: _row(server, i).ownCertTold for i in links}
    assert told == {a: (None if a == missed else OWN) for a in told}


# ---------- an invitation (S11.1.1, link-protocol.md §4.1)


def test_an_invitation_is_a_link_waiting_for_the_other_server_and_a_code_shown_once(
    server, monkeypatch
):
    """The code carries this server's link address, its link key's fingerprint, a one-time
    secret, of which the link keeps only the hash, for 24 hours, and its own certificate's key.
    The link names the admin who made it, as does the link key when the invitation makes it,
    and the invitation is in the admins' activity."""
    monkeypatch.setattr(clock, "_fixed", NOW)
    monkeypatch.setattr(certs, "own_key_read", lambda srv, use="link": OWN)
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "publicUrl", "https://home.test", SYSTEM)
    admin, before = _admin(server), _activity_ids(server)
    link, code = manage.invite(server, admin)
    c = manage.decode_code(code)
    assert c == {
        "a": "https://home.test",
        "f": keys.own_public(server)[1],
        "c": c["c"],
        "t": OWN,
    }
    row = _row(server, link.id)
    assert (row.state, row.role, row.createdById) == ("invited", "inviter", admin)
    assert row.codeHash == hashlib.sha256(c["c"].encode()).hexdigest()
    assert row.codeExpiresAt == NOW + dt.timedelta(hours=24)
    assert (row.address, row.peerKey) == (None, None)
    with server.db.read(unscoped="test") as s:
        key = s.scalars(select(Secret).where(Secret.recordType == "Setting")).one()
        assert (key.recordId, key.field, key.setById) == ("link", "privateKey", admin)
    assert _activity_since(server, before) == [("link.invited", admin, "link", link.id, True)]


# ---------- joining with a code (S11.1.2, S11.6, link-protocol.md §4.1)

# The inviting server's certificate key, as its code names it.
THEIRS = "ab" * 32


class Inviter:
    """The inviting server's unsigned hello, as `client.hello` would reach it: `answer` is
    what it says, and each hello made is kept in `hellos` with the certificate keys it
    pinned."""

    def __init__(self):
        self.key = _new_key()
        self.answer = {"protocol": 3, "key": keys.b64(self.key)}
        self.hellos: list[tuple[str, frozenset[str] | None]] = []

    def hello(self, srv, address, pins=None):
        self.hellos.append((address, pins))
        return self.answer

    def code(self, cert: str | None = THEIRS) -> str:
        return manage.encode_code(
            "https://peer.test/", keys.fingerprint(self.key), "one-time", cert
        )


@pytest.fixture
def inviter(server, peer, monkeypatch) -> Inviter:
    """The inviting server, answering a join with its version; this server's link address
    set, and its own certificate's key `OWN`."""
    i = Inviter()
    monkeypatch.setattr(client, "hello", i.hello)
    monkeypatch.setattr(certs, "own_key_read", lambda srv, use="link": OWN)
    peer.answer = lambda path, data: {"version": "1.4.0"}
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "publicUrl", "https://home.test", SYSTEM)
    return i


def test_joining_checks_the_inviters_key_then_asks_it_to_link_and_waits_for_its_admin(
    server, peer, inviter
):
    """§4.1: the hello and the join both pin the certificate key the code names; the join
    sends the code's secret, this server's address and its own certificate's key. The link
    waits for the other admin, keeps the peer's keys, version and protocol, names the admin
    who joined, counts as a good call now, and the request is in the admins' activity."""
    admin, before = _admin(server), _activity_ids(server)
    link = manage.join(server, inviter.code(), admin)
    assert inviter.hellos == [("https://peer.test/", frozenset([THEIRS]))]
    assert peer.calls == [
        (
            "https://peer.test/",
            "/link/v1/join",
            {"code": "one-time", "address": "https://home.test", "t": OWN},
        )
    ]
    assert peer.pins == [frozenset([THEIRS])]
    row = _row(server, link.id)
    got = {
        k: getattr(row, k)
        for k in (
            "state",
            "role",
            "address",
            "peerKey",
            "peerCert",
            "peerVersion",
            "peerProtocol",
            "createdById",
            "lastOkAt",
            "brokenAt",
        )
    }
    assert got == {
        "state": "pending",
        "role": "joiner",
        "address": "https://peer.test",
        "peerKey": keys.b64(inviter.key),
        "peerCert": THEIRS,
        "peerVersion": "1.4.0",
        "peerProtocol": 3,
        "createdById": admin,
        "lastOkAt": NOW,
        "brokenAt": None,
    }
    assert _activity_since(server, before) == [("link.requested", admin, "link", link.id, True)]


def test_joining_a_server_whose_certificate_is_public_pins_no_key(
    server, peer, inviter, monkeypatch
):
    """A code naming no certificate key, or naming something that isn't one, means the
    inviter's certificate is public: nothing is pinned, its system roots judge it. This
    server's own certificate public, the join sends no key of its own."""
    monkeypatch.setattr(certs, "own_key_read", lambda srv, use="link": None)
    admin = _admin(server)
    first = manage.join(server, inviter.code(None), admin)
    with server.db.tx(unscoped="test") as s:
        s.get(Link, first.id).state = "ended"
    second = manage.join(server, inviter.code("not a key"), admin)
    assert inviter.hellos == [("https://peer.test/", None)] * 2
    assert peer.pins == [None, None]
    assert [data for _, _, data in peer.calls] == [
        {"code": "one-time", "address": "https://home.test"}
    ] * 2
    assert (_row(server, first.id).peerCert, _row(server, second.id).peerCert) == (None, None)


@pytest.mark.parametrize("other", [True, False], ids=["another key", "no key"])
def test_a_server_without_the_key_the_code_names_is_sent_nothing(server, peer, inviter, other):
    """§4.1: the hello's key must be the one whose fingerprint the code carries; another, or
    none, is refused before the join is sent, and no link is made."""
    inviter.answer = {"protocol": 3, **({"key": keys.b64(_new_key())} if other else {})}
    with pytest.raises(client.LinkError) as e:
        manage.join(server, inviter.code(), _admin(server))
    assert (e.value.code, e.value.reason) == ("fingerprint-mismatch", "fingerprint-mismatch")
    assert peer.calls == []
    with server.db.read(unscoped="test") as s:
        assert s.scalars(select(Link)).all() == []


def test_joining_a_server_already_linked_is_refused_before_anything_is_sent(server, peer, inviter):
    """S11.6: a link the two have that is neither ended nor broken is the link they have; a
    join is refused before the other server is asked."""
    have = _link(server, peerKey=keys.b64(inviter.key))
    with pytest.raises(client.LinkError) as e:
        manage.join(server, inviter.code(), _admin(server))
    assert (e.value.code, e.value.reason) == ("already-linked", "already-linked")
    assert peer.calls == []
    assert (_row(server, have).state, _row(server, have).deleted) == ("active", False)


@pytest.mark.parametrize(("state", "broken"), [("ended", None), ("active", EARLIER)])
def test_joining_again_puts_the_old_link_aside_removed_by_the_admin_who_joined(
    server, peer, inviter, state, broken
):
    """S11.6: an ended link with the inviter is put aside for the new one, a broken one ended
    first (in the admins' activity); either is removed by the admin who joined."""
    admin = _admin(server)
    old = _link(server, state, peerKey=keys.b64(inviter.key), brokenAt=broken)
    before = _activity_ids(server)
    link = manage.join(server, inviter.code(), admin)
    row = _row(server, old)
    assert (row.state, row.deleted, row.deletedById, row.codeHash) == ("ended", True, admin, None)
    ended = [("link.ended", admin, "link", old, True)] if broken else []
    assert sorted(_activity_since(server, before)) == sorted(
        [*ended, ("link.requested", admin, "link", link.id, True)]
    )


def test_joining_a_server_whose_old_link_was_put_aside_leaves_that_one_as_it_was(
    server, peer, inviter
):
    """S11.6: a link put aside is no link with that server any more: joining it again is no
    link again, and the old one stays removed when and by whom it was."""
    old = _link(server, "ended", peerKey=keys.b64(inviter.key))
    with server.db.tx(unscoped="test") as s:
        s.get(Link, old).mark_deleted(SYSTEM, EARLIER)  # put aside by the peer's own join
    before = _activity_ids(server)
    link = manage.join(server, inviter.code(), _admin(server))
    row = _row(server, old)
    assert (row.deleted, row.deletedAt, row.deletedById) == (True, EARLIER, SYSTEM)
    assert _activity_since(server, before) == [
        ("link.requested", _admin(server), "link", link.id, True)
    ]


def test_linking_again_names_only_a_link_ended_now_for_its_copy_to_be_forgotten(server):
    """S11.6: a broken link ended to link again has its copy forgotten after, so its id comes
    back; an ended one put aside had its copy forgotten when it ended, and no link is none."""
    key, ended_key, broken_key = _new_key(), _new_key(), _new_key()
    ended = _link(server, "ended", peerKey=keys.b64(ended_key))
    broken = _link(server, "active", peerKey=keys.b64(broken_key), brokenAt=EARLIER)
    with server.db.tx(unscoped="test") as s:
        got = [manage._link_again(s, k, SYSTEM) for k in (key, ended_key, broken_key)]
    assert got == [None, None, broken]
    assert [_row(server, i).deleted for i in (ended, broken)] == [True, True]


# ---------- an invitation answered (S11.1.2, link-protocol.md §4.1)


@pytest.fixture
def invited(server, monkeypatch) -> tuple[str, str]:
    """An invitation made now: its link's id and the one-time secret its code carries."""
    monkeypatch.setattr(clock, "_fixed", NOW)
    monkeypatch.setattr(certs, "own_key_read", lambda srv, use="link": OWN)
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "publicUrl", "https://home.test", SYSTEM)
    link, code = manage.invite(server, _admin(server))
    return link.id, manage.decode_code(code)["c"]


def _code_used(out: dict) -> bool:
    return set(out) == {"error"} and out["error"].code == "code-used"


@pytest.mark.parametrize(("sent", "pinned"), [(THEIRS, THEIRS), (None, None)])
def test_a_live_code_turns_its_invitation_into_a_request_from_the_joining_server(
    server, invited, monkeypatch, sent, pinned
):
    """§4.1: the joining server's code, address and certificate key make the invitation a
    request for this side's admin: it keeps the joiner's link key, its address, the
    certificate key it named (none: its certificate is public), counts as a good call now, and
    the request is in the admins' activity. The code is spent: nothing of it is kept, and it
    answers no second join."""
    link_id, secret = invited
    joiner, before = _new_key(), _activity_ids(server)
    later = NOW + dt.timedelta(hours=1)
    monkeypatch.setattr(clock, "_fixed", later)
    body = {"code": secret, "address": "https://joiner.test/", **({"t": sent} if sent else {})}
    assert manage.answer_join(server, joiner, body) == {}
    row = _row(server, link_id)
    got = {
        k: getattr(row, k)
        for k in ("state", "codeHash", "peerKey", "address", "peerCert", "lastOkAt", "brokenAt")
    }
    assert got == {
        "state": "requested",
        "codeHash": None,
        "peerKey": keys.b64(joiner),
        "address": "https://joiner.test",
        "peerCert": pinned,
        "lastOkAt": later,
        "brokenAt": None,
    }
    assert _activity_since(server, before) == [
        ("link.request-received", SYSTEM, "link", link_id, True)
    ]
    assert _code_used(manage.answer_join(server, _new_key(), body))


def test_a_code_is_refused_from_the_instant_it_expires(server, invited, monkeypatch):
    """A link code lasts 24 hours (S11.1.1), counted from its expiry's instant on: a join at
    that instant is refused and the invitation still waits; one a moment before is taken."""
    link_id, secret = invited
    body = {"code": secret, "address": "https://joiner.test"}
    monkeypatch.setattr(clock, "_fixed", NOW + dt.timedelta(hours=24))
    assert _code_used(manage.answer_join(server, _new_key(), body))
    assert (_row(server, link_id).state, _row(server, link_id).peerKey) == ("invited", None)
    monkeypatch.setattr(clock, "_fixed", NOW + dt.timedelta(hours=24, microseconds=-1))
    assert manage.answer_join(server, _new_key(), body) == {}
    assert _row(server, link_id).state == "requested"


def test_a_code_answers_only_its_own_invitation(server, invited):
    """A code that is no invitation's is refused, with an invitation waiting, which is
    untouched. Only a waiting invitation holds a code, and none is removed (the table's
    checks: test_store_shapes)."""
    link_id, secret = invited
    body = {"code": "no invitation's", "address": "https://joiner.test"}
    assert _code_used(manage.answer_join(server, _new_key(), body))
    row = _row(server, link_id)
    assert (row.state, row.codeHash) == ("invited", hashlib.sha256(secret.encode()).hexdigest())


# ---------- a peer's directory, checked before any is kept (S11.3, link-protocol.md §4.2)


def test_a_peers_server_name_is_held_to_60_characters(server):
    """§4.2: a server name of up to 60 characters is kept; a longer one refuses the whole
    directory, saying the bound, and the name kept before stays."""
    link_id = _link(server, peerName="before")
    with server.db.tx(unscoped="test") as s:
        link = s.get(Link, link_id)
        manage.apply_directory(s, link, {"household": {"serverName": "x" * 60}})
        assert link.peerName == "x" * 60
        with pytest.raises(manage.BadDirectory) as e:
            manage.apply_directory(s, link, {"household": {"serverName": "y" * 61}})
        assert str(e.value) == "its server name is longer than 60 characters"
        assert link.peerName == "x" * 60


@pytest.mark.parametrize(
    ("sent", "why"),
    [
        ({"email": ""}, "an email is empty"),
        ({"username": None}, "a user has no username or no display name"),
        ({"username": ""}, "a user has no username or no display name"),
        ({"displayName": None}, "a user has no username or no display name"),
        ({"displayName": " "}, "a user has no username or no display name"),
    ],
)
def test_a_peers_user_without_both_names_or_with_an_empty_email_refuses_the_directory(
    server, sent, why
):
    """§4.2 (the owner's walk, #839): a user's username and display name are both required,
    and an email is absent, null or 1 to 254 characters; a user sent otherwise refuses the
    whole directory, and the users kept before stay as they were."""
    link_id = _link(server)
    user = {"id": "u1", "username": "kim", "displayName": "Kim Lee", "email": "kim@peer.test"}
    with server.db.tx(unscoped="test") as s:
        link = s.get(Link, link_id)
        manage.apply_directory(s, link, {"users": [user]})
        with pytest.raises(manage.BadDirectory) as e:
            manage.apply_directory(s, link, {"users": [{**user, "id": "u2"}, {**user, **sent}]})
        assert str(e.value) == why
        kept = s.scalars(select(User).where(User.linkId == link_id)).all()
        assert [(u.remoteId, u.username, u.displayName, u.email, u.deleted) for u in kept] == [
            ("u1", "kim", "Kim Lee", "kim@peer.test", False)
        ]


def _remote_users(srv, link_id: str) -> dict[str, dict]:
    """A link's remote users by their id there: each one's own fields and its person's."""
    with srv.db.read(unscoped="test") as s:
        out = {}
        for u in s.scalars(select(User).where(User.linkId == link_id)):
            p = s.get(Person, u.personId)
            out[u.remoteId] = {
                "id": u.id,
                "username": u.username,
                "displayName": u.displayName,
                "email": u.email,
                "active": u.active,
                "alertEmails": u.alertEmails,
                "deletedAt": u.deletedAt,
                "person": (p.id, p.name, p.sex, p.ownerId),
            }
        return out


def _apply(srv, link_id: str, users: list[dict]) -> None:
    with srv.db.tx(unscoped="test") as s:
        manage.apply_directory(s, s.get(Link, link_id), {"users": users})


KIM = {
    "id": "u1",
    "username": "kim",
    "displayName": "Kim Lee",
    "email": "kim@peer.test",
    "sex": "female",
}


def test_a_peers_new_users_are_kept_as_remote_users_each_with_a_person_of_its_own(server):
    """§4.2, S10.10.1: each user a peer lists is kept once, by its id there, with its username
    and display name; it gets no alert emails here (S12.11.1), and has a person of its own,
    owned by no one here, with its name and sex (a sex not sent: male). A user listed twice is
    kept as first listed, and the users after it are kept all the same."""
    link_id = _link(server)
    lou = {"id": "u2", "username": "lou", "displayName": "Lou Ray"}
    _apply(server, link_id, [KIM, {**KIM, "username": "twice"}, lou])
    got = _remote_users(server, link_id)
    fields = {k: {f: v for f, v in u.items() if f not in ("id", "person")} for k, u in got.items()}
    common = {"active": True, "alertEmails": "none", "deletedAt": None}
    assert fields == {
        "u1": {"username": "kim", "displayName": "Kim Lee", "email": "kim@peer.test", **common},
        "u2": {"username": "lou", "displayName": "Lou Ray", "email": None, **common},
    }
    assert {k: u["person"][1:] for k, u in got.items()} == {
        "u1": ("Kim Lee", "female", SYSTEM),  # made by System with its user (S10.1.10.1)
        "u2": ("Lou Ray", "male", SYSTEM),
    }


def test_a_peers_user_is_updated_in_place_its_own_person_with_it(server):
    """§4.2: a user listed again is the same remote user, with what the peer now sends: its
    names, its email (none sent: none), and its own person's name and sex (S10.10.1)."""
    link_id = _link(server)
    _apply(server, link_id, [KIM])
    was = _remote_users(server, link_id)["u1"]
    new = {"id": "u1", "username": "kimmy", "displayName": "Kim Park", "email": "kp@peer.test"}
    _apply(server, link_id, [{**new, "sex": "male"}])
    now = _remote_users(server, link_id)["u1"]
    assert (now["id"], now["person"][0]) == (was["id"], was["person"][0])
    assert (now["username"], now["displayName"], now["email"]) == (
        "kimmy",
        "Kim Park",
        new["email"],
    )
    assert now["person"][1:] == ("Kim Park", "male", SYSTEM)
    _apply(
        server,
        link_id,
        [{"id": "u1", "username": "kimmy", "displayName": "Kim Park", "sex": "female"}],
    )
    now = _remote_users(server, link_id)["u1"]
    assert (now["username"], now["displayName"], now["email"]) == ("kimmy", "Kim Park", None)
    assert now["person"][1:] == ("Kim Park", "female", SYSTEM)


def test_a_peers_user_joined_to_a_person_here_leaves_that_person_as_it_is(server):
    """S10.10.1: once a remote user is joined to a person here, that person is this server's,
    changed only here: the peer's new name and sex are the remote user's alone."""
    admin = _admin(server)
    link_id = _link(server)
    _apply(server, link_id, [KIM])
    with server.db.tx(unscoped="test") as s:
        here = people.make(s, "Kim Lee", "female", owner_id=admin)
        remote = s.scalars(select(User).where(User.linkId == link_id)).one()
        people.join(s, admin, here, remote)
        here_id = here.id
    _apply(server, link_id, [{**KIM, "displayName": "Kim Park", "sex": "male"}])
    got = _remote_users(server, link_id)["u1"]
    assert got["displayName"] == "Kim Park"
    assert got["person"] == (here_id, "Kim Lee", "female", admin)


def test_ending_a_link_removes_its_users_now_and_one_gone_before_stays_gone_since_then(
    server, peer, monkeypatch
):
    """S10.3.3, S11.6: a link ended here removes its remote users at that moment; one already
    removed when it left the peer's directory keeps when that was."""
    link_id = _link(server)
    monkeypatch.setattr(clock, "_fixed", EARLIER)
    _apply(server, link_id, [KIM, {"id": "u2", "username": "lou", "displayName": "Lou Ray"}])
    _apply(server, link_id, [KIM])
    monkeypatch.setattr(clock, "_fixed", NOW)
    manage.set_state(server, link_id, _admin(server), "ended")
    got = _remote_users(server, link_id)
    assert {k: u["deletedAt"] for k, u in got.items()} == {"u1": NOW, "u2": EARLIER}


# ---------- approving, pausing, resuming and ending (S11.1, S11.6, S11.7.2)

UNREACHABLE = client.LinkError("unreachable", said="peer.test did not answer.")


def test_approving_a_request_names_the_admin_and_tells_the_other_server_when_it_can(server, peer):
    """S11.1.2: an approved request is active, naming the admin who approved it and when, in
    the admins' activity; it tells the other server at once, and one that can't be reached
    learns at its next exchange, the approval kept all the same."""
    admin = _admin(server)
    told, unreached = _link(server, state="requested"), _link(server, state="requested")
    for link_id in (told, unreached):
        peer.answer = (
            (lambda path, data: {"state": "active"}) if link_id == told else _refusing(UNREACHABLE)
        )
        peer.calls.clear()
        before = _activity_ids(server)
        assert manage.approve(server, link_id, admin).state == "active"
        row = _row(server, link_id)
        assert (row.state, row.approvedById, row.approvedAt) == ("active", admin, NOW)
        assert _activity_since(server, before) == [("link.approved", admin, "link", link_id, True)]
        assert [path for _, path, _ in peer.calls][:1] == ["/link/v1/exchange"]
    assert (
        stored.text_of(_row(server, unreached), "lastError"),
        _row(server, unreached).failingSince,
    ) == (
        UNREACHABLE.message,
        NOW,
    )


def test_a_link_paused_resumed_and_ended_says_so_naming_the_admin(server, peer):
    """S11.7.2, S11.6: a pause holds until when it ends, which a link not paused never keeps;
    each step is in the admins' activity naming the admin."""
    admin, link_id = _admin(server), _link(server)
    until = NOW + dt.timedelta(days=1)
    steps = [("paused", until, until), ("active", until, None), ("ended", until, None)]
    for state, asked, kept in steps:
        before = _activity_ids(server)
        assert manage.set_state(server, link_id, admin, state, asked).state == state
        assert _row(server, link_id).pausedUntil == kept
        kind = {"paused": "link.paused", "active": "link.resumed", "ended": "link.ended"}[state]
        assert _activity_since(server, before) == [(kind, admin, "link", link_id, True)]


def test_an_invitation_withdrawn_forgets_its_code(server, invited):
    """S11.1.1: a withdrawn invitation's code works no more; nothing of it is kept."""
    link_id, _secret = invited
    manage.set_state(server, link_id, _admin(server), "ended")
    assert (_row(server, link_id).state, _row(server, link_id).codeHash) == ("ended", None)


def test_a_link_ended_here_forgets_its_copy_and_its_copy_key(server, peer):
    """S11.4, S11.6: what was copied from the other server goes with the link, and the key it
    sealed its copy for this one with."""
    admin = _admin(server)
    link_id = _link(server, copyPublicKey="Y29weQ", copyKeyAt=EARLIER, copyKeyById=admin)
    manage.set_state(server, link_id, admin, "ended")
    row = _row(server, link_id)
    assert (row.copyPublicKey, row.copyKeyAt, row.copyKeyById) == (None, None, None)


def test_ending_a_link_tells_the_other_server_once_it_knows_of_the_link(server, peer):
    """S11.6: a request rejected, and a link waiting for the other server's admin, active or
    paused, ended here, is ended there by a signed call; one that can't be reached learns at
    its next call, the end kept here. An invitation, which no server has answered, tells no
    one."""
    admin = _admin(server)
    for state in ("requested", "pending", "active", "paused"):
        for answer in (lambda path, data: {"ok": True}, _refusing(UNREACHABLE)):
            peer.answer, link_id = answer, _link(server, state=state)
            peer.calls.clear()
            assert manage.set_state(server, link_id, admin, "ended").state == "ended"
            assert peer.calls == [("https://peer.test", "/link/v1/end", None)], state
    peer.calls.clear()
    manage.set_state(server, _link(server, state="invited", peerKey=None), admin, "ended")
    assert peer.calls == []


def test_a_links_pulls_go_one_at_a_time_and_its_answers_never_wait_on_them():
    """S11.4: while this server pulls a link, its answer to that link's peer is refused
    `busy` at once; another link's goes ahead, and once the pull is done that link's too."""
    pulls = manage.Pulls()
    pulling, done = threading.Event(), threading.Event()

    def pull():
        with pulls.pulling("lnk_a"):
            pulling.set()
            done.wait(30)

    t = threading.Thread(target=pull)
    t.start()
    try:
        assert pulling.wait(30)
        with pytest.raises(client.LinkError) as e, pulls.answering("lnk_a"):
            pass
        assert (e.value.code, e.value.reason) == ("busy", "busy")
        with pulls.answering("lnk_b"):
            pass
    finally:
        done.set()
        t.join(30)
    with pulls.answering("lnk_a"):
        pass


# ---------- an exchange, as the link keeps its answers (S11.4, S11.7, link-protocol.md §4.3)


def _exchanges(*answers):
    """The peer answering each exchange with the next of `answers` (an answer, or a refusal it
    raises), each part delivered with its seq as its new `have`, and no further part to pull."""
    left = list(answers)
    told: list[dict] = []

    def answer(path, data):
        if path == "/link/v1/deliver":
            if "refused" in data:  # word that this side refused its change (§4.3.5)
                told.append(data["refused"])
                return {"have": None}
            return {"have": data["change"].get("upTo")}
        if path == "/link/v1/next":
            return {"change": None}
        got = left.pop(0)
        if isinstance(got, Exception):
            raise got
        return got

    answer.told = told
    return answer


def _sent(peer: Peer) -> list[dict]:
    """What this server sent the peer at each exchange call."""
    return [data for _, path, data in peer.calls if path == "/link/v1/exchange"]


def _directory(srv) -> dict:
    with srv.db.read(unscoped="test") as s:
        return manage.directory(s)


# The other side's answer to an exchange, approved there (§4.3.3).
PEERS = {"household": {"serverName": "Lees", "name": "The Lees"}, "users": [KIM]}


def _set_row(srv, link_id: str, **values) -> None:
    with srv.db.tx(unscoped="test") as s:
        row = s.get(Link, link_id)
        for k, v in values.items():
            stored.assign(row, k, v)


def _answer(state: str = "active", **more) -> dict:
    if state == "paused":  # a peer paused there answers its removals alone (§4.3.6)
        return {"state": state, "have": 0, "wantFull": False, "registryOnly": True, **more}
    return {**PEERS, "state": state, "have": 0, "wantFull": False, **more}


def test_a_link_waiting_for_the_other_servers_admin_sends_no_directory_and_waits_quietly(
    server, peer
):
    """§4.1, S11.1.2: a link joined here and not yet approved there sends no directory; the
    peer's `link-requested` is no failure, so the link shows none, and nothing is raised."""
    link_id = _link(server, state="pending", gotUpTo=4)
    peer.answer = _exchanges(
        client.LinkError(
            "link-requested",
            *client.refusal("link-requested", 403)[:1],
            **client.refusal("link-requested", 403)[1],
        )
    )
    assert manage.exchange(server, link_id) is None
    assert _sent(peer) == [{"have": 4, "wantFull": False}]
    row = _row(server, link_id)
    assert (row.state, stored.text_of(row, "lastError"), row.failingSince, row.lastOkAt) == (
        "pending",
        None,
        None,
        None,
    )


@pytest.mark.parametrize("there", ["active", "paused"])
def test_a_link_approved_over_there_turns_active_and_sends_its_directory_at_once(
    server, peer, there
):
    """S11.1.2, §4.3: the first answer saying the link is active there, or paused there (which
    it can be only once approved), makes it active here, and this side's directory goes at
    once in a second exchange; a peer paused there is said so on the link (S11.7.2)."""
    link_id = _link(server, state="pending")
    peer.answer = _exchanges(_answer(there), _answer(there))
    assert manage.exchange(server, link_id) is None
    assert _sent(peer) == [
        {"have": 0, "wantFull": False},
        {**_directory(server), "have": 0, "wantFull": False},
    ]
    row = _row(server, link_id)
    assert (row.state, row.lastOkAt, row.failingSince) == ("active", NOW, None)
    assert stored.text_of(row, "lastError") == (
        manage.PEER_PAUSED.plain() if there == "paused" else None
    )


def test_a_link_paused_here_sends_its_removals_alone_and_its_copy_key_only_once_it_has_one(
    server, peer
):
    """§4.3.6: a link paused here sends no directory, and asks for removals alone; §4.3.2: the
    copy key goes only once the copy has one, and is absent before."""
    paused = _link(server, state="paused", gotUpTo=2, copyPublicKey="Y29weQ")
    active = _link(server, gotUpTo=3)
    peer.answer = _exchanges(_answer("active", registryOnly=True), _answer("active"))
    manage.exchange(server, paused)
    manage.exchange(server, active)
    assert _sent(peer) == [
        {"have": 2, "wantFull": False, "registryOnly": True, "copyKey": "Y29weQ"},
        {**_directory(server), "have": 3, "wantFull": False},
    ]


def test_a_link_paused_here_while_its_exchange_is_out_takes_the_answers_removals_alone(
    server, peer
):
    """§4.3.6: a link paused here takes no directory and no change but removals, though the
    peer answered as to an active link (paused here while the call was out)."""
    admin, link_id = _admin(server), _link(server)

    def answer(path, data):
        manage.set_state(server, link_id, admin, "paused")
        return _answer("active")

    peer.answer = answer
    manage.exchange(server, link_id)
    assert [path for _, path, _ in peer.calls] == ["/link/v1/exchange"]
    assert _remote_users(server, link_id) == {}
    row = _row(server, link_id)
    assert (row.state, row.peerName, row.lastOkAt) == ("paused", None, NOW)


def test_an_exchange_refused_for_now_or_failing_says_so_on_the_link(server, peer):
    """S11.7.2: a peer pulling from this one is asked again next time, said on the link but
    no failure; S12.11.1: any other refusal fails the link since its first failure, a clock
    more than a minute off named as such (S12.11.1.1)."""
    skew = client.LinkError(
        "clock-skew", *client.refusal("clock-skew", 401)[:1], **client.refusal("clock-skew", 401)[1]
    )
    busy = client.LinkError(
        "busy", *client.refusal("busy", 409)[:1], **client.refusal("busy", 409)[1]
    )
    cases = [
        (busy, None, busy.message, None),
        (UNREACHABLE, None, UNREACHABLE.message, NOW),
        (UNREACHABLE, EARLIER, UNREACHABLE.message, EARLIER),
        (skew, None, words.text("link-clocks-disagree"), NOW),
    ]
    for refusal, since, said, failing in cases:
        link_id = _link(server, failingSince=since)
        peer.answer = _exchanges(refusal)
        with pytest.raises(client.LinkError) as e:
            manage.exchange(server, link_id)
        assert e.value is refusal
        row = _row(server, link_id)
        assert (row.state, stored.text_of(row, "lastError"), row.failingSince) == (
            "active",
            said,
            failing,
        )


def test_an_exchange_the_peer_ended_or_has_no_link_for_is_kept_as_the_call_said(server, peer):
    """S11.6: the peer's `link-ended` ends the link here too, quietly; its `not-linked` is
    raised, the link saying to end it or link again."""
    ended = _link(server)
    peer.answer = _exchanges(
        client.LinkError(
            "link-ended",
            *client.refusal("link-ended", 403)[:1],
            **client.refusal("link-ended", 403)[1],
        )
    )
    assert manage.exchange(server, ended) is None
    row = _row(server, ended)
    assert (row.state, row.endedAt, stored.text_of(row, "lastError"), row.failingSince) == (
        "ended",
        NOW,
        None,
        None,
    )

    broken = _link(server)
    peer.answer = _exchanges(
        client.LinkError(
            "not-linked",
            *client.refusal("not-linked", 403)[:1],
            **client.refusal("not-linked", 403)[1],
        )
    )
    with pytest.raises(client.LinkError) as e:
        manage.exchange(server, broken)
    assert e.value.code == "not-linked"
    row = _row(server, broken)
    assert (row.brokenAt, stored.text_of(row, "lastError"), row.failingSince) == (
        NOW,
        words.text("link-gone-there"),
        NOW,
    )


def test_a_peers_version_is_the_one_its_last_answer_named(server, peer):
    """S11.2: the link shows the release the peer's last answer named; an answer naming none
    keeps the one known before."""
    link_id = _link(server, peerVersion="0.9.0")
    peer.answer = _exchanges(_answer(version="1.0.0"), _answer())
    manage.exchange(server, link_id)
    assert _row(server, link_id).peerVersion == "1.0.0"
    manage.exchange(server, link_id)
    assert _row(server, link_id).peerVersion == "1.0.0"


def test_a_peers_build_is_named_with_its_version_and_kept_only_beside_it(server, peer):
    """S11.10.2, link-protocol.md §3.1: the build an answer names beside its version is the
    peer's; a version named with none, or with no digest, is a build none is known of; an
    answer naming no version keeps both."""
    link_id = _link(server, peerVersion="0.9.0")
    peer.answer = _exchanges(
        _answer(version="1.0.0", build="a" * 64),
        _answer(),
        _answer(version="1.1.0", build="not a digest"),
        _answer(version="1.2.0"),
    )
    manage.exchange(server, link_id)
    assert (_row(server, link_id).peerVersion, _row(server, link_id).peerBuild) == (
        "1.0.0",
        "a" * 64,
    )
    manage.exchange(server, link_id)
    assert _row(server, link_id).peerBuild == "a" * 64, "no version named: as before"
    manage.exchange(server, link_id)
    assert (_row(server, link_id).peerVersion, _row(server, link_id).peerBuild) == ("1.1.0", None)
    _set_row(server, link_id, peerBuild="c" * 64)
    manage.exchange(server, link_id)
    assert (_row(server, link_id).peerVersion, _row(server, link_id).peerBuild) == ("1.2.0", None)


def test_an_exchange_answered_here_names_this_servers_build_and_keeps_the_callers(server):
    """link-protocol.md §3.1, §4.3.3: the answer names this server's build beside its version,
    and the caller's, from its call, is kept beside the caller's version."""
    link_id = _link(server, peerVersion="0.9.0")
    server.build = "d" * 64
    try:
        out = manage.answer_exchange(server, _row(server, link_id), PEERS, "1.2.0", 1, "e" * 64)
    finally:
        server.build = None
    assert (out["version"], out["build"]) == (server.version, "d" * 64)
    assert (_row(server, link_id).peerVersion, _row(server, link_id).peerBuild) == (
        "1.2.0",
        "e" * 64,
    )
    assert "build" not in manage.answer_exchange(server, _row(server, link_id), PEERS, None, 1)
    assert _row(server, link_id).peerBuild == "e" * 64, "no version named: as before"


@pytest.mark.parametrize("unread", [None, "2", True, 2.0])
def test_a_peers_protocol_is_the_one_its_last_answer_named_as_a_whole_number(server, peer, unread):
    """link-protocol.md §5.4 (the owner's walk, #839): the link keeps the protocol the peer's
    last answer named, shown beside its version; an answer naming none, or anything but a
    whole number, keeps the one known before."""
    link_id = _link(server, peerProtocol=1)
    peer.answer = _exchanges(_answer(protocol=2), _answer(protocol=unread))
    manage.exchange(server, link_id)
    assert _row(server, link_id).peerProtocol == 2
    manage.exchange(server, link_id)
    assert _row(server, link_id).peerProtocol == 2


def test_a_change_the_peer_sent_that_fails_here_shows_the_link_refusing_it(server, peer):
    """S11.7: a change the peer sent that fails here (its signature, say) is refused: the
    peer answered, so the link shows refusing with why, never unreachable, and the exchange
    raises `change-failed` with the same words."""
    link_id = _link(server)
    peer.answer = _exchanges(_answer(change={"upTo": 1, "signature": "AAAA"}))
    with pytest.raises(client.LinkError) as e:
        manage.exchange(server, link_id)
    said = words.text("change-unsigned", {"seq": "1"})
    assert (e.value.code, e.value.message) == ("change-failed", said)
    row = _row(server, link_id)
    assert (stored.text_of(row, "refusal"), stored.text_of(row, "lastError"), row.failingSince) == (
        said,
        None,
        None,
    )
    # The peer is told, so it shows refused by this side (link-protocol.md §4.3.5).
    assert peer.answer.told == [{"message": said}]


# ---------- the rest of an exchange: the peer's change pulled whole, then this side's sent
# (S11.4, link-protocol.md §4.3.3 to §4.3.5)


class Source:
    """The peer as the source of its changes: its link key, and each change signed with it."""

    def __init__(self):
        self.key = signing.Ed25519PrivateKey.generate()
        self.public = keys.b64(keys.raw_public(self.key.public_key()))

    def change(self, up_to: int, since: int | None = None, more: bool = False, **rest) -> dict:
        """A part of the change from `since` (none: everything) up to `up_to`; `more`: parts
        follow it, from its cursor."""
        n = rest.pop("n", 0)
        body = {
            "upTo": up_to,
            "from": since,
            "asOf": NOW.isoformat(),
            "full": since is None,
            "items": [],
            "removed": [],
            **({"cursor": {"upTo": up_to, "from": since, "n": n}} if more else {}),
        }
        return changes.sign(self.key, {**body, **rest})


# The peer's copy's key: its changes are sealed to it.
COPY_KEY = keys.b64(
    __import__("cryptography.hazmat.primitives.asymmetric.x25519", fromlist=["x"])
    .X25519PrivateKey.generate()
    .public_key()
    .public_bytes_raw()
)


def _taken(change: dict) -> int:
    """The `have` a peer answers a delivered part with: its `upTo` once it has the last one."""
    return change.get("upTo") if not change.get("cursor") else (change.get("from") or 0)


def _pulled(answer: dict, parts: list, took=_taken):
    """The peer answering the exchange with `answer`, then each `next` with the next of
    `parts` (a part, or a refusal it raises), and with none once they have run out; each part
    this side delivers answered with `took(it)` as the new `have`."""
    left = list(parts)

    def answer_(path, data):
        if path == "/link/v1/exchange":
            return answer
        if path == "/link/v1/next":
            got = left.pop(0) if left else None
            if isinstance(got, Exception):
                raise got
            return {"change": got}
        if path == "/link/v1/deliver":
            return {"have": took(data["change"])}
        raise AssertionError(path)

    return answer_


def _after_exchange(peer: Peer) -> list[tuple[str, dict | None]]:
    """The calls made after the exchange call: each path, and what it sent (a delivered part:
    whether it is everything and whether more follow it; a `next`: its `have` and whether it
    sent a cursor)."""
    out = []
    for _, path, data in peer.calls:
        if path == "/link/v1/deliver":
            data = {"full": data["change"]["full"], "more": bool(data["change"].get("cursor"))}
        elif path == "/link/v1/next":
            data = {"have": data["have"], "cursor": data.get("cursor") is not None}
        if path != "/link/v1/exchange":
            out.append((path, data))
    return out


def _served(srv, before: set[str]) -> list[tuple]:
    """Each `link.served` in the admins' activity since `before`: its link and how many
    items it says went."""
    with srv.db.read(unscoped="test") as s:
        return [
            (e.actorId, e.subjectKind, e.subjectId, e.forAdmins, json.loads(e.detail)["count"])
            for e in s.scalars(select(Activity).where(Activity.kind == "link.served"))
            if e.id not in before
        ]


def test_the_peers_change_is_pulled_part_by_part_until_it_says_none_is_left(server, peer):
    """§4.3.3, S11.4: the peer's change comes whole in the exchange's answer when it carries no
    cursor, and nothing more is asked for; a large one is asked for a part at a time, each by
    the cursor the last carried and the `have` it starts from, until a part comes without
    one; only then does the `have` reach the change's `upTo`."""
    src = Source()
    whole = _link(server, peerKey=src.public)
    peer.answer = _pulled(_answer(change=src.change(7)), [])
    manage.exchange(server, whole)
    assert _after_exchange(peer) == []
    assert _row(server, whole).gotUpTo == 7

    peer.calls.clear()
    src = Source()  # a link per peer key
    large = _link(server, peerKey=src.public)
    parts = [src.change(9, more=True, n=1), src.change(9)]
    peer.answer = _pulled(_answer(change=src.change(9, more=True)), parts)
    manage.exchange(server, large)
    asked = ("/link/v1/next", {"have": 0, "cursor": True})
    assert _after_exchange(peer) == [asked, asked]
    assert (_row(server, large).gotUpTo, _row(server, large).pullCursor) == (9, None)


def test_a_part_the_peer_no_longer_has_ends_the_pull_and_this_sides_change_still_goes(server, peer):
    """§4.3.3 to §4.3.4: a `next` that brings no part ends the pull where it reached, giving
    the change under way up, and the exchange goes on: this side's change is delivered, and
    the peer's refusal ends once it takes it (§4.3.5)."""
    src = Source()
    link_id = _link(server, peerKey=src.public, peerRefusal="it refused")
    peer.answer = _pulled(_answer(change=src.change(5, more=True), wantFull=True), [])
    manage.exchange(server, link_id)
    assert _after_exchange(peer) == [
        ("/link/v1/next", {"have": 0, "cursor": True}),
        ("/link/v1/deliver", {"full": True, "more": False}),
    ]
    row = _row(server, link_id)
    assert (row.gotUpTo, row.pullCursor, row.peerRefusal) == (0, None, None)
    assert row.pendingUpTo is not None, "sent whole: counted once the peer says it has it"


def test_a_pull_cut_short_carries_on_from_its_cursor_at_the_next_exchange(server, peer):
    """S11.4: a restart carries on from the last part taken: the next exchange sends that
    part's cursor and the `have` the change starts from, and takes the part the peer answers
    with as the next of that change."""
    src = Source()
    link_id = _link(server, peerKey=src.public)
    peer.answer = _pulled(_answer(change=src.change(5, more=True)), [UNREACHABLE])
    with pytest.raises(client.LinkError):
        manage.exchange(server, link_id)
    kept = _row(server, link_id).pullCursor
    assert kept is not None, "the cursor of the last part taken"
    peer.calls.clear()
    peer.answer = _pulled(_answer(change=src.change(5, n=1)), [])
    manage.exchange(server, link_id)
    (sent,) = _sent(peer)
    assert sent["cursor"] == exactjson.loads(kept) and sent["have"] == 0
    assert (_row(server, link_id).gotUpTo, _row(server, link_id).pullCursor) == (5, None)


def test_a_document_that_cant_be_fetched_is_asked_for_once_in_an_exchange(
    server, peer, monkeypatch
):
    """§4.3.5, S11.4: a document a part names that can't be fetched is kept as not arrived and
    holds nothing back; the documents not yet arrived are asked for again at the end of the
    pull, but not one already tried in the same exchange, whichever part named it: the next
    exchange asks for it again."""
    src = Source()
    link_id = _link(server, peerKey=src.public, copyPublicKey=keys.b64(bytes(32)))
    asked = []

    def iter_file(srv, address, peer_key, file_id, digest_out, pins=None):
        asked.append(file_id)
        raise UNREACHABLE

    monkeypatch.setattr(client, "iter_file", iter_file)
    parts = [src.change(2)]
    entry = {"id": "r1", "name": "r1.png", "sealedLength": 9, "sealedSha256": "0" * 64}
    peer.answer = _pulled(_answer(change=src.change(2, more=True, fetch=[entry])), parts)
    manage.exchange(server, link_id)
    assert asked == ["r1"]
    with server.db.read(unscoped="test") as s:
        f = s.scalars(select(LinkFile).where(LinkFile.linkId == link_id)).one()
        assert (f.fileId, f.tries, stored.text_of(f, "error")) == ("r1", 1, UNREACHABLE.message)
        assert f.missedAt is not None, "not arrived"
    assert _row(server, link_id).gotUpTo == 2

    peer.answer = _pulled(_answer(have=0), [])
    manage.exchange(server, link_id)
    assert asked == ["r1", "r1"]


def test_the_peer_gets_everything_when_it_asks_and_nothing_when_it_has_all_this_side_has(
    server, peer
):
    """§4.3.4, S11.4: this side's change starts from the `have` in the peer's answer:
    everything when the peer asks for it, nothing when its `have` is the change last sent and
    nothing has changed since. Either way the peer's refusal is over (§4.3.5), and what went
    is in the admins' activity, nothing when nothing went."""
    asks = _link(server, peerRefusal="it refused")
    before = _activity_ids(server)
    peer.answer = _pulled(_answer(wantFull=True), [])
    manage.exchange(server, asks)
    assert _after_exchange(peer) == [("/link/v1/deliver", {"full": True, "more": False})]
    sent = _row(server, asks).pendingUpTo
    peer.calls.clear()
    peer.answer = _pulled(_answer(have=sent), [])
    manage.exchange(server, asks)
    assert _after_exchange(peer) == []
    row = _row(server, asks)
    assert (row.sentUpTo, row.pendingUpTo, row.peerRefusal) == (sent, None, None)
    assert _served(server, before) == [(SYSTEM, "link", asks, True, 0)]


def test_a_part_the_peer_missed_stops_this_sides_change_there(server, peer, monkeypatch):
    """§4.3.4, S11.4: this side's change goes a part at a time, oldest first, each read from
    the cursor of the one before; one the peer didn't take leaves its `have` short of the
    change's `upTo`, so nothing counts as sent and its refusal stands. A change taken ends the
    peer's refusal (§4.3.5), and the admins' activity says what went: the first part's
    items."""
    link_id = _link(server, peerRefusal="it refused")
    _apply(server, link_id, [KIM])
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    acct = make(jane, "Acct", name="Brokerage", type="brokerage").json()
    kim = _remote_users(server, link_id)["u1"]["id"]
    assert share(jane, "account", acct["id"], users={kim: "read"}).status_code == 200
    # A part size no requirement names, made tiny: each record is a part of its own.
    monkeypatch.setattr(serve, "PART_BYTES", 1)
    before = _activity_ids(server)
    peer.answer = _pulled(_answer(copyKey=COPY_KEY), [], took=lambda c: 0)  # none whole
    manage.exchange(server, link_id)
    sent = _after_exchange(peer)
    # The first part replaces everything; the parts after it follow it, the last with no
    # cursor.
    assert len(sent) > 1 and sent[0] == ("/link/v1/deliver", {"full": True, "more": True})
    assert sent[-1] == ("/link/v1/deliver", {"full": False, "more": False})
    assert all(d["more"] for _, d in sent[:-1])
    row = _row(server, link_id)
    assert (row.peerRefusal, row.sentUpTo) == ("it refused", 0)
    assert _served(server, before) == []

    peer.calls.clear()
    peer.answer = _pulled(_answer(copyKey=COPY_KEY), [])
    manage.exchange(server, link_id)
    assert _row(server, link_id).peerRefusal is None
    assert _served(server, before) == [(SYSTEM, "link", link_id, True, 1)]


# ---------- what an exchange sends, and says it sent (S11.4, S11.8, link-protocol.md §4.3)


def _shared_with_kim(srv, link_id: str, **documents) -> tuple[object, dict, str]:
    """Jane here shares a brokerage account with the peer's Kim. Returns Jane's client, the
    account, and Kim's id here."""
    _apply(srv, link_id, [KIM])
    make_user(srv, "jane")
    jane = sign_in(srv, "jane")
    acct = make(jane, "Acct", name="Brokerage", type="brokerage").json()
    kim = _remote_users(srv, link_id)["u1"]["id"]
    assert share(jane, "account", acct["id"], users={kim: "read"}, **documents).status_code == 200
    return jane, acct, kim


def _served_details(srv, before: set[str]) -> list[tuple[str, dict]]:
    """Each `link.served` since `before`: its link and its detail as recorded."""
    with srv.db.read(unscoped="test") as s:
        return [
            (e.subjectId, json.loads(e.detail))
            for e in s.scalars(select(Activity).where(Activity.kind == "link.served"))
            if e.id not in before
        ]


def test_what_a_link_sent_names_whose_item_of_what_kind_and_for_which_of_the_peers_people(
    server, peer
):
    """S11.8: the admins' activity says how many items a change sent, and each share it
    carried: whose item, of what kind, and for whom among the peer's people, by their names
    (never the item's own name)."""
    link_id = _link(server)
    _shared_with_kim(server, link_id)
    before = _activity_ids(server)
    peer.answer = _pulled(_answer(), [])
    manage.exchange(server, link_id)
    assert _served_details(server, before) == [
        (link_id, {"count": 1, "shares": ["Jane's account for Kim Lee"]})
    ]


def test_a_link_paused_here_sends_what_is_no_longer_shared_and_says_so_once(server, peer):
    """§4.3.6, S11.4: a link paused here still sends the peer the items no longer shared with
    its people, and nothing else; once sent the peer's refusal is over (§4.3.5). The admins'
    activity says how many items it removed the first time it goes (S11.8), and nothing when
    the same removal goes again at the next paused exchange."""
    link_id = _link(server)
    jane, acct, kim = _shared_with_kim(server, link_id)
    peer.answer = _pulled(_answer(), [])
    manage.exchange(server, link_id)  # the account goes while active
    assert share(jane, "account", acct["id"], users={kim: "none"}).status_code == 200
    with server.db.tx(unscoped="test") as s:
        row = s.get(Link, link_id)
        row.state, row.peerRefusal = "paused", "it refused"
    for first in (True, False):
        peer.calls.clear()
        before = _activity_ids(server)
        peer.answer = _pulled(_answer(registryOnly=True), [])
        manage.exchange(server, link_id)
        delivered = [data for _, path, data in peer.calls if path == "/link/v1/deliver"]
        assert [(d["registryOnly"], d["change"]["removed"]) for d in delivered] == [
            (True, [acct["id"]])
        ]
        assert _row(server, link_id).peerRefusal is None
        said = [(link_id, {"count": 1, "shares": []})] if first else []
        assert _served_details(server, before) == said


def test_a_peers_copy_key_is_kept_only_as_32_bytes_in_base64url(server, peer):
    """§4.3.2: the peer's copy key is kept as it sent it only when it is 32 bytes in base64url;
    anything else, or none, is no key, and nothing is sealed to it."""
    good = keys.b64(bytes(range(32)))
    sent = [good, keys.b64(bytes(31)), keys.b64(bytes(33)), "not base64!", 32, None, good]
    link_id = _link(server)
    peer.answer = _exchanges(*(_answer(copyKey=k) for k in sent))
    kept = []
    for _ in sent:
        manage.exchange(server, link_id)
        kept.append(_row(server, link_id).peerCopyKey)
    assert kept == [good, None, None, None, None, None, good]


def test_a_document_goes_sealed_to_the_peers_copy_over_the_pinned_certificate_then_is_gone(
    server, peer, monkeypatch
):
    """§4.3, S11.9.5.2: a document a share includes goes ahead of the change naming it, sealed
    to the peer's copy key and written aside only while it is sent: over the certificate keys
    the link pins (S11.6), its digest the sealed bytes', and the sealed file gone after."""
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    from test_accounts import add
    from test_documents import png

    from moolakata.links import sealed

    link_id = _link(server, peerCert=PINNED, peerCertNext=NEXT)
    jane, acct, kim = _shared_with_kim(server, link_id)
    t = add(jane, acct["id"], amount="-12.50", payee="Blue Bottle")
    rid = jane.post(
        "/ui/api/documents", files={"file": ("r.png", png(), "application/octet-stream")}
    ).json()["id"]
    saved(attach(jane, rid, t["id"]))
    r = share(jane, "account", acct["id"], users={kim: "read"}, receipts={link_id: True})
    assert r.status_code == 200
    copy = X25519PrivateKey.generate().public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    sends = []

    def send_file(srv, address, peer_key, file_id, path, digest, pins=None):
        data = path.read_bytes()
        assert data.startswith(sealed.MAGIC)
        sends.append(
            (address, peer_key, file_id, hashlib.sha256(data).hexdigest() == digest, pins, path)
        )

    monkeypatch.setattr(client, "send_file", send_file)
    peer.answer = _pulled(_answer(copyKey=keys.b64(copy)), [])
    manage.exchange(server, link_id)
    peer_key = keys.unb64(_row(server, link_id).peerKey)
    [(address, to, file_id, digest_ok, pins, path)] = sends
    assert (address, to, file_id, digest_ok) == ("https://peer.test", peer_key, rid, True)
    assert pins == frozenset({PINNED, NEXT})
    assert not path.exists()
    fetch = [data["change"]["fetch"] for _, p, data in peer.calls if p == "/link/v1/deliver"]
    sealed_bytes = sealed.sealed_size(len(png()))
    assert [[(f["id"], f["name"], f["sealedLength"]) for f in fs] for fs in fetch] == [
        [(rid, "r.png", sealed_bytes)]
    ]


def test_a_document_that_cannot_be_delivered_never_holds_its_change_back(
    server, peer, monkeypatch, caplog
):
    """S11.4: a document refused on its way is logged and left for the peer to fetch, which
    keeps it as not arrived until it has it; the change naming it is delivered all the same,
    and taken: the peer's refusal is over, and what it sent recorded (S11.8)."""
    from test_accounts import add
    from test_documents import png

    link_id = _link(server, peerRefusal="it refused")
    jane, acct, kim = _shared_with_kim(server, link_id)
    t = add(jane, acct["id"], amount="-12.50", payee="Blue Bottle")
    rid = jane.post(
        "/ui/api/documents", files={"file": ("r.png", png(), "application/octet-stream")}
    ).json()["id"]
    saved(attach(jane, rid, t["id"]))
    r = share(jane, "account", acct["id"], users={kim: "read"}, receipts={link_id: True})
    assert r.status_code == 200

    def send_file(*a, **kw):
        raise client.LinkError("file-refused", said="The other server refused the file.")

    monkeypatch.setattr(client, "send_file", send_file)
    peer.answer = _pulled(_answer(copyKey=COPY_KEY), [])
    before = _activity_ids(server)
    with caplog.at_level("INFO", logger=manage.log.name):
        manage.exchange(server, link_id)
    assert f"delivering a document to link {link_id} failed: file-refused" in caplog.text
    fetch = [data["change"]["fetch"] for _, p, data in peer.calls if p == "/link/v1/deliver"]
    assert [[f["id"] for f in fs] for fs in fetch] == [[rid]], "named for the peer to fetch"
    assert _row(server, link_id).peerRefusal is None
    assert [k for k, _ in _served_details(server, before)] == [link_id]


# ---------- an exchange answered here, and the parts pulled after it (S11.4, link-protocol.md §4.3)


def _answered(
    srv, link_id: str, body: dict, version: str | None = None, protocol: int | None = None
) -> dict:
    return manage.answer_exchange(srv, _row(srv, link_id), body, version, protocol)


def _next(srv, link_id: str, **body) -> dict:
    return manage.answer_next(srv, _row(srv, link_id), body)


NOTHING = {"change": None}


def test_an_exchange_answered_here_says_where_this_side_is_and_keeps_the_peers_version(
    server, peer
):
    """§4.3.3: an active link's answer carries this side's directory, its state, version,
    `have`, and whether it wants everything; its copy key only once it has one (§4.3.2). A
    peer naming no `have` has nothing yet, and with nothing shared nothing goes. The exchange
    is a good call: the failure and the refusal the link showed are over (S12.11.1, S11.7),
    and the peer's version and the protocol it spoke are kept, or those before when it names
    none (§5.4); the answer names the protocol it answers in, this server's own by default."""
    link_id = _link(
        server,
        gotUpTo=5,
        needsFull=True,
        **stored.columns("lastError", "it failed"),
        failingSince=EARLIER,
        **stored.columns("refusal", "it refused"),
        peerVersion="0.9.0",
        peerProtocol=7,
    )
    out = _answered(server, link_id, PEERS, "1.2.0", 3)
    assert out == {
        **_directory(server),
        "state": "active",
        "version": server.version,
        "build": server.build,
        "protocol": 3,
        "have": 5,
        "wantFull": True,
    }
    row = _row(server, link_id)
    assert (
        row.lastOkAt,
        row.failingSince,
        stored.text_of(row, "lastError"),
        stored.text_of(row, "refusal"),
        row.peerVersion,
        row.peerProtocol,
    ) == (NOW, None, None, None, "1.2.0", 3)
    with server.db.tx(unscoped="test") as s:
        s.get(Link, link_id).copyPublicKey = "Y29weQ"
        s.get(Link, link_id).pullCursor = '{"upTo":9}'
    out = _answered(server, link_id, {**PEERS, "have": 0})
    assert (out["copyKey"], out["protocol"]) == ("Y29weQ", PROTOCOL)
    assert out["cursor"] == {"upTo": 9}, "the change under way from the peer carries on"
    assert (_row(server, link_id).peerVersion, _row(server, link_id).peerProtocol) == ("1.2.0", 3)


def test_a_peer_paused_there_is_answered_with_removals_alone(server, peer):
    """§4.3.6, S11.7.2: a peer paused there asks for removals alone, sending no directory; the
    answer carries none and says so, and the link shows the peer paused."""
    link_id = _link(server, gotUpTo=2)
    out = _answered(server, link_id, {"have": 2, "registryOnly": True})
    assert out == {
        "state": "active",
        "version": server.version,
        "build": server.build,
        "protocol": PROTOCOL,
        "have": 2,
        "wantFull": False,
        "registryOnly": True,
    }
    assert stored.text_of(_row(server, link_id), "lastError") == manage.PEER_PAUSED.plain()


def test_a_peer_whose_copy_cant_take_data_gets_the_registry_alone(server, peer):
    """§4.4.6: `registryOnly` with the peer's directory is no pause: the answer carries this
    side's directory and a change of the registry alone, every item shared, no data, and
    nothing counted as sent."""
    link_id = _link(server)
    _shared_with_kim(server, link_id)
    out = _answered(server, link_id, {**PEERS, "have": 0, "registryOnly": True})
    assert "users" in out and "registryOnly" not in out
    assert _row(server, link_id).lastErrorCode is None
    change = out["change"]
    assert change["items"] and "sealed" not in change and "cursor" not in change
    assert _row(server, link_id).pendingUpTo is None


def test_an_exchange_answered_while_paused_here_carries_what_is_no_longer_shared(server, peer):
    """§4.3.6, S11.4: answered while active, the change goes whole with no part left, and
    the admins' activity names the link (S11.8); answered while paused here, the answer
    carries the items no longer shared, whole, and the activity says how many it removed."""
    link_id = _link(server)
    jane, acct, kim = _shared_with_kim(server, link_id)
    before = _activity_ids(server)
    out = _answered(server, link_id, {**PEERS, "have": 0})
    assert out["change"]["full"] and "cursor" not in out["change"]
    assert _served_details(server, before) == [
        (link_id, {"count": 1, "shares": ["Jane's account for Kim Lee"]})
    ]
    assert share(jane, "account", acct["id"], users={kim: "none"}).status_code == 200
    with server.db.tx(unscoped="test") as s:
        s.get(Link, link_id).state = "paused"
    before = _activity_ids(server)
    out = _answered(server, link_id, {"have": 1})
    assert (out["change"]["removed"], out["registryOnly"]) == ([acct["id"]], True)
    assert "cursor" not in out["change"]
    assert _served_details(server, before) == [(link_id, {"count": 1, "shares": []})]


def test_a_large_change_is_pulled_a_part_at_a_time_from_the_cursor_each_carries(
    server, peer, monkeypatch
):
    """§4.3.3, S11.4: a large change's first part goes in the answer with its cursor; each next
    part is read when a peer asks with the cursor the last carried and the `have` the change
    starts from, nothing held between; a `have` it doesn't start from, or no cursor, gets
    none; the last part carries no cursor."""
    link_id = _link(server)
    _shared_with_kim(server, link_id)
    # A part size no requirement names, made tiny: each record is a part of its own.
    monkeypatch.setattr(serve, "PART_BYTES", 1)
    out = _answered(server, link_id, {**PEERS, "have": 0, "copyKey": COPY_KEY})
    cursor = out["change"]["cursor"]
    assert _next(server, link_id) == NOTHING  # no cursor
    assert _next(server, link_id, have=0, cursor="elsewhere") == NOTHING
    part, n = out["change"], 1
    while part.get("cursor") and n < 100:
        part = _next(server, link_id, have=0, cursor=part["cursor"])["change"]
        n += 1
    assert 2 < n < 100 and "cursor" not in part, "the change is in several parts, and ends"
    assert part["upTo"] == out["change"]["upTo"]
    again = _next(server, link_id, have=0, cursor=cursor)["change"]
    assert again["upTo"] == out["change"]["upTo"], "read again from the same cursor"


# ---------- a change the peer delivers, its end, and the hourly run (S11.4, S11.6, S11.7.2)


def _items(srv, link_id: str, *remote_ids: str) -> list[str]:
    """The items the peer shares over the link, after adding those named."""
    with srv.db.tx(unscoped="test") as s:
        for rid in remote_ids:
            s.add(
                LinkedItem(
                    id=ids.new_id("LItem"),
                    linkId=link_id,
                    remoteId=rid,
                    kind="account",
                    ownerName="Kim Lee",
                    sharedAt=EARLIER,
                    createdAt=EARLIER,
                )
            )
    with srv.db.read(unscoped="test") as s:
        return sorted(s.scalars(select(LinkedItem.remoteId).where(LinkedItem.linkId == link_id)))


def _delivered(srv, link_id: str, body: dict) -> dict:
    return manage.answer_deliver(srv, _row(srv, link_id), body)


def test_a_change_delivered_to_a_link_paused_here_is_taken_for_its_removals_alone(server, peer):
    """§4.3.6, S11.4: a link paused here takes only the removals of a change delivered to it,
    though the peer didn't say it is paused there too; its sequence stays where the last full
    exchange left it, and the answer says so."""
    src = Source()
    link_id = _link(server, state="paused", gotUpTo=3, peerKey=src.public)
    _items(server, link_id, "r1", "r2")
    change = changes.sign(src.key, {"upTo": 4, "asOf": NOW.isoformat(), "removed": ["r1"]})
    assert _delivered(server, link_id, {"change": change}) == {"have": 3}
    assert _items(server, link_id) == ["r2"]
    assert (_row(server, link_id).gotUpTo, _row(server, link_id).needsFull) == (3, False)


def test_a_document_delivered_ahead_of_its_change_is_taken_with_it_and_not_fetched(
    server, peer, monkeypatch
):
    """§4.3.4, S11.4: a document the peer sent before the change naming it is the change's,
    under the name it was kept by; it is neither fetched nor waited for, and nothing is held
    for the link once the change is taken. The answer is the change's `have`."""
    from moolakata.links import receive, routes

    src = Source()
    link_id = _link(server, peerKey=src.public, copyPublicKey="Y29weQ")
    monkeypatch.setattr(routes, "DELIVERED", routes.Delivered())
    data = b"sealed by the peer"
    routes.DELIVERED.put(link_id, "Docmt_1", receive.keep_delivered(server, link_id, [data]))
    fetched = []

    def iter_file(srv, address, peer_key, file_id, digest_out, pins=None):
        fetched.append(file_id)
        raise UNREACHABLE

    monkeypatch.setattr(client, "iter_file", iter_file)
    entry = {"id": "Docmt_1", "name": "r.png", "sealedLength": len(data)}
    entry["sealedSha256"] = hashlib.sha256(data).hexdigest()
    change = src.change(1, fetch=[entry])
    assert _delivered(server, link_id, {"change": change}) == {"have": 1}
    assert fetched == []
    with server.db.read(unscoped="test") as s:
        (row,) = s.scalars(select(LinkFile).where(LinkFile.linkId == link_id))
        assert (row.fileId, row.name, row.tries, row.missedAt) == ("Docmt_1", "r.png", 0, None)
        staged = lcopy.handoff(server.config.data_dir, link_id, "files")
        assert (staged / sealed.staged_name("Docmt_1")).is_file(), "staged for the copy's worker"
    assert routes.DELIVERED.take(link_id) is None


def test_a_link_the_peer_ended_is_ended_here_and_said_so_to_admins(server, peer):
    """S11.6, S11.8: the peer's signed end ends the link here, named in the admins' activity
    as the other server's doing, about that link."""
    link_id = _link(server)
    before = _activity_ids(server)
    manage.answer_end(server, _row(server, link_id))
    assert _row(server, link_id).state == "ended"
    assert _activity_since(server, before) == [
        ("link.ended-by-peer", SYSTEM, "link", link_id, True)
    ]


@pytest.mark.parametrize("ending", ["answer_end", "ended_by_peer"])
def test_a_link_paused_here_that_the_peer_ends_keeps_no_pause_end(server, peer, ending):
    """S11.7.2: a pause's end belongs to a paused link alone; one the peer ends while it is
    paused here is ended with none, as an end here leaves it."""
    link_id = _link(server, state="paused", pausedUntil=NOW + dt.timedelta(days=1))
    if ending == "answer_end":
        manage.answer_end(server, _row(server, link_id))
    else:
        manage.ended_by_peer(server, link_id)
    row = _row(server, link_id)
    assert (row.state, row.pausedUntil) == ("ended", None)


def test_a_pause_ends_on_its_own_from_the_instant_it_runs_out(server, peer):
    """S11.7.2: a paused link whose pause has run out, at its instant or before, resumes on
    its own, naming no admin; one whose pause runs on, or that names no end, stays paused.
    A link not paused, or a removed one, holding an end that has passed is left as it is
    (nothing keeps one so; the query says so all the same)."""
    due = _link(server, state="paused", pausedUntil=NOW)
    later = _link(server, state="paused", pausedUntil=NOW + dt.timedelta(seconds=1))
    endless = _link(server, state="paused")
    ended = _link(server, state="ended", pausedUntil=EARLIER)
    removed = _link(
        server, state="paused", pausedUntil=EARLIER, deletedAt=EARLIER, deletedById=SYSTEM
    )
    before = _activity_ids(server)
    assert manage.resume_due(server) == 1
    states = [_row(server, i).state for i in (due, later, endless, ended, removed)]
    assert states == ["active", "paused", "paused", "ended", "paused"]
    assert _activity_since(server, before) == [("link.resumed", SYSTEM, "link", due, True)]


def test_the_hourly_run_exchanges_every_link_that_exchanges_and_no_other(server, peer, monkeypatch):
    """S11.4, S11.1.2: active links, paused ones for their removals, and those joined here
    waiting for the other server's admin; never an invitation, a request, an ended link or a
    removed one, though the exchange would turn those away too. One that fails stops none of
    the others."""
    links = {
        state: _link(server, state=state, address=f"https://{state}.test")
        for state in ("active", "paused", "pending", "invited", "requested", "ended")
    }
    _link(server, address="https://removed.test", deletedAt=EARLIER, deletedById=SYSTEM)
    asked = []
    exchange = manage.exchange

    def spied(srv, link_id):
        asked.append(link_id)
        return exchange(srv, link_id)

    monkeypatch.setattr(manage, "exchange", spied)
    peer.answer = _refusing(UNREACHABLE)
    manage.exchange_all(server)
    assert sorted(asked) == sorted(links[s] for s in ("active", "paused", "pending"))
    assert sorted(a for a, path, _ in peer.calls if path == "/link/v1/exchange") == [
        "https://active.test",
        "https://paused.test",
        "https://pending.test",
    ]


def test_a_peers_user_with_an_email_of_one_character_is_kept(server):
    """§4.2 (the owner's walk, #839): an email is 1 to 254 characters; one of exactly one is
    kept as sent."""
    link_id = _link(server)
    _apply(server, link_id, [{**KIM, "email": "k"}])
    assert _remote_users(server, link_id)["u1"]["email"] == "k"


def _ticking(monkeypatch) -> None:
    """A clock that moves on at every reading, so a second reading can't pass for the first."""
    import itertools

    ticks = itertools.count()
    start = dt.datetime(2026, 9, 1, tzinfo=dt.UTC)
    monkeypatch.setattr(clock, "now", lambda: start + dt.timedelta(seconds=next(ticks)))


def test_a_peers_users_gone_from_its_directory_are_removed_at_the_directorys_one_moment(
    server, monkeypatch
):
    """S11.3: the users a directory no longer lists are removed by System, all at the one
    moment the directory was taken (one save, one instant)."""
    link_id = _link(server)
    _apply(server, link_id, [KIM, {**KIM, "id": "u2", "username": "lee"}])
    _ticking(monkeypatch)
    with server.db.tx(unscoped="test") as s:
        manage.apply_directory(s, s.get(Link, link_id), {"users": []})
        gone = s.scalars(select(User).where(User.linkId == link_id)).all()
        assert len(gone) == 2 and {u.deletedById for u in gone} == {SYSTEM}
        assert len({u.deletedAt for u in gone}) == 1


def test_a_links_users_ended_with_it_are_removed_at_one_moment_by_who_ended_it(server, monkeypatch):
    """S10.3.3: a link ended removes its users here, each by who ended it, all at the one
    moment it ended (one save, one instant)."""
    link_id = _link(server)
    _apply(server, link_id, [KIM, {**KIM, "id": "u2", "username": "lee"}])
    with server.db.read(unscoped="test") as s:
        admin = s.scalars(select(User.id).where(User.linkId.is_(None), User.id != SYSTEM)).first()
    with server.db.tx(unscoped="test") as s:
        _ticking(monkeypatch)
        manage.end_users(s, s.get(Link, link_id), admin)
        gone = s.scalars(select(User).where(User.linkId == link_id)).all()
        assert len(gone) == 2 and {u.deletedById for u in gone} == {admin}
        assert len({u.deletedAt for u in gone}) == 1

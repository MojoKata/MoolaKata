"""What this server takes from a linked server, on its own (links/receive.py; requirements
S11.4, S11.9)."""

import datetime as dt
import re

import pytest
from conftest import make_user
from sqlalchemy import select

from moolakata import clock, ids
from moolakata.ids import SYSTEM
from moolakata.links import changes, client, copy, keys, receive, signing
from moolakata.store.entities.links import Link, LinkedItem, LinkFile
from moolakata.store.entities.users import User

EARLIER = dt.datetime(2026, 3, 1, tzinfo=dt.UTC)


def test_a_receipt_not_yet_arrived_is_found_by_its_link_and_its_id_together(server):
    """S11.4: a receipt waiting to arrive is the one of that link with that id; another
    link's receipt of the same id, or another receipt of the link, is not it."""
    with server.db.tx(unscoped="test") as s:
        a, b = (
            Link(
                createdById=SYSTEM,
                id=ids.new_id("Link"),
                state="active",
                address="https://peer.test",
                role="inviter",
            )
            for _ in "ab"
        )
        s.add_all([a, b])
        s.flush()
        waiting = {
            key: LinkFile(linkId=link.id, fileId=fid, missedAt=EARLIER)
            for key, link, fid in (("a1", a, "Rcpt_1"), ("a2", a, "Rcpt_2"), ("b1", b, "Rcpt_1"))
        }
        s.add_all(waiting.values())
        a_id, b_id = a.id, b.id
        want = {key: row.id for key, row in waiting.items()}
    with server.db.read(unscoped="test") as s:
        found = {
            (link, fid): getattr(receive._missing(s, link, fid), "id", None)
            for link in (a_id, b_id)
            for fid in ("Rcpt_1", "Rcpt_2")
        }
    assert found == {
        (a_id, "Rcpt_1"): want["a1"],
        (a_id, "Rcpt_2"): want["a2"],
        (b_id, "Rcpt_1"): want["b1"],
        (b_id, "Rcpt_2"): None,
    }


# ---------- a change taken (S11.4, S11.7.1, S11.8; link-protocol.md §4.2, §4.3)

NOW = dt.datetime(2026, 3, 2, 9, 30, tzinfo=dt.UTC)


class Source:
    """The peer as the source of its changes: its link key, and each change signed with it."""

    def __init__(self):
        self.key = signing.Ed25519PrivateKey.generate()
        self.public = keys.b64(keys.raw_public(self.key.public_key()))

    def change(self, seq: int | None, **more) -> dict:
        """A change reaching `seq` from the one before it; the first replaces everything
        (link-protocol.md §4.4)."""
        since = seq - 1 if isinstance(seq, int) and seq > 1 else None
        body = {
            "upTo": seq,
            "from": since,
            "asOf": NOW.isoformat(),
            "full": since is None,
            "items": [],
            "removed": [],
        }
        if seq is None:
            del body["upTo"]
        return changes.sign(self.key, {**body, **more})


@pytest.fixture
def fixed(monkeypatch) -> None:
    monkeypatch.setattr(clock, "_fixed", NOW)


def _link(srv, **fields) -> tuple[str, Source]:
    """A link, and its peer as the source of its changes (each link's peer has its own key)."""
    src = Source()
    with srv.db.tx(unscoped="test") as s:
        row = Link(
            id=ids.new_id("Link"),
            state="active",
            role="inviter",
            address="https://peer.test",
            peerKey=src.public,
            **{"createdById": SYSTEM, **fields},
        )
        s.add(row)
        return row.id, src


def _row(srv, link_id: str) -> Link:
    with srv.db.read(unscoped="test") as s:
        return s.get(Link, link_id)


def _add_items(srv, link_id: str, *remote_ids: str) -> None:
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


def _items(srv, link_id: str) -> dict[str, str]:
    """The link's items: each remote id with its kind."""
    with srv.db.read(unscoped="test") as s:
        return dict(
            s.execute(
                select(LinkedItem.remoteId, LinkedItem.kind).where(LinkedItem.linkId == link_id)
            ).all()
        )


def _waiting(srv, link_id: str) -> dict[str, tuple]:
    """The link's receipts not yet arrived: each id with its tries, why, and since when."""
    with srv.db.read(unscoped="test") as s:
        return {
            f.fileId: (f.tries, f.error, f.missedAt.replace(tzinfo=None))
            for f in s.scalars(select(LinkFile).where(LinkFile.linkId == link_id))
        }


def test_a_change_out_of_sequence_is_not_taken_and_the_next_exchange_asks_for_everything(
    server, fixed
):
    """S11.4: a change that doesn't start from the `upTo` last taken (ahead of it, or the same
    again) is left whole, and the link asks for everything at its next exchange; one that
    doesn't say how far it reaches is refused; a full change is taken whatever its `upTo`, and
    asks for nothing more after."""
    item = {"id": "r1", "kind": "account", "ownerName": "Kim Lee", "viewers": [], "version": 1}
    ahead, again = _link(server, gotUpTo=3), _link(server, gotUpTo=3)
    for (link_id, src), seq in ((ahead, 5), (again, 3)):
        assert receive.take(server, link_id, src.change(seq, items=[item])) == set()
        assert (_row(server, link_id).needsFull, _row(server, link_id).pulledAt) == (True, None)
        assert _items(server, link_id) == {}
    assert [_row(server, i).gotUpTo for i, _ in (ahead, again)] == [3, 3]
    unnumbered, src = _link(server)
    with pytest.raises(changes.ChangeError, match="doesn't say how far it reaches"):
        receive.take(server, unnumbered, src.change(None, items=[item]))
    assert _items(server, unnumbered) == {}

    nxt, full = _link(server, gotUpTo=3), _link(server, gotUpTo=3, needsFull=True)
    for (link_id, src), seq, whole in ((nxt, 4, False), (full, 9, True)):
        assert receive.take(server, link_id, src.change(seq, full=whole, items=[item])) == set()
        row = _row(server, link_id)
        assert (row.needsFull, row.gotUpTo) == (False, seq)
        assert row.pulledAt.replace(tzinfo=None) == NOW.replace(tzinfo=None)
        assert _items(server, link_id) == {"r1": "account"}


def test_a_change_touches_only_its_own_links_items(server, fixed):
    """S11.4: a change removes, replaces and (full) clears the items of its own link alone;
    another link sharing items of the same ids keeps them, and the link's other items stay."""
    (a, src), (b, _) = _link(server, gotUpTo=1), _link(server)
    _add_items(server, a, "r1", "r2", "r3")
    _add_items(server, b, "r1", "r2", "r3")
    changed = {"id": "r2", "kind": "tax-book", "ownerName": "Kim Lee", "viewers": [], "version": 1}
    receive.take(server, a, src.change(2, removed=["r1"], items=[changed]))
    assert _items(server, a) == {"r2": "tax-book", "r3": "account"}
    assert _items(server, b) == {"r1": "account", "r2": "account", "r3": "account"}

    new = {"id": "r4", "kind": "gift-plan", "ownerName": "Kim Lee", "viewers": [], "version": 7}
    receive.take(server, a, src.change(7, full=True, items=[new]))
    assert _items(server, a) == {"r4": "gift-plan"}
    assert _items(server, b) == {"r1": "account", "r2": "account", "r3": "account"}


def test_a_shared_item_is_kept_with_what_the_peer_sent_of_it_within_its_bounds(server, fixed):
    """Link protocol §4.2: of each item its kind, up to 20 characters, when it was shared (the
    time it was taken when none came, or none that reads as a time), and whether its receipts
    are shared with it (not unless it says so)."""
    link_id, src = _link(server)
    items = [
        {
            "id": "whole",
            "kind": "account",
            "ownerName": "Kim Lee",
            "sharedAt": "2026-01-05T10:00:00+00:00",
            "viewers": [],
            "includeReceipts": True,
            "version": 1,
        },
        {"id": "bare", "kind": "person", "ownerName": "Kim Lee", "version": 1},
        {
            "id": "long",
            "kind": "k" * 25,
            "ownerName": "Kim Lee",
            "version": 1,
            "sharedAt": "not a time",
            "includeReceipts": False,
        },
    ]
    receive.take(server, link_id, src.change(1, items=items))
    with server.db.read(unscoped="test") as s:
        kept = {
            it.remoteId: (it.kind, it.sharedAt.replace(tzinfo=None), it.includeReceipts)
            for it in s.scalars(select(LinkedItem).where(LinkedItem.linkId == link_id))
        }
    now = NOW.replace(tzinfo=None)
    assert kept == {
        "whole": ("account", dt.datetime(2026, 1, 5, 10), True),
        "bare": ("person", now, False),
        "long": ("k" * 20, now, False),
    }


WHOLE = {"id": "whole", "kind": "account", "ownerName": "Kim Lee", "viewers": [], "version": 1}


@pytest.mark.parametrize("item", [{"id": "bare"}, {"id": "odd", "kind": 7}, "r1"])
def test_a_change_with_an_item_without_its_kind_is_refused_and_nothing_kept(server, fixed, item):
    """R3.11, S11.9.5.3: an item comes with its kind; one without, or not one, refuses the
    change before any of it is kept, never stored as a kind of none."""
    link_id, src = _link(server)
    with pytest.raises(changes.ChangeError, match="an item without its kind"):
        receive.take(server, link_id, src.change(1, items=[WHOLE, item]))
    assert _items(server, link_id) == {}
    assert _row(server, link_id).gotUpTo == 0


@pytest.mark.parametrize(
    "item",
    [
        {"id": "r1", "kind": "account", "ownerName": "Kim Lee"},
        {"id": "r1", "kind": "account", "ownerName": "Kim Lee", "version": None},
        {"id": "r1", "kind": "account", "ownerName": "Kim Lee", "version": "3"},
        {"id": "r1", "kind": "account", "ownerName": "Kim Lee", "version": True},
        {"id": "r1", "kind": "account", "version": 1},
        {"id": "r1", "kind": "account", "ownerName": None, "version": 1},
        {"id": "r1", "kind": "account", "ownerName": "   ", "version": 1},
        {"id": "r1", "kind": "account", "ownerName": 7, "version": 1},
    ],
)
def test_a_change_with_an_item_without_its_version_or_owner_is_refused_whole(server, fixed, item):
    """Link protocol §4.4, R3.11: each item comes with its version and its owner's name; a
    change with one that hasn't either (left out, blank, or not one) is refused before any of
    it is kept, never filled in (GH #890)."""
    link_id, src = _link(server)
    with pytest.raises(changes.ChangeError, match="an item without its version or owner"):
        receive.take(server, link_id, src.change(1, items=[WHOLE, item]))
    assert _items(server, link_id) == {}
    assert _row(server, link_id).gotUpTo == 0


@pytest.mark.parametrize("as_of", [None, "", "not a time", 1700000000])
def test_a_change_without_when_it_was_read_is_refused_whole(server, fixed, as_of):
    """Link protocol §4.4, R3.11: a change says when it was read (`asOf`); one without it, or
    with one that isn't a time, is refused before any of it is kept (GH #890)."""
    link_id, src = _link(server)
    body = {"upTo": 1, "full": True, "items": [WHOLE], "removed": []}
    if as_of is not None:
        body["asOf"] = as_of
    with pytest.raises(changes.ChangeError, match="without when it was read"):
        receive.take(server, link_id, changes.sign(src.key, body))
    assert _items(server, link_id) == {}
    assert _row(server, link_id).gotUpTo == 0


FULL = {
    "from": "2011-03-02",
    "through": "2024-07-01",
    "records": 412_300,
    "recordsTotal": 1_904_112,
    "fileBytes": 47,
    "fileBytesTotal": 1200,
}


@pytest.mark.parametrize(
    ("progress", "cursor", "kept"),
    [
        (FULL, True, (dt.date(2011, 3, 2), dt.date(2024, 7, 1), 412_300, 1_904_112, 47, 1200)),
        ({**FULL, "fileBytesTotal": 0}, True, (*[dt.date(2011, 3, 2), dt.date(2024, 7, 1)],
                                                412_300, 1_904_112, None, None)),
        ({"records": 0, "recordsTotal": 1}, True, (None, None, 0, 1, None, None)),
        (FULL, False, (None,) * 6),
        (None, False, (None,) * 6),
    ],
)  # fmt: skip
def test_a_pull_under_way_keeps_how_far_it_has_come_until_it_has_all(
    server, fixed, progress, cursor, kept
):
    """S11.7.1: while more parts are to come, the link keeps the last part's progress: by
    date, records and, while files are due, file bytes; the last part, or a change in one
    part, clears it."""
    link_id, src = _link(
        server, syncThrough=dt.date(2024, 1, 1), syncRecords=5, syncRecordsTotal=2000
    )
    more = {"progress": progress} if progress is not None else {}
    if cursor:
        more["cursor"] = {"upTo": 1}
    receive.take(server, link_id, src.change(1, **more))
    row = _row(server, link_id)
    assert (
        row.syncFrom,
        row.syncThrough,
        row.syncRecords,
        row.syncRecordsTotal,
        row.syncFileBytes,
        row.syncFileBytesTotal,
    ) == kept
    assert (row.pullCursor is not None, row.gotUpTo) == (cursor, 0 if cursor else 1)


def test_a_change_taken_says_to_admins_how_many_items_it_added_changed_or_removed(server, fixed):
    """S11.8: Activity's line for a pull counts its items and its removals together."""
    import json

    from moolakata.store.entities.core import Activity

    link_id, src = _link(server)
    _add_items(server, link_id, "gone")
    items = [
        {"id": f"r{i}", "kind": "account", "ownerName": "Kim", "viewers": [], "version": 1}
        for i in (1, 2)
    ]
    receive.take(server, link_id, src.change(1, items=items, removed=["gone"]))
    with server.db.read(unscoped="test") as s:
        details = [
            json.loads(a.detail)
            for a in s.scalars(
                select(Activity).where(
                    Activity.kind == "link.pulled", Activity.subjectId == link_id
                )
            )
        ]
    assert details == [{"count": 3, "shares": ["Kim's account", "Kim's account"]}]


def test_a_receipt_taken_stops_waiting_and_one_that_cant_be_fetched_waits_once_more(
    server, fixed, monkeypatch
):
    """S11.4: a receipt the change brings (here, delivered with it) is no longer waited for;
    one that can't be fetched is kept as not arrived, a try more and the newest reason on
    the row already waiting for it, or a row of its own from now. Another link's receipts of
    the same ids are its own."""
    (a, src), (b, _) = _link(server, copyPublicKey=keys.b64(b"c" * 32)), _link(server)
    with server.db.tx(unscoped="test") as s:
        for link_id in (a, b):
            s.add(LinkFile(linkId=link_id, fileId="Rcpt_1", missedAt=EARLIER, tries=1))
            s.add(LinkFile(linkId=link_id, fileId="Rcpt_2", missedAt=EARLIER, tries=2, error="x"))

    def iter_file(srv, address, peer_key, file_id, digest_out, pins=None):
        raise client.LinkError("unreachable", "peer.test didn't answer.")

    monkeypatch.setattr(client, "iter_file", iter_file)
    change = src.change(1, fetch=["Rcpt_1", "Rcpt_2", "Rcpt_3"])
    failed = receive.take(server, a, change, delivered={"Rcpt_1": "kept.mkr"})
    assert failed == {"Rcpt_2", "Rcpt_3"}
    early, now = EARLIER.replace(tzinfo=None), NOW.replace(tzinfo=None)
    assert _waiting(server, a) == {
        "Rcpt_2": (3, "peer.test didn't answer.", early),
        "Rcpt_3": (1, "peer.test didn't answer.", now),
    }
    assert _waiting(server, b) == {"Rcpt_1": (1, None, early), "Rcpt_2": (2, "x", early)}


# ---------- a paused link's change: removals and narrowings alone (S11.4; §4.3.6)


def _paused(src: Source, seq: int, **more) -> dict:
    """A paused link's change as the peer signs it: its sequence and time, and what it holds."""
    return changes.sign(src.key, {"upTo": seq, "asOf": NOW.isoformat(), **more})


def _viewers(srv, link_id: str) -> dict[str, list[str]]:
    """The link's items: each remote id with the people here it names."""
    import json

    with srv.db.read(unscoped="test") as s:
        return {
            it.remoteId: json.loads(it.viewers or "[]")
            for it in s.scalars(select(LinkedItem).where(LinkedItem.linkId == link_id))
        }


def _name(srv, link_id: str, viewers: dict[str, str]) -> None:
    """Set the people (as stored: JSON text, or as given when not a list) each item names."""
    import json

    with srv.db.tx(unscoped="test") as s:
        for it in s.scalars(select(LinkedItem).where(LinkedItem.linkId == link_id)):
            if it.remoteId in viewers:
                v = viewers[it.remoteId]
                it.viewers = json.dumps(v) if isinstance(v, list) else v


def _pulls(srv) -> list[tuple]:
    """Each `link.pulled` line: who did it, what about, for whom, and its detail."""
    import json

    from moolakata.store.entities.core import Activity

    with srv.db.read(unscoped="test") as s:
        return [
            (a.actorId, a.subjectKind, a.subjectId, a.forAdmins, json.loads(a.detail))
            for a in s.scalars(select(Activity).where(Activity.kind == "link.pulled"))
        ]


def test_a_paused_links_change_removes_and_narrows_its_own_links_items_alone(server, fixed):
    """S11.4: a change over a paused link removes the items it names and takes the people it
    names off those still shared, on its own link alone (another link's items of the same ids
    keep theirs), its sequence unmoved; Activity says to admins how many items it changed. A
    narrowing naming no one the item names changes nothing and isn't counted, nor is an item
    that names no one (its people never stored: empty text). Sent again, it finds nothing to
    change and says nothing."""
    (a, src), (b, _) = _link(server, gotUpTo=4), _link(server, gotUpTo=4)
    both = ["Usr_1", "Usr_2"]
    for link_id in (a, b):
        _add_items(server, link_id, "gone", "narrowed", "untouched", "named-no-one", "kept")
        _name(server, link_id, {r: both for r in ("gone", "narrowed", "untouched", "kept")})
        _name(server, link_id, {"named-no-one": ""})
    narrowed = [
        {"id": "narrowed", "viewers": ["Usr_1"]},
        {"id": "untouched", "viewers": ["Usr_9"]},
        {"id": "named-no-one", "viewers": ["Usr_1"]},
    ]
    change = _paused(src, 5, removed=["gone"], narrowed=narrowed)
    assert receive.take(server, a, change, registry_only=True) == set()
    assert _viewers(server, a) == {
        "narrowed": ["Usr_2"],
        "untouched": both,
        "named-no-one": [],
        "kept": both,
    }
    assert _viewers(server, b) == {
        **{r: both for r in ("gone", "narrowed", "untouched", "kept")},
        "named-no-one": [],
    }
    assert _row(server, a).gotUpTo == 4
    assert _pulls(server) == [(SYSTEM, "link", a, True, {"count": 2, "shares": []})]

    assert receive.take(server, a, change, registry_only=True) == set()
    assert len(_pulls(server)) == 1


def test_a_paused_links_change_with_removals_and_no_narrowings_is_taken(server, fixed):
    """Link protocol §4.3.6: a paused link's change may leave its narrowings out; its
    removals are taken the same."""
    link_id, src = _link(server)
    _add_items(server, link_id, "gone", "kept")
    change = _paused(src, 1, removed=["gone"])
    assert receive.take(server, link_id, change, registry_only=True) == set()
    assert set(_items(server, link_id)) == {"kept"}
    assert _pulls(server) == [(SYSTEM, "link", link_id, True, {"count": 1, "shares": []})]


# ---------- what Activity says a change carried (S11.8)


def _directory(srv, link_id: str, users: dict[str, str]) -> None:
    """The peer's users kept here as the link's remote users: each id there with its name."""
    from moolakata.links import manage

    with srv.db.tx(unscoped="test") as s:
        manage.apply_directory(
            s,
            s.get(Link, link_id),
            {"users": [{"id": rid, "username": rid, "displayName": n} for rid, n in users.items()]},
        )


def _shares(srv, link_id: str, change: dict, here: bool) -> list[str]:
    with srv.db.read(unscoped="test") as s:
        return receive.shares_of(s, link_id, change, here=here)


def test_a_change_sent_names_its_viewers_by_this_links_remote_users_names(server):
    """S11.8: a change this server sends names the people each share names as the peer's
    users this link knows them by (their ids there), in name order, *someone* for one it
    doesn't know; another link's user of the same id there, or a user of this server, is not
    them. Each share is its owner's (*someone's* when none came) kind of item (*item* when
    none came), dashes read as spaces, never the item's name."""
    (a, _), (b, _) = _link(server), _link(server)
    _directory(server, a, {"u1": "Kim Lee", "u2": "Al Ng"})
    _directory(server, b, {"u1": "Bo Other", "u3": "Cy Other"})
    zed = make_user(server, "zed")
    change = {
        "items": [
            {
                "id": "r1",
                "name": "Joint",
                "kind": "tax-book",
                "ownerName": "Jo Doe",
                "viewers": ["u1", "u3", "u2", zed.id],
            },
            {"id": "r2", "viewers": ["u2"]},
            {"id": "r3", "kind": "account", "ownerName": "Jo Doe", "viewers": []},
        ]
    }
    assert _shares(server, a, change, here=False) == [
        "Jo Doe's tax book for Al Ng, Kim Lee, someone, someone",
        "someone's item for Al Ng",
        "Jo Doe's account",
    ]


def test_a_change_taken_names_its_viewers_by_this_servers_own_users_names(server):
    """S11.8: a change taken names the people each share names as this server's own users
    (their ids here), *someone* for one that isn't: a remote user is not one, whatever its
    id there."""
    link_id, _ = _link(server)
    zed = make_user(server, "zed")
    _directory(server, link_id, {"u1": "Kim Lee"})
    with server.db.read(unscoped="test") as s:
        (kim,) = s.scalars(select(User.id).where(User.linkId == link_id))
    change = {"items": [{"kind": "account", "ownerName": "Jo", "viewers": [kim, "u1", zed.id]}]}
    assert _shares(server, link_id, change, here=True) == ["Jo's account for Zed, someone, someone"]


# ---------- a link ended (S11.4, S11.6)


def test_an_ended_links_copy_and_what_this_server_knew_of_it_go_and_no_other_links(server):
    """S11.6: ending a link here deletes its copy, the items it brought, what this server
    sent over it, and the copy's access key (S11.9.2); another link keeps all of its own."""
    from moolakata.store.entities.links import LinkSent

    with server.db.read(unscoped="test") as s:
        admin = s.scalars(select(User.id).where(User.username == "admin")).one()
    key = {"copyPublicKey": keys.b64(b"c" * 32), "copyKeyAt": EARLIER, "copyKeyById": admin}
    (a, _), (b, _) = _link(server, **key), _link(server, **key)
    folders = {}
    for link_id in (a, b):
        _add_items(server, link_id, "r1", "r2")
        with server.db.tx(unscoped="test") as s:
            for item in ("r1", "r2"):
                s.add(LinkSent(linkId=link_id, itemId=item, path="p", viewer="u1", hash="h"))
        folders[link_id] = copy.folder(server.config.data_dir, link_id)
        folders[link_id].mkdir(parents=True)
        (folders[link_id] / "copy.db").write_bytes(b"x")

    receive.forget(server, a)

    def kept(link_id: str) -> tuple:
        with server.db.read(unscoped="test") as s:
            link = s.get(Link, link_id)
            sent = s.scalars(select(LinkSent.itemId).where(LinkSent.linkId == link_id)).all()
            return (
                sorted(_items(server, link_id)),
                sorted(sent),
                (link.copyPublicKey, link.copyKeyAt and link.copyKeyAt.replace(tzinfo=None)),
                link.copyKeyById,
                folders[link_id].exists(),
            )

    early = EARLIER.replace(tzinfo=None)
    assert kept(a) == ([], [], (None, None), None, False)
    assert kept(b) == (["r1", "r2"], ["r1", "r2"], (key["copyPublicKey"], early), admin, True)


# ---------- receipts fetched (S11.4, S11.9.6)


class Stop(BaseException):
    """What interrupts a fetch, as a shutdown would: not one of the failures it notes."""


def _receipts(srv, link_id: str) -> list[str]:
    """The files in the link's copy's receipts folder."""
    d = copy.folder(srv.config.data_dir, link_id) / "receipts"
    return sorted(p.name for p in d.iterdir()) if d.exists() else []


def _peer_files(monkeypatch, answers: dict) -> list[tuple]:
    """The peer's receipts at `client.iter_file` (the network's edge): each id's sealed bytes,
    signed, or the failure it raises after its first piece. Returns the calls made, each id
    with the certificate keys it was fetched over."""
    calls: list[tuple] = []

    def iter_file(srv, address, peer_key, file_id, digest_out, pins=None):
        calls.append((file_id, pins))
        yield b"sealed " + file_id.encode()
        if isinstance(answers.get(file_id), BaseException):
            raise answers[file_id]
        digest_out.append("signed")

    monkeypatch.setattr(client, "iter_file", iter_file)
    return calls


def test_receipts_are_fetched_over_the_pinned_certificate_and_a_failed_one_leaves_nothing(
    server, monkeypatch
):
    """S11.9.6: each receipt a change names is fetched over the certificate keys pinned for
    the peer and kept sealed as it came under a random name; one that fails partway leaves
    no file, half-written or whole, and stops none of the others (S11.4), its reason the
    failure's words, or its kind when it has none."""
    key = {"copyPublicKey": keys.b64(b"c" * 32), "peerCert": "pin-a", "peerCertNext": "pin-b"}
    link_id, _ = _link(server, **key)
    cut = client.LinkError("unreachable", "peer.test didn't answer.")
    calls = _peer_files(monkeypatch, {"Rcpt_cut": cut, "Rcpt_bare": OSError()})
    names, failed = receive.fetch_files(server, link_id, ["Rcpt_cut", "Rcpt_ok", "Rcpt_bare"])
    assert calls == [
        (fid, frozenset({"pin-a", "pin-b"})) for fid in ("Rcpt_cut", "Rcpt_ok", "Rcpt_bare")
    ]
    assert failed == {"Rcpt_cut": "peer.test didn't answer.", "Rcpt_bare": "OSError"}
    assert list(names) == ["Rcpt_ok"] and re.fullmatch(r"[0-9a-f]+\.mkr", names["Rcpt_ok"])
    assert _receipts(server, link_id) == [names["Rcpt_ok"]]
    kept = copy.folder(server.config.data_dir, link_id) / "receipts" / names["Rcpt_ok"]
    assert kept.read_bytes() == b"sealed Rcpt_ok"


def test_no_receipt_is_fetched_for_a_copy_without_its_access_key(server, monkeypatch):
    """S11.9.6: a copy with no access key yet takes no receipt (it asks for everything once
    it has one), and with nothing named nothing is fetched."""
    calls = _peer_files(monkeypatch, {})
    keyless, _ = _link(server)
    keyed, _ = _link(server, copyPublicKey=keys.b64(b"c" * 32))
    assert receive.fetch_files(server, keyless, ["Rcpt_1"]) == ({}, {})
    assert receive.fetch_files(server, keyed, []) == ({}, {})
    assert calls == []


@pytest.mark.parametrize("started", [False, True], ids=["before-writing", "while-writing"])
def test_a_fetch_interrupted_leaves_no_file_and_raises_what_interrupted_it(
    server, monkeypatch, started
):
    """S11.9.6.6: a fetch interrupted (a shutdown) before its file was opened, or while it was
    being written, leaves no file behind, and what interrupted it goes on as itself."""
    link_id, _ = _link(server, copyPublicKey=keys.b64(b"c" * 32))
    if started:
        _peer_files(monkeypatch, {"Rcpt_1": Stop()})
    else:

        def iter_file(*args, **kwargs):
            raise Stop()

        monkeypatch.setattr(client, "iter_file", iter_file)
    with pytest.raises(Stop):
        receive.fetch_files(server, link_id, ["Rcpt_1"])
    assert _receipts(server, link_id) == []


def _files(srv, link_id: str) -> dict[str, tuple]:
    """The link's receipts' rows: each id with its tries, why, and whether it has arrived."""
    with srv.db.read(unscoped="test") as s:
        return {
            f.fileId: (f.tries, f.error, f.fileName is not None)
            for f in s.scalars(select(LinkFile).where(LinkFile.linkId == link_id))
        }


def test_receipts_not_yet_arrived_are_asked_again_the_longest_waiting_first_a_few_at_a_time(
    server, monkeypatch
):
    """S11.4: at an exchange, the link's receipts not yet arrived are asked for again, the
    longest waiting first, a few at a time, but those already tried in this exchange and those
    fetched and waiting to be placed; each that comes is kept, each that fails is a try more
    with its newest reason. Another link's receipts are its own."""
    monkeypatch.setattr(receive, "MISSING_PER_EXCHANGE", 3)
    a, _ = _link(server, copyPublicKey=keys.b64(b"c" * 32))
    b, _ = _link(server, copyPublicKey=keys.b64(b"c" * 32))

    def at(minute: int) -> dt.datetime:
        return EARLIER + dt.timedelta(minutes=minute)

    with server.db.tx(unscoped="test") as s:
        # Added neither in the order they were missed nor by id, so only the order asked for
        # tells which come first.
        for fid, minute in (("Rcpt_a", 2), ("Rcpt_d", 5), ("Rcpt_c", 1), ("Rcpt_e", 4)):
            s.add(LinkFile(linkId=a, fileId=fid, missedAt=at(minute), tries=1, error="x"))
        s.add(LinkFile(linkId=a, fileId="Rcpt_b", missedAt=at(3), tries=1, error="x"))
        s.add(LinkFile(linkId=a, fileId="Rcpt_tried", missedAt=at(0), tries=1, error="x"))
        s.add(LinkFile(linkId=a, fileId="Rcpt_kept", missedAt=at(0), fileName="k.mkr"))
        s.add(LinkFile(linkId=b, fileId="Rcpt_old", missedAt=at(-1), tries=1, error="x"))
    cut = client.LinkError("unreachable", "peer.test didn't answer.")
    calls = _peer_files(monkeypatch, {"Rcpt_a": cut})
    assert receive.fetch_missing(server, a, tried={"Rcpt_tried"}) == 2
    assert [fid for fid, _ in calls] == ["Rcpt_c", "Rcpt_a", "Rcpt_b"]
    assert _files(server, a) == {
        "Rcpt_c": (1, "x", True),
        "Rcpt_a": (2, "peer.test didn't answer.", False),
        "Rcpt_b": (1, "x", True),
        "Rcpt_d": (1, "x", False),
        "Rcpt_e": (1, "x", False),
        "Rcpt_tried": (1, "x", False),
        "Rcpt_kept": (0, None, True),
    }
    assert _files(server, b) == {"Rcpt_old": (1, "x", False)}


def test_with_no_receipt_left_to_ask_for_those_fetched_are_placed_in_the_open_copy(
    server, monkeypatch
):
    """S11.4: an exchange with no receipt left to ask for still places those fetched after
    their change in the copy, when it is open, where their rows wait for them; none arrived
    in this exchange."""
    calls = _peer_files(monkeypatch, {})
    link_id, _ = _link(server)
    _opened(server, link_id, ("Rcpt_1", ""))
    try:
        _fetched(server, link_id, ("Rcpt_1", "k.mkr"))
        (copy.folder(server.config.data_dir, link_id) / "receipts" / "k.mkr").write_bytes(b"x")
        assert receive.fetch_missing(server, link_id) == 0
        assert calls == []
        # Its bytes open to no receipt's type, so its type is unknown (S11.9.6.5).
        assert _placed(server, link_id) == {"Rcpt_1": ("k.mkr", "application/octet-stream")}
        assert _copy_names(server, link_id) == {"Rcpt_1": "k.mkr"}
    finally:
        server.copies.release(link_id)


# ---------- receipts placed in the copy (S11.9.5.2)


def _opened(srv, link_id: str, *files: tuple[str, str]):
    """The link's copy made and unlocked, each receipt of `files` in it as an applied change
    leaves it (its id and its file's name, "" while it hasn't arrived): its row in the copy, and
    this server's record of it (`LinkFile`); and this server's link key made as it is when it
    first links. Released by the caller."""
    from copyview import copy_engine
    from sqlalchemy import insert

    from moolakata.links import copydb

    data_dir = srv.config.data_dir
    public, words, _ = srv.copies.create(data_dir, link_id)
    o = srv.copies.unlock(data_dir, link_id, public, " ".join(words), "User_x", NOW)
    with copy_engine(srv, link_id).begin() as conn:
        for fid, name in files:
            row = {"id": fid, "itemId": "Acct_1", "fileName": name, "contentType": ""}
            conn.execute(insert(copydb.File).values(**row, length=1, sha256="h", meta="{}"))
    with srv.db.tx(unscoped="test") as s:
        for fid, name in files:
            placed = {"fileName": name, "contentType": "image/png"} if name else {}
            s.add(
                LinkFile(
                    linkId=link_id,
                    fileId=fid,
                    itemId="Acct_1",
                    sha256="h",
                    missedAt=None if name else EARLIER,
                    **placed,
                )
            )
        keys.public_of(s, srv.keys.secrets)
    return o


def _copy_names(srv, link_id: str) -> dict[str, str]:
    """The copy's receipt records, as its worker wrote them: each id with its file's name."""
    from copyview import copy_engine

    from moolakata.links import copydb

    with copy_engine(srv, link_id).connect() as conn:
        return dict(conn.execute(select(copydb.File.c.id, copydb.File.c.fileName)).all())


def _placed(srv, link_id: str) -> dict[str, tuple]:
    """This server's records of the copy's receipts: each id with its file's name and type."""
    with srv.db.read(unscoped="test") as s:
        return {
            f.fileId: (f.fileName, f.contentType)
            for f in s.scalars(select(LinkFile).where(LinkFile.linkId == link_id))
        }


def _fetched(srv, link_id: str, *names: tuple[str, str | None]) -> None:
    """The link's receipts fetched after their change: each id with the name it was fetched
    under, None for one not yet fetched, on its record, or a new one no applied change names
    yet."""
    with srv.db.tx(unscoped="test") as s:
        for fid, name in names:
            row = receive._missing(s, link_id, fid)
            row = row or LinkFile(linkId=link_id, fileId=fid, missedAt=EARLIER)
            row.fileName = name
            s.add(row)


def test_a_receipt_fetched_is_placed_in_its_own_record_of_the_open_copy_alone(server, monkeypatch):
    """S11.9.5.2: a receipt fetched after its change reaches the copy as soon as it is open and
    its worker can run, in the one record of the copy that waits for it, and stops waiting. A
    record that already has its file keeps it; one still waiting for another receipt stays
    waiting, as does one no record names yet, and another link's receipts are its own. Placing
    them is no use of the copy by a person, so it doesn't put off when the copy locks
    (S11.9.4)."""
    now = [100.0]
    monkeypatch.setattr(server.copies, "clock", lambda: now[0])
    link_id, _ = _link(server)
    other, _ = _link(server)
    o = _opened(server, link_id, ("Rcpt_1", ""), ("Rcpt_2", ""), ("Rcpt_3", "had.mkr"))
    try:
        _fetched(server, other, ("Rcpt_2", "theirs.mkr"))
        _fetched(server, link_id, ("Rcpt_1", "k1.mkr"), ("Rcpt_4", None), ("Rcpt_5", "k5.mkr"))
        d = copy.folder(server.config.data_dir, link_id) / "receipts"
        for name in ("k1.mkr", "had.mkr", "k5.mkr"):
            (d / name).write_bytes(b"sealed")
        now[0] = 1000.0
        assert receive.place_arrived(server, link_id) is None
        assert _copy_names(server, link_id) == {
            "Rcpt_1": "k1.mkr",
            "Rcpt_2": "",
            "Rcpt_3": "had.mkr",
        }
        assert _placed(server, link_id) == {
            "Rcpt_1": ("k1.mkr", "application/octet-stream"),
            "Rcpt_2": (None, None),
            "Rcpt_3": ("had.mkr", "image/png"),
            "Rcpt_4": (None, None),
            "Rcpt_5": ("k5.mkr", None),
        }
        assert sorted(p.name for p in d.iterdir()) == ["had.mkr", "k1.mkr", "k5.mkr"]
        assert _files(server, other) == {"Rcpt_2": (0, None, True)}
        assert o.used == 100.0
    finally:
        server.copies.release(link_id)


def test_nothing_is_placed_while_the_copy_is_locked_or_no_receipt_has_been_fetched(server):
    """S11.9.5.2: a receipt fetched while the copy is locked waits for its unlock, and with
    none fetched there is nothing to place."""
    locked, _ = _link(server)
    _fetched(server, locked, ("Rcpt_1", "k1.mkr"))
    receive.place_arrived(server, locked)
    assert _files(server, locked) == {"Rcpt_1": (0, None, True)}
    link_id, _ = _link(server)
    _opened(server, link_id, ("Rcpt_1", ""))
    try:
        receive.place_arrived(server, link_id)
        assert _copy_names(server, link_id) == {"Rcpt_1": ""}
        assert _files(server, link_id) == {"Rcpt_1": (0, None, False)}
    finally:
        server.copies.release(link_id)


def test_a_receipt_delivered_with_its_change_is_kept_sealed_in_the_copys_receipts_folder(server):
    """S11.9.1, S11.9.5.2: a receipt the peer delivers is written as it came into the copy's
    `receipts/` folder, as `<random-id>.mkr`, a new name for each."""
    link_id, _ = _link(server)
    first = receive.keep_delivered(server, link_id, [b"sealed ", b"by the peer"])
    second = receive.keep_delivered(server, link_id, [b"another"])
    assert re.fullmatch(r"[0-9a-f]+\.mkr", first) and re.fullmatch(r"[0-9a-f]+\.mkr", second)
    assert first != second
    assert _receipts(server, link_id) == sorted([first, second])
    kept = copy.folder(server.config.data_dir, link_id) / "receipts" / first
    assert kept.read_bytes() == b"sealed by the peer"


def test_a_receipt_no_record_names_yet_holds_back_none_fetched_after_it(server):
    """S11.9.5.2: a receipt fetched before any applied change names it waits for its change,
    and those fetched after it are each placed in their own record all the same."""
    link_id, _ = _link(server)
    _opened(server, link_id, ("Rcpt_2", ""))
    try:
        _fetched(server, link_id, ("Rcpt_1", "k1.mkr"), ("Rcpt_2", "k2.mkr"))
        d = copy.folder(server.config.data_dir, link_id) / "receipts"
        for name in ("k1.mkr", "k2.mkr"):
            (d / name).write_bytes(b"sealed")
        assert receive.place_arrived(server, link_id) is None
        assert _copy_names(server, link_id) == {"Rcpt_2": "k2.mkr"}
        assert _placed(server, link_id)["Rcpt_1"] == ("k1.mkr", None)
    finally:
        server.copies.release(link_id)


def test_receipts_fetched_whose_files_are_all_gone_are_asked_again_and_no_worker_runs(
    server, monkeypatch
):
    """S11.4, S11.9.5.2: when every receipt fetched for a copy has lost its file before it was
    placed, each is asked for again, and with nothing left to place no worker is started."""
    from moolakata.links import workers

    link_id, _ = _link(server)
    _opened(server, link_id, ("Rcpt_1", ""), ("Rcpt_2", ""))
    started = []
    monkeypatch.setattr(workers, "opened", lambda srv, link: started.append(link.id))
    try:
        _fetched(server, link_id, ("Rcpt_1", "k1.mkr"), ("Rcpt_2", "k2.mkr"))
        assert receive.place_arrived(server, link_id) is None
        assert _placed(server, link_id) == {"Rcpt_1": (None, None), "Rcpt_2": (None, None)}
        assert _copy_names(server, link_id) == {"Rcpt_1": "", "Rcpt_2": ""}
        assert started == [], "nothing to place: no worker asked"
    finally:
        server.copies.release(link_id)

"""What this server takes from a linked server, on its own (links/receive.py; requirements
S11.4, S11.9)."""

import datetime as dt
import hashlib

import kept_words as stored
import pytest
from conftest import make_user
from sqlalchemy import select

from moolakata import clock, ids
from moolakata import words as msg
from moolakata.ids import SYSTEM
from moolakata.links import changes, client, copy, keys, receive, sealed, signing
from moolakata.said import Said
from moolakata.store.entities.links import Link, LinkedItem, LinkFile
from moolakata.store.entities.users import User

EARLIER = dt.datetime(2026, 3, 1, tzinfo=dt.UTC)


def test_a_file_is_found_by_its_link_and_its_id_together(server):
    """S11.4: a file of a copy is the one of that link with that id; another link's file of
    the same id, or another file of the link, is not it."""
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
            for key, link, fid in (("a1", a, "Docmt_1"), ("a2", a, "Docmt_2"), ("b1", b, "Docmt_1"))
        }
        s.add_all(waiting.values())
        a_id, b_id = a.id, b.id
        want = {key: row.id for key, row in waiting.items()}
    with server.db.read(unscoped="test") as s:
        found = {
            (link, fid): getattr(receive._row(s, link, fid), "id", None)
            for link in (a_id, b_id)
            for fid in ("Docmt_1", "Docmt_2")
        }
    assert found == {
        (a_id, "Docmt_1"): want["a1"],
        (a_id, "Docmt_2"): want["a2"],
        (b_id, "Docmt_1"): want["b1"],
        (b_id, "Docmt_2"): None,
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
    """The link's documents not yet arrived: each id with its tries, why, and since when."""
    with srv.db.read(unscoped="test") as s:
        return {
            f.fileId: (
                f.tries,
                stored.text_of(f, "error"),
                f.missedAt and f.missedAt.replace(tzinfo=None),
            )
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
    with pytest.raises(changes.ChangeError, match="does not say how far it reaches"):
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
    time it was taken when none came, or none that reads as a time), and whether its documents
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
    with pytest.raises(changes.ChangeError, match="has an item with no kind"):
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
    with pytest.raises(changes.ChangeError, match="has an item with no version or no owner"):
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
    with pytest.raises(changes.ChangeError, match="does not say when it was read"):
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


def test_a_file_taken_stops_waiting_and_one_that_cant_be_fetched_waits_once_more(
    server, fixed, monkeypatch
):
    """S11.4: a file the change brings (here, delivered with it) is no longer waited for;
    one that can't be fetched is kept as not arrived, a try more and the newest reason on
    the row already waiting for it, or a row of its own from now. Another link's files of
    the same ids are its own."""
    (a, src), (b, _) = _link(server, **KEYED), _link(server)
    with server.db.tx(unscoped="test") as s:
        for link_id in (a, b):
            s.add(LinkFile(linkId=link_id, fileId="Docmt_1", missedAt=EARLIER, tries=1))
            s.add(
                LinkFile(
                    linkId=link_id,
                    fileId="Docmt_2",
                    missedAt=EARLIER,
                    tries=2,
                    **stored.columns("error", "x"),
                )
            )

    def iter_file(srv, address, peer_key, file_id, digest_out, pins=None):
        raise client.LinkError("unreachable", said="peer.test did not answer.")

    monkeypatch.setattr(client, "iter_file", iter_file)
    kept = receive.keep_delivered(server, a, [_sealed("Docmt_1")])
    change = src.change(1, fetch=[_entry(f) for f in ("Docmt_1", "Docmt_2", "Docmt_3")])
    failed = receive.take(server, a, change, delivered={"Docmt_1": kept})
    assert failed == {"Docmt_2", "Docmt_3"}
    early, now = EARLIER.replace(tzinfo=None), NOW.replace(tzinfo=None)
    assert _waiting(server, a) == {
        "Docmt_1": (0, None, None),
        "Docmt_2": (3, "peer.test did not answer.", early),
        "Docmt_3": (1, "peer.test did not answer.", now),
    }
    assert _waiting(server, b) == {"Docmt_1": (1, None, early), "Docmt_2": (2, "x", early)}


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


def test_a_paused_links_change_deletes_the_files_it_names_removed(server, fixed):
    """Link protocol §4.3.6: a paused link's change names the files of the items it removes,
    which are deleted here, records and blobs; one that names them by no id is refused."""
    link_id, src = _link(server, **KEYED)
    _add_items(server, link_id, "gone")
    blobs = copy.private(server.config.data_dir, link_id, "handoff", "files")
    (blobs / sealed.staged_name("Docmt_1")).write_bytes(b"x")
    with server.db.tx(unscoped="test") as s:
        s.add(LinkFile(linkId=link_id, fileId="Docmt_1"))
        s.add(LinkFile(linkId=link_id, fileId="Docmt_2", missedAt=EARLIER))
    change = _paused(src, 1, removed=["gone"], filesRemoved=["Docmt_1"])
    assert receive.take(server, link_id, change, registry_only=True) == set()
    assert list(_files(server, link_id)) == ["Docmt_2"]
    assert not (blobs / sealed.staged_name("Docmt_1")).exists()
    with pytest.raises(changes.ChangeError):
        receive.take(
            server, link_id, _paused(src, 1, removed=[], filesRemoved=[7]), registry_only=True
        )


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


# ---------- files fetched and checked (S11.4, S11.9.5.2, S11.9.6)


class Stop(BaseException):
    """What interrupts a fetch, as a shutdown would: not one of the failures it notes."""


def _sealed(fid: str) -> bytes:
    return b"sealed " + fid.encode()


def _entry(fid: str, data: bytes | None = None, **more) -> dict:
    """A file as a registry names it: by its id, name, and sealed length and hash."""
    data = _sealed(fid) if data is None else data
    return {
        "id": fid,
        "name": f"{fid}.pdf",
        "sealedLength": len(data),
        "sealedSha256": hashlib.sha256(data).hexdigest(),
        **more,
    }


def _staged(srv, link_id: str) -> list[str]:
    """The blobs staged in the link's hand-off for its worker."""
    d = copy.handoff(srv.config.data_dir, link_id, "files")
    return sorted(p.name for p in d.iterdir()) if d.exists() else []


def _peer_files(monkeypatch, answers: dict) -> list[tuple]:
    """The peer's files at `client.iter_file` (the network's edge): each id's sealed bytes,
    signed, or what `answers` gives for it: a failure it raises after its first piece, or
    other bytes. Returns the calls made, each id with the certificate keys it went over."""
    calls: list[tuple] = []

    def iter_file(srv, address, peer_key, file_id, digest_out, pins=None):
        calls.append((file_id, pins))
        got = answers.get(file_id)
        yield got if isinstance(got, bytes) else _sealed(file_id)
        if isinstance(got, BaseException):
            raise got
        if got != "unsigned":
            digest_out.append("signed")

    monkeypatch.setattr(client, "iter_file", iter_file)
    return calls


def _files(srv, link_id: str) -> dict[str, tuple]:
    """The link's records of its files: each id with its blob's name once arrived (the one its
    id gives, S11.9.1), tries and why."""
    with srv.db.read(unscoped="test") as s:
        return {
            f.fileId: (
                sealed.staged_name(f.fileId) if f.missedAt is None else None,
                f.tries,
                stored.text_of(f, "error"),
            )
            for f in s.scalars(select(LinkFile).where(LinkFile.linkId == link_id))
        }


KEYED = {"copyPublicKey": keys.b64(b"c" * 32)}


def test_files_are_fetched_over_the_pinned_certificate_checked_and_moved_in_whole(
    server, fixed, monkeypatch
):
    """S11.9.5.2: each file the registry names is fetched by id over the certificate pinned
    for the peer, written into this server's own folder as it arrives, checked against its
    sealed length and hash, and moved whole into the hand-off under the name its id gives; one that
    fails leaves nothing behind, and stops none of the others."""
    link_id, src = _link(server, peerCert="pin-a", peerCertNext="pin-b", **KEYED)
    cut = client.LinkError("unreachable", said="peer.test did not answer.")
    calls = _peer_files(monkeypatch, {"Docmt_cut": cut, "Docmt_bare": OSError()})
    entries = [_entry(f) for f in ("Docmt_cut", "Docmt_ok", "Docmt_bare")]
    failed = receive.take(server, link_id, src.change(1, fetch=entries))
    assert failed == {"Docmt_cut", "Docmt_bare"}
    assert [(f, sorted(p)) for f, p in calls] == [
        (f, ["pin-a", "pin-b"]) for f in ("Docmt_cut", "Docmt_ok", "Docmt_bare")
    ]
    got = _files(server, link_id)
    (blob,) = _staged(server, link_id)
    assert blob == sealed.staged_name("Docmt_ok") and got["Docmt_ok"] == (blob, 0, None)
    assert (copy.handoff(server.config.data_dir, link_id, "files") / blob).read_bytes() == (
        _sealed("Docmt_ok")
    )
    assert got["Docmt_cut"] == (None, 1, "peer.test did not answer.")
    assert got["Docmt_bare"] == (None, 1, msg.text("file-unkept", {"name": "Docmt_bare.pdf"}))
    fetching = copy.server_folder(server.config.data_dir, link_id, "fetching")
    assert list(fetching.iterdir()) == [], "nothing half fetched is left"


@pytest.mark.parametrize(
    "answer",
    [b"other bytes", b"sealed Docmt_1 and more", "unsigned"],
    ids=["damaged", "longer", "unsigned"],
)
def test_a_file_that_does_not_match_its_registry_is_fetched_again_by_its_name(
    server, fixed, monkeypatch, answer
):
    """S11.9.5.2, S11.7: a file whose bytes are not the sealed length and hash its registry
    names, or that came unsigned, is deleted and fetched again at the next exchange, the link
    refusing by the file's name; fetched right, it is staged and the link no longer says so."""
    link_id, src = _link(server, **KEYED)
    _peer_files(monkeypatch, {"Docmt_1": answer})
    receive.take(server, link_id, src.change(1, fetch=[_entry("Docmt_1")]))
    blob, tries, why = _files(server, link_id)["Docmt_1"]
    said = msg.text(
        "file-unsigned" if answer == "unsigned" else "file-damaged", {"name": "Docmt_1.pdf"}
    )
    assert (blob, tries, why) == (None, 1, said)
    assert _staged(server, link_id) == []
    if answer != "unsigned":
        assert stored.text_of(_row(server, link_id), "refusal") == said
    _peer_files(monkeypatch, {})
    assert receive.fetch_missing(server, link_id) == 1
    assert _files(server, link_id)["Docmt_1"][1:] == (0, None)


def test_a_file_staged_as_its_registry_names_it_is_not_fetched_again(server, fixed, monkeypatch):
    """S11.9.5.2: a change that names a file already staged with the same sealed hash (a full
    change sending it again, sealed as before) fetches nothing; one whose sealed hash differs
    drops the old blob and fetches the new."""
    link_id, src = _link(server, **KEYED)
    calls = _peer_files(monkeypatch, {})
    receive.take(server, link_id, src.change(1, fetch=[_entry("Docmt_1")]))
    (first,) = _staged(server, link_id)
    receive.take(server, link_id, src.change(2, fetch=[_entry("Docmt_1")]))
    assert len(calls) == 1 and _staged(server, link_id) == [first]
    again = _peer_files(monkeypatch, {"Docmt_1": b"sealed again"})
    receive.take(server, link_id, src.change(3, fetch=[_entry("Docmt_1", b"sealed again")]))
    (second,) = _staged(server, link_id)
    # One file, one name (S11.9.1): the new blob is in the old one's place.
    assert second == first and _files(server, link_id)["Docmt_1"][0] == second
    staged = copy.handoff(server.config.data_dir, link_id, "files") / second
    assert len(again) == 1 and staged.read_bytes() != _sealed("Docmt_1")


def test_a_file_delivered_with_its_change_is_checked_and_moved_in_or_fetched(
    server, fixed, monkeypatch
):
    """S11.4, link-protocol.md §4.3.4: a file the peer delivered ahead of its change waits in
    this server's own folder; checked against the registry, it is moved in, and a damaged one
    deleted and fetched instead."""
    link_id, src = _link(server, **KEYED)
    calls = _peer_files(monkeypatch, {})
    good = receive.keep_delivered(server, link_id, [_sealed("Docmt_1")])
    bad = receive.keep_delivered(server, link_id, [b"changed on its way"])
    incoming = copy.server_folder(server.config.data_dir, link_id, "incoming")
    assert sorted(p.name for p in incoming.iterdir()) == sorted([good, bad])
    change = src.change(1, fetch=[_entry("Docmt_1"), _entry("Docmt_2")])
    assert receive.take(server, link_id, change, {"Docmt_1": good, "Docmt_2": bad}) == set()
    assert [f for f, _ in calls] == ["Docmt_2"], "the damaged one fetched instead"
    assert list(incoming.iterdir()) == []
    assert len(_staged(server, link_id)) == 2


def test_files_the_registry_removes_go_with_their_blobs(server, fixed, monkeypatch):
    """S11.5.1: a file the registry removes is deleted here, record and blob; one never held
    changes nothing."""
    link_id, src = _link(server, **KEYED)
    _peer_files(monkeypatch, {})
    receive.take(server, link_id, src.change(1, fetch=[_entry("Docmt_1"), _entry("Docmt_2")]))
    receive.take(server, link_id, src.change(2, filesRemoved=["Docmt_1", "Docmt_9"]))
    assert list(_files(server, link_id)) == ["Docmt_2"]
    assert len(_staged(server, link_id)) == 1


def test_the_last_part_of_everything_drops_the_files_it_did_not_name(server, fixed, monkeypatch):
    """S11.9.5.2: a full change names every file the copy holds: once its last part is taken,
    a file none of its parts named is deleted; the parts before keep them."""
    link_id, src = _link(server, **KEYED)
    _peer_files(monkeypatch, {})
    receive.take(server, link_id, src.change(1, fetch=[_entry("Docmt_1"), _entry("Docmt_2")]))
    cursor = {"upTo": 5, "from": None, "full": True}
    receive.take(
        server, link_id, src.change(5, full=True, cursor=cursor, fetch=[_entry("Docmt_2")])
    )
    assert sorted(_files(server, link_id)) == ["Docmt_1", "Docmt_2"], "more to come"
    last = src.change(5, full=False, fetch=[_entry("Docmt_3")], **{"from": None})
    receive.take(server, link_id, last, continuing=True)
    assert sorted(_files(server, link_id)) == ["Docmt_2", "Docmt_3"]
    assert len(_staged(server, link_id)) == 2


def test_no_file_is_fetched_for_a_copy_without_its_access_key(server, fixed, monkeypatch):
    """S11.9.2.2: a copy with no access key takes the registry alone: nothing to fetch."""
    link_id, src = _link(server)
    calls = _peer_files(monkeypatch, {})
    receive.take(server, link_id, src.change(1))
    with server.db.tx(unscoped="test") as s:
        s.add(LinkFile(linkId=link_id, fileId="Docmt_1", missedAt=EARLIER))
    assert receive.fetch_missing(server, link_id) == 0
    assert calls == []


@pytest.mark.parametrize("started", [False, True], ids=["before-writing", "while-writing"])
def test_a_fetch_interrupted_leaves_no_file_and_raises_what_interrupted_it(
    server, monkeypatch, started
):
    """S11.9.6.6: whatever interrupts a fetch, before its first byte or part-way, leaves no
    file behind, and is raised as it came."""
    link_id, _ = _link(server, **KEYED)

    def iter_file(srv, address, peer_key, file_id, digest_out, pins=None):
        if started:
            yield b"half"
        raise Stop

    monkeypatch.setattr(client, "iter_file", iter_file)
    with pytest.raises(Stop):
        receive.fetch_one(server, link_id, _entry("Docmt_1"))
    fetching = copy.server_folder(server.config.data_dir, link_id, "fetching")
    assert list(fetching.iterdir()) == []


def test_files_not_yet_arrived_are_asked_again_the_longest_waiting_first_a_few_at_a_time(
    server, monkeypatch
):
    """S11.4: those not arrived are asked for again, the longest waiting first, at most
    MISSING_PER_EXCHANGE an exchange, none tried already in it, none staged, and only the
    link's own."""

    def at(minute: int) -> dt.datetime:
        return EARLIER + dt.timedelta(minutes=minute)

    (a, _), (b, _) = _link(server, **KEYED), _link(server, **KEYED)
    monkeypatch.setattr(receive, "MISSING_PER_EXCHANGE", 3)

    def row(link_id, fid, minute, **more) -> LinkFile:
        e = _entry(fid)
        return LinkFile(
            linkId=link_id,
            fileId=fid,
            name=e["name"],
            sealedLength=e["sealedLength"],
            sealedSha256=e["sealedSha256"],
            missedAt=at(minute),
            tries=1,
            **stored.columns("error", "x"),
            **more,
        )

    with server.db.tx(unscoped="test") as s:
        for fid, minute in (("Docmt_c", 2), ("Docmt_a", 1), ("Docmt_d", 4)):
            s.add(row(a, fid, minute))
        s.add(row(a, "Docmt_b", 3))
        s.add(row(a, "Docmt_tried", 0))
        kept = row(a, "Docmt_kept", 0)
        kept.missedAt = None  # arrived
        s.add(kept)
        s.add(row(b, "Docmt_old", -1))
    staged = copy.private(server.config.data_dir, a, "handoff", "files")
    (staged / sealed.staged_name("Docmt_kept")).write_bytes(b"x")
    cut = client.LinkError("unreachable", said="peer.test did not answer.")
    calls = _peer_files(monkeypatch, {"Docmt_a": cut})
    assert receive.fetch_missing(server, a, tried={"Docmt_tried"}) == 2
    assert [f for f, _ in calls] == ["Docmt_a", "Docmt_c", "Docmt_b"]
    got = _files(server, a)
    assert got["Docmt_a"][1:] == (2, "peer.test did not answer.")
    assert got["Docmt_c"][1:] == (0, None) and got["Docmt_b"][1:] == (0, None)
    assert got["Docmt_d"][1:] == (1, "x") and got["Docmt_tried"][1:] == (1, "x")


def test_a_fetch_for_a_file_its_change_has_since_removed_keeps_nothing(server):
    """S11.9.5.2: a file fetched while its record was removed (the registry took it back
    meanwhile) is no one's: its blob is deleted, and a failure for one records nothing."""
    link_id, _ = _link(server, **KEYED)
    files = copy.private(server.config.data_dir, link_id, "handoff", "files")
    blob = files / sealed.staged_name("Docmt_gone")
    blob.write_bytes(b"x")
    receive._recorded(server, link_id, ["Docmt_gone"], {"Docmt_lost": "no answer"})
    assert not blob.exists()
    assert _files(server, link_id) == {}


def test_a_file_whose_blob_is_gone_is_fetched_again(server, fixed, monkeypatch):
    """S11.4: whatever took a staged blob, its file is one not arrived, fetched again."""
    link_id, _ = _link(server, **KEYED)
    e = _entry("Docmt_1")
    with server.db.tx(unscoped="test") as s:
        s.add(
            LinkFile(
                linkId=link_id, fileId="Docmt_1", name=e["name"],
                sealedLength=e["sealedLength"], sealedSha256=e["sealedSha256"],
            )
        )  # fmt: skip
    calls = _peer_files(monkeypatch, {})
    assert receive.fetch_missing(server, link_id) == 1
    assert [f for f, _ in calls] == ["Docmt_1"]
    blob, tries, why = _files(server, link_id)["Docmt_1"]
    assert _staged(server, link_id) == [blob] and (tries, why) == (0, None)


def test_files_staged_wait_while_no_worker_can_run_and_a_bad_one_named_by_no_record_is_left(
    server, monkeypatch
):
    """S11.10.4: with the copy unlocked and no worker for its release, staged files wait to be
    placed; a file the worker names as bad that has no record here changes nothing."""
    from moolakata.links import workers

    link_id, _ = _link(server, **KEYED)
    with server.db.tx(unscoped="test") as s:
        s.add(LinkFile(linkId=link_id, fileId="Docmt_1"))
    monkeypatch.setattr(server.copies, "get", lambda lid, for_person=True: object())

    def cannot(srv, link):
        raise workers.WindowError(
            409, "cant-show", Said("notice.release-downloading", {"peer": [], "version": "1"})
        )

    monkeypatch.setattr(workers, "opened", cannot)
    receive.place_arrived(server, link_id)
    assert _files(server, link_id)["Docmt_1"][0] == sealed.staged_name("Docmt_1"), "waits"

    class Worker:
        def job(self, op, **params):
            return {
                "placed": 0,
                "bad": {"Docmt_9": "File Docmt_9 is not the file its change signed."},
            }

    monkeypatch.setattr(workers, "opened", lambda srv, link: Worker())
    receive.place_arrived(server, link_id)
    assert _files(server, link_id) == {"Docmt_1": (sealed.staged_name("Docmt_1"), 0, None)}

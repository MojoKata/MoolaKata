"""Applying a linked copy's inbox (requirements S11.4, S11.9.5.3, link-protocol.md §4.3.6):
every waiting change opened and checked, each following the last one applied, then all of them
in one transaction; a failure sets the whole inbox aside and is recorded on the link."""

import datetime as dt

import pytest
from sqlalchemy import create_engine, select
from test_changes_inbox import _keyed, _peer
from test_copies import setup  # noqa: F401
from test_sealed import signed_change

from moolakata import checkpoints, clock, exactjson
from moolakata.links import changes, copydb, keys
from moolakata.links import copy as lcopy
from moolakata.store.entities.links import Link, LinkFile

ITEM = {"id": "Acct_1", "kind": "account", "name": "Mom's IRA", "ownerName": "Jane", "version": 1}
PREFIX = "A pulled change can't be applied, so everything is asked for: "


@pytest.fixture
def locked(server, setup):  # noqa: F811
    """A link whose copy has its key and is locked, its peer's key named on it, so what is
    enqueued waits in the inbox. The link, the peer's key, and a way to open the copy without
    the unlock's own apply."""
    link_id, admin, jane, _ = setup
    peer = _peer(server, link_id)
    words = " ".join(_keyed(server, admin, link_id))
    with server.db.tx(unscoped="test") as s:  # this server's link key, made on first use
        keys.public_of(s, server.keys.secrets)
    jane_id = jane.get("/ui/api/session").json()["user"]["id"]

    def open_copy():
        with server.db.read(unscoped="test") as s:
            public = s.get(Link, link_id).copyPublicKey
        return server.copies.unlock(
            server.config.data_dir, link_id, public, words, jane_id, clock.now()
        )

    return link_id, peer, open_copy


def _removals(peer, seq, removed: list[str], **more) -> dict:
    """A paused link's change: its registry alone, signed (link-protocol.md §4.3.6)."""
    return changes.sign(
        peer, {"upTo": seq, "asOf": clock.now().isoformat(), "removed": removed, **more}
    )


def _items(o) -> list[str]:
    with o.engine.connect() as conn:
        return sorted(conn.execute(select(copydb.Item.c.id)).scalars())


def _applied(o) -> list[tuple]:
    with o.engine.connect() as conn:
        q = select(copydb.Applied.c.upTo, copydb.Applied.c.appliedAt).order_by(copydb.Applied.c.n)
        return [tuple(r) for r in conn.execute(q).all()]


def _link(server, link_id) -> Link:
    with server.db.read(unscoped="test") as s:
        return s.get(Link, link_id)


def _refused(server, link_id) -> str:
    """The apply's refusal, which is also what the link records."""
    with pytest.raises(changes.ChangeError) as e:
        changes.apply(server, link_id)
    link = _link(server, link_id)
    assert link.lastError == PREFIX + str(e.value) and link.needsFull
    assert changes.waiting(server.config.data_dir, link_id) == [], "the inbox is set aside"
    return str(e.value)


def test_an_open_copy_with_nothing_waiting_applies_nothing_and_is_not_used(server, locked):
    # S11.9.4.1: applying is background work, never a person's use of the copy, so it doesn't
    # move the copy's last use even when there is nothing to apply.
    link_id, _, open_copy = locked
    now = [1000.0]
    server.copies.clock = lambda: now[0]
    o = open_copy()
    now[0] += 60
    assert changes.apply(server, link_id) == 0
    assert o.used == 1000.0


def test_an_entry_longer_than_a_chunk_is_read_back_whole(server, locked):
    # The entry beside a change is sealed in chunks of sealed.CHUNK; one longer than a chunk
    # (here a long owner's name in the registry) opens to the bytes written, joined as they are.
    link_id, peer, open_copy = locked
    owner = "C" * (70 * 1024)
    changes.enqueue(
        server,
        link_id,
        signed_change(peer, 1, server, link_id, items=[{**ITEM, "ownerName": owner}]),
    )
    o = open_copy()
    assert changes.apply(server, link_id) == 1
    with o.engine.connect() as conn:
        assert conn.execute(select(copydb.Item.c.ownerName)).scalar_one() == "C" * 120  # §4.2


@pytest.mark.parametrize("extra", ["a field", "a sealed part"])
def test_a_paused_links_removals_holding_anything_more_are_refused(server, locked, extra):
    # link-protocol.md §4.3.6: a paused link's change is its removals and narrowings alone,
    # with no sealed part; either more is refused before any of it is applied.
    link_id, peer, open_copy = locked
    if extra == "a field":
        change = _removals(peer, 1, ["Acct_x"], items=[{"id": "Acct_2", "kind": "account"}])
    else:
        change = _removals(peer, 1, ["Acct_x"], sealed=changes.b64(b"more"))
    changes.enqueue(server, link_id, change, {"registryOnly": True})
    open_copy()
    assert _refused(server, link_id) == "change 1 holds more than removals and narrowings"


def test_this_servers_own_words_are_recorded_whole_however_long(server, locked):
    # S13.7.9 bounds the text a peer chose (here the sequence, 161 digits, under its 200),
    # never this server's own refusal around it, which is recorded as it was raised.
    link_id, peer, open_copy = locked
    seq = 10**160
    changes.enqueue(
        server, link_id, _removals(peer, seq, ["Acct_x"], full=True), {"registryOnly": True}
    )
    open_copy()
    why = _refused(server, link_id)
    assert why == f"change {seq} holds more than removals and narrowings" and len(why) > 200


def test_a_change_numbered_0_doesnt_follow_an_empty_copy(server, locked):
    # S11.9.5.3: each change follows the last applied; a copy with none applied has 0, and a
    # change numbered 0 doesn't follow it.
    link_id, peer, open_copy = locked
    changes.enqueue(server, link_id, signed_change(peer, 0, server, link_id, items=[ITEM]))
    o = open_copy()
    assert _refused(server, link_id) == (
        "change 0 doesn't follow the last one applied (0); if the other server was restored "
        "from a backup, reset the copy"
    )
    assert _items(o) == []


def test_a_sequence_too_long_to_show_is_named_as_not_shown(server, locked):
    # S13.7.9: a peer's text past 200 characters is never quoted; a sequence of 251 digits,
    # sent twice, is refused the second time as "(not shown)", the one applied before it too.
    link_id, peer, open_copy = locked
    seq = 10**250
    for full in (True, False):
        changes.enqueue(
            server, link_id, signed_change(peer, seq, server, link_id, items=[ITEM], full=full)
        )
    open_copy()
    assert _refused(server, link_id) == (
        "change (not shown) doesn't follow the last one applied ((not shown)); if the other "
        "server was restored from a backup, reset the copy"
    )


def _bad_entry(server, link_id, peer) -> None:
    """A waiting change whose sealed entry isn't one: this server's own words say so."""
    changes.enqueue(server, link_id, signed_change(peer, 1, server, link_id, items=[ITEM]))
    (p,) = changes.waiting(server.config.data_dir, link_id)
    p.with_suffix(changes.ENTRY).write_bytes(b"junk")


def _long_seq(server, link_id, peer) -> None:
    """A change whose sequence isn't a number, and too long to show: Python's words would
    quote 200 characters of it."""
    changes.enqueue(server, link_id, signed_change(peer, "x" * 300, server, link_id, items=[ITEM]))


@pytest.mark.parametrize(
    ("make", "why"),
    [
        (_bad_entry, "not a sealed file"),
        (
            _long_seq,
            "change (not shown) doesn't follow the last one applied (0); if the other server "
            "was restored from a backup, reset the copy",
        ),
    ],
)
def test_another_errors_words_are_recorded_only_as_shown(server, locked, make, why):
    # S13.7.9: an error other than this server's refusals may quote what the peer sent, so
    # its words are kept only as `shown` keeps them, and past that only the error's kind.
    link_id, peer, open_copy = locked
    make(server, link_id, peer)
    open_copy()
    assert _refused(server, link_id) == why


def test_a_change_without_its_entry_sets_the_whole_inbox_aside(server, locked):
    # S11.9.5.3: whatever fails, nothing of the inbox is applied; what of it is there is set
    # aside, the part already gone skipped, and the failure recorded.
    link_id, peer, open_copy = locked
    changes.enqueue(server, link_id, signed_change(peer, 1, server, link_id, items=[ITEM]))
    (p,) = changes.waiting(server.config.data_dir, link_id)
    p.with_suffix(changes.ENTRY).unlink()
    o = open_copy()
    assert _refused(server, link_id).startswith("[Errno 2] No such file or directory")
    aside = lcopy.folder(server.config.data_dir, link_id) / "set-aside"
    assert sorted(x.name for x in aside.iterdir()) == ["0000000001.mks"]
    assert _items(o) == []


def _with_file(peer, seq, server, link_id, fid) -> dict:
    f = {"id": fid, "itemId": ITEM["id"], "sha256": "0" * 64, "length": 3}
    return signed_change(peer, seq, server, link_id, items=[ITEM], files=[f])


def test_every_receipt_not_arrived_is_asked_for_once_from_every_change(server, locked):
    # S11.4: a receipt whose file isn't there is one not yet arrived, asked for again: from
    # each change applied together, and never twice for one already asked for.
    link_id, peer, open_copy = locked
    with server.db.tx(unscoped="test") as s:
        s.add(LinkFile(linkId=link_id, fileId="F1", missedAt=clock.now()))
    changes.enqueue(
        server, link_id, _with_file(peer, 1, server, link_id, "F2"), {"fileNames": {"F2": "r2"}}
    )
    changes.enqueue(
        server, link_id, _with_file(peer, 2, server, link_id, "F1"), {"fileNames": {"F1": "r1"}}
    )
    open_copy()
    assert changes.apply(server, link_id) == 2
    with server.db.read(unscoped="test") as s:
        missed = s.scalars(select(LinkFile.fileId).where(LinkFile.linkId == link_id)).all()
    assert sorted(missed) == ["F1", "F2"]


def test_a_receipt_already_gone_from_the_disk_is_removed_without_fault(server, locked):
    # S11.4: a receipt the change removes is deleted with its row; one whose file is already
    # gone (whatever took it) leaves only its row to delete.
    link_id, peer, open_copy = locked
    receipts = lcopy.private(server.config.data_dir, link_id, "receipts")
    (receipts / "r1").write_bytes(b"abc")
    changes.enqueue(
        server, link_id, _with_file(peer, 1, server, link_id, "F1"), {"fileNames": {"F1": "r1"}}
    )
    o = open_copy()
    assert changes.apply(server, link_id) == 1
    with o.engine.connect() as conn:
        assert conn.execute(select(copydb.File.c.fileName)).scalars().all() == ["r1"]
    (receipts / "r1").unlink()
    changes.enqueue(
        server, link_id, signed_change(peer, 2, server, link_id, items=[ITEM], filesRemoved=["F1"])
    )
    assert changes.waiting(server.config.data_dir, link_id) == [], "applied as it arrived"
    with o.engine.connect() as conn:
        assert conn.execute(select(copydb.File.c.id)).all() == []


T1 = dt.datetime(2026, 3, 2, 9, 0, tzinfo=dt.UTC)


def test_a_paused_links_removals_are_no_applied_change(server, locked, monkeypatch):
    # link-protocol.md §4.3.6: a paused link's removals carry the sequence of the last change
    # sent, which they don't move: the copy's record of that change stays as it was applied.
    link_id, peer, open_copy = locked
    monkeypatch.setattr(clock, "_fixed", T1)
    o = open_copy()
    changes.enqueue(server, link_id, signed_change(peer, 1, server, link_id, items=[ITEM]))
    monkeypatch.setattr(clock, "_fixed", T1 + dt.timedelta(hours=1))
    changes.enqueue(server, link_id, _removals(peer, 1, ["Acct_1"]), {"registryOnly": True})
    assert changes.waiting(server.config.data_dir, link_id) == [], "applied as it arrived"
    assert _items(o) == []
    assert _applied(o) == [(1, T1.isoformat())]


def test_a_change_after_a_paused_links_removals_is_applied_with_them(server, locked):
    # link-protocol.md §4.3.6: the next change follows the one before the removals, and an
    # inbox holding both applies both, in order.
    link_id, peer, open_copy = locked
    changes.enqueue(server, link_id, signed_change(peer, 1, server, link_id, items=[ITEM]))
    changes.enqueue(server, link_id, _removals(peer, 1, ["Acct_1"]), {"registryOnly": True})
    two = {**ITEM, "id": "Acct_2", "name": "Dad's IRA", "version": 2}
    changes.enqueue(server, link_id, signed_change(peer, 2, server, link_id, items=[two]))
    o = open_copy()
    assert changes.apply(server, link_id) == 3
    assert _items(o) == ["Acct_2"]
    assert [seq for seq, _ in _applied(o)] == [1, 2]


def test_the_sequence_recorded_is_the_sources(server, locked):
    # S11.9.5.3: how far a change reaches is the source's, whatever it starts at: one that
    # replaces everything starts the copy there, so a change from below it is refused next.
    link_id, peer, open_copy = locked
    changes.enqueue(
        server, link_id, signed_change(peer, 7, server, link_id, items=[ITEM], full=True)
    )
    o = open_copy()
    assert changes.apply(server, link_id) == 1
    assert [seq for seq, _ in _applied(o)] == [7]
    with pytest.raises(
        changes.ChangeError, match=r"^change 6 doesn't follow the last one applied \(7\)"
    ):
        changes.enqueue(server, link_id, signed_change(peer, 6, server, link_id, items=[ITEM]))


def test_a_change_from_a_later_revision_migrates_the_copy_before_it_is_applied(
    server, locked, monkeypatch
):
    """S11.9.11, link-protocol.md §5.5: the apply has the worker for a later release migrate
    the copy before that release's change is applied; a change from the copy's own revision,
    or the first, doesn't."""
    from moolakata.links import workers

    link_id, peer, open_copy = locked
    o = open_copy()
    calls = []
    monkeypatch.setattr(
        workers, "migrate", lambda srv, link, release: calls.append((link.id, release, _applied(o)))
    )

    def at(seq, revision, **body):
        release = {"version": "1.6.0", "revision": revision}
        changes.enqueue(
            server, link_id, signed_change(peer, seq, server, link_id, release=release, **body)
        )

    at(7, "0096", items=[ITEM], full=True)
    at(8, "0096")
    assert calls == [], "the first, and one from the copy's own revision, migrate nothing"
    at(9, "0098")
    (call,) = calls
    assert call[:2] == (link_id, {"version": "1.6.0", "revision": "0098"})
    assert [seq for seq, _ in call[2]] == [7, 8], "migrated before the change is applied"
    assert [seq for seq, _ in _applied(o)] == [7, 8, 9]


def test_a_revision_that_isnt_a_number_ranks_after_every_number():
    """S11.9.11: revisions are numbered; one that isn't (a development build's) is later than
    any number, so it migrates rather than being taken for an older one."""
    assert changes._rank("0098") > changes._rank("0097")
    assert changes._rank("abc1") > changes._rank("9999")
    assert changes._revision_of({"release": {"revision": 98}}) is None
    assert changes._revision_of({}) is None


def test_two_applies_started_together_apply_each_change_once(server, locked, monkeypatch):
    # S11.9.5.3, S17.5.10: an unlock's apply and a pull's can start together on one inbox; the
    # second waits for the first, then finds its changes applied and gone, so an appended
    # piece is never applied twice.
    import threading

    link_id, peer, open_copy = locked
    log = {"itemId": "Acct_1", "path": "log", "viewer": ""}
    for seq, body in ((1, {**log, "body": {"items": ["a"]}}),
                      (2, {**log, "append": True, "body": {"items": ["b"]}})):  # fmt: skip
        changes.enqueue(
            server, link_id, signed_change(peer, seq, server, link_id, items=[ITEM], docs=[body])
        )
    o = open_copy()
    second: list = []
    waited: list[bool] = []

    def start_another():
        if second:
            return  # the other apply passes this point too
        t = threading.Thread(target=lambda: second.append(changes.apply(server, link_id)))
        second.append(t)
        t.start()
        t.join(timeout=0.5)
        waited.append(t.is_alive())  # still waiting on this apply

    monkeypatch.setitem(checkpoints.HOOKS, "apply.opened", start_another)
    assert changes.apply(server, link_id) == 2
    second[0].join()
    assert waited == [True] and second[1:] == [0]
    with o.engine.connect() as conn:
        body = conn.execute(select(copydb.Doc.c.body)).scalar_one()
    assert exactjson.loads(body)["items"] == ["b", "a"]
    assert changes.waiting(server.config.data_dir, link_id) == []
    assert _link(server, link_id).lastError is None


def test_a_locked_copy_applies_nothing_and_its_inbox_waits(server, locked):
    # S11.9.5.3: the inbox is applied to the unlocked copy; while it is locked nothing is
    # applied and the changes wait for the unlock.
    link_id, peer, _ = locked
    changes.enqueue(server, link_id, signed_change(peer, 1, server, link_id, items=[ITEM]))
    assert changes.apply(server, link_id) == 0
    assert len(changes.waiting(server.config.data_dir, link_id)) == 1


def test_an_apply_holds_its_own_copys_lock_while_it_applies(server, locked, monkeypatch):
    # S11.9.5.3: one apply of a copy at a time: the lock held is that copy's own, the one an
    # unlock's apply and a pull's of the same copy both take.
    link_id, peer, open_copy = locked
    changes.enqueue(server, link_id, signed_change(peer, 1, server, link_id, items=[ITEM]))
    open_copy()
    held: list[bool] = []
    monkeypatch.setitem(
        checkpoints.HOOKS, "apply.opened",
        lambda: held.append(server.copies.applying(link_id).locked()),
    )  # fmt: skip
    assert changes.apply(server, link_id) == 1
    assert held == [True]


def test_an_inbox_file_already_gone_when_the_apply_ends_is_no_fault(server, locked, monkeypatch):
    # S11.9.5.3: applied files are deleted; one something else took first leaves nothing to
    # delete, and the apply still ends as applied.
    link_id, peer, open_copy = locked
    changes.enqueue(server, link_id, signed_change(peer, 1, server, link_id, items=[ITEM]))
    (p,) = changes.waiting(server.config.data_dir, link_id)
    o = open_copy()

    def taken():
        p.unlink()
        p.with_suffix(changes.ENTRY).unlink()

    monkeypatch.setitem(checkpoints.HOOKS, "apply.opened", taken)
    assert changes.apply(server, link_id) == 1
    assert _items(o) == ["Acct_1"] and [seq for seq, _ in _applied(o)] == [1]
    assert _link(server, link_id).lastError is None


# Every part a change can carry, each in its shape: what `_shape` lets through.
WELL_FORMED = {
    "upTo": 7,
    "from": 6,
    "asOf": "2026-03-02T09:00:00+00:00",
    "removed": ["Acct_0"],
    "narrowed": [{"id": "Acct_1", "viewers": ["Per_1"]}],
    "items": [{"id": "Acct_1", "kind": "account", "ownerName": "Jane", "version": 3}],
    "docsRemoved": [{"itemId": "Acct_1", "path": "notes", "viewer": "Per_1"}],
    "docs": [
        {"itemId": "Acct_1", "path": "plan", "viewer": "Per_1", "body": {"x": 1}},
        {"itemId": "Acct_1", "path": "log", "viewer": "", "append": True, "body": {"items": []}},
    ],
    "filesRemoved": ["File_0"],
    "files": [{"id": "File_1", "itemId": "Acct_1", "sha256": "ab", "length": 5}],
    "rows": [{"table": "Transaction", "itemId": "Acct_1", "key": "Txn_1", "row": {"changeSeq": 7}}],
    "totals": [],
}
ROW = {"table": "Transaction", "itemId": "Acct_1", "key": "Txn_1", "row": {"changeSeq": 7}}
DOC = {"itemId": "Acct_1", "path": "plan", "viewer": "Per_1", "body": {}}
FILE = {"id": "File_1", "itemId": "Acct_1", "sha256": "ab"}


def test_a_change_with_every_part_in_its_shape_is_let_through():
    assert changes._shape(WELL_FORMED) is None
    every_but_its_time = {"upTo": 7, "asOf": WELL_FORMED["asOf"]}
    assert changes._shape(every_but_its_time) is None, (
        "every part but its time and how far it reaches may be left out"
    )


@pytest.mark.parametrize(
    "part",
    [
        {"removed": "Acct_0"},
        {"removed": [1]},
        {"narrowed": [{"viewers": ["Per_1"]}]},
        {"narrowed": [{"id": "Acct_1", "viewers": [1]}]},
        {"items": [{"kind": "account"}]},
        {"items": [{"id": "Acct_1"}]},
        {"items": [{"id": "Acct_1", "kind": "account", "version": "3"}]},
        {"docsRemoved": [{"path": "notes", "viewer": "Per_1"}]},
        {"docsRemoved": [{"itemId": "Acct_1", "viewer": "Per_1"}]},
        {"docsRemoved": [{"itemId": "Acct_1", "path": "notes"}]},
        {"docs": [{k: v for k, v in DOC.items() if k != "itemId"}]},
        {"docs": [{k: v for k, v in DOC.items() if k != "path"}]},
        {"docs": [{k: v for k, v in DOC.items() if k != "viewer"}]},
        {"docs": [{k: v for k, v in DOC.items() if k != "body"}]},
        {"docs": [{**DOC, "append": True, "body": {"items": "x"}}]},
        {"filesRemoved": [1]},
        {"files": [{k: v for k, v in FILE.items() if k != "id"}]},
        {"files": [{k: v for k, v in FILE.items() if k != "itemId"}]},
        {"files": [{k: v for k, v in FILE.items() if k != "sha256"}]},
        {"files": [{**FILE, "length": "5"}]},
        {"from": "6"},
        {"rows": [{k: v for k, v in ROW.items() if k != "key"}]},
        {"rows": [{**ROW, "row": {"changeSeq": "7"}}]},
        {"rows": [{**ROW, "row": None}]},
        {"totals": {}},
        {"totals": [{"itemId": "Bdgt_1", "viewer": "u1", "figures": {}}]},
        {"totals": [{"itemId": "Bdgt_1", "viewer": "u1", "key": "plan", "figures": "x"}]},
        {"totalsRemoved": [{"itemId": "Bdgt_1", "key": "plan"}]},
    ],
    ids=lambda p: repr(p)[:60],
)
def test_a_change_with_any_part_out_of_its_shape_is_refused_whole(part):
    # S11.9.5.3: a signed change that isn't one is refused before any of it is applied, each
    # part checked: a list of texts, rows holding each key they're read by as text, a whole
    # number where one is counted, an appended doc's body a list of items.
    with pytest.raises(changes.ChangeError) as e:
        changes._shape({**WELL_FORMED, **part})
    assert str(e.value) == "change 7 isn't in the shape of a change"


# ---------- One change applied to the copy's tables (`_apply_one`, S11.4)

PNG = "data:image/png;base64,iVBORw0KGgo="  # a thumbnail kept as it came (S11.9.6.5)


def _copydb():
    """A copy's tables, empty, in memory: `_apply_one` works on a connection alone."""
    engine = create_engine("sqlite://")
    copydb.metadata.create_all(engine)
    return engine


def _put(engine, table, *rows: dict) -> None:
    with engine.begin() as conn:
        for r in rows:
            conn.execute(table.insert(), r)


def _one(engine, c: dict, names=None, types=None) -> list[str]:
    with engine.begin() as conn:
        return changes._apply_one(conn, c, names or {}, types or {})


def _rows(engine, table) -> list[dict]:
    with engine.connect() as conn:
        rows = [dict(r._mapping) for r in conn.execute(select(table))]
    return sorted(rows, key=lambda r: [str(v) for v in r.values()])


def _item(id_: str, **more) -> dict:
    row = {"id": id_, "kind": "account", "name": id_, "ownerName": "Jane", "viewers": "[]"}
    return {**row, "version": 1, "asOf": "2026-03-01T09:00:00+00:00", **more}


def _doc(item_id: str, path: str, viewer: str, body: str = '{"x":1}') -> dict:
    return {"itemId": item_id, "path": path, "viewer": viewer, "body": body}


def _file(id_: str, item_id: str, file_name: str, **more) -> dict:
    row = {"id": id_, "itemId": item_id, "fileName": file_name, "length": 1, "sha256": "ab"}
    return {**row, "contentType": "image/png", "thumbnail": None, "meta": "{}", **more}


def test_a_full_change_replaces_everything_and_its_files_go():
    # S11.4: a full change is the whole of what is shared: every item, doc and file the copy
    # held before goes, and the files that had arrived are returned to delete; a row whose
    # file never arrived ("") has none.
    e = _copydb()
    _put(e, copydb.Item, _item("Acct_1"))
    _put(e, copydb.Doc, _doc("Acct_1", "", "Per_1"))
    _put(e, copydb.File, _file("F1", "Acct_1", "r1"), _file("F2", "Acct_1", "r2"))
    _put(e, copydb.File, _file("F3", "Acct_1", ""))
    whole = {"id": "Acct_2", "kind": "account", "ownerName": "Jane", "version": 1}
    gone = _one(e, {"full": True, "asOf": "2026-03-02T09:00:00+00:00", "items": [whole]})
    assert sorted(gone) == ["r1", "r2"]
    assert [r["id"] for r in _rows(e, copydb.Item)] == ["Acct_2"]
    assert _rows(e, copydb.Doc) == [] and _rows(e, copydb.File) == []


def test_a_removed_item_takes_its_own_docs_and_files_alone():
    # S11.4: an item no longer shared leaves the copy with its docs and files; another
    # item's stay.
    e = _copydb()
    _put(e, copydb.Item, _item("Acct_1"), _item("Acct_2"))
    _put(e, copydb.Doc, _doc("Acct_1", "", "Per_1"), _doc("Acct_2", "", "Per_1"))
    _put(e, copydb.File, _file("F1", "Acct_1", "r1"), _file("F2", "Acct_2", "r2"))
    _one(e, {"removed": ["Acct_1"]})
    assert [r["id"] for r in _rows(e, copydb.Item)] == ["Acct_2"]
    assert [r["itemId"] for r in _rows(e, copydb.Doc)] == ["Acct_2"]
    assert [r["id"] for r in _rows(e, copydb.File)] == ["F2"]


def test_people_taken_off_an_item_lose_its_docs_alone():
    # S11.4: people taken off an item still shared are hidden from it and their documents of
    # it go; their documents of another item, and others' of this one, stay.
    e = _copydb()
    _put(e, copydb.Item, _item("Acct_1", viewers='["Per_1", "Per_2"]'), _item("Acct_2"))
    _put(e, copydb.Doc, _doc("Acct_1", "", "Per_1"), _doc("Acct_1", "", "Per_2"))
    _put(e, copydb.Doc, _doc("Acct_2", "", "Per_1"))
    _one(e, {"narrowed": [{"id": "Acct_1", "viewers": ["Per_1"]}]})
    viewers = {r["id"]: r["viewers"] for r in _rows(e, copydb.Item)}
    assert viewers == {"Acct_1": '["Per_2"]', "Acct_2": "[]"}
    docs = [(r["itemId"], r["viewer"]) for r in _rows(e, copydb.Doc)]
    assert docs == [("Acct_1", "Per_2"), ("Acct_2", "Per_1")]


def test_an_item_is_kept_as_it_came_at_its_changes_time():
    # S11.4, link-protocol.md §4.2, §4.4: an item's row is what the change names, its owner
    # and version among them, at the time the change was read; a name left out is blank.
    e = _copydb()
    c = {
        "asOf": "2026-03-02T09:00:00+00:00",
        "items": [
            {"id": "Acct_1", "kind": "account", "ownerName": "Jane", "version": 0},
            {"id": "Acct_2", "kind": "plan", "name": "Plan", "ownerName": "Jo", "version": 3,
             "viewers": ["Per_1"]},
        ],
    }  # fmt: skip
    _one(e, c)
    assert _rows(e, copydb.Item) == [
        {"id": "Acct_1", "kind": "account", "name": "", "ownerName": "Jane", "viewers": "[]",
         "version": 0, "asOf": c["asOf"]},
        {"id": "Acct_2", "kind": "plan", "name": "Plan", "ownerName": "Jo",
         "viewers": '["Per_1"]', "version": 3, "asOf": c["asOf"]},
    ]  # fmt: skip


@pytest.mark.parametrize(
    "c",
    [
        {"items": [{"id": "Acct_1", "kind": "account", "ownerName": "Jane", "version": 1}]},
        {"asOf": "2026-03-02T09:00:00+00:00", "items": [{"id": "Acct_1", "kind": "account",
                                                         "version": 1}]},
        {"asOf": "2026-03-02T09:00:00+00:00", "items": [{"id": "Acct_1", "kind": "account",
                                                         "ownerName": "Jane"}]},
    ],
    ids=["no time", "no owner", "no version"],
)  # fmt: skip
def test_a_change_missing_its_time_or_an_items_owner_or_version_is_refused_by_the_copy(c):
    # link-protocol.md §4.4, R3.11: the copy checks again what the receiver checked: none of
    # them is filled in (GH #890).
    with pytest.raises(changes.ChangeError, match=r"without when it was read|version or owner"):
        changes._shape({"upTo": 7, **c})


def test_a_removed_doc_is_the_one_named_by_item_path_and_viewer():
    # S11.4: a doc is named by its item, path and viewer together; removing one leaves those
    # that differ in any one of the three.
    e = _copydb()
    target = _doc("Acct_1", "p", "Per_1")
    others = [
        _doc("Acct_2", "p", "Per_1"),
        _doc("Acct_1", "q", "Per_1"),
        _doc("Acct_1", "p", "Per_2"),
    ]
    _put(e, copydb.Doc, target, *others)
    _one(e, {"docsRemoved": [{k: target[k] for k in ("itemId", "path", "viewer")}]})
    assert _rows(e, copydb.Doc) == sorted(others, key=lambda r: [str(v) for v in r.values()])


def test_a_first_appended_piece_follows_no_other_docs_records():
    # S11.4: a later piece of a long list goes ahead of that same doc's older records alone;
    # the first piece of it, with others of the same path for another item or viewer, is
    # kept as it came, compact.
    e = _copydb()
    _put(e, copydb.Doc, _doc("Acct_2", "log", "Per_1", '{"items":[1]}'))
    _put(e, copydb.Doc, _doc("Acct_1", "log", "Per_2", '{"items":[2]}'))
    d = {"itemId": "Acct_1", "path": "log", "viewer": "Per_1", "append": True}
    _one(e, {"docs": [{**d, "body": {"items": [3]}}]})
    bodies = {(r["itemId"], r["viewer"]): r["body"] for r in _rows(e, copydb.Doc)}
    assert bodies[("Acct_1", "Per_1")] == '{"items":[3]}'


def test_every_removed_file_is_returned_to_delete():
    # S11.4: each file a change removes goes with its row, and its file is returned to delete;
    # another file stays.
    e = _copydb()
    _put(e, copydb.File, *(_file(f"F{n}", "Acct_1", f"r{n}") for n in (1, 2, 3)))
    assert _one(e, {"filesRemoved": ["F1", "F2"]}) == ["r1", "r2"]
    assert [r["id"] for r in _rows(e, copydb.File)] == ["F3"]


def test_a_file_not_arrived_waits_as_a_row_without_one():
    # S11.4: a file whose bytes haven't arrived gets a row naming none ("") and an unknown
    # type, with its length, thumbnail and details as the change names them (a part left out
    # blank); one already here stays as it is, and each later file is still kept.
    e = _copydb()
    here = _file("F1", "Acct_1", "r1")
    _put(e, copydb.File, here)
    files = [
        {"id": "F1", "itemId": "Acct_1", "sha256": "cd", "length": 9},
        {"id": "F2", "itemId": "Acct_1", "sha256": "ef", "length": 3, "thumbnail": PNG},
        {"id": "F3", "itemId": "Acct_1", "sha256": "01"},
    ]
    files[1]["meta"] = {"payee": "Cafe"}
    assert _one(e, {"files": files}) == []
    waiting = {"fileName": "", "contentType": "application/octet-stream"}
    assert _rows(e, copydb.File) == [
        here,
        {"id": "F2", "itemId": "Acct_1", **waiting, "length": 3, "sha256": "ef"}
        | {"thumbnail": PNG, "meta": '{"payee": "Cafe"}'},
        {"id": "F3", "itemId": "Acct_1", **waiting, "length": 0, "sha256": "01"}
        | {"thumbnail": None, "meta": "{}"},
    ]


def test_an_arrived_file_takes_its_found_type_and_returns_the_one_it_replaces():
    # S11.4, S11.9.6.5: an arrived file's row names it, its type the one found from its bytes
    # (unknown when none was), its length and thumbnail as the change names them (left out:
    # 0, none); the file it replaces is returned to delete, never another's.
    e = _copydb()
    _put(e, copydb.File, _file("F1", "Acct_1", "old"), _file("F4", "Acct_1", "r4"))
    files = [
        {"id": "F1", "itemId": "Acct_1", "sha256": "cd", "length": 5, "thumbnail": PNG},
        {"id": "F2", "itemId": "Acct_1", "sha256": "ef"},
    ]
    names = {"F1": "new", "F2": "r2"}
    assert _one(e, {"files": files}, names, {"F1": "image/jpeg"}) == ["old"]
    got = {r["id"]: r for r in _rows(e, copydb.File)}
    assert got["F1"] == {"id": "F1", "itemId": "Acct_1", "fileName": "new"} | {
        "contentType": "image/jpeg",
        "length": 5,
        "sha256": "cd",
        "thumbnail": PNG,
        "meta": "{}",
    }
    assert got["F2"] == {"id": "F2", "itemId": "Acct_1", "fileName": "r2"} | {
        "contentType": "application/octet-stream",
        "length": 0,
        "sha256": "ef",
        "thumbnail": None,
        "meta": "{}",
    }
    assert got["F4"]["fileName"] == "r4"


def test_a_file_sent_again_under_its_own_name_is_not_deleted():
    # S11.4: a file the change names under the name it already has is the same file, kept.
    e = _copydb()
    _put(e, copydb.File, _file("F1", "Acct_1", "r1"))
    files = [{"id": "F1", "itemId": "Acct_1", "sha256": "ab"}]
    assert _one(e, {"files": files}, {"F1": "r1"}, {"F1": "image/png"}) == []

"""Link sync's core (requirements S11.4, S11.7.1; link-protocol.md §4.4): changes by `have` and
`upTo`, records found by their `changeSeq`, parts read oldest to newest from a cursor, nothing
counted as sent until the receiver says it has it, and how far a change has come."""

import datetime as dt

import pytest
from edits import make
from test_link_serve import _made, _paired, _to_bart, jane  # noqa: F401 - fixture

from moolakata import clock, exactjson
from moolakata.links import changes, copyapply, keys, parts, records, serve
from moolakata.store import data_version, migrate
from moolakata.store.entities.links import Link, LinkSent


def _account(jane, name: str = "Checking", days: tuple[str, ...] = ()) -> str:  # noqa: F811
    a = _made(make(jane, "Acct", name=name, type="checking"))["id"]
    for d in days:
        _made(make(jane, "Txn", accountId=a, date=d, amount="-1.00", payee="Shop"))
    return a


def _open(peer, part: dict) -> dict:
    copy, way = peer
    return changes.open_part(copy, part, way, keys.unb64(part["sealed"]))


def _whole_change(server, link_id: str, peer, have: int, full: bool = False) -> list[dict]:
    """Every part of the exchange's change for a peer holding `have`, opened."""
    out = []
    part = parts.change_for(server, link_id, have, full)
    while part is not None:
        out.append(_open(peer, part))
        if not part.get("cursor"):
            break
        part = parts.next_part(server, link_id, have, part["cursor"])
    return out


def _version(server) -> int:
    with server.db.read(unscoped="test") as s:
        return data_version.read(s)


def _rows(opened: list[dict], table: str | None = None) -> list[dict]:
    return [r for p in opened for r in p["rows"] if table is None or r["table"] == table]


def _link(server, link_id: str) -> Link:
    with server.db.read(unscoped="test") as s:
        return s.get(Link, link_id)


def test_a_first_change_sends_every_record_up_to_its_upto(server, jane):  # noqa: F811
    """S11.4.1: with nothing taken, everything, from none up to the data version read first."""
    a = _account(jane, days=("2026-03-01", "2026-03-02"))
    link_id = _to_bart(server, ("account", a))
    peer = _paired(server, link_id)
    now = _version(server)
    (part,) = _whole_change(server, link_id, peer, 0)
    assert part["full"] is True and part["from"] is None and part["upTo"] >= now
    assert [r["table"] for r in _rows([part])] == ["Account", "Transaction", "Transaction"]
    assert all(r["row"]["changeSeq"] <= part["upTo"] for r in _rows([part]))
    assert part["release"] == {
        "version": server.version,
        "build": server.build,
        "revision": migrate.head(),
    }


def test_only_records_written_after_the_have_cross(server, jane):  # noqa: F811
    """S11.4.1: one new transaction sends that transaction, not its account's history."""
    a = _account(jane, days=("2026-03-01", "2026-03-02"))
    link_id = _to_bart(server, ("account", a))
    peer = _paired(server, link_id)
    (first,) = _whole_change(server, link_id, peer, 0)
    t = _made(make(jane, "Txn", accountId=a, date="2026-03-05", amount="-2.00", payee="Shop"))
    (second,) = _whole_change(server, link_id, peer, first["upTo"])
    assert second["from"] == first["upTo"] and not second["full"]
    assert [r["key"] for r in _rows([second], "Transaction")] == [t["id"]]


def test_nothing_sent_counts_until_the_receiver_says_it_has_it(server, jane):  # noqa: F811
    """S11.4.2, link-protocol.md §4.4.5: what a change sends waits as pending; a `have` that
    doesn't reach it (the change never arrived) gets it again, whole; one that does makes it
    the peer's, and then nothing more is sent."""
    a = _account(jane, days=("2026-03-01",))
    link_id = _to_bart(server, ("account", a))
    peer = _paired(server, link_id)
    (first,) = _whole_change(server, link_id, peer, 0)
    with server.db.read(unscoped="test") as s:
        rows = list(s.query(LinkSent).filter(LinkSent.linkId == link_id))
        assert rows and all(r.hash == "" and r.pendingUpTo == first["upTo"] for r in rows)
        assert s.get(Link, link_id).sentUpTo == 0
    # The confirmation dropped: the peer still holds nothing, and is sent it all again.
    (again,) = _whole_change(server, link_id, peer, 0)
    assert again["full"] and len(again["docs"]) == len(first["docs"]) > 0
    assert len(_rows([again])) == len(_rows([first]))
    # It says it has it: counted as sent, and nothing more goes.
    assert parts.change_for(server, link_id, again["upTo"], False) is None
    with server.db.read(unscoped="test") as s:
        assert s.get(Link, link_id).sentUpTo == again["upTo"]
        rows = list(s.query(LinkSent).filter(LinkSent.linkId == link_id))
        assert rows and all(r.hash and r.pendingHash is None for r in rows)


def test_a_have_that_isnt_an_upto_sent_gets_everything(server, jane):  # noqa: F811
    a = _account(jane, days=("2026-03-01",))
    link_id = _to_bart(server, ("account", a))
    peer = _paired(server, link_id)
    (first,) = _whole_change(server, link_id, peer, 0)
    (wrong,) = _whole_change(server, link_id, peer, first["upTo"] + 1000)
    assert wrong["full"] and wrong["from"] is None


def test_a_document_is_sent_only_when_its_hash_moves(server, jane, monkeypatch):  # noqa: F811
    """link-protocol.md §4.4.2: a write that leaves a document as it was sends nothing; one
    that changes it sends it, stamped with the data version and day it was worked out at; with
    nothing written and the same day, it isn't worked out again at all."""

    a = _account(jane, days=("2026-03-01",))
    link_id = _to_bart(server, ("account", a))
    peer = _paired(server, link_id)
    (first,) = _whole_change(server, link_id, peer, 0)
    assert parts.change_for(server, link_id, first["upTo"], False) is None  # confirmed
    worked: list = []
    real = serve.doc_keys

    def counted(srv, link_id, items):
        return {
            k: (lambda fn=fn, k=k: worked.append(k) or fn())
            for k, fn in real(srv, link_id, items).items()
        }

    monkeypatch.setattr(serve, "doc_keys", counted)
    assert parts.change_for(server, link_id, first["upTo"], False) is None
    assert worked == [], "nothing written since: nothing worked out again"
    _made(make(jane, "Acct", name="Not shared", type="checking"))  # moves the version only
    assert parts.change_for(server, link_id, first["upTo"], False) is None
    assert worked, "worked out again, the same: not sent"
    _made(make(jane, "Txn", accountId=a, date="2026-03-04", amount="-9.00", payee="Shop"))
    (moved,) = _whole_change(server, link_id, peer, first["upTo"])
    paths = {d["path"] for d in moved["docs"]}
    assert f"/accounts/{a}" in paths
    assert all(d["stamp"]["version"] >= moved["upTo"] for d in moved["docs"])
    assert {d["stamp"]["day"] for d in moved["docs"]} == {clock.today().isoformat()}


def test_a_budgets_totals_cross_a_key_at_a_time_and_leave_when_no_longer_sent(
    server,
    jane,  # noqa: F811
    monkeypatch,
):
    """S11.3.1.2, link-protocol.md §6: a budget's monthly totals cross under their keys, each
    whole in a part of its own when parts are small, stamped as documents are, and sent again
    only when they change; a key the budget no longer sends is taken out of the copy."""
    a = _account(jane, days=("2026-03-01",))
    b = _made(make(jane, "Bdgt", name="Household", accountIds=[a]))["id"]
    link_id = _to_bart(server, ("budget", b))
    peer = _paired(server, link_id)
    monkeypatch.setattr(serve, "PART_BYTES", 600)
    opened = _whole_change(server, link_id, peer, 0)
    sent = [t for p in opened for t in p["totals"]]
    assert {t["key"] for t in sent} >= {"plan", "recurring"}
    assert all(t["itemId"] == b and t["viewer"] == "bart" for t in sent)
    assert all("version" in t["stamp"] for t in sent)
    assert max(len(p["totals"]) for p in opened) < len(sent), "the totals span parts"
    keyed = serve.budget_totals

    def without_plan(*args):
        return {k: v for k, v in keyed(*args).items() if k != "plan"}

    monkeypatch.setattr(serve, "budget_totals", without_plan)
    later = _whole_change(server, link_id, peer, opened[0]["upTo"])
    assert [t for p in later for t in p["totals"]] == []  # nothing changed: none sent again
    gone = [t for p in later for t in p["totalsRemoved"]]
    assert gone == [{"itemId": b, "viewer": "bart", "key": "plan"}]


@pytest.fixture
def long_history(server, jane, monkeypatch):  # noqa: F811
    """An account with 40 days of transactions, two of them on one day, over a link whose
    parts are made small: (link id, peer, the account's id)."""
    days = [f"2025-{m:02}-{d:02}" for m in range(1, 5) for d in range(1, 11)]
    a = _account(jane, days=(*days, days[5]))
    link_id = _to_bart(server, ("account", a))
    peer = _paired(server, link_id)
    monkeypatch.setattr(serve, "PART_BYTES", 6000)
    return link_id, peer, a


def test_a_large_change_comes_in_parts_oldest_to_newest_each_within_its_size(server, long_history):
    """S11.4: parts of whole records up to a date, oldest first across the change, each within
    a part's size; how far each has come counts up to the exact whole the first counted."""
    link_id, peer, _ = long_history
    opened = _whole_change(server, link_id, peer, 0)
    assert len(opened) > 3, "a large change travels in parts"
    dates = [r["row"].get("date") or "" for r in _rows(opened)]
    assert dates == sorted(dates), "oldest to newest"
    keys_ = [(r["table"], r["key"]) for r in _rows(opened)]
    assert len(keys_) == len(set(keys_)) == 42, "each record once, none lost"
    totals = {p["progress"]["recordsTotal"] for p in opened}
    assert totals == {42}
    counts = [p["progress"]["records"] for p in opened]
    assert counts == sorted(counts) and counts[-1] == 42
    throughs = [p["progress"]["through"] for p in opened if p["progress"]["through"]]
    assert throughs == sorted(throughs) and opened[0]["progress"]["from"] == "2025-01-01"
    assert all(p["upTo"] == opened[0]["upTo"] for p in opened)
    assert [bool(p.get("cursor")) for p in opened] == [True] * (len(opened) - 1) + [False]
    for p in opened:
        held = sum(len(exactjson.dumps(e, separators=(",", ":"))) for e in p["rows"] + p["docs"])
        assert held <= serve.PART_BYTES or len(p["rows"]) + len(p["docs"]) == 1
    # A day's records stay in one part when they fit one.
    for p in opened:
        if p["rows"]:
            last = p["rows"][-1]["row"].get("date")
            later = [r for q in opened[opened.index(p) + 1 :] for r in q["rows"]]
            assert all(r["row"].get("date") != last for r in later) or not p.get("cursor")


def test_a_days_records_go_whole_into_the_next_part_when_they_dont_fit(server, jane, monkeypatch):  # noqa: F811
    """S11.4: parts hold whole days: a day whose records don't all fit after others goes whole
    into the next part, each record once, oldest first, read from the store a chunk at a time."""
    days = [f"2025-02-{d:02}" for d in range(1, 13)]
    a = _account(jane, days=days * 3)
    link_id = _to_bart(server, ("account", a))
    peer = _paired(server, link_id)
    monkeypatch.setattr(serve, "PART_BYTES", 5000)
    monkeypatch.setattr(records, "CHUNK", 4)
    opened = _whole_change(server, link_id, peer, 0)
    assert len(opened) > 3, "the change travels in parts"
    txns = [(i, r["row"]["date"]) for i, p in enumerate(opened) for r in _rows([p], "Transaction")]
    assert len(txns) == len({r["key"] for r in _rows(opened, "Transaction")}) == 36
    assert [d for _, d in txns] == sorted(d for _, d in txns), "oldest to newest"
    for day in days:
        assert len({i for i, d in txns if d == day}) == 1, f"{day} is in one part"


def test_documents_files_come_in_parts_each_once_oldest_first(server, jane, monkeypatch):  # noqa: F811
    """S11.4, S11.5.1: a change's files come after its records, as many to a part as fit, read
    a chunk at a time, each once and oldest first, the next part carrying on after the last."""
    from edits import attach
    from test_link_serve import _document

    from moolakata.links import files

    days = [f"2025-03-{d:02}" for d in range(1, 6)]
    a = _account(jane)
    sent = []
    for n, day in enumerate(days):
        t = _made(make(jane, "Txn", accountId=a, date=day, amount="-1.00", payee="Shop"))["id"]
        sent.append(_document(jane, 40 + n))
        attach(jane, sent[-1], t)
    link_id = _to_bart(server, ("account", a), receipts=(a,))
    peer = _paired(server, link_id)
    whole = [f["id"] for p in _whole_change(server, link_id, peer, 0) for f in p["files"]]
    assert sorted(whole) == sorted(sent)
    one = max(
        len(exactjson.dumps(f)) for f in (_whole_change(server, link_id, peer, 0)[0]["files"])
    )
    monkeypatch.setattr(serve, "PART_BYTES", 3 * one)
    monkeypatch.setattr(files, "CHUNK", 2)
    opened = _whole_change(server, link_id, peer, 0)
    got = [f["id"] for p in opened for f in p["files"]]
    assert got == whole, "each once, in the same order"
    assert max(len(p["files"]) for p in opened) < len(sent), "the files span parts"


def test_a_restart_mid_change_carries_on_from_the_cursor_and_loses_nothing(server, long_history):
    """S11.4: this server holds nothing between parts. A peer that stopped part-way sends its
    `have` and the cursor of the last part it took at its next exchange; the change carries on
    from there, the same records following, none sent twice."""
    link_id, peer, _ = long_history
    whole = _whole_change(server, link_id, peer, 0)
    first = parts.change_for(server, link_id, 0, False)
    second = parts.next_part(server, link_id, 0, first["cursor"])
    # Restarted: the next exchange carries the cursor back.
    resumed = []
    part = parts.change_for(server, link_id, 0, False, second["cursor"])
    while part is not None:
        resumed.append(_open(peer, part))
        if not part.get("cursor"):
            break
        part = parts.next_part(server, link_id, 0, part["cursor"])
    got = _rows([_open(peer, first), _open(peer, second), *resumed])
    assert [(r["table"], r["key"]) for r in got] == [(r["table"], r["key"]) for r in _rows(whole)]


def test_a_record_written_while_parts_are_read_waits_for_the_next_change(
    server,
    jane,  # noqa: F811
    long_history,
):
    link_id, peer, a = long_history
    first = parts.change_for(server, link_id, 0, False)
    late = _made(make(jane, "Txn", accountId=a, date="2025-12-01", amount="-3.00", payee="X"))
    rest = []
    part = first
    while part.get("cursor"):
        part = parts.next_part(server, link_id, 0, part["cursor"])
        rest.append(_open(peer, part))
    assert late["id"] not in {r["key"] for r in _rows(rest)}
    later = _whole_change(server, link_id, peer, first["upTo"])
    assert late["id"] in {r["key"] for r in _rows(later)}


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "cursor",
        {},
        {"upTo": "7"},
        {"phase": "elsewhere"},
        {"at": ["2025-01-01", "Txn_x"]},
        {"items": "Acct_x"},
        {"records": -1},
    ],
)
def test_a_cursor_not_in_the_shape_parts_carry_is_refused(server, long_history, bad):
    """link-protocol.md §4.4.3: a cursor the peer sends back is checked whole before it is
    used; one that isn't one this server's parts carry reads nothing, and `next` answers with
    no part, so the peer's next exchange starts again."""
    link_id, _, _ = long_history
    good = parts.change_for(server, link_id, 0, False)["cursor"]
    cursor = bad if not isinstance(bad, dict) or not bad else {**good, **bad}
    with pytest.raises(parts.CursorError):
        parts.next_part(server, link_id, 0, cursor)
    from moolakata.links import manage

    assert manage.answer_next(server, _link(server, link_id), {"have": 0, "cursor": cursor}) == {
        "change": None
    }


def test_a_part_for_another_have_is_none(server, long_history):
    link_id, _, _ = long_history
    first = parts.change_for(server, link_id, 0, False)
    cursor = {**first["cursor"], "full": False, "from": 5}
    assert parts.next_part(server, link_id, 6, cursor) is None


def _first_keys(server, link_id, peer, cursor=None) -> list[tuple[str, str]]:
    part = parts.change_for(server, link_id, 0, False, cursor)
    return [(r["table"], r["key"]) for r in _open(peer, part)["rows"]]


@pytest.mark.parametrize("cursor", ["cursor", {"phase": "elsewhere"}, "another have"])
def test_an_exchange_with_a_cursor_it_cant_carry_on_starts_its_change_again(
    server, long_history, cursor
):
    """link-protocol.md §4.4.3, §4.4.5: a cursor not in the shape parts carry, or one of a
    change from another `have`, is given up: the exchange's change starts again from its first
    part, as one with no cursor does."""
    link_id, peer, _ = long_history
    fresh = _first_keys(server, link_id, peer)
    if cursor == "another have":
        cursor = {**parts.change_for(server, link_id, 0, False)["cursor"], "full": False, "from": 5}
    assert _first_keys(server, link_id, peer, cursor) == fresh


def test_a_change_under_way_stops_when_the_peers_copy_has_no_key_any_more(server, long_history):
    """link-protocol.md §4.4.4: a peer whose copy no longer sends its access key (its copy made
    again) gets no more parts of the change under way: its next exchange starts again."""
    link_id, _, _ = long_history
    first = parts.change_for(server, link_id, 0, False)
    with server.db.tx(unscoped="test") as s:
        s.get(Link, link_id).peerCopyKey = None
    assert parts.next_part(server, link_id, 0, first["cursor"]) is None


def test_a_document_its_person_cant_read_isnt_sent_and_one_sent_is_taken_back(
    server,
    jane,  # noqa: F811
    monkeypatch,
):
    """S11.3, link-protocol.md §4.4.2: a document crosses as its person sees it here, only when
    they can read it: one they can't isn't sent, its item's other documents still are, and one
    sent before is taken out of the copy. Kept as a second guard behind the shares: the
    stand-in is a list of the kind the person can't read."""
    from moolakata.errors import Problem

    a = _account(jane, days=("2026-03-01",))
    link_id = _to_bart(server, ("account", a))
    peer = _paired(server, link_id)
    listed = serve._rows

    def unreadable(srv, kind, c):
        raise Problem(403, "forbidden", {}, said="Not this person's to read.")

    def docs(opened):
        return {(d["itemId"], d["path"]) for p in opened for d in p["docs"]}

    monkeypatch.setattr(serve, "_rows", unreadable)
    first = _whole_change(server, link_id, peer, 0)
    assert (a, "") not in docs(first) and {i for i, _ in docs(first)} == {a}
    _, worked_out = serve.work_out(server, link_id)
    assert (a, "", "bart") not in worked_out and (a, "", "") not in worked_out
    monkeypatch.setattr(serve, "_rows", listed)
    second = _whole_change(server, link_id, peer, first[0]["upTo"])
    assert (a, "") in docs(second)
    _made(make(jane, "Txn", accountId=a, date="2026-03-02", amount="-1.00", payee="Shop"))
    monkeypatch.setattr(serve, "_rows", unreadable)
    third = _whole_change(server, link_id, peer, second[0]["upTo"])
    gone = [d for p in third for d in p["docsRemoved"]]
    assert gone == [{"itemId": a, "path": "", "viewer": "bart"}]


# ---------- the receiving side ----------


def _take(server, link_id: str, change: dict, continuing: bool = False):
    from moolakata.links import receive

    return receive.take(server, link_id, change, continuing=continuing)


def test_the_receiver_keeps_the_cursor_and_progress_until_the_last_part(server, long_history):
    """S11.7.1: each part's progress kept; its cursor kept until the last part, which moves
    the `have` to the change's `upTo` and clears them."""
    from moolakata.links import receive

    link_id, _, _ = long_history
    # The same server stands as its own peer: what it sends, signed by its own key, it takes.
    with server.db.tx(unscoped="test") as s:
        row = s.get(Link, link_id)
        row.peerKey = keys.b64(keys.own_public(server)[0])
    part = parts.change_for(server, link_id, 0, False)
    receive.take(server, link_id, part)
    got = _link(server, link_id)
    assert exactjson.loads(got.pullCursor) == part["cursor"] and got.gotUpTo == 0
    assert got.syncRecordsTotal == part["progress"]["recordsTotal"] == 42
    assert got.syncRecords == part["progress"]["records"] > 0
    assert got.syncFrom == dt.date(2025, 1, 1) and got.syncThrough is not None
    assert got.syncFileBytesTotal is None and got.syncFileBytes is None, "no files due"
    while part.get("cursor"):
        part = parts.next_part(server, link_id, 0, part["cursor"])
        receive.take(server, link_id, part, continuing=True)
    got = _link(server, link_id)
    assert got.gotUpTo == part["upTo"] and got.pullCursor is None
    assert got.syncRecordsTotal is None and got.syncFrom is None


def test_a_part_of_another_change_gives_the_one_under_way_up(server, long_history):
    from moolakata.links import receive

    link_id, _, _ = long_history
    with server.db.tx(unscoped="test") as s:
        s.get(Link, link_id).peerKey = keys.b64(keys.own_public(server)[0])
    first = parts.change_for(server, link_id, 0, False)
    receive.take(server, link_id, first)
    other = parts.next_part(server, link_id, 0, {**first["cursor"], "upTo": first["upTo"] - 1})
    receive.take(server, link_id, other, continuing=True)
    got = _link(server, link_id)
    assert got.pullCursor is None and got.syncRecordsTotal is None and got.gotUpTo == 0


@pytest.mark.parametrize(
    ("progress", "want"),
    [
        ({"records": 3, "recordsTotal": 9, "fileBytes": 4, "fileBytesTotal": 8}, (3, 9, 4, 8)),
        (
            {"records": 3, "recordsTotal": 9, "fileBytes": 4, "fileBytesTotal": 0},
            (3, 9, None, None),
        ),
        (
            {"records": "3", "recordsTotal": True, "fileBytes": -1, "fileBytesTotal": 8},
            (None, None, None, 8),
        ),
        (None, (None, None, None, None)),
    ],
)
def test_progress_keeps_only_the_counts_the_peer_sent_as_counts(progress, want):
    from moolakata.links import receive

    link = Link(id="Link_x", state="active", role="inviter", createdById="User_x")
    receive.progress_of(link, progress)
    assert (
        link.syncRecords,
        link.syncRecordsTotal,
        link.syncFileBytes,
        link.syncFileBytesTotal,
    ) == want


def test_progress_keeps_only_the_dates_the_peer_sent_as_dates():
    """S11.7.1: how far a change has come by date, from its oldest record to the newest so far;
    a value that isn't a day is left out."""
    from moolakata.links import receive

    link = Link(id="Link_x", state="active", role="inviter", createdById="User_x")
    receive.progress_of(link, {"from": "2025-01-02", "through": "2025-02-30"})
    assert (link.syncFrom, link.syncThrough) == (dt.date(2025, 1, 2), None)
    receive.progress_of(link, {"from": 20250102, "through": "2025-03-04"})
    assert (link.syncFrom, link.syncThrough) == (None, dt.date(2025, 3, 4))


@pytest.mark.parametrize(
    ("kept", "want"), [(None, None), ('{"upTo": 7}', {"upTo": 7}), ("[7]", None), ("{7", None)]
)
def test_a_change_is_under_way_only_by_a_cursor_kept_whole(kept, want):
    """S11.7.1, link-protocol.md §4.4.3: the change under way from the peer is the cursor its
    last part carried, kept as it came; a cursor kept that doesn't read as one names none, and
    the next exchange reads the change again from the same `have`."""
    from moolakata.links import receive

    link = Link(id="Link_x", state="active", role="inviter", createdById="User_x")
    link.pullCursor = kept
    assert receive.under_way_of(link) == want


# ---------- the copy's order (S11.9.5.3) ----------


def _order(done: int, last=None):
    return copyapply.Order(done, last)


def test_the_copy_takes_the_next_part_of_a_change_under_way_or_a_change_from_the_last_whole():
    o = _order(10)
    o.follow({"upTo": 20, "from": 10, "cursor": {"at": None}}, False)
    o.follow({"upTo": 20, "from": 10, "cursor": {"at": None}}, False)  # its next part
    o.follow({"upTo": 20, "from": 10}, False)  # its last
    assert o.done == 20
    o.follow({"upTo": 30, "from": 20, "cursor": {"at": None}}, False)
    o.follow({"upTo": 35, "from": 20}, False)  # one given up part-way, read again from 20
    assert o.done == 35
    o.follow({"upTo": 35, "removed": []}, True)  # a paused link's removals, as new
    o.follow({"upTo": 40, "from": None, "full": True}, False)
    assert o.done == 40


@pytest.mark.parametrize(
    "change",
    [
        {"upTo": 20, "from": 5},  # not from the last applied whole
        {"upTo": 10, "from": 10},  # reaching no further
        {"upTo": 5, "from": None, "full": True},  # older than what it holds
        {"upTo": "20", "from": 10},
    ],
)
def test_the_copy_refuses_a_change_out_of_order(change):
    with pytest.raises(changes.ChangeError, match="does not follow"):
        _order(10).follow(change, False)


def test_a_paused_links_older_removals_are_refused():
    with pytest.raises(changes.ChangeError):
        _order(10).follow({"upTo": 9}, True)


def test_a_row_steps_back_never():
    """link-protocol.md §4.4.4: a record is kept only when its changeSeq is above the copy's."""
    from sqlalchemy import create_engine, select

    from moolakata.links import copydb

    engine = create_engine("sqlite://")
    copydb.metadata.create_all(engine)
    with engine.begin() as conn:
        for seq, payee in ((5, "new"), (3, "old"), (5, "same")):
            copyapply._apply_row(
                conn,
                {"table": "Transaction", "itemId": "Acct_x", "key": "Txn_x",
                 "row": {"changeSeq": seq, "payee": payee}},
            )  # fmt: skip
        body = conn.execute(select(copydb.Row.c.body)).scalar_one()
    assert exactjson.loads(body)["payee"] == "new"


def test_records_of_a_relation_are_keyed_by_their_table_and_pair():
    src = records.Source("account", "TransactionTags", "transactionId")
    assert "TransactionTags:" in str(src.key_col().compile(compile_kwargs={"literal_binds": True}))

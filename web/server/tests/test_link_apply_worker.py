"""A linked copy's inbox applied by its release's worker (requirements S11.9.5.3, S11.10.1,
S11.10.4): this server checks and opens each change and hands them over in order, in batches
of one transaction; the inbox waits while no worker can run, a change the worker can't write
is set aside, and the receipts the changes carry are recorded here (`LinkFile`), which is what
this server serves them from."""

import pytest
from copyview import copy_engine
from sqlalchemy import select
from test_changes_apply import ITEM, PREFIX, _applied, _items, _link, locked  # noqa: F401
from test_copies import setup  # noqa: F401
from test_sealed import signed_change

from moolakata import clock
from moolakata.links import changes, copies, copydb, receive, workers
from moolakata.links import copy as lcopy
from moolakata.store.entities.links import Link, LinkFile
from moolakata.store.entities.users import User


def _set(server, link_id, **values) -> None:
    with server.db.tx(unscoped="test") as s:
        row = s.get(Link, link_id)
        for k, v in values.items():
            setattr(row, k, v)


def _files(server, link_id) -> dict[str, LinkFile]:
    with server.db.read(unscoped="test") as s:
        rows = s.scalars(select(LinkFile).where(LinkFile.linkId == link_id)).all()
    return {r.fileId: r for r in rows}


def _jobs(monkeypatch, answer=None) -> list:
    """Every job the copy's workers are given, with what they answered; `answer(op, params)`
    stands in for the worker's own answer where it gives one."""
    sent = []
    real = workers.Worker.job

    def job(self, op, limit=workers.READ_LIMIT, **params):
        out = answer(op, params) if answer is not None else None
        out = real(self, op, limit, **params) if out is None else out
        sent.append((op, params, out))
        return out

    monkeypatch.setattr(workers.Worker, "job", job)
    return sent


# --- when no worker can run ----------------------------------------------------------------------


def test_without_a_worker_the_inbox_waits_and_is_applied_once_one_can_run(server, locked):  # noqa: F811
    # S11.10.4: a copy unlocked while its source's release can't run here keeps every change
    # in its inbox, nothing refused; once a worker can run, what waited is applied in order.
    link_id, peer, open_copy = locked
    _set(server, link_id, peerVersion="1.6.0")  # published, downloads not allowed
    open_copy()
    changes.enqueue(server, link_id, signed_change(peer, 1, server, link_id, items=[ITEM]))
    two = {**ITEM, "id": "Acct_2", "version": 2}
    changes.enqueue(server, link_id, signed_change(peer, 2, server, link_id, items=[two]))
    assert len(changes.waiting(server.config.data_dir, link_id)) == 2
    assert changes.apply_waiting(server, link_id) == 0
    assert _link(server, link_id).lastError is None, "waiting is no failure"
    _set(server, link_id, peerVersion=server.version)
    assert changes.apply_waiting(server, link_id) == 2
    assert _items(server, link_id) == ["Acct_1", "Acct_2"]
    assert changes.waiting(server.config.data_dir, link_id) == []
    assert changes.apply_waiting(server, link_id) == 0, "nothing left to apply"


def test_a_worker_that_cant_start_or_open_the_copy_leaves_the_inbox_waiting(
    server,
    locked,  # noqa: F811
    monkeypatch,
):
    # S11.10.4: a worker that couldn't start, or couldn't open the copy, isn't the change's
    # fault: the inbox waits for the next try, and nothing is set aside.
    link_id, peer, open_copy = locked
    open_copy()
    answers = {"open": {"error": workers.NOT_STARTED}}
    _jobs(monkeypatch, lambda op, params: answers.get(op))
    changes.enqueue(server, link_id, signed_change(peer, 1, server, link_id, items=[ITEM]))
    assert len(changes.waiting(server.config.data_dir, link_id)) == 1
    answers.pop("open")
    answers["apply"] = {"error": workers.NOT_STARTED}
    assert changes.apply(server, link_id) == 0
    assert len(changes.waiting(server.config.data_dir, link_id)) == 1
    assert _link(server, link_id).lastError is None
    answers.clear()
    assert changes.apply(server, link_id) == 1


@pytest.mark.parametrize(
    "answer",
    [
        {"error": "the worker stopped"},
        ["not", "a", "dict"],
        {"done": "1"},
        {"done": True},
        {"done": 0, "last": "x"},
        {"done": 0, "last": {"n": 1, "upTo": 1, "since": None}},
        {"done": 0, "last": {"n": "1", "upTo": 1, "since": None, "more": False}},
        {"done": 0, "last": {"n": 1, "upTo": None, "since": None, "more": False}},
        {"done": 0, "last": {"n": 1, "upTo": 1, "since": "0", "more": False}},
    ],
    ids=repr,
)
def test_how_far_the_copy_has_come_in_no_shape_leaves_the_inbox_waiting(
    server,
    locked,  # noqa: F811
    monkeypatch,
    answer,
):
    # S11.9.5.3: the order is checked here against what the worker says the copy holds; an
    # answer this server can't read is no order to check against, so nothing is applied yet.
    link_id, peer, open_copy = locked
    changes.enqueue(server, link_id, signed_change(peer, 1, server, link_id, items=[ITEM]))
    open_copy()
    _jobs(monkeypatch, lambda op, params: answer if op == "applied" else None)
    assert changes.apply(server, link_id) == 0
    assert len(changes.waiting(server.config.data_dir, link_id)) == 1
    assert _link(server, link_id).lastError is None


def test_how_far_the_copy_has_come_is_read_from_its_worker():
    # S11.9.5.3: the worker's answer, read: the last change applied whole, and the last part.
    order = changes._order_of({"done": 4, "last": {"n": 9, "upTo": 5, "since": 4, "more": True}})
    assert (order.done, order.last.upTo, order.last.since, order.last.more, order.last.n) == (
        4, 5, 4, True, 9,
    )  # fmt: skip
    assert changes._order_of({"done": 0, "last": None}).last is None


# --- what the worker refuses ---------------------------------------------------------------------


def test_a_change_the_worker_cant_write_sets_the_inbox_aside(server, locked, monkeypatch):  # noqa: F811
    # S11.9.5.3: a change that fails as the worker writes it is set aside and reported, as one
    # that fails its checks here is, and the copy asks for everything.
    link_id, peer, open_copy = locked
    changes.enqueue(server, link_id, signed_change(peer, 1, server, link_id, items=[ITEM]))
    open_copy()
    _jobs(
        monkeypatch,
        lambda op, p: {"error": "the worker failed (KeyError)"} if op == "apply" else None,
    )
    with pytest.raises(changes.ChangeError) as e:
        changes.apply(server, link_id)
    assert str(e.value) == "its copy's worker couldn't apply it: the worker failed (KeyError)"
    link = _link(server, link_id)
    assert link.lastError == PREFIX + str(e.value) and link.needsFull
    assert changes.waiting(server.config.data_dir, link_id) == []
    assert _items(server, link_id) == []


def test_a_large_inbox_goes_in_batches_of_one_transaction(server, locked, monkeypatch):  # noqa: F811
    # S11.9.5.3: the inbox is applied in one transaction, handed over a batch a job so no job
    # passes the worker's frame: only the last commits, each follows the copy as it was read.
    link_id, peer, open_copy = locked
    for seq in (1, 2, 3):
        item = {**ITEM, "id": f"Acct_{seq}"}
        changes.enqueue(server, link_id, signed_change(peer, seq, server, link_id, items=[item]))
    open_copy()
    monkeypatch.setattr(workers, "APPLY_BATCH", 1)
    sent = _jobs(monkeypatch)
    assert changes.apply(server, link_id) == 3
    batches = [p for op, p, _ in sent if op == "apply"]
    assert [len(p["changes"]) for p in batches] == [1, 1, 1], "a change larger goes alone"
    assert [p["last"] for p in batches] == [False, False, True]
    assert {p["after"] for p in batches} == {None}
    assert len({p["appliedAt"] for p in batches}) == 1, "the apply's one time"
    assert _items(server, link_id) == ["Acct_1", "Acct_2", "Acct_3"]


def test_a_batch_that_fails_takes_those_before_it_back(server, locked, monkeypatch):  # noqa: F811
    # S11.9.5.3: nothing of the inbox is applied when any of it fails: a later batch the worker
    # can't write rolls back the earlier ones, and everything is asked for.
    link_id, peer, open_copy = locked
    for seq in (1, 2):
        item = {**ITEM, "id": f"Acct_{seq}"}
        changes.enqueue(server, link_id, signed_change(peer, seq, server, link_id, items=[item]))
    open_copy()
    monkeypatch.setattr(workers, "APPLY_BATCH", 1)
    real = workers.Worker.job

    def job(self, op, limit=workers.READ_LIMIT, **params):
        if op == "apply" and params["last"]:
            params = {**params, "changes": [{"change": {}}]}  # one it can't write
        return real(self, op, limit, **params)

    monkeypatch.setattr(workers.Worker, "job", job)
    with pytest.raises(changes.ChangeError, match="couldn't apply it: the worker failed"):
        changes.apply(server, link_id)
    assert _items(server, link_id) == [] and _applied(server, link_id) == []
    assert _link(server, link_id).needsFull


def test_an_apply_starts_only_where_the_copy_was_read(server, locked, monkeypatch):  # noqa: F811
    # S11.9.5.3: the worker begins the apply only if the copy is still at the change this
    # server read it at, so no change is applied twice or out of turn.
    link_id, peer, open_copy = locked
    changes.enqueue(server, link_id, signed_change(peer, 1, server, link_id, items=[ITEM]))
    open_copy()
    real = workers.Worker.job
    monkeypatch.setattr(
        workers.Worker,
        "job",
        lambda self, op, limit=60, **p: real(
            self, op, limit, **({**p, "after": 7} if op == "apply" else p)
        ),
    )
    with pytest.raises(changes.ChangeError, match=r"the worker failed \(LookupError\)"):
        changes.apply(server, link_id)
    assert _items(server, link_id) == []


# --- the inbox at its cap ------------------------------------------------------------------------


def _full(server, link_id) -> None:
    inbox = lcopy.private(server.config.data_dir, link_id, "inbox")
    for n in range(workers.MAX_CHANGES):
        (inbox / f"{n:010d}.mks").write_bytes(b"")


def test_an_inbox_full_while_no_worker_can_run_says_whats_missing(server, setup):  # noqa: F811
    # S11.9.5.4, S11.10.4, S12.10.6: at the cap, a copy whose release can't run takes no more
    # data whether or not it is unlocked, and its sync state names what's missing; once the
    # release runs, only an unlock is waited for.
    link_id, admin, jane, _ = setup
    words = " ".join(admin.post(f"/ui/api/settings/links/{link_id}/copy-key").json()["words"])
    _set(server, link_id, peerVersion="1.6.0", needsFull=False)
    server.copies.release(link_id)
    with server.db.read(unscoped="test") as s:
        assert workers.blocked(server, s.get(Link, link_id)) is None, "below the cap: everything"
    _full(server, link_id)
    missing = "inbox full: allow downloads in Settings › Linked Servers"
    for unlocked in (False, True):
        if unlocked:
            r = jane.post(f"/ui/api/linked/{link_id}/unlock", json={"words": words})
            assert r.status_code == 200, r.text
        with server.db.read(unscoped="test") as s:
            assert workers.blocked(server, s.get(Link, link_id)) == missing
        copy = admin.get("/ui/api/settings/links").json()["links"][0]["linkedCopy"]
        assert copy["inboxFull"] == missing
        assert jane.get(f"/ui/api/linked/{link_id}").json()["inboxFull"] == missing
        assert len(changes.waiting(server.config.data_dir, link_id)) == workers.MAX_CHANGES
    server.copies.release(link_id)
    _set(server, link_id, peerVersion=server.version)
    copy = admin.get("/ui/api/settings/links").json()["links"][0]["linkedCopy"]
    assert copy["inboxFull"] == "waiting for an unlock"


def test_an_unlocked_inbox_full_with_its_release_ready_says_its_worker_couldnt_apply_it(
    server,
    locked,  # noqa: F811
):
    # S11.9.5.4: unlocked, its release ready, yet still at its cap: its worker couldn't apply
    # it, and the copy takes no more data until it does.
    link_id, _, open_copy = locked
    _full(server, link_id)
    open_copy()
    with server.db.read(unscoped="test") as s:
        why = workers.blocked(server, s.get(Link, link_id))
    assert why == "inbox full: its worker couldn't apply it"


def test_a_full_inbox_without_a_worker_asks_for_the_registry_alone(server, setup, monkeypatch):  # noqa: F811
    # link-protocol.md §4.3.2: the exchange of a copy that can't take data sends registryOnly.
    from moolakata.links import manage

    link_id, admin, _, _ = setup
    admin.post(f"/ui/api/settings/links/{link_id}/copy-key")
    _set(server, link_id, peerVersion="1.6.0")
    sent = {}

    def call(srv, lid, path, body, **kw):
        sent[path] = body
        raise manage.LinkError("unreachable", "no answer")

    monkeypatch.setattr(manage, "call", call)
    _full(server, link_id)
    with pytest.raises(manage.LinkError):
        manage._exchange(server, link_id)
    assert sent["/link/v1/exchange"]["registryOnly"] is True


def test_a_release_fetched_applies_what_waited(server, locked, monkeypatch):  # noqa: F811
    # S11.10.3, S11.10.4: once a release fetched ahead is installed, the copy's inbox is
    # applied without waiting for the next change.
    from moolakata.releases import catalog

    link_id, peer, open_copy = locked
    open_copy()
    with server.db.read(unscoped="test") as s:
        admin = s.scalars(select(User.id).where(User.linkId.is_(None))).first()
    _set(server, link_id, peerVersion="1.6.0")
    _set(server, link_id, downloadsAllowedAt=clock.now(), downloadsAllowedById=admin)
    changes.enqueue(server, link_id, signed_change(peer, 1, server, link_id, items=[ITEM]))
    done = []
    monkeypatch.setattr(catalog, "fetch_soon", lambda srv, v, d=None: done.append(d) or True)
    with server.db.read(unscoped="test") as s:
        assert workers.ahead(server, s.get(Link, link_id)) is True
    _set(server, link_id, peerVersion=server.version)  # as if installed: it runs here
    done[0]()
    assert _items(server, link_id) == ["Acct_1"]


# --- the receipts, recorded here -----------------------------------------------------------------


def _change(peer, seq, server, link_id, files, **more) -> dict:
    return signed_change(peer, seq, server, link_id, items=[ITEM], files=files, **more)


def _receipt(server, link_id, name: str) -> None:
    (lcopy.private(server.config.data_dir, link_id, "receipts") / name).write_bytes(b"x")


def test_each_receipt_is_recorded_here_as_it_is_placed(server, locked):  # noqa: F811
    # S11.9.6.4: a receipt's item, file name, type (from its bytes: here none it knows), length
    # and hash are this server's own record; one not arrived is recorded as asked for again.
    link_id, peer, open_copy = locked
    open_copy()
    _receipt(server, link_id, "r1")
    files = [
        {"id": "F1", "itemId": "Acct_1", "sha256": "a" * 64, "length": 3},
        {"id": "F2", "itemId": "Acct_1", "sha256": "b" * 64},
    ]
    changes.enqueue(
        server,
        link_id,
        _change(peer, 1, server, link_id, files),
        {"fileNames": {"F1": "r1", "F2": "r2"}},
    )
    got = _files(server, link_id)
    one, two = got["F1"], got["F2"]
    assert (one.itemId, one.fileName, one.contentType, one.length, one.sha256) == (
        "Acct_1", "r1", "application/octet-stream", 3, "a" * 64,
    )  # fmt: skip
    assert one.missedAt is None
    assert (two.fileName, two.contentType, two.length, two.missedAt is not None) == (
        None, None, 0, True,
    ), "its file isn't here: not arrived"  # fmt: skip
    with copy_engine(server, link_id).connect() as conn:
        held = {r.id: r.fileName for r in conn.execute(select(copydb.File))}
    assert held == {"F1": "r1", "F2": ""}, "the copy's rows as the worker wrote them"


def test_a_receipt_sent_again_under_a_new_name_replaces_the_old_file(server, locked):  # noqa: F811
    # S11.4: the file a receipt is sent again under replaces the one it had, which is deleted;
    # one sent again under its own name is the same file, kept.
    link_id, peer, open_copy = locked
    open_copy()
    receipts = lcopy.folder(server.config.data_dir, link_id) / "receipts"
    for name in ("old", "new", "same"):
        _receipt(server, link_id, name)
    f1 = {"id": "F1", "itemId": "Acct_1", "sha256": "a" * 64}
    f2 = {"id": "F2", "itemId": "Acct_1", "sha256": "b" * 64}
    changes.enqueue(
        server,
        link_id,
        _change(peer, 1, server, link_id, [f1, f2]),
        {"fileNames": {"F1": "old", "F2": "same"}},
    )
    changes.enqueue(
        server,
        link_id,
        _change(peer, 2, server, link_id, [f1, f2]),
        {"fileNames": {"F1": "new", "F2": "same"}},
    )
    assert {k: r.fileName for k, r in _files(server, link_id).items()} == {
        "F1": "new",
        "F2": "same",
    }
    assert sorted(p.name for p in receipts.iterdir()) == ["new", "same"]


def test_a_receipt_in_the_copy_stays_when_a_change_names_it_not_arrived(server, locked):  # noqa: F811
    # S11.9.5.2: a receipt already in the copy counts as arrived: a change whose fetch of it
    # failed leaves its record, and its file, as they are.
    link_id, peer, open_copy = locked
    open_copy()
    _receipt(server, link_id, "r1")
    f1 = {"id": "F1", "itemId": "Acct_1", "sha256": "a" * 64}
    changes.enqueue(
        server, link_id, _change(peer, 1, server, link_id, [f1]), {"fileNames": {"F1": "r1"}}
    )
    changes.enqueue(
        server,
        link_id,
        _change(peer, 2, server, link_id, [{**f1, "sha256": "c" * 64}]),
        {"fileNames": {}},
    )
    row = _files(server, link_id)["F1"]
    assert (row.fileName, row.sha256, row.missedAt) == ("r1", "a" * 64, None)


@pytest.mark.parametrize("how", ["full", "removed", "filesRemoved"])
def test_a_receipt_removed_goes_with_its_record_and_file(server, locked, how):  # noqa: F811
    # S11.4: a full change, an item no longer shared and a receipt removed each take the
    # receipt's record here and its file; another item's stays.
    link_id, peer, open_copy = locked
    open_copy()
    two = {**ITEM, "id": "Acct_2"}
    for name in ("r1", "r2"):
        _receipt(server, link_id, name)
    files = [
        {"id": "F1", "itemId": "Acct_1", "sha256": "a" * 64},
        {"id": "F2", "itemId": "Acct_2", "sha256": "b" * 64},
    ]
    first = signed_change(peer, 1, server, link_id, items=[ITEM, two], files=files)
    changes.enqueue(server, link_id, first, {"fileNames": {"F1": "r1", "F2": "r2"}})
    body = {
        "full": {"items": [two], "files": [files[1]], "full": True},
        "removed": {"removed": ["Acct_1"]},
        "filesRemoved": {"filesRemoved": ["F1"]},
    }[how]
    changes.enqueue(server, link_id, signed_change(peer, 2, server, link_id, **body))
    receipts = lcopy.folder(server.config.data_dir, link_id) / "receipts"
    assert sorted(_files(server, link_id)) == ["F2"]
    if how == "full":
        # Sent again with the full change, not arrived: its old file goes.
        assert _files(server, link_id)["F2"].fileName is None
        assert sorted(p.name for p in receipts.iterdir()) == []
    else:
        assert sorted(p.name for p in receipts.iterdir()) == ["r2"]


def test_a_receipt_fetched_late_is_placed_once_its_worker_can_run(server, locked):  # noqa: F811
    # S11.9.5.2, S11.10.4: a receipt that arrives after its change is placed in the open copy
    # by its worker: while none can run it waits, typed and recorded once one can; one whose
    # file is gone by then is asked for again.
    link_id, peer, open_copy = locked
    open_copy()
    files = [
        {"id": "F1", "itemId": "Acct_1", "sha256": "a" * 64},
        {"id": "F2", "itemId": "Acct_1", "sha256": "b" * 64},
    ]
    changes.enqueue(server, link_id, _change(peer, 1, server, link_id, files), {"fileNames": {}})
    _receipt(server, link_id, "late")
    with server.db.tx(unscoped="test") as s:
        for fid, name in (("F1", "late"), ("F2", "gone")):
            receive._missing(s, link_id, fid).fileName = name
    _set(server, link_id, peerVersion="1.6.0")
    receive.place_arrived(server, link_id)
    got = _files(server, link_id)
    assert (got["F1"].contentType, got["F2"].fileName) == (None, None), "F2's file is gone"
    _set(server, link_id, peerVersion=server.version)
    receive.place_arrived(server, link_id)
    one = _files(server, link_id)["F1"]
    assert (one.fileName, one.contentType, one.missedAt) == (
        "late",
        "application/octet-stream",
        None,
    )
    with copy_engine(server, link_id).connect() as conn:
        held = {r.id: r.fileName for r in conn.execute(select(copydb.File))}
    assert held == {"F1": "late", "F2": ""}


def test_a_receipt_fetched_before_its_change_is_applied_waits_for_it(server, locked):  # noqa: F811
    # S11.4: a late receipt whose change still waits in the inbox has no record in the copy
    # to take it yet: it is placed once its change is applied.
    link_id, _, _ = locked
    with server.db.tx(unscoped="test") as s:
        s.add(LinkFile(linkId=link_id, fileId="F1", fileName="late", missedAt=clock.now()))
    _receipt(server, link_id, "late")
    receive.place_arrived(server, link_id)  # locked: nothing to place it in
    assert _files(server, link_id)["F1"].contentType is None
    receive.fetch_missing(server, link_id)  # nothing to fetch: what has arrived is placed
    assert _files(server, link_id)["F1"].contentType is None, "its change isn't applied"


def test_a_failed_fetch_leaves_a_receipt_already_in_the_copy_as_it_is(
    server,
    locked,  # noqa: F811
    monkeypatch,
):
    # S11.9.5.2: a receipt the copy already holds isn't asked for again when a later change's
    # fetch of it fails; one not arrived is, its tries counted and why kept.
    link_id, peer, _ = locked
    with server.db.tx(unscoped="test") as s:
        s.add(LinkFile(linkId=link_id, fileId="F1", fileName="r1", contentType="image/png"))
        s.add(LinkFile(linkId=link_id, fileId="F2", missedAt=clock.now()))
        s.get(Link, link_id).gotUpTo = 1
    monkeypatch.setattr(
        receive, "fetch_files", lambda srv, lid, ids: ({}, dict.fromkeys(ids, "no answer"))
    )
    files = [{"id": f, "itemId": "Acct_1", "sha256": "a" * 64} for f in ("F1", "F2")]
    failed = receive.take(server, link_id, _change(peer, 2, server, link_id, files))
    assert failed == {"F1", "F2"}
    got = _files(server, link_id)
    assert (got["F1"].fileName, got["F1"].tries, got["F1"].error) == ("r1", 0, None)
    assert (got["F2"].fileName, got["F2"].tries, got["F2"].error) == (None, 1, "no answer")


def test_resetting_the_copy_forgets_its_receipts(server, locked):  # noqa: F811
    # S11.9.8: the copy's folder goes, its receipts with it: none is kept or asked for again.
    link_id, _, _ = locked
    with server.db.tx(unscoped="test") as s:
        s.add(LinkFile(linkId=link_id, fileId="F1", missedAt=clock.now()))
    with server.db.read(unscoped="test") as s:
        by = s.get(Link, link_id).createdById
    copies.reset(server, link_id, by)
    assert _files(server, link_id) == {}


def test_the_copys_sweep_waits_while_changes_wait_in_its_inbox(server, locked):  # noqa: F811
    # S11.9.6.6: a waiting change's receipts are named only in the inbox until it is applied,
    # so the sweep leaves the copy's receipts alone meanwhile.
    import os

    link_id, peer, open_copy = locked
    _set(server, link_id, peerVersion="1.6.0")
    open_copy()
    _receipt(server, link_id, "r1.mkr")
    path = lcopy.folder(server.config.data_dir, link_id) / "receipts" / "r1.mkr"
    os.utime(path, (0, 0))
    changes.enqueue(
        server, link_id, _change(peer, 1, server, link_id, []), {"fileNames": {"F1": "r1.mkr"}}
    )
    assert copies.orphans(server, link_id) == 0 and path.exists()
    _set(server, link_id, peerVersion=server.version)
    changes.apply(server, link_id)
    assert copies.orphans(server, link_id) == 1, "applied, a file no record names is swept"


def test_what_waits_applied_reports_a_change_refused_and_applies_nothing(
    server,
    locked,  # noqa: F811
):
    # S11.9.5.3: a release now able to run applies what waited; a change that fails is set
    # aside and reported on the link, as an unlock's is, and nothing is applied.
    link_id, peer, open_copy = locked
    changes.enqueue(server, link_id, signed_change(peer, 0, server, link_id, items=[ITEM]))
    open_copy()
    assert changes.apply_waiting(server, link_id) == 0
    assert _link(server, link_id).lastError.startswith(PREFIX + "change 0 doesn't follow")
    assert _items(server, link_id) == []


def test_a_receipt_removed_before_it_arrived_leaves_no_record(
    server,
    locked,  # noqa: F811
):
    # S11.4: a receipt removed while not arrived has no file to delete, and one removed that
    # the copy never held changes nothing.
    link_id, peer, open_copy = locked
    open_copy()
    f1 = {"id": "F1", "itemId": "Acct_1", "sha256": "a" * 64}
    changes.enqueue(server, link_id, _change(peer, 1, server, link_id, [f1]), {"fileNames": {}})
    assert _files(server, link_id)["F1"].fileName is None
    gone = signed_change(peer, 2, server, link_id, items=[ITEM], filesRemoved=["F1", "F9"])
    changes.enqueue(server, link_id, gone)
    assert _files(server, link_id) == {}


def test_a_receipt_its_worker_couldnt_place_or_one_taken_again_meanwhile_waits(
    server,
    locked,  # noqa: F811
    monkeypatch,
):
    # S11.9.5.2: a late receipt its worker refuses is placed at the next try; one a change
    # sent again under another name while it was being placed is left to that change.
    link_id, peer, open_copy = locked
    open_copy()
    f1 = {"id": "F1", "itemId": "Acct_1", "sha256": "a" * 64}
    changes.enqueue(server, link_id, _change(peer, 1, server, link_id, [f1]), {"fileNames": {}})
    _receipt(server, link_id, "late")
    with server.db.tx(unscoped="test") as s:
        receive._missing(s, link_id, "F1").fileName = "late"
    refuse = {"place": {"error": "the worker stopped"}}
    _jobs(monkeypatch, lambda op, p: refuse.get(op))
    receive.place_arrived(server, link_id)
    assert _files(server, link_id)["F1"].contentType is None
    refuse.clear()
    real = workers.Worker.job

    def meanwhile(self, op, limit=workers.READ_LIMIT, **params):
        if op == "place":
            with server.db.tx(unscoped="test") as s:
                receive._missing(s, link_id, "F1").fileName = "newer"
        return real(self, op, limit, **params)

    monkeypatch.setattr(workers.Worker, "job", meanwhile)
    receive.place_arrived(server, link_id)
    row = _files(server, link_id)["F1"]
    assert (row.fileName, row.contentType) == ("newer", None)

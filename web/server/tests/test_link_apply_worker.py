"""A linked copy's inbox applied by its release's worker (requirements S11.9.5.3, S11.10.1,
S11.10.4): this server stages each change as it came and hands them over a change a job, in
order; the inbox waits while no worker can run, a change the worker refuses is set aside and
told to its source, everything asked for once and no more, and a worker that keeps stopping on
a change has it set aside after its third stop. The files staged are typed and checked by the
worker, which this server never opens."""

import hashlib
import json

import kept_words as kept
import pytest
from copyview import copy_engine
from sqlalchemy import select
from test_changes_apply import ITEM, _applied, _items, _link, locked  # noqa: F401
from test_copies import setup  # noqa: F401
from test_sealed import signed_change

from moolakata import alerts, clock, settings
from moolakata import words as msg
from moolakata.ids import SYSTEM
from moolakata.links import changes, copies, copydb, keys, manage, receive, sealed, workers
from moolakata.links import copy as lcopy
from moolakata.store.entities.links import Link, LinkFile


def _set(server, link_id, **values) -> None:
    with server.db.tx(unscoped="test") as s:
        row = s.get(Link, link_id)
        for k, v in values.items():
            kept.assign(row, k, v)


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
    assert _link(server, link_id).refusalCode is None, "waiting is no failure"
    _set(server, link_id, peerVersion=server.version, peerBuild=server.build)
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
    # fault: the inbox waits for the next try, and nothing is set aside or counted.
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
    link = _link(server, link_id)
    assert link.refusalCode is None and link.applyDeaths == 0
    answers.clear()
    assert changes.apply(server, link_id) == 1


def test_each_change_is_handed_over_alone_by_its_staged_name(server, locked, monkeypatch):  # noqa: F811
    # S11.9.5.3: a change a job, in order, by its name in the hand-off inbox, with the files
    # staged so far; the worker opens it there, and this server opens none of it.
    link_id, peer, open_copy = locked
    for seq in (1, 2, 3):
        item = {**ITEM, "id": f"Acct_{seq}"}
        changes.enqueue(server, link_id, signed_change(peer, seq, server, link_id, items=[item]))
    open_copy()
    sent = _jobs(monkeypatch)
    assert changes.apply(server, link_id) == 3
    applies = [p for op, p, _ in sent if op == "apply"]
    assert [p["change"] for p in applies] == [f"{n:010d}.mkc" for n in (1, 2, 3)]
    assert all(p["files"] == {} for p in applies)
    assert _items(server, link_id) == ["Acct_1", "Acct_2", "Acct_3"]


# --- what the worker refuses ---------------------------------------------------------------------


def test_a_change_refused_is_set_aside_with_those_after_it_and_everything_asked_once(
    server,
    locked,  # noqa: F811
):
    # S11.9.5.3: the worker refuses a change that doesn't follow; it and those after it go to
    # this server's own folder, the link shows refusing with the worker's reason, naming the
    # change, and everything is asked for once; the source is yet to be told.
    link_id, peer, open_copy = locked
    _set(server, link_id, peerVersion="1.6.0")
    for seq in (3, 4):
        changes.enqueue(server, link_id, signed_change(peer, seq, server, link_id, items=[ITEM]))
    _set(server, link_id, peerVersion=server.version, peerBuild=server.build)
    open_copy()
    with pytest.raises(changes.ChangeError):
        changes.apply(server, link_id)
    link = _link(server, link_id)
    assert kept.text_of(link, "refusal") == msg.text(
        "change-order-invalid", {"seq": "3", "done": "0"}
    )
    assert link.needsFull and link.refusedRelease == server.version
    assert not link.refusedStuck and not link.refusedTold
    aside = lcopy.server_folder(server.config.data_dir, link_id, "aside")
    assert sorted(p.name for p in aside.iterdir()) == ["0000000001.mkc", "0000000002.mkc"]
    assert changes.waiting(server.config.data_dir, link_id) == []


def _refused_once(server, link_id, peer, open_copy) -> None:
    """A change the copy refused, and everything asked for."""
    open_copy()
    changes.enqueue(server, link_id, signed_change(peer, 3, server, link_id, items=[ITEM]))
    assert _link(server, link_id).needsFull


def test_what_comes_of_the_ask_refused_too_asks_nothing_more(server, locked):  # noqa: F811
    # S11.9.5.3, the no-loop rule: a full change refused after the copy asked for everything
    # leaves the link refusing, the copy as last applied, and asks for nothing more.
    link_id, peer, open_copy = locked
    _refused_once(server, link_id, peer, open_copy)
    unshaped = [{"itemId": "Acct_1", "viewer": ""}]  # a document with no path
    changes.enqueue(
        server,
        link_id,
        signed_change(peer, 4, server, link_id, items=[ITEM], docs=unshaped, full=True),
    )
    link = _link(server, link_id)
    assert link.refusedStuck and not link.needsFull
    assert kept.text_of(link, "refusal") == msg.text("change-shape-invalid", {"seq": "4"})
    assert _items(server, link_id) == []


def test_a_stuck_copy_asks_again_only_for_a_new_change_after_it_told_its_source(
    server,
    locked,  # noqa: F811
):
    # S11.9.5.3: while stuck, a change from the source is staged nothing of; once the source
    # has been told of the refusal, its next change asks for everything once more.
    link_id, peer, _ = locked
    _set(server, link_id, refusedRelease=server.version, refusedStuck=True, gotUpTo=4)
    change = signed_change(peer, 5, server, link_id, items=[ITEM])
    receive.take(server, link_id, change)
    link = _link(server, link_id)
    assert link.refusedStuck and not link.needsFull, "not told yet: nothing asked"
    assert changes.waiting(server.config.data_dir, link_id) == [], "nothing staged"
    _set(server, link_id, refusedTold=True)
    receive.take(server, link_id, signed_change(peer, 6, server, link_id, items=[ITEM]))
    link = _link(server, link_id)
    assert link.needsFull and not link.refusedStuck
    assert link.refusedRelease == server.version, "one more refusal sticks again"
    assert changes.waiting(server.config.data_dir, link_id) == []


def test_a_stuck_copy_asks_again_when_its_source_runs_another_release(server, locked):  # noqa: F811
    # S11.9.5.3: a source on another release than the one refused may send what the copy
    # can apply: everything is asked for once more.
    link_id, _, _ = locked
    _set(server, link_id, refusedRelease="1.6.0", refusedStuck=True, peerVersion="1.6.0")
    with server.db.tx(unscoped="test") as s:
        link = s.get(Link, link_id)
        manage.released(link)
        assert link.refusedStuck, "the same release: nothing asked"
        link.peerVersion = "1.7.0"
        manage.released(link)
        assert link.needsFull and not link.refusedStuck and link.refusedRelease == "1.7.0"


def test_pull_now_on_a_stuck_copy_asks_again(server, locked):  # noqa: F811
    # S11.9.5.3, S11.7: Pull now asks for everything once more; on a copy not stuck it asks
    # nothing it wouldn't.
    link_id, _, _ = locked
    manage.again(server, link_id)
    assert not _link(server, link_id).needsFull
    _set(server, link_id, refusedRelease=server.version, refusedStuck=True)
    manage.again(server, link_id)
    link = _link(server, link_id)
    assert link.needsFull and not link.refusedStuck


def test_a_change_applied_ends_the_refusal(server, locked):  # noqa: F811
    # S11.9.5.3: once the copy applies a change, the refusal it made of an earlier one is over.
    link_id, peer, open_copy = locked
    _refused_once(server, link_id, peer, open_copy)
    changes.enqueue(
        server, link_id, signed_change(peer, 5, server, link_id, items=[ITEM], full=True)
    )
    link = _link(server, link_id)
    assert link.refusalCode is None and link.refusedRelease is None
    assert not link.refusedStuck and not link.refusedTold
    assert _items(server, link_id) == ["Acct_1"]


def test_a_change_taken_while_everything_is_asked_for_is_not_staged(server, locked):  # noqa: F811
    # S11.9.5.3: a change that isn't everything can't follow a copy that asked for everything:
    # its registry is kept, nothing of it staged.
    link_id, peer, _ = locked
    _set(server, link_id, needsFull=True, gotUpTo=4)
    receive.take(server, link_id, signed_change(peer, 5, server, link_id, items=[ITEM]))
    assert changes.waiting(server.config.data_dir, link_id) == []
    receive.take(server, link_id, signed_change(peer, 6, server, link_id, items=[ITEM], full=True))
    assert len(changes.waiting(server.config.data_dir, link_id)) == 1


def test_a_worker_that_dies_on_a_change_three_times_has_it_set_aside(server, locked, monkeypatch):  # noqa: F811
    # S11.9.5.3: a worker that stops mid-apply (a crash, its memory, its time) leaves the
    # change waiting, tried again at the next exchange; at its third stop on the same change it
    # is set aside as one it can't apply.
    link_id, peer, open_copy = locked
    changes.enqueue(server, link_id, signed_change(peer, 1, server, link_id, items=[ITEM]))
    open_copy()
    _jobs(
        monkeypatch,
        lambda op, p: {"error": "the worker stopped", "died": True} if op == "apply" else None,
    )
    for n in (1, 2):
        assert changes.apply(server, link_id) == 0
        link = _link(server, link_id)
        assert (link.applyDying, link.applyDeaths) == ("0000000001.mkc", n)
        assert link.refusalCode is None
        assert len(changes.waiting(server.config.data_dir, link_id)) == 1
    with pytest.raises(changes.ChangeError) as e:
        changes.apply(server, link_id)
    assert (e.value.code, e.value.values) == ("change-worker-stopped", {"deaths": 3})
    link = _link(server, link_id)
    assert (
        kept.text_of(link, "refusal") == str(e.value) and link.needsFull and link.applyDeaths == 0
    )
    assert changes.waiting(server.config.data_dir, link_id) == []


def test_a_worker_that_dies_on_another_change_counts_it_from_one(server, locked, monkeypatch):  # noqa: F811
    # S11.9.5.3: the stops are counted on one change; one that applies starts the count again.
    link_id, peer, open_copy = locked
    changes.enqueue(server, link_id, signed_change(peer, 1, server, link_id, items=[ITEM]))
    open_copy()
    _set(server, link_id, applyDying="0000000009.mkc", applyDeaths=2)
    dying = {"apply": {"error": "the worker stopped", "died": True}}
    _jobs(monkeypatch, lambda op, p: dying.get(op))
    changes.apply(server, link_id)
    assert _link(server, link_id).applyDeaths == 1
    dying.clear()
    assert changes.apply(server, link_id) == 1
    link = _link(server, link_id)
    assert (link.applyDying, link.applyDeaths) == (None, 0)


def test_a_worker_answer_in_no_shape_leaves_the_inbox_waiting(server, locked, monkeypatch):  # noqa: F811
    # S11.9.5.3: an answer that is neither applied, refused nor a stop, or names another
    # change, is no reason to set anything aside: the inbox waits for the next try.
    link_id, peer, open_copy = locked
    changes.enqueue(server, link_id, signed_change(peer, 1, server, link_id, items=[ITEM]))
    open_copy()
    for answer in ({"applied": "0000000002.mkc"}, {"refused": "x", "why": "no"}, {"ok": True}):
        _jobs(monkeypatch, lambda op, p, a=answer: a if op == "apply" else None)
        assert changes.apply(server, link_id) == 0
        assert len(changes.waiting(server.config.data_dir, link_id)) == 1
        assert _link(server, link_id).refusalCode is None


# --- telling the source -------------------------------------------------------------------------


def test_a_refusal_is_told_at_the_next_exchange_this_side_makes(server, locked, monkeypatch):  # noqa: F811
    # S11.9.5.3, link-protocol.md §4.3.5: the source is told with `deliver {refused}`, after
    # this side's own change, at every exchange while the refusal stands; told, it is marked so.
    link_id, _, _ = locked
    _set(server, link_id, refusedRelease=server.version, refusal="Change 3 does not follow.")
    sent = []

    def call(srv, lid, path, data=None):
        sent.append((path, data))
        if path == "/link/v1/exchange":
            return {"state": "active", "have": 0}
        return {}

    monkeypatch.setattr(manage, "call", call)
    monkeypatch.setattr(manage, "_rest_of_exchange", lambda srv, lid, out: None)
    manage._exchange(server, link_id)
    assert sent[-1] == ("/link/v1/deliver", {"refused": {"message": "Change 3 does not follow."}})
    link = _link(server, link_id)
    assert link.refusedTold and kept.text_of(link, "refusal") == "Change 3 does not follow.", (
        "it stands"
    )


def test_a_refusal_is_told_in_the_answer_to_the_sources_exchange(server, locked):  # noqa: F811
    # link-protocol.md §4.3.5: when the source calls, the answer to its exchange carries it.
    link_id, _, _ = locked
    _set(server, link_id, refusedRelease=server.version, refusal="Change 3 does not follow.")
    with server.db.read(unscoped="test") as s:
        link = s.get(Link, link_id)
    out = manage.answer_exchange(server, link, {"have": 0}, server.version)
    assert out["refused"] == {"message": "Change 3 does not follow."}
    assert _link(server, link_id).refusedTold
    _set(server, link_id, refusedRelease=None, refusal=None)
    assert "refused" not in manage.answer_exchange(server, link, {"have": 0}, server.version)


def test_the_source_shows_refused_by_once_its_own_change_is_taken(server, locked):  # noqa: F811
    # S11.7: the word comes after this side's own change was taken, so it isn't undone by it.
    link_id, _, _ = locked
    manage.told_refused(server, link_id, {"message": "<b>Change 3</b> does not follow."})
    assert _link(server, link_id).peerRefusal == "Change 3 does not follow."
    manage.told_refused(server, link_id, None)
    assert _link(server, link_id).peerRefusal == "Change 3 does not follow."


def test_a_worker_refusal_stands_through_an_exchange_that_takes_everything(server, locked):  # noqa: F811
    # S11.9.5.3: an exchange's own refusals clear at the next good exchange; the worker's
    # stands until a change is applied.
    with server.db.tx(unscoped="test") as s:
        link = s.get(Link, locked[0])
        kept.put(link, "refusal", "worker")
        link.refusedRelease = "1.6.0"
        manage.unrefused(link)
        assert kept.text_of(link, "refusal") == "worker"
        link.refusedRelease = None
        manage.unrefused(link)
        assert link.refusalCode is None


# --- the inbox at its cap ------------------------------------------------------------------------


def _full(server, link_id) -> None:
    inbox = lcopy.private(server.config.data_dir, link_id, "handoff", "inbox")
    for n in range(workers.MAX_CHANGES):
        (inbox / f"{n:010d}.mkc").write_bytes(b"")


def test_an_inbox_full_names_each_step_still_missing(server, setup):  # noqa: F811
    # S11.9.5.4, S11.9.5.5, S12.10.6: at the cap, the sync state names both steps missing,
    # locked and no worker for the release, and each drops once it is done.
    link_id, admin, jane, _ = setup
    words = " ".join(admin.post(f"/ui/api/settings/links/{link_id}/copy-key").json()["words"])
    _set(server, link_id, peerVersion="1.6.0", peerBuild="b" * 64, needsFull=False)
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "linkDownloads", False, SYSTEM)
    server.copies.release(link_id)
    with server.db.read(unscoped="test") as s:
        assert workers.blocked(server, s.get(Link, link_id)) is None, "below the cap: everything"
    _full(server, link_id)
    with server.db.read(unscoped="test") as s:
        why = workers.blocked(server, s.get(Link, link_id))
        step = workers.release(server, s.get(Link, link_id)).step()
    assert step.code == "notice.step-downloads-off"
    off = msg.entry(step.code, **step.values)
    both = {"locked": "yes", "missing": "yes", "step": [off]}
    assert (why.code, why.values) == ("notice.inbox-full", both)
    copy = admin.get("/ui/api/settings/links").json()["links"][0]["linkedCopy"]
    assert copy["inboxFull"] == msg.text("notice.inbox-full", both)
    r = jane.post(f"/ui/api/linked/{link_id}/unlock", json={"words": words})
    assert r.status_code == 200, r.text
    release = msg.text("notice.inbox-full", {**both, "locked": "no"})
    assert jane.get(f"/ui/api/linked/{link_id}").json()["inboxFull"] == release
    assert len(changes.waiting(server.config.data_dir, link_id)) == workers.MAX_CHANGES
    server.copies.release(link_id)
    _set(server, link_id, peerVersion=server.version, peerBuild=server.build)
    copy = admin.get("/ui/api/settings/links").json()["links"][0]["linkedCopy"]
    unlock = {"locked": "yes", "missing": "no", "step": []}
    assert copy["inboxFull"] == msg.text("notice.inbox-full", unlock)


def test_an_unlocked_inbox_full_with_its_release_ready_says_its_worker_couldnt_apply_it(
    server,
    locked,  # noqa: F811
    monkeypatch,
):
    # S11.9.5.4: unlocked, its release ready, yet still at its cap: its worker couldn't apply
    # it, and the copy takes no more data until it does.
    link_id, _, open_copy = locked
    _full(server, link_id)
    _jobs(monkeypatch, lambda op, p: {"error": workers.NOT_STARTED} if op == "apply" else None)
    open_copy()
    with server.db.read(unscoped="test") as s:
        why = workers.blocked(server, s.get(Link, link_id))
    assert (why.code, why.values) == (
        "notice.inbox-full",
        {"locked": "no", "missing": "no", "step": []},
    )


def test_a_full_inbox_without_a_worker_asks_for_the_registry_alone(server, setup, monkeypatch):  # noqa: F811
    # link-protocol.md §4.3.2: the exchange of a copy that can't take data sends registryOnly.
    link_id, admin, _, _ = setup
    admin.post(f"/ui/api/settings/links/{link_id}/copy-key")
    _set(server, link_id, peerVersion="1.6.0")
    sent = {}

    def call(srv, lid, path, body, **kw):
        sent[path] = body
        raise manage.LinkError("unreachable", said="no answer")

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
    _set(server, link_id, peerVersion="1.6.0", peerBuild="b" * 64)
    changes.enqueue(server, link_id, signed_change(peer, 1, server, link_id, items=[ITEM]))
    done = []
    monkeypatch.setattr(catalog, "fetch_soon", lambda srv, v, d=None, *a: done.append(d) or True)
    with server.db.read(unscoped="test") as s:
        assert workers.ahead(server, s.get(Link, link_id)) is True
    # As if installed: it runs here.
    _set(server, link_id, peerVersion=server.version, peerBuild=server.build)
    done[0]()
    assert _items(server, link_id) == ["Acct_1"]


# --- the files, staged here and opened by the worker ----------------------------------------------


def _way(server, link_id) -> str:
    with server.db.read(unscoped="test") as s:
        return workers.way_of(server, s.get(Link, link_id))


def _blob(server, link_id, fid: str, data: bytes, sha: str | None = None) -> str:
    """A file staged as a fetch stages it: sealed by its source to the copy, under the name
    its id gives in the hand-off, its record arrived."""
    with server.db.read(unscoped="test") as s:
        public = keys.unb64(s.get(Link, link_id).copyPublicKey)
    sha = sha or hashlib.sha256(data).hexdigest()
    name = sealed.staged_name(fid)
    path = lcopy.private(server.config.data_dir, link_id, "handoff", "files") / name
    # Sealed as its source seals it, `sha` its content's hash even when it is not (a stand-in
    # for a file changed since): `seal_file` itself refuses to seal other bytes.
    way = _way(server, link_id)
    seed = sealed.seed_of(b"s" * 32, public, way, fid, sha)
    sealed.write(path, sealed.seal(public, sealed.FILE, way, fid, [data], seed))
    with server.db.tx(unscoped="test") as s:
        row = s.scalars(
            select(LinkFile).where(LinkFile.linkId == link_id, LinkFile.fileId == fid)
        ).first() or LinkFile(linkId=link_id, fileId=fid)
        row.missedAt, row.name = None, f"{fid}.png"
        s.add(row)
    return name


def _copy_files(server, link_id) -> dict:
    with copy_engine(server, link_id).connect() as conn:
        return {r.id: (r.fileName, r.contentType) for r in conn.execute(select(copydb.File))}


PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40


def test_a_file_staged_with_its_change_is_typed_by_the_worker_from_its_bytes(server, locked):  # noqa: F811
    # S11.9.6.5: the worker opens the staged blob, checks it against the hash its change
    # signed, and types it from its first bytes; one that doesn't match is not arrived.
    link_id, peer, open_copy = locked
    good = _blob(server, link_id, "F1", PNG)
    _blob(server, link_id, "F2", PNG, sha="0" * 64)
    files = [
        {"id": "F1", "itemId": "Acct_1", "sha256": hashlib.sha256(PNG).hexdigest(), "length": 48},
        {"id": "F2", "itemId": "Acct_1", "sha256": "1" * 64, "length": 48},
        {"id": "F3", "itemId": "Acct_1", "sha256": "2" * 64, "length": 1},
    ]
    open_copy()
    changes.enqueue(
        server, link_id, signed_change(peer, 1, server, link_id, items=[ITEM], files=files)
    )
    got = _copy_files(server, link_id)
    assert got["F1"] == (good, "image/png")
    assert got["F2"][0] == "" and got["F3"][0] == "", "not as signed, and not staged"


def test_a_file_staged_after_its_change_is_placed_and_a_bad_one_fetched_again(server, locked):  # noqa: F811
    # S11.9.5.2: a file that arrives after its change is placed by the worker once staged;
    # one that doesn't open as its change signed it is dropped here and fetched again.
    link_id, peer, open_copy = locked
    sha = hashlib.sha256(PNG).hexdigest()
    files = [
        {"id": "F1", "itemId": "Acct_1", "sha256": sha, "length": 48},
        {"id": "F2", "itemId": "Acct_1", "sha256": sha, "length": 48},
    ]
    open_copy()
    changes.enqueue(
        server, link_id, signed_change(peer, 1, server, link_id, items=[ITEM], files=files)
    )
    assert _copy_files(server, link_id) == {"F1": ("", "application/octet-stream")} | {
        "F2": ("", "application/octet-stream")
    }
    good = _blob(server, link_id, "F1", PNG)
    bad = _blob(server, link_id, "F2", b"other bytes")
    receive.place_arrived(server, link_id)
    assert _copy_files(server, link_id)["F1"] == (good, "image/png")
    assert _copy_files(server, link_id)["F2"][0] == ""
    row = _files(server, link_id)["F2"]
    assert row.tries == 1 and row.missedAt is not None
    assert kept.text_of(row, "error") == "File F2 is not the file its change signed."
    assert not (lcopy.handoff(server.config.data_dir, link_id, "files") / bad).exists()


def test_a_file_whose_blob_is_dropped_is_not_arrived_in_the_copy_again(server, locked):  # noqa: F811
    # S11.9.5.2: the copy holds a file only while its blob is staged.
    link_id, peer, open_copy = locked
    sha = hashlib.sha256(PNG).hexdigest()
    _blob(server, link_id, "F1", PNG)
    open_copy()
    files = [{"id": "F1", "itemId": "Acct_1", "sha256": sha, "length": 48}]
    changes.enqueue(
        server, link_id, signed_change(peer, 1, server, link_id, items=[ITEM], files=files)
    )
    assert _copy_files(server, link_id)["F1"][1] == "image/png"
    _not_arrived(server, link_id, "F1")
    receive.place_arrived(server, link_id)
    assert _copy_files(server, link_id)["F1"][0] == ""


def _not_arrived(server, link_id, fid) -> None:
    with server.db.tx(unscoped="test") as s:
        s.scalars(
            select(LinkFile).where(LinkFile.linkId == link_id, LinkFile.fileId == fid)
        ).one().missedAt = clock.now()


def test_nothing_is_placed_while_the_copy_is_locked_or_its_release_cant_run(
    server,
    locked,  # noqa: F811
    monkeypatch,
):
    link_id, _, open_copy = locked
    sent = _jobs(monkeypatch)
    receive.place_arrived(server, link_id)
    _set(server, link_id, peerVersion="1.6.0")
    open_copy()
    receive.place_arrived(server, link_id)
    assert [op for op, _, _ in sent] == []


def test_a_place_the_worker_cannot_do_leaves_every_record_as_it_is(server, locked, monkeypatch):  # noqa: F811
    link_id, _, open_copy = locked
    _blob(server, link_id, "F1", PNG)
    open_copy()
    _jobs(monkeypatch, lambda op, p: {"error": "the worker stopped"} if op == "place" else None)
    receive.place_arrived(server, link_id)
    assert _files(server, link_id)["F1"].missedAt is None


def test_resetting_the_copy_forgets_its_files_and_its_refusal(server, locked):  # noqa: F811
    # S11.9.8: the copy's folder goes, its files with it: none is kept or asked for again; a
    # refusal it made of its source and its worker's stops go with it.
    link_id, _, _ = locked
    with server.db.tx(unscoped="test") as s:
        s.add(LinkFile(linkId=link_id, fileId="F1", missedAt=clock.now()))
    _set(
        server, link_id, refusal="no", refusedRelease="1.6.0", refusedStuck=True,
        refusedTold=True, applyDying="0000000001.mkc", applyDeaths=2,
    )  # fmt: skip
    with server.db.read(unscoped="test") as s:
        by = s.get(Link, link_id).createdById
    copies.reset(server, link_id, by)
    assert _files(server, link_id) == {}
    link = _link(server, link_id)
    assert (link.refusalCode, link.refusedRelease, link.refusedStuck, link.refusedTold) == (
        None, None, False, False,
    )  # fmt: skip
    assert (link.applyDying, link.applyDeaths) == (None, 0)
    assert not lcopy.folder(server.config.data_dir, link_id).exists()


def test_what_waits_applied_reports_a_change_refused_and_applies_nothing(
    server,
    locked,  # noqa: F811
):
    # S11.9.5.3: a release now able to run applies what waited; a change refused is set aside
    # and reported on the link, as an unlock's is, and nothing is applied.
    link_id, peer, open_copy = locked
    _set(server, link_id, peerVersion="1.6.0")
    changes.enqueue(server, link_id, signed_change(peer, 0, server, link_id, items=[ITEM]))
    _set(server, link_id, peerVersion=server.version, peerBuild=server.build)
    open_copy()
    assert changes.apply_waiting(server, link_id) == 0
    assert kept.text_of(_link(server, link_id), "refusal") == msg.text(
        "change-order-invalid", {"seq": "0", "done": "0"}
    )
    assert _items(server, link_id) == [] and _applied(server, link_id) == []


def test_a_copy_started_over_loses_its_workers_folder_and_waiting_changes_alone(server, locked):  # noqa: F811
    # S11.10.1, S11.9.11: a copy its worker refuses as a later release's starts over: its
    # worker's folder deleted whole and made again, the changes waiting with it, its worker
    # stopped to start again without the old folder; its staged files stay, and everything is
    # asked for.
    link_id, peer, open_copy = locked
    open_copy()
    changes.enqueue(server, link_id, signed_change(peer, 1, server, link_id, items=[ITEM]))
    _set(server, link_id, peerVersion="1.6.0")
    changes.enqueue(server, link_id, signed_change(peer, 2, server, link_id, items=[ITEM]))
    own = lcopy.worker_folder(server.config.data_dir, link_id)
    (own / "cache").mkdir()
    blob = _blob(server, link_id, "F1", PNG)
    assert workers.workers(server).by_release
    workers.start_over(server, link_id)
    assert own.is_dir() and list(own.iterdir()) == []
    assert changes.waiting(server.config.data_dir, link_id) == []
    assert (lcopy.handoff(server.config.data_dir, link_id, "files") / blob).exists()
    assert workers.workers(server).by_release == {}
    assert _link(server, link_id).needsFull


def test_a_workers_folder_past_its_size_is_alerted_to_admins(server, locked, monkeypatch):  # noqa: F811
    # S11.7.3: this server measures each copy's worker folder, never reading it, and alerts
    # admins once it passes WORKER_ALERT_BYTES.

    link_id, _, _ = locked
    own = lcopy.private(server.config.data_dir, link_id, "worker")
    (own / "big").write_bytes(b"x" * 10)
    monkeypatch.setattr(workers, "WORKER_ALERT_BYTES", 11)
    kinds = {a.kind for a in alerts.evaluate(server) if not a.resolvedAt}
    assert "link-worker-large" not in kinds
    monkeypatch.setattr(workers, "WORKER_ALERT_BYTES", 10)
    got = [a for a in alerts.evaluate(server) if a.kind == "link-worker-large"]
    assert [(a.titleCode, json.loads(a.titleValues)) for a in got] == [
        (
            "alert.link-worker-title",
            {"name": [msg.entry("entry.name", name="doe-parents")], "gb": 10 / 1024**3},
        )
    ]

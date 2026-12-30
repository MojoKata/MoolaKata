"""What a background task or a second call can do in the middle of an operation that writes
files or rows in more than one step (requirements S17.5.10). Each pair runs the competing work
at a named checkpoint (moolakata/checkpoints.py) inside the operation, so the race happens every
run, never by luck. The inventory names every task the server runs and the operations it
shares data with outside one transaction: a task added without its row fails here."""

import os
import threading
import time

import pytest
from conftest import make_user, sign_in
from test_links import _shared_document, admins, links_of, pair  # noqa: F401

from moolakata import checkpoints
from moolakata.documents import retention
from moolakata.links import copies, copy
from moolakata.links import manage as link_manage

# Every background task (S13.4), what it touches, and the operations it could race outside one
# transaction, each with its test below; "" where it works in single transactions only.
INVENTORY = {
    "backups": "the database by SQLite's backup, consistent on its own: none",
    "pruning": "sessions, one-time tokens and lapsed sign-ups' hashes, in one transaction: none",
    "certificate": "the self-signed pair's files, each written whole and renamed: none",
    "prices": "price rows, in transactions: none",
    "quotes": "quote rows, in one transaction; a watch changed meanwhile is the next run's: none",
    "mail": "the mail folder's files, its own: none",
    "options": "expiries, in transactions: none",
    "bitcoin": "wallet rows, in transactions: none",
    "links": (
        "pulls: test_the_hourly_pull_and_pull_now_on_one_link, "
        "test_two_servers_pulling_each_other_at_once"
    ),
    "linked-copies": (
        "copies' documents folders: test_the_sweep_during_a_pull, "
        "test_the_sweep_during_an_unlocks_apply, test_the_sweep_while_a_document_is_delivered"
    ),
    "alerts": "alert rows, in transactions: none",
    "host-events": "the host's events, read: none",
    "alert-summaries": "emails queued, in transactions: none",
    "courier": "the Courier row and its credentials, each write one transaction: none",
}
# And what admins start by hand on the same data: the main documents folder.
BY_HAND = {
    "Settings › Storage › Remove orphans": "test_remove_orphans_during_an_upload",
    "Settings › Storage › Prune": "test_a_prune_while_an_upload_reuses_the_file",
}


def test_every_task_is_in_the_inventory(server):
    from moolakata import runtime

    runtime.register_tasks(server)
    assert set(server.tasks._tasks) == set(INVENTORY)


def at(monkeypatch, name, fn):
    """Run `fn` at the named checkpoint, once."""
    done = []

    def hook():
        if not done:
            done.append(True)
            fn()

    monkeypatch.setitem(checkpoints.HOOKS, name, hook)
    return done


def age(folder):
    """Every file in it an hour old: past the sweep's grace, so only the rule keeps it."""
    hour_ago = time.time() - 3600
    for f in folder.iterdir():
        os.utime(f, (hour_ago, hour_ago))


def documents_of(srv, link_id):
    """The copy's staged files, in its hand-off."""
    return copy.handoff(srv.config.data_dir, link_id, "files")


def incoming_of(srv, link_id):
    """The files a peer delivered, waiting in this server's own folder for their change."""
    return copy.private(srv.config.data_dir, link_id, "server", "incoming")


def opened(bart, b_id, image):
    files = bart.get(f"/ui/api/linked/{b_id}/files").json()["items"]
    assert files and all(f["arrived"] for f in files)
    got = [bart.get(f"/ui/api/linked/{b_id}/files/{f['id']}").content for f in files]
    assert image in got


def shared_account(src, c_src, c_dst):
    """Jane on `src` shares an account, its documents included, with Bart on the other
    server, whose copy has its access key; nothing pulled yet. Returns Jane, the words, the
    other side's link id and the account's id."""
    from edits import make, share
    from linkpair import linked

    make_user(src, "jane")
    jane = sign_in(src, "jane")
    src_id, dst_id = linked(c_src, c_dst)
    acct = make(jane, "Acct", name="Checking", type="checking").json()
    bart = next(u for u in links_of(c_src)["links"][0]["users"] if u["username"] == "bart")
    words = c_dst.post(f"/ui/api/settings/links/{dst_id}/copy-key").json()["words"]
    share(jane, "account", acct["id"], users={bart["id"]: "read"}, receipts={src_id: True})
    return jane, " ".join(words), dst_id, acct["id"]


def add_document(jane, acct_id: str, payee: str = "Blue Bottle") -> bytes:
    """A transaction on the account with a document of its own; the document's bytes."""
    from edits import attach, saved
    from test_accounts import add
    from test_documents import png

    t = add(jane, acct_id, amount="-12.50", payee=payee)
    image = png((len(payee) * 7 % 256, 90, 160))  # its own bytes, so never one already kept
    rid = jane.post(
        "/ui/api/documents", files={"file": ("r.png", image, "application/octet-stream")}
    ).json()["id"]
    saved(attach(jane, rid, t["id"]))
    return image


# ---------- a linked copy's documents


def test_the_sweep_during_an_unlocks_apply(admins, monkeypatch):  # noqa: F811
    """A file pulled while the copy was locked is named by its record here from the pull on:
    the sweep, run as the unlock's apply begins, keeps it."""
    a, b, ca, cb, _ = admins
    make_user(b, "bart")
    _jane, words, b_id, image = _shared_document(a, ca, cb)
    cb.post(f"/ui/api/settings/links/{b_id}/pull")  # waits in the inbox: the copy is locked
    age(documents_of(b, b_id))
    swept = []
    ran = at(monkeypatch, "apply.opened", lambda: swept.append(copies.orphans(b, b_id)))
    bart = sign_in(b, "bart")
    assert bart.post(f"/ui/api/linked/{b_id}/unlock", json={"words": " ".join(words)}).is_success
    assert ran and swept == [0], "the store was busy: nothing went"
    opened(bart, b_id, image)


def test_the_sweep_during_a_pull(admins, monkeypatch):  # noqa: F811
    """A pull's fetched files are moved in before their records name them: the sweep, run as
    each arrives, keeps them."""
    a, b, ca, cb, _ = admins
    make_user(b, "bart")
    jane, words, b_id, acct = shared_account(a, ca, cb)
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    bart = sign_in(b, "bart")
    assert bart.post(f"/ui/api/linked/{b_id}/unlock", json={"words": words}).is_success
    image = add_document(jane, acct)
    swept = []

    def sweep():
        age(documents_of(b, b_id))
        swept.append(copies.orphans(b, b_id))

    ran = at(monkeypatch, "file.fetched", sweep)
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    assert ran and swept == [0], "the store was busy: nothing went"
    opened(bart, b_id, image)


def test_the_sweep_while_a_document_is_delivered(admins, monkeypatch):  # noqa: F811
    """A document the peer delivers with its change is kept, then named for the change that
    follows it: the sweep between the two keeps it."""
    a, b, ca, cb, _ = admins
    make_user(a, "bart")
    # B's Jane shares with A's Bart, and B makes the exchange, so B delivers to A.
    jane, words, a_id, acct = shared_account(b, cb, ca)
    b_id = links_of(cb)["links"][0]["id"]
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    bart = sign_in(a, "bart")
    assert bart.post(f"/ui/api/linked/{a_id}/unlock", json={"words": words}).is_success
    image = add_document(jane, acct)
    swept = []

    def sweep():
        age(documents_of(a, a_id))
        age(incoming_of(a, a_id))
        swept.append(copies.orphans(a, a_id))

    ran = at(monkeypatch, "deliver.kept", sweep)
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    assert ran and swept == [0]
    opened(bart, a_id, image)


def test_a_document_whose_file_is_gone_by_the_unlock_is_asked_for_again(admins):  # noqa: F811
    """Whatever took the file, it is one not yet arrived, and the next exchange fetches it,
    never a record naming a missing file."""
    a, b, ca, cb, _ = admins
    make_user(b, "bart")
    _jane, words, b_id, image = _shared_document(a, ca, cb)
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    for f in documents_of(b, b_id).iterdir():
        f.unlink()
    bart = sign_in(b, "bart")
    assert bart.post(f"/ui/api/linked/{b_id}/unlock", json={"words": " ".join(words)}).is_success
    (f,) = bart.get(f"/ui/api/linked/{b_id}/files").json()["items"]
    assert f["arrived"] is False
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    opened(bart, b_id, image)


# ---------- the main documents folder


def test_remove_orphans_during_an_upload(server, monkeypatch):
    """An upload writes its file before its row is committed (the thumbnail drawn between):
    Remove orphans then keeps it, and removes an old file no row names."""
    from conftest import new_client

    make_user(server, "jane")
    jane = sign_in(server, "jane")
    folder = server.config.documents_dir
    folder.mkdir(parents=True, exist_ok=True)
    leftover = folder / ("0" * 32 + ".mkr")
    leftover.write_bytes(b"left by a restore")
    removed = []

    def remove():
        # Read only: the upload holds the write lock today; the rule, not the lock,
        # is what keeps its file once the thumbnail is drawn outside it.
        age(folder)
        with server.db.read(unscoped="test") as s:
            removed.append(retention.remove_orphans(server, s))

    ran = at(monkeypatch, "document.written", remove)
    from test_documents import png

    image = png()
    r = jane.post("/ui/api/documents", files={"file": ("r.png", image, "application/octet-stream")})
    assert r.status_code == 201, r.text
    assert ran and removed[0][0] == 1, "the leftover went, the upload's file stayed"
    assert not leftover.exists()
    got = jane.get(f"/ui/api/documents/{r.json()['id']}/file")
    assert got.status_code == 200 and got.content == image
    assert new_client  # the upload went through the app, as a browser's does


def test_a_prune_while_an_upload_reuses_the_file(server, monkeypatch):
    """John uploads the bytes of Jane's document as it is pruned: the file John's document reuses
    stays, though Jane's no longer needs it."""
    from test_documents import png

    from moolakata.store.entities.documents import Document

    make_user(server, "jane")
    make_user(server, "john")
    jane, john = sign_in(server, "jane"), sign_in(server, "john")
    image = png()
    first = jane.post(
        "/ui/api/documents", files={"file": ("r.png", image, "application/octet-stream")}
    )
    freed = []
    with server.db.read(unscoped="test") as s:
        name = f"{s.get(Document, first.json()['id']).fileId}.mkr"

    def prune():
        # What remove_pruned does with the file once no live document needs it (S14.10.5).
        freed.append(server.files.of(server.config.documents_dir).remove(name))

    ran = at(monkeypatch, "document.reused", prune)
    second = john.post(
        "/ui/api/documents", files={"file": ("r.png", image, "application/octet-stream")}
    )
    assert second.status_code == 201, second.text
    assert ran and freed == [0], "held for John's document"
    got = john.get(f"/ui/api/documents/{second.json()['id']}/file")
    assert got.status_code == 200 and got.content == image


# ---------- two pulls of one link


def test_the_hourly_pull_and_pull_now_on_one_link(admins, monkeypatch):  # noqa: F811
    """The hourly task's pull and an admin's Pull now on the same link at once. The second, started
    while the first is between its call and its rows, waits its turn: the link comes out as two
    pulls in a row leave it, nothing asked for again in full."""
    from moolakata.store.entities.links import Link

    a, b, ca, cb, _ = admins
    make_user(b, "bart")
    jane, words, b_id, acct = shared_account(a, ca, cb)
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    bart = sign_in(b, "bart")
    assert bart.post(f"/ui/api/linked/{b_id}/unlock", json={"words": words}).is_success
    image = add_document(jane, acct)
    errors, threads = [], []

    def run():
        try:
            link_manage.exchange(b, b_id)
        except Exception as e:
            errors.append(e)

    def second():
        t = threading.Thread(target=run)
        t.start()
        threads.append(t)

    ran = at(monkeypatch, "exchange.called", second)
    link_manage.exchange(b, b_id)
    threads[0].join(30)
    assert ran and not threads[0].is_alive(), "the second pull ran once the first was done"
    assert errors == []
    link = next(x for x in links_of(cb)["links"] if x["id"] == b_id)
    assert link["lastError"] is None
    with b.db.read(unscoped="test") as s:
        assert not s.get(Link, b_id).needsFull, "no change was taken twice or out of order"
    opened(bart, b_id, image)


def test_two_servers_pulling_each_other_at_once(admins, monkeypatch):  # noqa: F811
    """While B pulls from A, A's pull from B is refused `busy` at once, never kept waiting (both
    waiting would hold both); it is no failure, and A's next pull goes through."""
    from moolakata.links.client import LinkError

    a, b, ca, cb, _ = admins
    make_user(b, "bart")
    jane, _words, b_id, acct = shared_account(a, ca, cb)
    a_id = links_of(ca)["links"][0]["id"]
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    add_document(jane, acct)
    refused = []

    def a_pulls():
        def run():
            try:
                link_manage.exchange(a, a_id)
            except LinkError as e:
                refused.append(e.code)

        t = threading.Thread(target=run)
        t.start()
        t.join(30)
        assert not t.is_alive(), "answered at once, never kept waiting"

    ran = at(monkeypatch, "exchange.called", a_pulls)
    link_manage.exchange(b, b_id)
    assert ran and refused == ["busy"]
    link = next(x for x in links_of(ca)["links"] if x["id"] == a_id)
    assert link["lastError"] and link["failingSince"] is None, "named, not alerted"
    link_manage.exchange(a, a_id)
    link = next(x for x in links_of(ca)["links"] if x["id"] == a_id)
    assert link["lastError"] is None


@pytest.fixture(autouse=True)
def no_hooks_left():
    yield
    checkpoints.HOOKS.clear()

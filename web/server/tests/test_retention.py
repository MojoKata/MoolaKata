"""File retention and pruning (requirements S14.10): when each file expires, from when its
records ended and their periods; what Settings › Storage shows; and pruning, with no backup
first, which keeps every record."""

import datetime as dt

import pytest
from conftest import make_user, sign_in
from edits import attach, change, drop, edit, make, save_settings, saved
from sqlalchemy import select
from test_accounts import add, new_account
from test_documents import png, upload

from moolakata import clock
from moolakata.ids import SYSTEM
from moolakata.store.entities.accounts import Category
from moolakata.store.entities.documents import Document

T0 = dt.datetime(2033, 3, 1, 12, tzinfo=dt.UTC)


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


def cat(server, name, years=None):
    with server.db.tx(unscoped="test") as s:
        c = s.scalars(select(Category).where(Category.name == name)).first()
        c.keepDocumentsYears = years
        return c.id, c.parentId


def document_on(c, txn_id, data):
    rid = upload(c, data).json()["id"]
    saved(attach(c, rid, txn_id))
    return rid


def kept(c, rid):
    d = c.get(f"/ui/api/documents/{rid}").json()
    return d["keptState"], d["kept"]


def test_a_file_expires_after_its_record_ended_and_its_categorys_period(server, frozen):
    make_user(server, "jane")
    c = sign_in(server, "jane")
    acct = new_account(c)
    child, parent = cat(server, "Doctor")
    with server.db.tx(unscoped="test") as s:
        s.get(Category, parent).keepDocumentsYears = 3  # the subcategory takes its parent's
    t = add(c, acct["id"], "-42.18", "2029-10-02", payee="Clinic", categoryId=child)
    rid = document_on(c, t["id"], png((1, 2, 3)))
    assert kept(c, rid) == ("expired", "Expired Oct 2032, prunable")
    newer = add(c, acct["id"], "-10.00", "2030-05-01", payee="Clinic", categoryId=child)
    soon = document_on(c, newer["id"], png((4, 5, 6)))
    d = c.get(f"/ui/api/documents/{soon}").json()
    assert (d["kept"], d["keptSoon"]) == ("Kept until May 2033", True)
    # Keep's tooltip names what sets the date; the warning by it shows within 90 days, and once
    # expired (S14.10.3).
    assert (d["keptWhy"], d["keptWarn"]) == (
        "Kept until May 2033: Health keeps documents 3 years",
        "Expires May 2033",
    )
    d = c.get(f"/ui/api/documents/{rid}").json()
    assert (d["keptWhy"], d["keptWarn"]) == (
        "Expired Oct 2032: Health keeps documents 3 years",
        "Expired, prunable",
    )
    # With Keep on the file is kept for ever; the tooltip and the warning say what it would be
    # without, for the dialog to show once Keep is off.
    saved(change(c, "Docmt", c.get(f"/ui/api/documents/{soon}").json(), keep=True))
    d = c.get(f"/ui/api/documents/{soon}").json()
    assert (d["keptState"], d["keptWhy"], d["keptWarn"]) == (
        "forever",
        "Kept until May 2033: Health keeps documents 3 years",
        "Expires May 2033",
    )
    # Uncategorized, attached to nothing, or Keep on: kept for ever.
    loose = add(c, acct["id"], "-5.00", "2020-01-01", payee="Shop")
    assert kept(c, document_on(c, loose["id"], png((7, 8, 9))))[0] == "forever"
    assert kept(c, upload(c, png((9, 9, 9))).json()["id"])[0] == "forever"
    saved(edit(c, "Docmt", f"/ui/api/documents/{rid}", keep=True))
    assert kept(c, rid) == ("forever", "Kept for ever")


def test_a_lots_document_is_kept_while_the_lot_is_open(server, frozen):
    make_user(server, "jane")
    c = sign_in(server, "jane")
    acct = new_account(c, type="brokerage")
    with server.db.tx(unscoped="test") as s:
        any_cat = s.scalars(select(Category)).first()
        any_cat.keepDocumentsYears = 2
        cid = any_cat.id
    buy = make(
        c,
        "Txn",
        accountId=acct["id"],
        date="2020-01-02",
        kind="buy",
        symbol="VTI",
        quantity="10",
        price="100",
        amount="-1000.00",
        categoryId=cid,
    )
    assert buy.status_code == 200, buy.text
    rid = document_on(c, buy.json()["id"], png((10, 20, 30)))
    assert kept(c, rid) == ("open", "Kept while the lot is open")
    sell = make(
        c,
        "Txn",
        accountId=acct["id"],
        date="2030-02-03",
        kind="sell",
        symbol="VTI",
        quantity="10",
        price="120",
        amount="1200.00",
    )
    assert sell.status_code == 200, sell.text
    assert kept(c, rid) == ("expired", "Expired Feb 2032, prunable")


def test_a_deleted_accounts_records_end_with_its_deletion(server, frozen):
    """schema.md §6.2, S14.10.2: a record deleted with its account ends at the earlier of its
    own end and the deletion: an open lot, a later transaction or expense all end on Mar 1,
    2033, never at once from the buy's date."""
    from decimal import Decimal

    from moolakata.ids import new_id
    from moolakata.store.entities.accounts import Account
    from moolakata.store.entities.documents import DocumentLink
    from moolakata.store.entities.education import QualifiedExpense

    jane = make_user(server, "jane")
    c = sign_in(server, "jane")
    acct = new_account(c, type="brokerage")
    with server.db.tx(unscoped="test") as s:
        any_cat = s.scalars(select(Category)).first()
        any_cat.keepDocumentsYears = 2
        cid = any_cat.id
    r = make(c, "Txn", accountId=acct["id"], date="2020-01-02", kind="buy", symbol="VTI",
             quantity="10", price="100", amount="-1000.00", categoryId=cid)  # fmt: skip
    assert r.status_code == 200, r.text
    buy = r.json()
    later = add(c, acct["id"], "-50.00", "2033-05-01", payee="Fee", categoryId=cid)
    lot_r = document_on(c, buy["id"], png((1, 1, 1)))
    later_r = document_on(c, later["id"], png((2, 2, 2)))
    expense_r = upload(c, png((4, 4, 4))).json()["id"]
    with server.db.tx(unscoped="test") as s:
        expense = QualifiedExpense(id=new_id("QExpn"), accountId=acct["id"],
                                   date=dt.date(2033, 6, 1), year=2033, kind="tuition",
                                   amount=Decimal("50"), transactionId=later["id"])  # fmt: skip
        s.add(expense)
        s.flush()
        link = DocumentLink(
            id=new_id("DcLnk"),
            documentId=expense_r,
            kind="expense",
            itemId=expense.id,
            createdAt=clock.now(),
            linkedById=jane.id,
        )
        s.add(link)
    before = {rid: kept(c, rid)[1] for rid in (lot_r, later_r, expense_r)}
    assert before == {
        lot_r: "Kept while the lot is open",
        later_r: "Kept until May 2035",
        expense_r: "Kept until Jun 2035",
    }
    with server.db.tx(unscoped="test") as s:
        s.get(Account, acct["id"]).mark_deleted(jane.id)
    for rid in (lot_r, later_r, expense_r):
        assert kept(c, rid) == ("until", "Kept until Mar 2035"), before[rid]


def test_an_items_document_is_kept_for_ever_sold_or_not(server, frozen):
    """S14.10.2: a physical-asset item has no category, so no period: a document kept only
    with one is kept for ever, before its sale and after it, even with every category kept
    for a time (G#675)."""
    from test_assets import item

    make_user(server, "jane")
    c = sign_in(server, "jane")
    with server.db.tx(unscoped="test") as s:
        for x in s.scalars(select(Category)):
            x.keepDocumentsYears = 1
    coll = new_account(c, name="Collectibles", type="collectibles")
    watch = item(c, coll["id"], name="Watch", acquiredOn="2020-01-10")
    rid = upload(c, png((5, 6, 7))).json()["id"]
    path = f"/ui/api/items/{watch['id']}"
    saved(edit(c, "Item", path, documentIds={"add": [rid], "remove": []}))
    d = c.get(f"/ui/api/documents/{rid}").json()
    assert (d["keptState"], d["kept"], d["keptWhy"], d["keptWarn"]) == (
        "forever",
        "Kept for ever",
        "Kept for ever",
        None,
    )
    saved(edit(c, "Item", path, soldOn="2021-02-03", proceeds="1500", saleFees="0"))
    assert kept(c, rid) == ("forever", "Kept for ever"), "sold long ago, still kept"


def test_pruning_needs_the_password_again_and_the_count_and_keeps_the_record(
    server, frozen, admin_client
):
    from moolakata.store.entities.users import Session

    make_user(server, "jane")
    c = sign_in(server, "jane")
    acct = new_account(c)
    cid, _ = cat(server, "Groceries", 1)
    t = add(c, acct["id"], "-42.18", "2026-10-02", payee="Kroger", categoryId=cid)
    rid = document_on(c, t["id"], png((50, 60, 70)))
    st = admin_client.get("/ui/api/settings/storage").json()
    assert st["expired"]["files"] == 1 and st["expiredBy"][0]["category"] == "Groceries"
    assert "text" not in str(st), "sizes and counts only"
    with server.db.tx(unscoped="test") as s:
        for row in s.scalars(select(Session)):
            row.authAt -= dt.timedelta(minutes=11)
    body = {"categories": ["Groceries"], "deleted": False, "count": 1}
    r = admin_client.post("/ui/api/settings/storage/prune", json=body)
    assert r.json()["code"] == "reauth-required"
    admin_client.post("/ui/api/session/reauth", json={"password": "a long admin passphrase"})
    r = admin_client.post("/ui/api/settings/storage/prune", json={**body, "count": 2})
    assert r.json()["code"] == "count-mismatch"
    r = admin_client.post("/ui/api/settings/storage/prune", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["files"] == 1 and "backup" not in r.json()  # no backup first (S14.10.5)
    d = c.get(f"/ui/api/documents/{rid}").json()
    assert d["keptState"] == "pruned" and d["kept"].startswith("File pruned")
    assert d["links"] and d["links"][0]["transactionId"] == t["id"], "the record keeps its links"
    assert c.get(f"/ui/api/documents/{rid}/file").json()["code"] == "file-pruned"
    acts = admin_client.get("/ui/api/activity").json()["items"]
    assert any("pruned 1 files" in a["text"] for a in acts)
    # The same file uploaded again is a new document with its file.
    again = upload(c, png((50, 60, 70))).json()
    assert again["id"] != rid
    assert c.get(f"/ui/api/documents/{again['id']}/file").status_code == 200


def _two_expired(server, c):
    """Two expired Groceries documents, each its own file: their ids and paths."""
    from moolakata.documents import file_path

    cid, _ = cat(server, "Groceries", 1)
    acct = new_account(c)
    ids = []
    for n in (1, 2):
        t = add(c, acct["id"], f"-{n}.00", "2026-10-02", payee="Kroger", categoryId=cid)
        ids.append(document_on(c, t["id"], png((n, 60, 70))))
    with server.db.read(unscoped="test") as s:
        paths = [file_path(server.config.documents_dir, s.get(Document, r).fileId) for r in ids]
    return ids, paths


def test_a_prune_that_fails_before_its_commit_leaves_every_file(
    server, frozen, admin_client, monkeypatch
):
    """S14.10.5: the files go only once the prune's rows are committed, so a prune whose
    Activity entry fails leaves every document not pruned with its file."""
    from moolakata import activity

    make_user(server, "jane")
    c = sign_in(server, "jane")
    ids, paths = _two_expired(server, c)
    _reauth(server)
    real = activity.record

    def failing(s, kind, *a, **k):
        if kind == "files.pruned":
            raise RuntimeError("the database is busy")
        return real(s, kind, *a, **k)

    monkeypatch.setattr(activity, "record", failing)
    body = {"categories": ["Groceries"], "deleted": False, "count": 2}
    with pytest.raises(RuntimeError):
        admin_client.post("/ui/api/settings/storage/prune", json=body)
    assert all(p.exists() for p in paths)
    with server.db.read(unscoped="test") as s:
        assert [s.get(Document, r).filePrunedAt for r in ids] == [None, None]
    for rid in ids:
        assert c.get(f"/ui/api/documents/{rid}/file").status_code == 200


def test_a_prune_removes_only_the_rows_it_counted(server, frozen, admin_client, monkeypatch):
    """S14.10.5: the count typed is checked against the rows the prune marks, found once: one
    more expiring between a first look and the write (a period shortened, midnight) is never
    pruned unasked."""
    from moolakata.documents import retention

    make_user(server, "jane")
    c = sign_in(server, "jane")
    ids, paths = _two_expired(server, c)
    _reauth(server)
    real, calls = retention.prunable, []

    def growing(s, *a, **k):
        calls.append(1)
        rows = real(s, *a, **k)
        return rows[:1] if len(calls) == 1 else rows

    monkeypatch.setattr(retention, "prunable", growing)
    body = {"categories": ["Groceries"], "deleted": False, "count": 1}
    r = admin_client.post("/ui/api/settings/storage/prune", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["files"] == 1 and [p.exists() for p in paths] == [False, True]
    with server.db.read(unscoped="test") as s:
        assert s.get(Document, ids[1]).filePrunedAt is None


def test_a_file_needed_again_after_the_prune_commits_is_kept(server, frozen):
    """S14.10.5: a file marked for removal is checked again once the prune is committed: one a
    live document names by then (an upload of the same bytes reusing it) stays."""
    from moolakata.documents import file_path, retention

    make_user(server, "jane")
    c = sign_in(server, "jane")
    first = upload(c, png((7, 7, 7))).json()["id"]
    with server.db.tx(unscoped="test") as s:
        a = s.get(Document, first)
        files = retention.mark_pruned(s, [a], a.ownerId)
        path = file_path(server.config.documents_dir, a.fileId)
    assert files == {a.fileId}
    with server.db.tx(unscoped="test") as s:
        again = s.get(Document, first)  # named again before the removal
        again.filePrunedAt = again.filePrunedById = None
    assert retention.remove_pruned(server, files) == 0 and path.exists()
    assert c.get(f"/ui/api/documents/{first}/file").status_code == 200


def test_a_statement_expires_after_its_period_and_the_storage_setting(server, frozen, admin_client):
    from moolakata import documents
    from moolakata.store.entities.documents import Document

    jane = make_user(server, "jane")
    c = sign_in(server, "jane")
    acct = new_account(c)
    rid = upload(c, png((90, 91, 92))).json()["id"]
    with server.db.tx(unscoped="test") as s:
        r = s.get(Document, rid)
        r.date = dt.date(2027, 9, 30)
        documents.attach_account(s, jane.id, r, acct["id"])
    assert kept(c, rid)[0] == "forever", "statements are kept for ever by default"
    r = save_settings(admin_client, {"keepStatementsYears": 5})
    assert r.status_code == 200, r.text
    d = c.get(f"/ui/api/documents/{rid}").json()
    assert (d["keptState"], d["kept"], d["keptWhy"]) == (
        "expired",
        "Expired Sep 2032, prunable",
        "Expired Sep 2032: Statements keeps statements 5 years",
    )


def test_a_pruned_file_that_cant_be_removed_is_left_as_an_orphan(
    server, frozen, monkeypatch, caplog
):
    """S16.17: a removal that fails frees nothing and says so; the file stays, for Settings ›
    Storage's orphans."""
    from moolakata import filestore
    from moolakata.documents import retention

    make_user(server, "jane")
    rid = upload(sign_in(server, "jane"), png((40, 41, 42))).json()["id"]
    with server.db.tx(unscoped="test") as s:
        r = s.get(Document, rid)
        path = retention.file_path(server.config.documents_dir, r.fileId)
        files = retention.mark_pruned(s, [r], r.ownerId)

    def refused(self, name):
        raise PermissionError(name)

    monkeypatch.setattr(filestore.FileStore, "remove", refused)
    assert retention.remove_pruned(server, files) == 0
    assert path.exists()
    assert "left as an orphan" in caplog.text


def test_a_loans_document_is_kept_until_it_is_paid_off_then_the_statements_period(
    server, frozen, admin_client
):
    """S14.10.1.2, S9.3: a loan's closing disclosure is kept while the loan is open, whatever
    its own date, and from the day it is paid off (closed) for the statements' period; a
    statement beside it still ends with its own date."""
    from moolakata import documents
    from moolakata.store.entities.accounts import Account

    jane = make_user(server, "jane")
    c = sign_in(server, "jane")
    loan = new_account(c, name="Mortgage", type="mortgage")
    doc = upload(c, png((70, 71, 72))).json()["id"]
    statement = upload(c, png((73, 74, 75))).json()["id"]
    assert make(c, "DcLnk", documentId=doc, kind="account", itemId=loan["id"]).status_code == 200
    with server.db.tx(unscoped="test") as s:
        s.get(Document, doc).date = dt.date(2020, 5, 1)
        r = s.get(Document, statement)
        r.date = dt.date(2027, 9, 30)
        documents.attach_account(s, jane.id, r, loan["id"])
    assert save_settings(admin_client, {"keepStatementsYears": 5}).status_code == 200
    assert kept(c, doc) == ("open", "Kept while the loan is open")
    tip = c.get(f"/ui/api/documents/{doc}").json()["keptWhy"]
    assert tip == "Kept while the loan is open, then Statements' 5 years"
    assert kept(c, statement) == ("expired", "Expired Sep 2032, prunable")
    with server.db.tx(unscoped="test") as s:
        s.get(Account, loan["id"]).closedOn = dt.date(2031, 6, 30)
    d = c.get(f"/ui/api/documents/{doc}").json()
    assert (d["keptState"], d["kept"], d["keptWhy"]) == (
        "until",
        "Kept until Jun 2036",
        "Kept until Jun 2036: Statements keeps a loan's documents 5 years after it is paid off",
    )


@pytest.mark.parametrize("other_deleted", [True, False])
def test_a_file_only_a_deleted_document_names_is_pruned(server, frozen, other_deleted):
    # S14.10.5: a file is removed once no live document needs it; a deleted one doesn't count.
    # Two users' uploads of the same bytes are two documents over one file: the other's,
    # deleted, lets the file go; live, it keeps it.
    from moolakata.documents import retention
    from moolakata.store.entities.documents import Document

    make_user(server, "jane")
    make_user(server, "john")
    first = upload(sign_in(server, "jane"), png((9, 8, 7))).json()["id"]
    second = upload(sign_in(server, "john"), png((9, 8, 7))).json()["id"]
    assert first != second
    with server.db.tx(unscoped="test") as s:
        a, b = s.get(Document, first), s.get(Document, second)
        assert a.fileId == b.fileId, "one file for the same bytes"
        if other_deleted:
            b.mark_deleted(SYSTEM)
        path = retention.file_path(server.config.documents_dir, a.fileId)
        size = path.stat().st_size
        files = retention.mark_pruned(s, [a], a.ownerId)
    assert retention.remove_pruned(server, files) == (size if other_deleted else 0)
    assert path.exists() is not other_deleted
    with server.db.read(unscoped="test") as s:
        assert (s.get(Document, second).filePrunedAt is None) is not other_deleted


def _reauth(server):
    from moolakata.store.entities.users import Session

    with server.db.tx(unscoped="test") as s:
        for row in s.scalars(select(Session)):
            row.authAt = clock.now()


def test_a_deleted_documents_file_is_a_part_of_storage_of_its_own_and_prunable(
    server, frozen, admin_client
):
    # S14.10.4, S14.10.5, S9.7: a file only deleted documents name is counted in a part of its
    # own, so the parts add up to the directory's size, and Prune offers it on its own.
    from moolakata.documents import retention
    from moolakata.store.entities.documents import Document

    make_user(server, "jane")
    make_user(server, "john")
    c, john = sign_in(server, "jane"), sign_in(server, "john")
    gone = upload(c, png((11, 22, 33))).json()["id"]
    live = upload(c, png((44, 55, 66))).json()["id"]
    # John's upload of the same bytes is his own document over the one file, which Jane's
    # live document still needs once he deletes his.
    twin = upload(john, png((44, 55, 66))).json()["id"]
    assert drop(john, "Docmt", f"/ui/api/documents/{twin}").status_code == 200
    assert drop(c, "Docmt", f"/ui/api/documents/{gone}").status_code == 200
    with server.db.read(unscoped="test") as s:
        gone_file = retention.file_path(server.config.documents_dir, s.get(Document, gone).fileId)
    st = admin_client.get("/ui/api/settings/storage").json()
    assert st["deleted"] == {"files": 1, "bytes": gone_file.stat().st_size}
    parts = ("expired", "later", "forever", "deleted", "orphans")
    assert sum(st[k]["bytes"] for k in parts) == st["documentsBytes"]
    _reauth(server)
    # Left unticked, a deleted document's file stays.
    r = admin_client.post(
        "/ui/api/settings/storage/prune", json={"categories": [], "deleted": False, "count": 1}
    )
    assert r.json()["code"] == "prune-categories-missing"
    r = admin_client.post(
        "/ui/api/settings/storage/prune", json={"categories": [], "deleted": True, "count": 1}
    )
    assert r.status_code == 200, r.text
    assert r.json()["files"] == 1 and not gone_file.exists()
    with server.db.read(unscoped="test") as s:
        assert s.get(Document, gone).filePrunedAt is not None, "the row stays, File pruned"
    st = admin_client.get("/ui/api/settings/storage").json()
    assert st["deleted"]["files"] == 0 and st["pruned"] == 1
    assert c.get(f"/ui/api/documents/{live}/file").status_code == 200


def test_a_prune_marks_every_document_of_a_file_it_removes(server, frozen, admin_client):
    """S14.10.5, S14.10.4: an expired document's file that a deleted document names too is removed
    once no live one needs it, and the deleted one is marked pruned in the same prune, so
    Settings › Storage's deleted part never counts a file that is gone."""
    from moolakata.documents import retention
    from moolakata.store.entities.documents import Document

    make_user(server, "jane")
    make_user(server, "john")
    c, john = sign_in(server, "jane"), sign_in(server, "john")
    cid, _ = cat(server, "Groceries", 1)
    acct = new_account(c)
    t = add(c, acct["id"], "-12.00", "2030-01-02", payee="Market", categoryId=cid)
    rid = document_on(c, t["id"], png((12, 34, 56)))
    twin = upload(john, png((12, 34, 56))).json()["id"]
    assert drop(john, "Docmt", f"/ui/api/documents/{twin}").status_code == 200
    with server.db.read(unscoped="test") as s:
        a, b = s.get(Document, rid), s.get(Document, twin)
        assert a.fileId == b.fileId
        path = retention.file_path(server.config.documents_dir, a.fileId)
    st = admin_client.get("/ui/api/settings/storage").json()
    assert st["expired"]["files"] == 1 and st["deleted"] == {"files": 0, "bytes": 0}
    _reauth(server)
    r = admin_client.post(
        "/ui/api/settings/storage/prune",
        json={"categories": ["Groceries"], "deleted": False, "count": 1},
    )
    assert r.status_code == 200, r.text
    assert r.json()["files"] == 1 and not path.exists()
    with server.db.read(unscoped="test") as s:
        assert s.get(Document, twin).filePrunedAt == s.get(Document, rid).filePrunedAt
    st = admin_client.get("/ui/api/settings/storage").json()
    assert st["deleted"] == {"files": 0, "bytes": 0} and st["pruned"] == 2


def test_after_a_prune_the_same_file_uploaded_again_is_stored_once(server, frozen):
    # S9.2, S14.10.5: the pruned document's file is gone; the next upload of the bytes writes
    # one new file, and every later one, anyone's, is kept with it.
    from moolakata.documents import retention
    from moolakata.store.entities.documents import Document

    make_user(server, "jane")
    make_user(server, "john")
    jane, john = sign_in(server, "jane"), sign_in(server, "john")
    data = png((3, 1, 4))
    first = upload(jane, data).json()["id"]
    with server.db.tx(unscoped="test") as s:
        a = s.get(Document, first)
        files = retention.mark_pruned(s, [a], a.ownerId)
    assert retention.remove_pruned(server, files) > 0
    again = upload(jane, data).json()["id"]
    theirs = upload(john, data).json()["id"]
    with server.db.read(unscoped="test") as s:
        ids = {rid: s.get(Document, rid).fileId for rid in (first, again, theirs)}
    assert ids[again] != ids[first], "the pruned file is not brought back"
    assert ids[theirs] == ids[again], "one file for the same bytes"
    on_disk = {
        f for f in set(ids.values()) if retention.file_path(server.config.documents_dir, f).exists()
    }
    assert on_disk == {ids[again]}


def test_how_long_a_categorys_documents_are_kept_is_an_admins(server, admin_client):
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    food = next(
        x for x in admin_client.get("/ui/api/categories").json()["items"] if x["name"] == "Food"
    )
    r = change(jane, "Cat", food, keepDocumentsYears=7)
    assert r.status_code == 403 and r.json()["errors"][0]["field"] == "keepDocumentsYears"
    r = change(admin_client, "Cat", food, keepDocumentsYears=0)
    assert r.json()["errors"][0]["code"] == "years-invalid"
    assert saved(change(admin_client, "Cat", food, keepDocumentsYears=7))["keepDocumentsYears"] == 7
    food = next(
        x for x in admin_client.get("/ui/api/categories").json()["items"] if x["name"] == "Food"
    )
    # Its name is anyone's to change (S7.2.3), and leaves how long its documents are kept be.
    renamed = saved(change(jane, "Cat", food, name="Eating"))
    assert renamed["name"] == "Eating" and renamed["keepDocumentsYears"] == 7


def test_an_admins_household_wide_file_work_counts_every_users_files(server, admin_client):
    """Storage's counts, its pruning and *Remove orphans* are the household's: a file is an
    orphan only when no one's record names it, never when the admin can't read that record
    (schema.md §7.6)."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    acct = new_account(c)
    t = add(c, acct["id"], "-42.18", "2026-10-02", payee="Kroger")
    rid = document_on(c, t["id"], png((10, 20, 30)))
    st = admin_client.get("/ui/api/settings/storage").json()
    assert st["orphans"]["files"] == 0 and st["documentsBytes"] > 0
    admin_client.post("/ui/api/session/reauth", json={"password": "a long admin passphrase"})
    r = admin_client.post("/ui/api/settings/storage/orphans/remove")
    assert r.status_code == 200 and r.json()["files"] == 0, r.text
    assert c.get(f"/ui/api/documents/{rid}/file").status_code == 200


def test_an_admins_reading_queue_and_wallets_are_the_households(server, admin_client):
    """Settings › Documents counts and reads again every user's documents, and Settings ›
    Bitcoin counts every wallet, not only what the admin reads (schema.md §7.6)."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    acct = new_account(c)
    t = add(c, acct["id"], "-42.18", "2026-10-02", payee="Kroger")
    assert save_settings(admin_client, {"readReceipts": False}).status_code == 200
    rid = document_on(c, t["id"], png((40, 50, 60)))
    assert c.get(f"/ui/api/documents/{rid}").json()["readStatus"] == "off"
    new_account(c, name="Cold storage", type="crypto-wallet")
    assert admin_client.get("/ui/api/settings/bitcoin").json()["wallets"] == 1
    assert save_settings(admin_client, {"readReceipts": True}).status_code == 200
    admin_client.post("/ui/api/settings/documents/reread")
    assert c.get(f"/ui/api/documents/{rid}").json()["readStatus"] != "off", "hers too"


# ---------- edges ----------


def test_a_period_from_29_february_ends_on_the_28th():
    from moolakata.documents.retention import Retention, add_years

    assert add_years(dt.date(2028, 2, 29), 3) == dt.date(2031, 2, 28)
    assert add_years(dt.date(2028, 2, 29), 4) == dt.date(2032, 2, 29)
    assert Retention("pruned").label == "File pruned"
    assert Retention("open").label == "Kept while what it belongs to is open"


def _linked(server, c, kind: str, item_id: str, color=(1, 2, 3)) -> str:
    """A document linked to `item_id`, whether or not that is there."""
    from moolakata.ids import new_id
    from moolakata.store.entities.documents import DocumentLink

    rid = upload(c, png(color)).json()["id"]
    with server.db.tx(unscoped="test") as s:
        s.add(
            DocumentLink(
                linkedById=SYSTEM, id=new_id("DcLnk"), documentId=rid, kind=kind, itemId=item_id
            )
        )
    return rid


def test_a_link_to_a_record_not_there_ended_long_ago(server, frozen, admin_client):
    """schema.md §6: a record a link names that isn't there (rows are never removed: a copy
    missing it) ended long ago; with no period it is kept for ever, and a statement's counts
    from when its file was uploaded."""
    from moolakata.ids import new_id

    make_user(server, "jane")
    c = sign_in(server, "jane")
    for i, (kind, prefix) in enumerate((("transaction", "Txn"), ("gift", "Gift"))):
        rid = _linked(server, c, kind, new_id(prefix), (i, 9, 9))
        assert kept(c, rid) == ("forever", "Kept for ever"), kind
    statement = _linked(server, c, "account", new_id("Acct"), (8, 8, 8))
    assert save_settings(admin_client, {"keepStatementsYears": 5}).status_code == 200
    assert kept(c, statement) == ("until", "Kept until Mar 2038")


def test_a_transfers_document_is_kept_for_ever(server, frozen):
    """S14.10.2: a transfer has no period, whatever its category."""
    from moolakata.store.entities.accounts import Transaction

    make_user(server, "jane")
    c = sign_in(server, "jane")
    cid, _ = cat(server, "Groceries", 1)
    acct, other = new_account(c), new_account(c, name="Savings")
    t = add(c, acct["id"], "-100.00", "2020-01-02", categoryId=cid)
    u = add(c, other["id"], "55.00", "2020-03-04")  # not matched as its other side
    rid = document_on(c, t["id"], png((5, 5, 1)))
    assert kept(c, rid)[0] == "expired"
    with server.db.tx(unscoped="test") as s:
        s.get(Transaction, t["id"]).transferId = u["id"]
    assert kept(c, rid) == ("forever", "Kept for ever")


def test_a_gifts_document_is_kept_while_it_is_not_given_then_from_its_occasion(server, frozen):
    """S14.10.2: a gift given or received ends at the later of its year's end and its purchase,
    with its transaction's period; until then it is open; with no transaction it has no
    period."""
    from moolakata.ids import new_id
    from moolakata.store.entities.education import Gift

    jane = make_user(server, "jane")
    c = sign_in(server, "jane")
    cid, _ = cat(server, "Groceries", 2)
    t = add(c, new_account(c)["id"], "-40.00", "2029-05-01", categoryId=cid)
    gid = new_id("Gift")
    with server.db.tx(unscoped="test") as s:
        s.add(Gift(id=gid, ownerId=jane.id, description="Scarf", status="bought",
                   occasionYear=2029, transactionId=t["id"]))  # fmt: skip
    rid = _linked(server, c, "gift", gid)
    assert kept(c, rid) == ("open", "Kept while the gift is open")
    with server.db.tx(unscoped="test") as s:
        g = s.get(Gift, gid)
        g.status, g.occasionYear = "given", 2030
    assert kept(c, rid) == ("expired", "Expired Dec 2032, prunable")
    with server.db.tx(unscoped="test") as s:
        s.get(Gift, gid).occasionYear = 2031
    assert kept(c, rid) == ("until", "Kept until Dec 2033"), "two years past its year, 2031"
    with server.db.tx(unscoped="test") as s:
        s.get(Gift, gid).transactionId = None
    assert kept(c, rid) == ("forever", "Kept for ever")


def test_a_lot_partly_sold_is_open_and_each_accounts_lots_are_replayed_once(server, frozen):
    """S14.10.2: a lot ends at the sale of its last share; an account not there has none."""
    from moolakata.documents import retention

    make_user(server, "jane")
    c = sign_in(server, "jane")
    acct = new_account(c, type="brokerage")
    cid, _ = cat(server, "Groceries", 2)
    trade = {"accountId": acct["id"], "symbol": "VTI", "price": "100", "categoryId": cid}
    buy = make(c, "Txn", date="2020-01-02", kind="buy", quantity="10", amount="-1000.00",
               **trade)  # fmt: skip
    assert buy.status_code == 200, buy.text
    sold = make(c, "Txn", date="2030-02-03", kind="sell", quantity="4", amount="400.00",
                **{**trade, "categoryId": None})  # fmt: skip
    assert sold.status_code == 200, sold.text
    rid = document_on(c, buy.json()["id"], png((6, 1, 6)))
    assert kept(c, rid) == ("open", "Kept while the lot is open")
    with server.db.read(unscoped="test") as s:
        ctx = retention.Context(s)
        ends = ctx.lot_ends(acct["id"])
        assert list(ends.values()) == [None]
        assert ctx.lot_ends(acct["id"]) is ends, "replayed once"
        assert ctx.lot_ends("Acct_00000000000000000000000000") == {}


def test_storage_counts_each_coming_year_a_lost_file_and_files_no_record_names(
    server, frozen, admin_client
):
    """S14.10.4: a bar per coming year by category; a document whose file is lost counts no
    bytes; a file in the folder no row names is an orphan; no folder, nothing."""
    from moolakata.documents import file_path, retention

    make_user(server, "jane")
    c = sign_in(server, "jane")
    cid, _ = cat(server, "Groceries", 3)
    acct = new_account(c)
    t = add(c, acct["id"], "-10.00", "2032-06-01", categoryId=cid)
    later = document_on(c, t["id"], png((3, 6, 9)))
    lost = upload(c, png((9, 6, 3))).json()["id"]
    with server.db.read(unscoped="test") as s:
        file_path(server.config.documents_dir, s.get(Document, lost).fileId).unlink()
        size = file_path(server.config.documents_dir, s.get(Document, later).fileId).stat().st_size
    stray = server.config.documents_dir / ("0" * 32 + ".mkr")
    stray.write_bytes(b"stray")
    st = admin_client.get("/ui/api/settings/storage").json()
    assert st["byYear"] == [
        {"year": 2035, "categories": [{"category": "Groceries", "files": 1, "bytes": size}]}
    ]
    assert st["forever"] == {"files": 1, "bytes": 0}, "the lost file counts no bytes"
    assert st["orphans"] == {"files": 1, "bytes": 5}
    with server.db.read(unscoped="test") as s:
        none = server.config.documents_dir / "none"
        assert retention.storage(s, none).documentsBytes == 0
        assert retention.orphan_files(s, none) == []


def test_a_prune_leaves_a_file_a_live_document_still_needs(server, frozen):
    """S14.10.5: the expired document is marked pruned; the file stays for the other's."""
    from moolakata.documents import file_path, retention

    make_user(server, "jane")
    make_user(server, "john")
    c, john = sign_in(server, "jane"), sign_in(server, "john")
    cid, _ = cat(server, "Groceries", 1)
    t = add(c, new_account(c)["id"], "-12.00", "2030-01-02", categoryId=cid)
    rid = document_on(c, t["id"], png((2, 7, 1)))
    his = upload(john, png((2, 7, 1))).json()["id"]
    with server.db.tx(unscoped="test") as s:
        a = s.get(Document, rid)
        path = file_path(server.config.documents_dir, a.fileId)
        assert retention.mark_pruned(s, [a], a.ownerId) == set()
        assert s.get(Document, his).filePrunedAt is None
    assert path.exists()
    assert john.get(f"/ui/api/documents/{his}/file").status_code == 200

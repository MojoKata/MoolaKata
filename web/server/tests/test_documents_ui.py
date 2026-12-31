"""A document as the screens show it (requirements S9), at its edges: what each reader may do
with the document's links."""

import datetime as dt
import hashlib

import pytest
from conftest import NUDGES, make_user, sign_in
from sqlalchemy import select
from test_accounts import add, new_account

from moolakata import access, ids
from moolakata.ids import SYSTEM
from moolakata.store.entities.documents import Document, DocumentLink
from moolakata.store.entities.users import User
from moolakata.ui import documents as ui_documents
from moolakata.ui.conventions import Access


def test_a_link_carries_what_its_reader_may_do_with_it_and_nothing_where_they_dont_read_it(
    server,
):
    """S9.3: whoever may change what a link names may take it away. A user's session lists
    only the links they read, so the second guard is shown with the server's session, where
    a link the reader doesn't read (the admin's, of Jane's account) is listed too."""
    jane = make_user(server, "jane")
    c = sign_in(server, "jane")
    t = add(c, new_account(c)["id"], "-12.00", "2030-01-02", payee="Shop")
    with server.db.tx(unscoped="test") as s:
        r = Document(
            id=ids.new_id("Docmt"),
            ownerId=jane.id,
            fileName="shop.png",
            mediaType="image/png",
            size=1,
            sha256=hashlib.sha256(b"x").hexdigest(),
            fileId="0" * 32,
        )
        s.add(r)
        s.flush()
        s.add(DocumentLink(documentId=r.id, kind="transaction", itemId=t["id"], linkedById=jane.id))
        admin = s.scalars(select(User).where(User.username == "admin")).one()
    with server.db.read(unscoped="test") as s:
        r = s.get(Document, r.id)
        (own,) = ui_documents.row(s, r, access.READ, jane.id).links
        (other,) = ui_documents.row(s, r, access.READ, admin.id).links
    changes = Access(mine=False, writable=True, deletable=True, shareable=False, configurable=False)
    assert (own.itemId, own.access) == (t["id"], changes)
    assert (other.itemId, other.access) == (t["id"], None)


def _kept_with(server, rid: str, *links: tuple[str, str], statement=()) -> None:
    """Links of the document to each (kind, id), written as an import or the dialog keeps them;
    an account's a statement when its id is in `statement`."""
    with server.db.tx(unscoped="test") as s:
        for kind, item_id in links:
            s.add(DocumentLink(linkedById=SYSTEM,
                              id=ids.new_id("DcLnk"), documentId=rid, kind=kind, itemId=item_id,
                              statement=item_id in statement))  # fmt: skip


def test_a_document_names_each_thing_it_is_kept_with_in_full(server):
    """S9.3: each link of the document's dialog names its record, the account it is kept in, its
    date and amount where it has them, and what its reader may do with it: an expense with no
    description is an *Expense*, a transaction with no payee a *Transaction*, a tax document
    names its issuer, and its file's link is none of the reader's to change."""
    from decimal import Decimal

    from test_assets import item
    from test_documents import png, upload

    from moolakata.store.entities.education import Gift, QualifiedExpense
    from moolakata.store.entities.giving import Donation, Organization
    from moolakata.store.entities.taxes import TaxBook, TaxDocument

    jane = make_user(server, "jane")
    c = sign_in(server, "jane")
    checking = new_account(c)
    shop = add(c, checking["id"], "-42.18", "2026-10-02", payee="Corner Store")
    nameless = add(c, checking["id"], "-7.50", "2026-10-03")
    coll = new_account(c, name="Collectibles", type="collectibles")
    watch = item(c, coll["id"], name="Watch")
    college = new_account(c, name="College")
    old = new_account(c, name="Old checking")
    loan = new_account(c, name="Mortgage", type="mortgage")
    rid = upload(c, png((4, 0, 4))).json()["id"]
    with server.db.tx(unscoped="test") as s:
        books = QualifiedExpense(id=ids.new_id("QExpn"), accountId=college["id"],
                                 date=dt.date(2026, 8, 1), year=2026, kind="books",
                                 amount=Decimal("120"), description="Textbooks")  # fmt: skip
        fees = QualifiedExpense(id=ids.new_id("QExpn"), accountId=college["id"],
                                date=dt.date(2026, 8, 2), year=2026, kind="tuition",
                                amount=Decimal("900"))  # fmt: skip
        red = Organization(id=ids.new_id("Orgzn"), ownerId=jane.id, name="Red Cross")
        scarf = Gift(id=ids.new_id("Gift"), ownerId=jane.id, description="Scarf",
                     cost=Decimal("30"))  # fmt: skip
        book = TaxBook(id=ids.new_id("TaxBk"), ownerId=jane.id, year=2026)
        s.add_all([books, fees, red, scarf, book])
        s.flush()
        gave = Donation(id=ids.new_id("Dnatn"), ownerId=jane.id, organizationId=red.id,
                        date=dt.date(2026, 3, 1), kind="cash", amount=Decimal("25"))  # fmt: skip
        w2 = TaxDocument(id=ids.new_id("TxDoc"), bookId=book.id, direction="received",
                         form="W-2", issuer="Acme Corp", documentId=rid)  # fmt: skip
        s.add_all([gave, w2])
    _kept_with(server, rid, ("transaction", shop["id"]), ("transaction", nameless["id"]),
               ("item", watch["id"]), ("expense", books.id), ("expense", fees.id),
               ("account", old["id"]), ("account", loan["id"]), ("gift", scarf.id),
               ("donation", gave.id), statement={old["id"]})  # fmt: skip
    changes = {"mine": False, "writable": True, "deletable": True, "shareable": False,
               "configurable": False}  # fmt: skip
    nothing = {"transactionId": None, "accountId": None, "accountName": None, "date": None,
               "amount": None, "payee": None, "statement": False}  # fmt: skip

    def on(kind, item_id, **kw):
        return {**nothing, "kind": kind, "itemId": item_id, "access": changes, **kw}

    in_checking = {"accountId": checking["id"], "accountName": "Checking"}
    in_college = {"accountId": college["id"], "accountName": "College"}
    want = [
        on("transaction", shop["id"], transactionId=shop["id"], **in_checking,
           date="2026-10-02", amount="-42.18", payee="Corner Store", label="Corner Store"),
        on("transaction", nameless["id"], transactionId=nameless["id"], **in_checking,
           date="2026-10-03", amount="-7.50", label="Transaction"),
        on("item", watch["id"], accountId=coll["id"], accountName="Collectibles",
           payee="Watch", label="Watch in Collectibles"),
        on("expense", books.id, **in_college, payee="Textbooks", label="Textbooks in College"),
        on("expense", fees.id, **in_college, payee="Expense", label="Expense in College"),
        on("account", old["id"], accountId=old["id"], accountName="Old checking",
           payee="Statement", label="The statement of Old checking", statement=True),
        on("account", loan["id"], accountId=loan["id"], accountName="Mortgage",
           payee="Document", label="A document of Mortgage"),
        on("gift", scarf.id, amount="30.00", label="The gift Scarf"),
        on("donation", gave.id, date="2026-03-01", amount="25.00",
           label="The donation to Red Cross"),
        {**on("tax-document", w2.id, payee="Acme Corp", label="W-2 in the 2026 tax book"),
         "access": None},
    ]  # fmt: skip
    got = c.get(f"/ui/api/documents/{rid}").json()["links"]
    for x in got:
        # A link's own id and version; a tax document's file has no link of its own.
        saved = x["kind"] != "tax-document"
        link_id, version = x.pop("id"), x.pop("version")
        assert (link_id is not None, version) == ((True, 1) if saved else (False, None))

    def key(x):
        return (x["kind"], x["itemId"])

    assert sorted(got, key=key) == sorted(want, key=key)


def test_a_link_to_a_deleted_record_or_one_in_a_deleted_account_is_left_out(server):
    """S9.3: the document's dialog names no link to a deleted item or expense, nor to one kept in
    an account deleted, nor a deleted account's statement. A user's session reads none of them
    (DocumentLinkAccess); the checks are a second guard, shown with the server's session, where
    every link is read."""
    from decimal import Decimal

    from test_assets import item
    from test_documents import png, upload

    from moolakata.store.entities.accounts import Account
    from moolakata.store.entities.assets import Item
    from moolakata.store.entities.education import QualifiedExpense

    jane = make_user(server, "jane")
    c = sign_in(server, "jane")
    coll = new_account(c, name="Collectibles", type="collectibles")
    gone = new_account(c, name="Old collectibles", type="collectibles")
    closed = new_account(c, name="Closed")
    watch, ring = item(c, coll["id"], name="Watch"), item(c, coll["id"], name="Ring")
    vase = item(c, gone["id"], name="Vase")
    rid = upload(c, png((4, 1, 4))).json()["id"]
    with server.db.tx(unscoped="test") as s:
        fees = QualifiedExpense(id=ids.new_id("QExpn"), accountId=coll["id"],
                                date=dt.date(2026, 8, 2), year=2026, kind="tuition",
                                amount=Decimal("900"))  # fmt: skip
        s.add(fees)
    _kept_with(server, rid, ("item", watch["id"]), ("item", ring["id"]), ("item", vase["id"]),
               ("expense", fees.id), ("account", closed["id"]),
               statement={closed["id"]})  # fmt: skip
    with server.db.tx(unscoped="test") as s:
        for x in (s.get(Item, watch["id"]), s.get(QualifiedExpense, fees.id),
                  s.get(Account, gone["id"]), s.get(Account, closed["id"])):  # fmt: skip
            x.mark_deleted(SYSTEM)
        assert not s.get(Item, vase["id"]).deleted, "the item itself is not deleted"
    with server.db.read(unscoped="test") as s:
        links = ui_documents.row(s, s.get(Document, rid), access.READ, jane.id).links
        assert [x.label for x in links] == ["Ring in Collectibles"]


def test_a_reader_of_its_tax_document_alone_is_told_what_else_it_is_kept_with_and_whose_it_is(
    server,
):
    """S9.3, S9.6: John, reading Jane's tax book, reads the document its document names: its
    document is listed, the transaction he doesn't read is counted, never named; its owner is
    named (once she is made inactive too: the next test)."""
    from edits import share
    from test_documents import png, upload

    from moolakata.store.entities.taxes import TaxBook, TaxDocument

    jane = make_user(server, "jane")
    john = make_user(server, "john")
    c, j = sign_in(server, "jane"), sign_in(server, "john")
    t = add(c, new_account(c, name="Private")["id"], "-42.18", "2026-10-02", payee="Secret")
    rid = upload(c, png((4, 2, 4))).json()["id"]
    with server.db.tx(unscoped="test") as s:
        book = TaxBook(id=ids.new_id("TaxBk"), ownerId=jane.id, year=2026)
        s.add(book)
        s.flush()
        s.add(TaxDocument(id=ids.new_id("TxDoc"), bookId=book.id, direction="received",
                          form="1099-INT", issuer="Bank", documentId=rid))  # fmt: skip
    _kept_with(server, rid, ("transaction", t["id"]))
    assert share(c, "tax-book", book.id, users={john.id: "read"}).status_code == 200
    seen = j.get(f"/ui/api/documents/{rid}").json()
    assert ([x["label"] for x in seen["links"]], seen["alsoKeptWith"], seen["ownerName"]) == (
        ["1099-INT in the 2026 tax book"],
        1,
        "Jane",
    )


def test_a_documents_owner_made_inactive_is_still_named_where_it_is_read(server):
    """R3.14, S10.1.7: an inactive user stays named where a record already names them. John,
    reading Jane's document through the tax book she shared, sees her named as its owner after
    she is made inactive (See GH #741)."""
    from edits import share
    from test_documents import png, upload

    from moolakata.store.entities.taxes import TaxBook, TaxDocument

    jane = make_user(server, "jane")
    john = make_user(server, "john")
    c, j = sign_in(server, "jane"), sign_in(server, "john")
    rid = upload(c, png((4, 4, 4))).json()["id"]
    with server.db.tx(unscoped="test") as s:
        book = TaxBook(id=ids.new_id("TaxBk"), ownerId=jane.id, year=2026)
        s.add(book)
        s.flush()
        s.add(TaxDocument(id=ids.new_id("TxDoc"), bookId=book.id, direction="received",
                          form="1099-INT", issuer="Bank", documentId=rid))  # fmt: skip
    assert share(c, "tax-book", book.id, users={john.id: "read"}).status_code == 200
    with server.db.tx(unscoped="test") as s:
        s.get(User, jane.id).active = False
    seen = j.get(f"/ui/api/documents/{rid}").json()
    assert (seen["ownerId"], seen["ownerName"]) == (jane.id, "Jane")


def test_a_pruned_document_says_when_its_file_was_pruned(server):
    """S14.10.5: a document whose file is pruned shows when, in the list and its dialog; Keep's
    tooltip and warning say nothing then (S14.10.3)."""
    from test_documents import png, upload

    from moolakata import clock
    from moolakata.documents import retention

    make_user(server, "jane")
    c = sign_in(server, "jane")
    rid = upload(c, png((4, 3, 4))).json()["id"]
    when = dt.datetime(2033, 3, 1, 12, tzinfo=dt.UTC)
    clock.fix(when)
    try:
        with server.db.tx(unscoped="test") as s:
            r = s.get(Document, rid)
            retention.mark_pruned(s, [r], r.ownerId)
    finally:
        clock.fix(None)
    got = c.get(f"/ui/api/documents/{rid}").json()
    assert dt.datetime.fromisoformat(got["filePrunedAt"]) == when
    assert (got["keptState"], got["kept"], got["keptWhy"], got["keptWarn"]) == (
        "pruned",
        "File pruned Mar 1, 2033",
        None,
        None,
    )


T0 = dt.datetime(2033, 3, 1, 12, tzinfo=dt.UTC)


@pytest.fixture
def frozen():
    from moolakata import clock

    clock.fix(T0)
    yield
    clock.fix(None)


def test_a_documents_dialog_says_what_was_read_when_what_it_matches_and_how_long_it_is_kept(
    server, frozen
):
    """S9.8.1: the dialog says how the document was read, by what and when; S9.3: the
    transactions it may be attached to name their payees; S14.10.3: a file kept until a day
    more than 90 days off says that day and why, a period of one year in the singular, and
    shows no warning."""
    from edits import attach, saved
    from test_documents import png, upload
    from test_retention import cat

    from moolakata.documents import reading

    make_user(server, "jane")
    c = sign_in(server, "jane")
    doctor, _ = cat(server, "Doctor", 1)
    acct = new_account(c)
    t = add(c, acct["id"], "-42.18", "2032-10-02", payee="Clinic", categoryId=doctor)
    other = add(c, acct["id"], "-42.18", "2032-10-03", payee="Corner Store")
    rid = upload(c, png((5, 0, 5))).json()["id"]
    saved(attach(c, rid, t["id"]))
    with server.db.tx(unscoped="test") as s:
        lines = ["CORNER STORE", "OCT 2, 2032", "TOTAL 42.18"]
        reading.save_reading(s, s.get(Document, rid), lines, "ocr", "tesseract 5.5")
    d = c.get(f"/ui/api/documents/{rid}").json()
    assert (d["readMethod"], d["readEngine"], dt.datetime.fromisoformat(d["readAt"])) == (
        "ocr",
        "tesseract 5.5",
        T0,
    )
    assert d["matches"] == [
        {"transactionId": other["id"], "accountName": "Checking", "date": "2032-10-03",
         "amount": "-42.18", "payee": "Corner Store"},
    ]  # fmt: skip
    kept = {k: d[k] for k in ("keptState", "kept", "keptUntil", "keptSoon", "keptWhy", "keptWarn")}
    assert kept == {
        "keptState": "until",
        "kept": "Kept until Oct 2033",
        "keptUntil": "2033-10-02",
        "keptSoon": False,
        "keptWhy": "Kept until Oct 2033: Doctor keeps documents 1 year",
        "keptWarn": None,
    }


def test_a_documents_save_changes_only_what_it_names_and_its_amount_unsigned(server):
    """S9.8: a save that names some fields leaves the rest as they are, its tags and Keep
    included; a set of tags changed by what it adds keeps the others, and one taken away is
    the saver's, who is named as having taken it away (schema.md §4.1). A document's amount is
    how much was paid, kept without its sign."""
    from edits import change, edit, saved, tag
    from test_documents import png, upload

    from moolakata.store.entities.documents import DocumentTag

    jane = make_user(server, "jane")
    c = sign_in(server, "jane")
    food, work = tag(c, "Food"), tag(c, "Work")
    rid = upload(c, png((5, 1, 5))).json()["id"]
    path = f"/ui/api/documents/{rid}"
    saved(edit(c, "Docmt", path, tagIds=[food], keep=True))
    got = saved(edit(c, "Docmt", path, notes="Lunch"))
    assert (got["notes"], got["tagIds"], got["keep"]) == ("Lunch", [food], True)
    got = saved(change(c, "Docmt", c.get(path).json(), tagIds={"add": [work]}))
    assert (got["tags"], got["keep"]) == (["food", "work"], True)
    got = saved(edit(c, "Docmt", path, tagIds=[work], amount="-42.18"))
    assert (got["tags"], got["amount"]) == (["work"], "42.18")
    with server.db.read(unscoped="test") as s:
        gone = s.get(DocumentTag, (rid, food))
        assert (gone.deleted, gone.deletedById) == (True, jane.id)


def test_a_document_is_deleted_only_by_its_owner_who_is_named_in_activity(server):
    """S9.7: someone who may write what a document is kept with may not delete it, before
    anything else is asked: it is its owner's to delete, once nothing links to it. Its row
    names who deleted it (schema.md §4.1), and Activity says so (S10.8)."""
    from edits import attach, detach, drop, saved, share
    from test_documents import png, upload

    jane = make_user(server, "jane")
    john = make_user(server, "john")
    c, j = sign_in(server, "jane"), sign_in(server, "john")
    acct = new_account(c)
    t = add(c, acct["id"], "-5.00", "2026-10-02")
    rid = upload(c, png((5, 2, 5))).json()["id"]
    saved(attach(c, rid, t["id"]))
    assert share(c, "account", acct["id"], users={john.id: "write"}).status_code == 200
    assert j.get(f"/ui/api/documents/{rid}").json()["access"]["writable"]
    r = drop(j, "Docmt", f"/ui/api/documents/{rid}")
    (err,) = r.json()["errors"]
    assert (r.status_code, err["code"], err["message"]) == (
        403,
        "document-owner-only",
        "Only the document's owner can do this.",
    )
    assert detach(c, rid, t["id"]).status_code == 200
    assert drop(c, "Docmt", f"/ui/api/documents/{rid}").status_code == 200
    with server.db.read(unscoped="test") as s:
        assert s.get(Document, rid).deletedById == jane.id
    entry = c.get("/ui/api/activity").json()["items"][0]  # the newest
    assert (entry["kind"], entry["actorId"], entry["text"]) == (
        "document.deleted",
        jane.id,
        "Jane deleted a document",
    )


def test_a_document_attached_to_a_transaction_names_who_did_it_and_tells_the_accounts_owner(
    server,
):
    """S9.3: a document attached to a transaction is a link naming who made it (schema.md
    §4.1), and Activity says so to them and to the owner of the account the transaction is in
    (S10.8), naming that account."""
    from edits import attach, drop, saved, share
    from test_documents import png, upload

    make_user(server, "jane")
    john = make_user(server, "john")
    c, j = sign_in(server, "jane"), sign_in(server, "john")
    acct = new_account(c)
    t = add(c, acct["id"], "-5.00", "2026-10-02")
    assert share(c, "account", acct["id"], users={john.id: "write"}).status_code == 200
    rid = upload(j, png((6, 0, 6))).json()["id"]
    link = saved(attach(j, rid, t["id"]))
    with server.db.read(unscoped="test") as s:
        assert s.get(DocumentLink, link["id"]).linkedById == john.id
    want = {
        "kind": "document.attached",
        "actorId": john.id,
        "subjectKind": "account",
        "subjectId": acct["id"],
        "text": "John attached a document to a transaction in Checking",
    }
    for reader in (c, j):
        entry = reader.get("/ui/api/activity").json()["items"][0]  # the newest
        assert {k: entry[k] for k in want} == want
    # The account's owner is concerned as its owner, not only while she reads the account:
    # once it is deleted, the entry is still hers.
    assert drop(c, "Acct", f"/ui/api/accounts/{acct['id']}", confirm=True).status_code == 200
    kinds = [x["kind"] for x in c.get("/ui/api/activity").json()["items"]]
    assert kinds[:2] == ["account.deleted", "document.attached"]


def test_a_save_attaching_two_documents_tells_the_saver_of_each(server, monkeypatch):
    """S13.8.11.6: once a save is kept, the saver's screens are told of each document it
    attached, however many links one save makes."""
    from edits import _op
    from test_documents import png, upload

    jane = make_user(server, "jane")
    c = sign_in(server, "jane")
    t = add(c, new_account(c)["id"], "-5.00", "2026-10-02")
    first = upload(c, png((6, 1, 6))).json()["id"]
    second = upload(c, png((6, 2, 6))).json()["id"]
    told = []

    def publish(kind, data=None, users=None, **kw):
        # The live stream itself is a boundary: what it was asked to tell, and whom.
        if kind not in NUDGES:
            told.append((kind, data, None if users is None else list(users)))

    monkeypatch.setattr(server.events, "publish", publish)
    ops = [_op("DcLnk", {"documentId": rid, "kind": "transaction", "itemId": t["id"]})
           for rid in (first, second)]  # fmt: skip
    assert c.post("/ui/api/save", json={"ops": ops}).status_code == 200
    # The save's own word that it was kept is the save's rule, not the documents'.
    assert [x for x in told if x[0] != "saved"] == [
        ("document", {"id": first}, [jane.id]),
        ("document", {"id": second}, [jane.id]),
    ]


def test_a_link_to_an_id_of_another_kind_or_a_link_changed_is_refused_in_words(server):
    """S9.3: a link names a record of its kind's table, and is made or taken away, never
    changed: each refused with words the dialog shows."""
    from edits import attach, change, saved
    from test_documents import png, upload

    make_user(server, "jane")
    c = sign_in(server, "jane")
    acct = new_account(c)
    t = add(c, acct["id"], "-5.00", "2026-10-02")
    rid = upload(c, png((6, 3, 6))).json()["id"]
    r = attach(c, rid, t["id"], kind="item")
    (err,) = r.json()["errors"]
    assert (r.status_code, err["field"], err["code"], err["message"]) == (
        422,
        "itemId",
        "id-invalid",
        "Not an id of Item.",
    )
    link = saved(attach(c, rid, t["id"]))
    r = change(c, "DcLnk", link, itemId=acct["id"])
    (err,) = r.json()["errors"]
    assert (r.status_code, err["field"], err["code"], err["message"]) == (
        422,
        None,
        "link-unchanged",
        "Cannot change a link: make one, or take it away.",
    )


def test_a_document_deleted_is_named_to_everyone_who_read_it_and_no_one_else(server, monkeypatch):
    """S12.6, S9.6: its id, so a documents list showing it drops it at once, to everyone its
    access view lets read it: its owner, and John, who reads it through the transaction it was
    kept with, shared with him, though the same save detached it first; not Dave, who reads
    nothing of it. One kept with nothing is its owner's alone to hear."""
    from edits import attach, saved, share
    from test_documents import png, upload

    jane, john, dave = (make_user(server, n) for n in ("jane", "john", "dave"))
    c, j, d = (sign_in(server, n) for n in ("jane", "john", "dave"))
    acct = new_account(c)
    t = add(c, acct["id"], "-5.00", "2026-10-02")
    kept, alone = (upload(c, png(rgb)).json()["id"] for rgb in ((7, 3, 9), (9, 3, 7)))
    saved(attach(c, kept, t["id"]))
    assert share(c, "account", acct["id"], users={john.id: "read"}).status_code == 200
    assert j.get(f"/ui/api/documents/{kept}").status_code == 200
    assert d.get(f"/ui/api/documents/{kept}").status_code == 404
    told = []
    monkeypatch.setattr(
        server.events, "publish", lambda kind, data=None, **kw: told.append((kind, data, kw))
    )

    def deleted(rid: str) -> list:
        return [kw["users"] for kind, data, kw in told if data == {"id": rid, "deleted": True}]

    rec = c.get(f"/ui/api/documents/{kept}").json()
    (link,) = rec["links"]
    ops = [
        {"op": "delete", "entity": "DcLnk", "id": link["id"], "version": link["version"]},
        {"op": "delete", "entity": "Docmt", "id": kept, "version": rec["version"]},
    ]
    assert c.post("/ui/api/save", json={"ops": ops}).status_code == 200
    assert deleted(kept) == [sorted([jane.id, john.id])]
    assert dave.id not in str(told)
    one = c.get(f"/ui/api/documents/{alone}").json()
    op = {"op": "delete", "entity": "Docmt", "id": alone, "version": one["version"]}
    assert c.post("/ui/api/save", json={"ops": [op]}).status_code == 200
    assert deleted(alone) == [[jane.id]]

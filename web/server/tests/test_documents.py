"""Documents (requirements S9.1–S9.7)."""

import io
import os
import stat

import pytest
from conftest import make_user, sign_in
from edits import attach, detach, drop, edit, save_settings, saved, share
from PIL import Image
from test_accounts import add, new_account
from test_store import reencrypted

from moolakata import documents
from moolakata.ids import SYSTEM
from moolakata.store.entities.documents import Document


def png(color=(200, 30, 30), size=(60, 90)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "PNG")
    return out.getvalue()


def jpeg_turned() -> bytes:
    """A photo taken on its side: 90 wide, 60 high, with EXIF saying turn it."""
    img = Image.new("RGB", (90, 60), (10, 120, 200))
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90° clockwise to show
    out = io.BytesIO()
    img.save(out, "JPEG", exif=exif)
    return out.getvalue()


def pdf() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (200, 300), (255, 255, 255)).save(out, "PDF")
    return out.getvalue()


def upload(c, data: bytes, name="document.png"):
    return c.post("/ui/api/documents", files={"file": (name, data, "application/octet-stream")})


@pytest.fixture
def jane(server):
    make_user(server, "jane")
    return sign_in(server, "jane")


def test_types_come_from_the_content(jane):
    r = upload(jane, b"MZ\x90\x00 not a document", name="document.pdf")
    assert r.status_code == 415 and r.json()["errors"][0]["field"] == "file"
    for data, media in (
        (png(), "image/png"),
        (jpeg_turned(), "image/jpeg"),
        (pdf(), "application/pdf"),
    ):
        r = upload(jane, data, name="anything.bin")
        assert r.status_code == 201, r.text
        assert r.json()["mediaType"] == media and r.json()["hasThumbnail"]
    assert documents.sniff(b"\x00\x00\x00\x18ftypheic\x00\x00") == "image/heic"


def test_stored_encrypted_once_and_served_back(server, jane):
    data = png()
    first = upload(jane, data).json()
    again = upload(jane, data, name="copy.png")
    assert again.status_code == 200 and again.json()["id"] == first["id"]
    files = list(server.config.documents_dir.glob("*.mkr"))
    assert len(files) == 1
    raw = files[0].read_bytes()
    assert raw.startswith(b"MKR1") and data not in raw
    r = jane.get(f"/ui/api/documents/{first['id']}/file")
    assert r.status_code == 200 and r.content == data
    assert r.headers["content-type"] == "image/png"
    assert r.headers["content-security-policy"] == "sandbox"
    assert r.headers["content-disposition"].startswith("inline")
    assert r.headers["x-content-type-options"] == "nosniff"
    # Someone else's upload of the same file is their own document, over the same file.
    make_user(server, "john")
    john = sign_in(server, "john")
    theirs = upload(john, data).json()
    assert theirs["id"] != first["id"]
    assert len(list(server.config.documents_dir.glob("*.mkr"))) == 1


def test_a_document_file_is_0600_in_a_0700_folder(server, jane):
    """S14.2: owned by the server's account, mode 0600 in a 0700 directory, a folder made
    looser (by an image or a restore) set back at the next write."""
    folder = server.config.documents_dir
    folder.mkdir(parents=True, exist_ok=True)
    os.chmod(folder, 0o755)
    assert upload(jane, png()).status_code == 201
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    (path,) = folder.glob("*.mkr")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert path.stat().st_uid == os.geteuid()


def test_a_thumbnail_follows_the_photos_orientation(jane):
    rid = upload(jane, jpeg_turned()).json()["id"]
    thumb = jane.get(f"/ui/api/documents/{rid}/thumbnail")
    assert thumb.headers["content-type"] == "image/webp"
    w, h = Image.open(io.BytesIO(thumb.content)).size
    assert h > w, "turned upright"


def test_one_accounts_documents_for_its_page(jane):
    """S12.2.2: an account page's Documents tab lists those kept with the account (a statement)
    or attached to its transactions, and no other."""
    acct, other = new_account(jane)["id"], new_account(jane, name="Other")["id"]
    t = add(jane, acct, "-42.18", "2026-10-02", payee="Blue Bottle")
    away = add(jane, other, "-9.00", "2026-10-02", payee="Elsewhere")
    on_txn, statement, elsewhere, _loose = (
        upload(jane, png((n * 40, 30, 30)), name=f"r{n}.png").json()["id"] for n in range(4)
    )
    saved(attach(jane, on_txn, t["id"]))
    saved(attach(jane, statement, acct, kind="account"))
    saved(attach(jane, elsewhere, away["id"]))
    items = jane.get("/ui/api/documents", params={"account": acct}).json()["items"]
    assert {r["id"] for r in items} == {on_txn, statement}
    assert jane.get("/ui/api/documents", params={"account": "Acct_none"}).json()["items"] == []


def test_attach_suggest_and_share_through_the_transaction(server, jane):
    acct = new_account(jane)
    t = add(jane, acct["id"], "-42.18", "2026-10-02", payee="Blue Bottle Coffee")
    add(jane, acct["id"], "-42.18", "2026-09-01", payee="Too early")
    tipped = add(jane, acct["id"], "-50.00", "2026-10-03", payee="Blue Bottle Coffee")
    rid = upload(jane, png()).json()["id"]
    r = edit(jane, "Docmt", f"/ui/api/documents/{rid}", date="2026-10-02", amount="42.18",
             payee="Blue Bottle")  # fmt: skip
    assert [m["transactionId"] for m in saved(r)["matches"]] == [t["id"], tipped["id"]]
    assert jane.get("/ui/api/documents", params={"show": "inbox"}).json()["items"][0]["id"] == rid
    assert saved(attach(jane, rid, t["id"]))["itemId"] == t["id"]
    assert jane.get(f"/ui/api/documents/{rid}").json()["links"][0]["transactionId"] == t["id"]
    assert jane.get("/ui/api/documents", params={"show": "inbox"}).json()["items"] == []
    page = jane.get("/ui/api/transactions", params={"account": acct["id"]}).json()
    assert {x["id"]: x["documents"] for x in page["items"]}[t["id"]] == 1
    # John sees it once the account is shared with him, and not before.
    make_user(server, "john")
    john = sign_in(server, "john")
    assert john.get(f"/ui/api/documents/{rid}").status_code == 404
    users = {
        u["displayName"]: u["id"]
        for u in jane.get(f"/ui/api/shares/account/{acct['id']}").json()["users"]
    }
    r = share(jane, "account", acct["id"], users={users["John"]: "read"}, groups={})
    assert r.status_code == 200, r.text
    held = john.get(f"/ui/api/documents/{rid}").json()["access"]
    assert not held["writable"] and not held["mine"]
    assert john.get(f"/ui/api/documents/{rid}/file").status_code == 200
    assert drop(john, "Docmt", f"/ui/api/documents/{rid}").status_code == 403
    # A read share shows it and attaches it nowhere: not to John's own transaction (S9.6).
    his = add(john, new_account(john, name="John's")["id"], "-42.18", "2026-10-02")
    r = attach(john, rid, his["id"])
    assert r.status_code == 403 and r.json()["errors"][0]["code"] == "document-read-only"
    # Deleted only by its owner, and only once nothing links to it.
    r = drop(jane, "Docmt", f"/ui/api/documents/{rid}")
    assert r.status_code == 409 and r.json()["errors"][0]["code"] == "document-in-use"
    assert detach(jane, rid, t["id"]).status_code == 200
    assert drop(jane, "Docmt", f"/ui/api/documents/{rid}").status_code == 200
    assert jane.get(f"/ui/api/documents/{rid}").status_code == 404
    assert list(server.config.documents_dir.glob("*.mkr")), "the file stays while a row names it"


def test_attaching_needs_write_on_the_account(server, jane):
    make_user(server, "john")
    john = sign_in(server, "john")
    acct = new_account(jane)
    t = add(jane, acct["id"], "-5.00", "2026-10-02")
    rid = upload(john, png()).json()["id"]
    r = attach(john, rid, t["id"])
    assert r.status_code == 404


def test_a_link_is_made_once_and_never_changed(server, jane):
    from edits import change, create

    acct = new_account(jane)
    t = add(jane, acct["id"], "-5.00", "2026-10-02")
    rid = upload(jane, png()).json()["id"]
    link = saved(attach(jane, rid, t["id"]))
    r = attach(jane, rid, t["id"])
    assert r.status_code == 409 and r.json()["errors"][0]["code"] == "document-attached-already"
    r = change(jane, "DcLnk", link, itemId=acct["id"])
    assert r.json()["errors"][0]["code"] == "link-unchanged"
    # An id of another table than its kind's is refused at the field.
    r = create(jane, "DcLnk", documentId=rid, kind="transaction", itemId=acct["id"])
    assert r.json()["errors"][0]["field"] == "itemId"
    # Taken away, it can be made again.
    assert detach(jane, rid, t["id"]).status_code == 200
    assert saved(attach(jane, rid, t["id"]))["id"] != link["id"]


def test_a_read_share_neither_attaches_nor_detaches(server, jane):
    make_user(server, "john")
    john = sign_in(server, "john")
    acct = new_account(jane)
    t = add(jane, acct["id"], "-5.00", "2026-10-02")
    users = {
        u["displayName"]: u["id"]
        for u in jane.get(f"/ui/api/shares/account/{acct['id']}").json()["users"]
    }
    assert share(jane, "account", acct["id"], users={users["John"]: "read"}).status_code == 200
    mine = upload(john, png(color=(1, 2, 3))).json()["id"]
    r = attach(john, mine, t["id"])
    assert r.status_code == 403 and r.json()["errors"][0]["code"] == "attach-read-only"
    rid = upload(jane, png()).json()["id"]
    saved(attach(jane, rid, t["id"]))
    [link] = john.get(f"/ui/api/documents/{rid}").json()["links"]
    assert not link["access"]["deletable"]
    assert detach(john, rid, t["id"]).status_code == 403


def test_size_limit_is_a_setting(server, jane, admin_client):
    assert save_settings(admin_client, {"documentMaxMb": 1}).status_code == 200
    big = png() + b"\x00" * (1024 * 1024)
    r = upload(jane, big)
    assert r.status_code == 413


def test_reencrypt_carries_the_documents_over(server, jane, keyed_config, master_key):
    data = png((1, 2, 3))
    rid = upload(jane, data).json()["id"]
    server.store = reencrypted(keyed_config, server.store, master_key)
    assert jane.get(f"/ui/api/documents/{rid}/file").content == data


def test_a_reader_sees_only_the_links_they_read_and_how_many_more(server, jane):
    """S9.3: John, reading the joint account, sees the document's joint link and that it is kept
    with one thing more, never what; the reason it is kept is named only from a link he reads. Jane,
    its owner, sees the same of a link John made to his own account, and the document stays out
    of her inbox."""
    from moolakata import ids
    from moolakata.store.entities.accounts import Category

    with server.db.tx(unscoped="test") as s:
        jewels = Category(createdById=SYSTEM,
                          id=ids.new_id("Cat"), name="Jewelry", kind="expense",
                          keepDocumentsYears=7)  # fmt: skip
        coffee = Category(createdById=SYSTEM, id=ids.new_id("Cat"), name="Coffee", kind="expense",
                          keepDocumentsYears=2)  # fmt: skip
        s.add_all([jewels, coffee])
    joint, private = new_account(jane, name="Joint"), new_account(jane, name="Jane private")
    ours = add(jane, joint["id"], "-42.18", "2026-10-02", payee="Blue Bottle",
               categoryId=coffee.id)  # fmt: skip
    hers = add(jane, private["id"], "-42.18", "2026-10-02", payee="Secret Jeweler",
               categoryId=jewels.id)  # fmt: skip
    rid = upload(jane, png((1, 2, 3))).json()["id"]
    assert saved(attach(jane, rid, ours["id"]))
    assert saved(attach(jane, rid, hers["id"]))
    make_user(server, "john")
    john = sign_in(server, "john")
    users = {
        u["displayName"]: u["id"]
        for u in jane.get(f"/ui/api/shares/account/{joint['id']}").json()["users"]
    }
    assert share(jane, "account", joint["id"], users={users["John"]: "write"}).status_code == 200
    seen = john.get(f"/ui/api/documents/{rid}").json()
    assert [x["payee"] for x in seen["links"]] == ["Blue Bottle"]
    assert seen["alsoKeptWith"] == 1 and "Secret Jeweler" not in str(seen)
    assert seen["keptWhy"] == "Kept for something not shared with you"
    mine = jane.get(f"/ui/api/documents/{rid}").json()
    assert len(mine["links"]) == 2 and mine["alsoKeptWith"] == 0
    assert mine["keptWhy"] == "Kept until Oct 2033: Jewelry keeps documents 7 years"
    assert seen["keptUntil"] == mine["keptUntil"], "the file's own date, for whoever reads"
    # John, writing the joint account, keeps it with a transaction of his own as well.
    his = add(john, new_account(john, name="John's")["id"], "-42.18", "2026-10-02")
    assert saved(attach(john, rid, his["id"]))
    assert jane.get(f"/ui/api/documents/{rid}").json()["alsoKeptWith"] == 1
    assert jane.get("/ui/api/documents", params={"show": "inbox"}).json()["items"] == []


def test_a_slow_thumbnail_holds_no_one_elses_write(server, jane, monkeypatch):
    """S9.5: an upload's thumbnail is drawn before its transaction, so another user's save goes
    through while the reader's worker is still drawing it."""
    import threading

    drawing, go = threading.Event(), threading.Event()

    class Slow:
        @staticmethod
        def thumbnail(data, media, *, user):
            drawing.set()
            assert go.wait(30)
            return None

    monkeypatch.setattr(documents, "_parsing", lambda: Slow)
    make_user(server, "john")
    john = sign_in(server, "john")
    acct = new_account(john, name="John's")
    answers = []
    t = threading.Thread(target=lambda: answers.append(upload(jane, png((9, 9, 9)))))
    t.start()
    try:
        assert drawing.wait(30), "the upload reached its thumbnail"
        made = add(john, acct["id"], "-5.00", "2026-10-02", payee="Meanwhile")
        assert made["payee"] == "Meanwhile"
    finally:
        go.set()
        t.join(30)
    assert answers and answers[0].status_code == 201, answers
    assert answers[0].json()["hasThumbnail"] is False, "it keeps its icon"


def test_a_loans_documents_are_kept_on_it_apart_from_its_statements(server):
    """S9.3, R1.6: a document attached to a loan is kept on its account, not as a statement
    (an import's or the connector's); the loan lists its documents alone, to those who see
    the account, and a detached one goes back to the inbox."""
    jane_id = make_user(server, "jane")
    john_id = make_user(server, "john")
    jane, john = sign_in(server, "jane"), sign_in(server, "john")
    loan = new_account(jane, name="Mortgage", type="mortgage")
    doc = upload(jane, png((30, 31, 32)), "closing.png").json()["id"]
    statement = upload(jane, png((33, 34, 35)), "statement.png").json()["id"]
    saved(attach(jane, doc, loan["id"], kind="account"))
    with server.db.tx(unscoped="test") as s:
        documents.attach_account(s, jane_id.id, s.get(Document, statement), loan["id"])
    path = f"/ui/api/accounts/{loan['id']}/documents"
    assert [r["id"] for r in jane.get(path).json()["items"]] == [doc]
    links = {
        rid: [(x["statement"], x["payee"], x["label"]) for x in jane.get(f"/ui/api/documents/{rid}")
              .json()["links"]]
        for rid in (doc, statement)
    }  # fmt: skip
    assert links == {
        doc: [(False, "Document", "A document of Mortgage")],
        statement: [(True, "Statement", "The statement of Mortgage")],
    }
    assert john.get(path).status_code == 404, "not until the account is shared with him"
    assert share(jane, "account", loan["id"], users={john_id.id: "read"}).status_code == 200
    assert [r["id"] for r in john.get(path).json()["items"]] == [doc]
    saved(detach(jane, doc, loan["id"]))
    assert jane.get(path).json()["items"] == []
    inbox = jane.get("/ui/api/documents", params={"show": "inbox"}).json()["items"]
    assert doc in {r["id"] for r in inbox}


def test_the_documents_guide_shares_a_document_through_everything_s9_6_names():
    """S9.6, S9.3: *All* lists every document the reader can see, and *Sharing* names each kind
    of thing a document is seen through, not transactions alone."""
    from moolakata import paths

    guide = (paths.UI / "guides" / "documents.md").read_text()
    show = guide.split("## Show", 1)[1].split("\n## ", 1)[0]
    sharing = " ".join(guide.split("## Sharing", 1)[1].split())
    assert "every document you can see" in " ".join(show.split())
    for kind in ("transaction", "gift", "donation", "item", "loan", "529", "statement", "tax"):
        assert kind in sharing, kind


def test_s9_6_cites_the_tax_books_sharing_for_who_sees_a_tax_documents_file():
    """S9.6 names who sees a tax document's file by the tax book's sharing (S8.14.3), never by
    the documents' own item (S8.16), which says nothing of who may read them."""
    from moolakata import paths

    text = " ".join((paths.ROOT / "docs/requirements/S9-documents.md").read_text().split())
    clause = text.split("a tax document's file by", 1)[1].split(")", 1)[0]
    assert clause.startswith(" whoever can read the tax book")
    assert "S8.14.3" in clause and "S8.16" not in clause


def test_the_list_is_read_a_block_at_a_time_and_filtered_by_its_columns(jane):
    """S13.8.5, S12.2.11: newest first, in blocks that keep what the first read found; its
    out-of-date check; its column filters (?filter=), checked as the server's other lists'."""
    import json

    made = [upload(jane, png(color=(10 * i, 40, 90)), f"r{i}.png").json() for i in range(3)]
    first = jane.get("/ui/api/documents", params={"limit": 2}).json()
    assert first["total"] == 3 and len(first["items"]) == 2
    assert [r["id"] for r in first["items"]] == [made[2]["id"], made[1]["id"]]
    token = first["cursorToken"]
    newer = {"cursorToken": token}
    assert jane.get("/ui/api/documents/newer", params=newer).json() == {"outOfDate": False}
    later = upload(jane, png(color=(250, 250, 10)), "later.png").json()
    rest = jane.get("/ui/api/documents", params={"offset": 2, "cursorToken": token}).json()
    assert [r["id"] for r in rest["items"]] == [made[0]["id"]] and rest["total"] == 3
    assert jane.get("/ui/api/documents/newer", params=newer).json() == {"outOfDate": True}
    # Attached to nothing yet: no value; uploaded today, the reader's day.
    loose = {"filter": json.dumps({"attached": None})}
    assert len(jane.get("/ui/api/documents", params=loose).json()["items"]) == 4
    today = {"filter": json.dumps({"uploaded": {"$period": "today"}})}
    assert jane.get("/ui/api/documents", params=today).json()["total"] == 4
    named = {"filter": json.dumps({"payee": {"$contains": "x"}})}
    assert jane.get("/ui/api/documents", params=named).json()["items"] == []
    bad = jane.get("/ui/api/documents", params={"filter": '{"kept": "x"}'})
    assert (bad.status_code, bad.json()["errors"][0]["code"]) == (400, "filter-invalid")
    assert later["id"] not in [r["id"] for r in first["items"]]


def test_documents_uploaded_go_on_the_rows_ticked_or_every_row_of_a_result(server, jane):
    """S12.2.3, S9.3: Transactions attach documents already uploaded to the rows ticked, or to
    every row of a result but those unticked (S12.20.10), of those the caller may change; a
    document on a row already is left as it is, and Activity counts, per account."""
    from test_sharing import share as share_with

    acct = new_account(jane)
    rows = [
        add(jane, acct["id"], f"-{i}.00", f"2026-10-0{i}", payee=f"Shop {i}") for i in (1, 2, 3)
    ]
    t1, t2, t3 = (t["id"] for t in rows)
    r1 = upload(jane, png()).json()["id"]
    r2 = upload(jane, png(color=(10, 200, 10))).json()["id"]
    saved(attach(jane, r1, t1))

    def counts():
        items = jane.get("/ui/api/transactions", params={"account": acct["id"]}).json()["items"]
        return {x["id"]: x["documents"] for x in items}

    def go(c, **body):
        return c.post("/ui/api/transactions/attach", json=body)

    # The rows ticked: Shop 1 keeps r1 and takes r2; Shop 2 takes both.
    r = go(jane, ids=[t1, t2], documentIds=[r1, r2, r1])
    assert r.status_code == 200, r.text
    assert r.json() == {"changed": 2}
    assert counts() == {t1: 2, t2: 2, t3: 0}
    assert go(jane, ids=[t1, t2], documentIds=[r2]).json() == {"changed": 0}
    # Out of the inbox once attached.
    assert jane.get("/ui/api/documents", params={"show": "inbox"}).json()["items"] == []
    # Every row of a result but those unticked; John's row, shared to read, is passed over.
    make_user(server, "john")
    john = sign_in(server, "john")
    his = new_account(john, name="His", mask="7777")
    theirs = add(john, his["id"], "-8.00", "2026-10-07", payee="Shop 9")
    people = {
        u["displayName"]: u["id"]
        for u in john.get(f"/ui/api/shares/account/{his['id']}").json()["users"]
    }
    share_with(john, "account", his["id"], users={people["Jane"]: "read"})
    first = jane.get("/ui/api/transactions", params={"payee": "shop", "limit": 2}).json()
    assert first["total"] == 4
    result = {"payee": "shop", "cursorToken": first["cursorToken"], "unticked": [t2]}
    r = go(jane, result=result, documentIds=[r1])
    assert r.json() == {"changed": 1}  # Shop 3; Shop 1 has it already
    assert counts() == {t1: 2, t2: 2, t3: 1}
    said = [
        x["text"]
        for x in jane.get("/ui/api/activity", params={"limit": 50}).json()["items"]
        if "attached" in x["text"]
    ]
    assert said[:2] == [
        "Jane attached 1 document to 1 transaction in Checking",
        "Jane attached 2 documents to 2 transactions in Checking",
    ]
    # A row read through a share, named, is refused, and nothing is attached.
    r = go(jane, ids=[t3, theirs["id"]], documentIds=[r2])
    assert r.status_code == 403
    assert counts()[t3] == 1
    # A document the caller can't see; none; the rows ticked and a result together.
    hers_not = upload(john, png(color=(1, 1, 1))).json()["id"]
    assert go(jane, ids=[t3], documentIds=[hers_not]).status_code == 404
    assert go(jane, ids=[t3], documentIds=[]).status_code == 422
    r = go(jane, ids=[t3], result=result, documentIds=[r2])
    assert (r.status_code, r.json()["code"]) == (400, "rows-or-result-not-both")

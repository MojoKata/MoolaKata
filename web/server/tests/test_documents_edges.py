"""Documents' edges (requirements S9): what the module and the routes refuse, at their field or
status, code and words, and the corners the main tests pass by."""

import io
from types import SimpleNamespace

import pytest
from conftest import make_user, sign_in
from edits import attach, change, detach, drop, edit, remove, saved, share
from PIL import Image
from test_accounts import add, new_account
from test_documents import png, upload
from test_reader_worker import huge_png

from moolakata import documents
from moolakata.errors import Problem
from moolakata.ids import SYSTEM
from moolakata.store.entities.documents import Document, DocumentLink


@pytest.fixture
def jane(server):
    make_user(server, "jane")
    return sign_in(server, "jane")


def john_reads(server, jane, account_id: str):
    """John, with Jane's account shared with him to read."""
    make_user(server, "john", sex="male")
    john = sign_in(server, "john")
    users = {
        u["displayName"]: u["id"]
        for u in jane.get(f"/ui/api/shares/account/{account_id}").json()["users"]
    }
    assert share(jane, "account", account_id, users={users["John"]: "read"}).status_code == 200
    return john


def refused(r, field, code, words, status):
    assert r.status_code == status, r.text
    e = r.json()["errors"][0]
    assert (e["field"], e["code"], e["message"]) == (field, code, words)


@pytest.mark.parametrize(
    ("head", "media"),
    [
        (b"%PDF-1.7\n", "application/pdf"),
        (b"\xff\xd8\xff\xe0", "image/jpeg"),
        (b"\x89PNG\r\n\x1a\n", "image/png"),
        (b"RIFF\x00\x00\x00\x00WEBPVP8 ", "image/webp"),
        (b"RIFF\x00\x00\x00\x00WAVEfmt ", None),
        # Every brand a HEIF image or image sequence carries (ISO/IEC 23008-12).
        (b"\x00\x00\x00\x18ftypheic", "image/heic"),
        (b"\x00\x00\x00\x18ftypheix", "image/heic"),
        (b"\x00\x00\x00\x18ftypheim", "image/heic"),
        (b"\x00\x00\x00\x18ftypheis", "image/heic"),
        (b"\x00\x00\x00\x18ftypmif1", "image/heic"),
        (b"\x00\x00\x00\x18ftypmsf1", "image/heic"),
        (b"\x00\x00\x00\x18ftypisom", None),
        (b"GIF89a", None),
        (b"", None),
    ],
)
def test_a_files_type_is_read_from_its_first_bytes(head, media):
    assert documents.sniff(head) == media


def test_a_thumbnail_of_an_image_past_the_pixel_cap_is_refused_not_left_out():
    """S9.8.4.3: the refusal reaches the upload, which no broken picture does."""
    with pytest.warns(Image.DecompressionBombWarning), pytest.raises(Problem) as e:
        documents.thumbnail(huge_png(10_000, 5_000), "image/png")
    assert (e.value.code, e.value.detail) == (
        "image-too-large",
        "Too large: the image must be at most 40 million pixels.",
    )


def picture(data: bytes) -> Image.Image:
    return Image.open(io.BytesIO(data))


def test_an_image_of_exactly_the_pixel_cap_is_drawn_and_one_pixel_more_is_refused_at_the_file():
    """S9.8.4.3: the cap is 40 million pixels, itself taken; past it the refusal is at the
    upload's file."""
    out = io.BytesIO()
    Image.new("L", (8_000, 5_000), 200).save(out, "PNG")
    assert picture(documents.thumbnail(out.getvalue(), "image/png")).size == (360, 225)
    with pytest.warns(Image.DecompressionBombWarning), pytest.raises(Problem) as e:
        documents.thumbnail(huge_png(40_000_001, 1), "image/png")
    (err,) = e.value.errors
    assert (err.field, err.code, err.message) == (
        "file", "image-too-large", "Too large: the image must be at most 40 million pixels."
    )  # fmt: skip


def page_pdf(w: float, h: float) -> bytes:
    """A one-page PDF whose page claims w × h points, its lower left quarter black."""
    content = f"0 0 0 rg 0 0 {w / 2} {h / 2} re f"
    objs = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {w} {h}] /Contents 4 0 R >>",
        f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
    ]
    out = "%PDF-1.4\n"
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n"
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    return out.encode()


def test_a_pdfs_page_is_drawn_at_the_thumbnails_size():
    """S9.5: a letter page, 612 × 792 points, is drawn 360 high, and its width of 278.2 pixels
    is rounded up to 279 as the page is drawn; one drawn larger and shrunk to fit would be
    278 wide."""
    assert picture(documents.thumbnail(page_pdf(612, 792), "application/pdf")).size == (279, 360)


def test_a_pdfs_page_is_drawn_within_the_pixel_cap_whatever_size_it_claims():
    """S9.8.4.3: a page claiming a million points a side is drawn at 40 million pixels at
    most, never more (which could not be drawn) nor less, and its thumbnail is the usual
    size."""
    assert picture(documents.thumbnail(page_pdf(1e6, 1e6), "application/pdf")).size == (360, 360)


def test_a_pdf_page_of_no_area_or_under_a_square_point_still_gets_a_thumbnail():
    """S9.5: a page whose box is empty, or flat, is drawn as the letter page PDF readers take
    it for; one under a square point is drawn too, scaled up to the usual size; one far
    smaller still gets a picture, however few its pixels. None is left without one."""
    for w, h in ((0, 0), (612, 0)):
        assert picture(documents.thumbnail(page_pdf(w, h), "application/pdf")).size == (279, 360)
    assert picture(documents.thumbnail(page_pdf(0.5, 0.5), "application/pdf")).size == (360, 360)
    assert documents.thumbnail(page_pdf(0.001, 0.001), "application/pdf") is not None


def test_a_thumbnail_and_a_photo_shown_as_jpeg_are_opaque_rgb():
    """S9.1, S9.5: a picture with transparency is drawn without it, as JPEG has none and
    the thumbnail's WebP keeps none."""
    out = io.BytesIO()
    Image.new("RGBA", (60, 40), (200, 30, 30, 90)).save(out, "PNG")
    see_through = out.getvalue()
    assert picture(documents.thumbnail(see_through, "image/png")).mode == "RGB"
    shown = picture(documents.as_jpeg(see_through))
    assert (shown.format, shown.mode, shown.size) == ("JPEG", "RGB", (60, 40))


def test_a_file_whose_bytes_are_not_the_ones_uploaded_is_refused_as_it_is_read(server, jane):
    """S9.4: the plaintext's hash is checked as it streams."""
    from moolakata.keys.files import FileError

    rid = upload(jane, png((1, 2, 3))).json()["id"]
    with server.db.read(unscoped="test") as s:
        r = s.get(Document, rid)
        s.expunge(r)
    assert documents.whole(server, r) == png((1, 2, 3))
    r.sha256 = "0" * 64
    with pytest.raises(FileError, match="the document's file is not the one uploaded"):
        documents.whole(server, r)


def test_a_document_shared_to_read_is_kept_with_none_of_the_readers_things(server, jane):
    """S9.6: John reads Jane's document through her account, and keeps it with none of his own
    items, refused at the field."""
    from test_assets import item

    acct = new_account(jane)
    t = add(jane, acct["id"], "-42.18", "2026-10-02")
    rid = upload(jane, png((4, 5, 6))).json()["id"]
    saved(attach(jane, rid, t["id"]))
    john = john_reads(server, jane, acct["id"])
    coll = new_account(john, name="Collectibles", type="collectibles")
    watch = item(john, coll["id"], name="Watch")
    r = edit(john, "Item", f"/ui/api/items/{watch['id']}", documentIds={"add": [rid], "remove": []})
    refused(
        r,
        "documentIds",
        "document-read-only",
        "That document is shared with you to read: it cannot be attached to anything else.",
        403,
    )


def test_a_document_taken_off_an_item_and_put_back_is_a_new_link(server, jane):
    """S1.10.1, S9.3: a link is a record of its own, never changed: put back, it is a new one,
    and the one taken away stays deleted."""
    from test_assets import item

    coll = new_account(jane, name="Collectibles", type="collectibles")
    watch = item(jane, coll["id"], name="Watch")
    rid = upload(jane, png((7, 8, 9))).json()["id"]
    path = f"/ui/api/items/{watch['id']}"
    for add_, remove_ in (([rid], []), ([], [rid]), ([rid], [])):
        saved(edit(jane, "Item", path, documentIds={"add": add_, "remove": remove_}))
    with server.db.read(unscoped="test") as s:
        rows = s.query(DocumentLink).filter_by(documentId=rid).all()
        assert sorted((x.kind, x.deleted) for x in rows) == [("item", False), ("item", True)]


def test_a_gifts_document_taken_away_and_put_back_is_a_new_link(server, jane):
    """S9.6, S7.8.1: through the gift's own documents, taken away and put back as a new link."""
    from test_gift_plan_save import gift, person

    g = gift(
        jane, people=[person(jane, "Lisa Doe")], status="given", occasionYear=2026, cost="40.00"
    )
    rid = upload(jane, png((9, 9, 1))).json()["id"]
    for add_, remove_, linked in (([rid], [], 1), ([], [rid], 0), ([rid], [], 1)):
        g = saved(change(jane, "Gift", g, documentIds={"add": add_, "remove": remove_}))
        assert len(jane.get(f"/ui/api/documents/{rid}").json()["links"]) == linked
    with server.db.read(unscoped="test") as s:
        rows = s.query(DocumentLink).filter_by(documentId=rid).all()
        assert sorted((x.kind, x.deleted) for x in rows) == [("gift", False), ("gift", True)]


def test_a_link_to_what_the_reader_cant_see_is_not_found_to_them(server, jane):
    """S9.3: John reads the document through Jane's shared account; its link to her private
    account's transaction is hers to take away, and to him not there."""
    shared, private = new_account(jane), new_account(jane, name="Private")
    t = add(jane, shared["id"], "-42.18", "2026-10-02")
    hers = add(jane, private["id"], "-42.18", "2026-10-02")
    rid = upload(jane, png((2, 4, 6))).json()["id"]
    saved(attach(jane, rid, t["id"]))
    link = saved(attach(jane, rid, hers["id"]))
    john = john_reads(server, jane, shared["id"])
    refused(remove(john, "DcLnk", link), None, "not-found", "Not found", 404)


@pytest.mark.parametrize(
    ("a", "b", "alike"),
    [
        (None, "Blue Bottle", 0.0),
        ("Blue Bottle", "", 0.0),
        ("AB", "Blue Bottle", 0.0),
        ("Blue Bottle", "of a", 0.0),
        ("Blue Bottle Coffee", "BLUE BOTTLE", 1.0),
        ("Blue Bottle Coffee", "Bottle Shop", 1 / 2),
        # A word of two letters is passed over on either side, one of three counts.
        ("Mr Pho", "Pho Noodle House", 1.0),
        ("Pho Noodle House", "Mr Pho", 1.0),
        # Case-folded: a name printed in capitals is the same words (See GH #747).
        ("Straße Market", "STRASSE MARKET", 1.0),
    ],
)
def test_how_alike_two_payees_are_counts_the_shorters_words(a, b, alike):
    """S9.8.2.6: words of three letters or more; a name with none is like nothing."""
    assert documents._alike(a, b) == alike


def kept_with(server, document_id: str) -> int:
    with server.db.read(unscoped="test") as s:
        return documents.kept_with(s, document_id)


def user_id(server, username: str) -> str:
    from moolakata.store.entities.users import User

    with server.db.read(unscoped="test") as s:
        return s.query(User).filter_by(username=username).one().id


def test_a_file_read_in_many_chunks_is_given_back_whole(server, jane):
    """S9.2: streamed in the chunks it was written in, and joined as they were."""
    from moolakata.keys.files import CHUNK

    data = png((1, 1, 2)) + bytes(range(256)) * (CHUNK // 256 * 2 + 1)
    rid = upload(jane, data).json()["id"]
    with server.db.read(unscoped="test") as s:
        r = s.get(Document, rid)
        s.expunge(r)
    assert len(list(documents.read_file(server, r))) == 3
    assert documents.whole(server, r) == data


def test_the_same_file_again_is_the_owners_live_document_never_a_deleted_one(server, jane):
    """S9.2, S9.7: recorded in the server's own session, as the connector keeps a statement:
    the owner's live document of the file is given back as theirs already; once it is deleted,
    the file again is a new document."""
    data, me = png((7, 1, 7)), user_id(server, "jane")
    first = upload(jane, data).json()["id"]
    with documents.prepared(server, me, "again.png", data) as p, server.db.tx(unscoped="test") as s:
        got = documents.record(s, server, me, p)
        assert (got.document.id, got.existing) == (first, True)
    assert drop(jane, "Docmt", f"/ui/api/documents/{first}").status_code == 200
    with documents.prepared(server, me, "again.png", data) as p, server.db.tx(unscoped="test") as s:
        got = documents.record(s, server, me, p)
        assert got.document.id != first and got.existing is False


def test_a_recorded_file_is_kept_from_the_sweep_until_its_row_is_committed(server, jane):
    """S9.7, S14.6: once recorded, the file is held until its row commits, even past the block
    that wrote it; after, only a row naming it keeps it."""
    me = user_id(server, "jane")
    store = server.files.of(server.config.documents_dir)
    with server.db.tx(unscoped="test") as s:
        with documents.prepared(server, me, "r.png", png((5, 5, 5))) as p:
            documents.record(s, server, me, p)
        name = documents.file_path(server.config.documents_dir, p.fileId).name
        assert store.sweep(set, (".mkr",), grace=-1) == []
    assert [n for n, _ in store.sweep(set, (".mkr",), grace=-1)] == [name]


def test_a_document_is_on_only_the_tax_documents_that_name_it(server, jane):
    """S9.3: a tax document holds the document it names, and no other: that one can't be
    deleted and names the document; its neighbor, on nothing, is deleted, naming who did."""
    from moolakata.ids import new_id
    from moolakata.store.entities.taxes import TaxBook, TaxDocument

    on = upload(jane, png((2, 2, 8))).json()["id"]
    off = upload(jane, png((8, 2, 2))).json()["id"]
    with server.db.tx(unscoped="test") as s:
        book = TaxBook(id=new_id("TaxBk"), ownerId=user_id(server, "jane"), year=2026)
        s.add(book)
        s.flush()
        s.add(TaxDocument(id=new_id("TxDoc"), bookId=book.id, direction="received",
                          form="1099-INT", documentId=on))  # fmt: skip
    assert jane.get(f"/ui/api/documents/{off}").json()["links"] == []
    assert drop(jane, "Docmt", f"/ui/api/documents/{off}").status_code == 200
    with server.db.read(unscoped="test") as s:
        r = s.get(Document, off)
        assert (r.deleted, r.deletedById) == (True, user_id(server, "jane"))
    labels = [x["label"] for x in jane.get(f"/ui/api/documents/{on}").json()["links"]]
    assert labels == ["1099-INT in the 2026 tax book"]
    refused(drop(jane, "Docmt", f"/ui/api/documents/{on}"), None, "document-linked",
            "Detach it from everything first: a document is deleted only when nothing links "
            "to it.", 409)  # fmt: skip


def test_a_link_keeps_a_document_only_with_a_record_of_the_kind_it_names(server, jane):
    """S9.3: a document is kept with a record by a link of that record's kind: a link of
    another kind naming the same id (a row no save makes) puts it on neither, read as the
    server too."""
    from moolakata.ids import new_id

    t = add(jane, new_account(jane)["id"], "-5.00", "2026-10-02")
    item_id = new_id("Item")
    on_gift, on_item = (upload(jane, png(c)).json()["id"] for c in ((3, 8, 3), (8, 3, 8)))
    with server.db.tx(unscoped="test: rows no save makes") as s:
        s.add(DocumentLink(linkedById=SYSTEM, documentId=on_gift, kind="gift", itemId=item_id))
        s.add(DocumentLink(linkedById=SYSTEM, documentId=on_item, kind="item", itemId=t["id"]))
    with server.db.read(unscoped="test") as s:
        assert documents.of_item(s, item_id) == []
        assert [r.id for r in documents.of_item(s, item_id, "gift")] == [on_gift]
        assert documents.documents_of(s, [t["id"]]) == {}


def test_every_transaction_asked_about_has_its_documents_once_however_many_are_asked(server, jane):
    """S9.3: the documents of every transaction asked about are listed, each once, past the
    number read at a time (the 501st here)."""
    t = add(jane, new_account(jane)["id"], "-42.18", "2026-10-02")
    rid = upload(jane, png((5, 3, 6))).json()["id"]
    saved(attach(jane, rid, t["id"]))
    asked = [f"Txn_{i:026d}" for i in range(500)] + [t["id"]]
    with server.db.read(unscoped="test") as s:
        assert documents.documents_of(s, asked) == {t["id"]: [rid]}


def test_a_file_of_no_documents_type_is_refused_by_its_name_at_the_file(jane):
    """S9.1, S9.4: the type is read from the content, whatever the name says."""
    r = upload(jane, b"MZ\x90\x00 not a document", name="document.pdf")
    words = "document.pdf: only PDF, JPEG, PNG, WebP and HEIC files can be documents."
    refused(r, "file", "type-not-allowed", words, 415)


def test_a_documents_name_is_its_files_own_cut_at_200_or_document_when_it_has_none(jane):
    """S9.2: the original name, without the folders it came from."""
    long = upload(jane, png((3, 3, 1)), name="scans/" + "n" * 250 + ".png").json()
    assert long["fileName"] == "n" * 200
    assert upload(jane, png((3, 3, 2)), name="/").json()["fileName"] == "document"


# ---------- the routes (ui/documents.py) ----------


def test_a_document_names_what_it_is_kept_with_leaving_out_what_was_deleted(server, jane):
    """S9.3: each link is named in the document's dialog, a donation by its organization, its
    description or *a cause*; a link to a record deleted, or kept in an account deleted, or a
    tax document of a deleted book, is left out."""
    import datetime as dt
    from decimal import Decimal

    from test_assets import item

    from moolakata.ids import new_id
    from moolakata.store.entities.accounts import Account, Transaction
    from moolakata.store.entities.assets import Item
    from moolakata.store.entities.education import Gift, QualifiedExpense
    from moolakata.store.entities.giving import Donation, Organization
    from moolakata.store.entities.taxes import TaxBook, TaxDocument
    from moolakata.store.entities.users import User

    acct = new_account(jane)
    t = add(jane, acct["id"], "-42.18", "2026-10-02", payee="Corner Store")
    coll = new_account(jane, name="Collectibles", type="collectibles")
    watch = item(jane, coll["id"], name="Watch")
    ring = item(jane, coll["id"], name="Ring")
    statement = new_account(jane, name="Old checking")
    rid = upload(jane, png((3, 1, 4))).json()["id"]
    with server.db.tx(unscoped="test") as s:
        me = s.query(User).filter_by(username="jane").one().id
        red = Organization(id=new_id("Orgzn"), ownerId=me, name="Red Cross")
        gift = Gift(id=new_id("Gift"), ownerId=me, description="Scarf")
        day, cash = dt.date(2026, 3, 1), Decimal("25")
        gifts = [
            Donation(id=new_id("Dnatn"), ownerId=me, date=day, kind="cash", amount=cash, **kw)
            for kw in ({"organizationId": red.id}, {"description": "Food bank"}, {})
        ]
        book = TaxBook(id=new_id("TaxBk"), ownerId=me, year=2026)
        books = QualifiedExpense(id=new_id("QExpn"), accountId=acct["id"], date=day, year=2026,
                                 kind="books", amount=cash, description="Books")  # fmt: skip
        doc = TaxDocument(id=new_id("TxDoc"), bookId=book.id, direction="received",
                          form="W-2", documentId=rid)  # fmt: skip
        s.add_all([red, gift, book])
        s.flush()
        s.add_all([*gifts, doc, books])
        kinds = [("transaction", t["id"]), ("item", watch["id"]), ("item", ring["id"]),
                 ("account", statement["id"]), ("gift", gift.id),
                 ("expense", books.id)]  # fmt: skip
        kinds += [("donation", d.id) for d in gifts]
        for kind, item_id in kinds:
            # The account's is a statement, as an import keeps one (S1.3.3).
            s.add(DocumentLink(linkedById=SYSTEM,
                              id=new_id("DcLnk"), documentId=rid, kind=kind, itemId=item_id,
                              statement=kind == "account"))  # fmt: skip
    # Kept with each of the nine links, of every kind; a tax document holds a document by its
    # own field, not a link.
    assert kept_with(server, rid) == 9
    labels = [x["label"] for x in jane.get(f"/ui/api/documents/{rid}").json()["links"]]
    assert sorted(labels) == sorted([
        "Corner Store",
        "Watch in Collectibles",
        "Ring in Collectibles",
        "The statement of Old checking",
        "Books in Checking",
        "The gift Scarf",
        "The donation to Red Cross",
        "The donation to Food bank",
        "The donation to a cause",
        "W-2 in the 2026 tax book",
    ])  # fmt: skip
    with server.db.tx(unscoped="test") as s:
        for row in (s.get(Transaction, t["id"]), s.get(Item, watch["id"]), s.get(Gift, gift.id),
                    s.get(Account, statement["id"]), s.get(TaxBook, book.id),
                    s.get(QualifiedExpense, books.id),
                    *(s.get(Donation, d.id) for d in gifts)):  # fmt: skip
            row.mark_deleted(SYSTEM)
    labels = [x["label"] for x in jane.get(f"/ui/api/documents/{rid}").json()["links"]]
    assert labels == ["Ring in Collectibles"]
    assert kept_with(server, rid) == 1
    with server.db.tx(unscoped="test") as s:
        s.get(Account, coll["id"]).mark_deleted(SYSTEM)
    assert jane.get(f"/ui/api/documents/{rid}").json()["links"] == []
    assert kept_with(server, rid) == 0


def test_an_upload_and_a_read_again_are_queued_for_the_reader(server, jane, monkeypatch):
    """S9.8.6: an upload waiting to be read, and Read Again, go to the reading queue."""
    queued = []
    monkeypatch.setattr(server, "reader", SimpleNamespace(queue=queued.append))
    rid = upload(jane, png((2, 7, 1))).json()["id"]
    assert jane.post(f"/ui/api/documents/{rid}/read").status_code == 200
    assert queued == [rid, rid]


def test_the_routes_refuse_at_their_field_or_status(server, jane, admin_client):
    """R3.11, S9.1, S9.8.6: an empty file, a document made but by upload, a payee or notes too
    long, Read Again with reading off, a link not there, a missing thumbnail, a transaction
    not there."""
    from edits import new_id, save_settings

    r = jane.post("/ui/api/documents", files={"file": ("r.png", b"", "image/png")})
    refused(r, "file", "file-empty", "Empty file: choose one with something in it.", 422)
    made = {"op": "create", "entity": "Docmt", "id": new_id("Docmt"), "fields": {}}
    refused(jane.post("/ui/api/save", json={"ops": [made]}), None, "document-uploaded",
            "Cannot make a document here: upload its file.", 422)  # fmt: skip
    rid = upload(jane, png((8, 1, 8))).json()["id"]
    got = jane.get(f"/ui/api/documents/{rid}").json()
    refused(change(jane, "Docmt", got, payee="p" * 201), "payee", "payee-too-long",
            "At most 200 characters.", 422)  # fmt: skip
    refused(change(jane, "Docmt", got, notes="n" * 2001), "notes", "document-notes-too-long",
            "At most 2,000 characters.", 422)  # fmt: skip
    assert change(jane, "Docmt", got, payee="p" * 200, notes="n" * 2000).status_code == 200
    assert save_settings(admin_client, {"readReceipts": False}).status_code == 200
    r = jane.post(f"/ui/api/documents/{rid}/read")
    assert (r.status_code, r.json()["code"], r.json()["detail"]) == (
        409, "reading-off",
        "Cannot read this document: reading receipts is off in Settings › Documents."
    )  # fmt: skip
    gone = {"id": "DcLnk_00000000000000000000000000", "version": 1}
    refused(remove(jane, "DcLnk", gone), None, "not-found", "Not found", 404)
    with server.db.tx(unscoped="test") as s:
        s.get(Document, rid).thumbnail = None
    r = jane.get(f"/ui/api/documents/{rid}/thumbnail")
    assert (r.status_code, r.json()["code"]) == (404, "no-thumbnail")
    r = jane.get("/ui/api/transactions/Txn_00000000000000000000000000/documents")
    assert (r.status_code, r.json()["code"]) == (404, "not-found")


def test_a_heic_photo_is_served_as_jpeg_drawn_in_the_worker(server, jane, monkeypatch):
    """S9.1, S9.8.4.2: decoded in the reader's worker, never in the server; one it can't
    decode is refused with the reason."""
    from moolakata import parsing

    heic = b"\x00\x00\x00\x18ftypheic\x00\x00" + b"h" * 100
    r = jane.post("/ui/api/documents", files={"file": ("p.heic", heic, "image/heic")})
    rid = r.json()["id"]
    monkeypatch.setattr(parsing, "as_jpeg", lambda data, user: b"\xff\xd8jpeg")
    got = jane.get(f"/ui/api/documents/{rid}/file")
    assert (got.status_code, got.headers["content-type"], got.content) == (
        200, "image/jpeg", b"\xff\xd8jpeg"
    )  # fmt: skip

    def broken(data, user):
        raise parsing.ReadError("not a photo")

    monkeypatch.setattr(parsing, "as_jpeg", broken)
    got = jane.get(f"/ui/api/documents/{rid}/file")
    assert (got.status_code, got.json()["code"], got.json()["detail"]) == (
        415, "document-unshowable", "The photo cannot be shown: not a photo"
    )  # fmt: skip


def test_a_file_lost_on_disk_is_refused_naming_no_path(server, jane):
    """S13.7.8: the reason, which may name a path on the host, goes to the log only."""
    rid = upload(jane, png((6, 2, 6))).json()["id"]
    with server.db.read(unscoped="test") as s:
        path = documents.file_path(server.config.documents_dir, s.get(Document, rid).fileId)
    path.unlink()
    r = jane.get(f"/ui/api/documents/{rid}/file")
    assert (r.status_code, r.json()["code"], r.json()["detail"]) == (
        500, "document-unreadable", "The document's file cannot be read."
    )  # fmt: skip
    assert str(server.config.documents_dir) not in r.text


def test_a_transactions_documents_are_listed_for_who_reads_it(server, jane):
    acct = new_account(jane)
    t = add(jane, acct["id"], "-42.18", "2026-10-02")
    rid = upload(jane, png((5, 3, 5))).json()["id"]
    saved(attach(jane, rid, t["id"]))
    got = jane.get(f"/ui/api/transactions/{t['id']}/documents").json()["items"]
    assert [x["id"] for x in got] == [rid]


def test_a_document_the_user_doesnt_read_is_not_found_in_any_session(server, jane):
    """S9.6: to someone it isn't shared with, a document is not there, never saying whether it
    exists; in the server's own session too, where only the access view tells."""
    rid = upload(jane, png((4, 4, 1))).json()["id"]
    make_user(server, "john")
    r = sign_in(server, "john").get(f"/ui/api/documents/{rid}")
    assert (r.status_code, r.json()["code"], r.json()["detail"]) == (404, "not-found", "Not found")
    with server.db.read(unscoped="test") as s, pytest.raises(Problem) as e:
        documents.get(s, user_id(server, "john"), rid)
    assert (e.value.status, e.value.code, e.value.detail) == (404, "not-found", "Not found")


def test_only_a_documents_owner_deletes_it_not_who_changes_it_through_what_its_kept_with(
    server, jane
):
    """S9.6: John may change Jane's document through her account shared with him to write, and
    only she deletes it; to a reader the same."""
    acct = new_account(jane)
    t = add(jane, acct["id"], "-42.18", "2026-10-02")
    rid = upload(jane, png((6, 1, 1))).json()["id"]
    saved(attach(jane, rid, t["id"]))
    make_user(server, "john")
    john = sign_in(server, "john")
    users = {
        u["displayName"]: u["id"]
        for u in jane.get(f"/ui/api/shares/account/{acct['id']}").json()["users"]
    }
    words = "Only the document's owner can do this."
    for level in ("write", "read"):
        assert share(jane, "account", acct["id"], users={users["John"]: level}).status_code == 200
        assert john.get(f"/ui/api/documents/{rid}").json()["access"]["writable"] == (
            level == "write"
        )
        refused(
            drop(john, "Docmt", f"/ui/api/documents/{rid}"), None, "document-owner-only", words, 403
        )


def test_a_document_shared_to_read_is_attached_to_nothing_refused_where_its_named(server, jane):
    """S9.6: John reads Jane's document and attaches it to nothing of his: not by a link, nor as
    his own tax document's file, refused at the field naming the document."""
    from edits import make
    from test_taxbooks import book

    acct = new_account(jane)
    t = add(jane, acct["id"], "-42.18", "2026-10-02")
    rid = upload(jane, png((6, 2, 1))).json()["id"]
    saved(attach(jane, rid, t["id"]))
    john = john_reads(server, jane, acct["id"])
    words = "That document is shared with you to read: it cannot be attached to anything else."
    his = add(john, new_account(john, name="John's")["id"], "-42.18", "2026-10-02")
    refused(attach(john, rid, his["id"]), "documentId", "document-read-only", words, 403)
    taxes = book(john, 2026, [user_id(server, "john")])
    r = make(john, "TxDoc", bookId=taxes["id"], form="W-2", documentId=rid)
    refused(r, "documentId", "document-read-only", words, 403)


def test_a_link_to_an_item_or_a_donation_is_taken_away_by_who_changes_it(server, jane):
    """S9.3: a link is taken away by whoever may change what it names, of each kind."""
    from test_assets import item
    from test_giving import donate, org

    coll = new_account(jane, name="Collectibles", type="collectibles")
    watch = item(jane, coll["id"], name="Watch")
    given = donate(jane, date="2026-04-01", kind="cash",
                   organizationId=org(jane, "Food Bank")["id"], amount="50")  # fmt: skip
    rid = upload(jane, png((6, 3, 1))).json()["id"]
    for kind, item_id in (("item", watch["id"]), ("donation", given["id"])):
        saved(attach(jane, rid, item_id, kind=kind))
        assert detach(jane, rid, item_id).status_code == 200
    assert jane.get(f"/ui/api/documents/{rid}").json()["links"] == []


def test_a_links_account_is_the_live_one_its_live_transaction_is_in(server, jane):
    """The account a link's transaction is in, while both are there; none for a transaction
    deleted, one in an account deleted, or nothing at all."""
    from moolakata.store.entities.accounts import Account, Transaction

    acct, other = new_account(jane), new_account(jane, name="Savings")
    t = add(jane, acct["id"], "-42.18", "2026-10-02")
    gone = add(jane, acct["id"], "-9.00", "2026-10-02")
    held = add(jane, other["id"], "-5.00", "2026-10-02")
    rid = upload(jane, png((6, 4, 1))).json()["id"]
    with server.db.tx(unscoped="test") as s:
        s.get(Transaction, gone["id"]).mark_deleted(SYSTEM)
        s.get(Account, other["id"]).mark_deleted(SYSTEM)

    def account_of(item_id):
        with server.db.read(unscoped="test") as s:
            a = documents._account_of(
                s,
                DocumentLink(linkedById=SYSTEM, documentId=rid, kind="transaction", itemId=item_id),
            )
            return None if a is None else a.id

    assert account_of(t["id"]) == acct["id"]
    assert account_of(gone["id"]) is None
    assert account_of(held["id"]) is None
    assert account_of("Txn_00000000000000000000000000") is None


def test_a_link_is_made_once_by_who_attaches_it_and_taken_away_by_who_changes_its_target(
    server, jane
):
    """S9.3, S9.6: attached twice, the second is refused at the field; a reader of what a link
    names can't take it away; the link names who made it and, taken away, who took it."""
    acct = new_account(jane)
    t = add(jane, acct["id"], "-42.18", "2026-10-02")
    rid = upload(jane, png((6, 5, 1))).json()["id"]
    link = saved(attach(jane, rid, t["id"]))
    words = "The document is attached to that already."
    refused(attach(jane, rid, t["id"]), "itemId", "already-attached", words, 409)
    john = john_reads(server, jane, acct["id"])
    words = "Only who can change it can take its document away."
    refused(remove(john, "DcLnk", link), None, "detach-read-only", words, 403)
    assert detach(jane, rid, t["id"]).status_code == 200
    me = user_id(server, "jane")
    with server.db.read(unscoped="test") as s:
        ln = s.get(DocumentLink, link["id"])
        assert (ln.linkedById, ln.deleted, ln.deletedById) == (me, True, me)


def test_a_document_taken_off_an_item_is_that_documents_link_to_that_item_alone(server, jane):
    """S1.10.1: a document taken off one item stays on another, and another document stays on the
    first; each link names who attached it and, taken off, who took it."""
    from test_assets import item

    coll = new_account(jane, name="Collectibles", type="collectibles")
    watch, ring = (item(jane, coll["id"], name=n)["id"] for n in ("Watch", "Ring"))
    a, b = (upload(jane, png(c)).json()["id"] for c in ((7, 1, 1), (7, 2, 2)))

    def documents(item_id, add_, remove_):
        path = f"/ui/api/items/{item_id}"
        saved(edit(jane, "Item", path, documentIds={"add": add_, "remove": remove_}))

    documents(watch, [a, b], [])
    documents(ring, [a, b], [])
    # Taken off in both orders, so a link found by fewer than all three keys is the wrong one
    # in one of them, whichever the database lists first.
    documents(ring, [], [a])
    documents(watch, [], [b])
    me = user_id(server, "jane")
    with server.db.read(unscoped="test") as s:
        rows = s.query(DocumentLink).filter(DocumentLink.documentId.in_([a, b])).all()
        assert {(x.documentId, x.itemId): (x.kind, x.linkedById, x.deletedById) for x in rows} == {
            (a, watch): ("item", me, None),
            (a, ring): ("item", me, me),
            (b, watch): ("item", me, me),
            (b, ring): ("item", me, None),
        }


def test_a_document_is_kept_on_an_account_or_its_item_only_by_who_changes_the_account(server, jane):
    """S9.6: John reads Jane's collectibles account; none of his documents is kept on it as a
    statement, nor put on or taken off its item, refused as the account's."""
    from test_assets import item

    from moolakata.store.entities.assets import Item

    coll = new_account(jane, name="Collectibles", type="collectibles")
    watch = item(jane, coll["id"], name="Watch")
    john = john_reads(server, jane, coll["id"])
    rid = upload(john, png((7, 3, 3))).json()["id"]
    who = user_id(server, "john")
    with server.db.tx(user=who) as s:
        r, it = s.get(Document, rid), s.get(Item, watch["id"])
        for keep in (
            lambda: documents.attach_account(s, who, r, coll["id"]),
            lambda: documents.attach_item(s, who, r, it),
            lambda: documents.detach_item(s, who, r, it),
        ):
            with pytest.raises(Problem) as e:
                keep()
            assert (e.value.status, e.value.code, e.value.detail) == (
                403,
                "share-read-only",
                "You can read this account but not change it.",
            )


def keep(c, g, add_, remove_):
    """A gift with documents kept with it and taken off, as its draft saves them."""
    return saved(change(c, "Gift", g, documentIds={"add": add_, "remove": remove_}))


def test_a_document_shared_to_read_is_kept_with_none_of_the_readers_gifts_or_donations(
    server, jane
):
    """S9.6: John reads Jane's document and keeps it with no gift or donation of his, refused at
    the field naming the documents."""
    from edits import make
    from test_gift_plan_save import gift, person
    from test_giving import org

    acct = new_account(jane)
    t = add(jane, acct["id"], "-42.18", "2026-10-02")
    rid = upload(jane, png((8, 3, 1))).json()["id"]
    saved(attach(jane, rid, t["id"]))
    john = john_reads(server, jane, acct["id"])
    words = "That document is shared with you to read: it cannot be attached to anything else."
    g = gift(
        john, people=[person(john, "Lisa Doe")], status="given", occasionYear=2026, cost="40.00"
    )
    r = change(john, "Gift", g, documentIds={"add": [rid], "remove": []})
    refused(r, "documentIds", "document-read-only", words, 403)
    r = make(john, "Dnatn", date="2026-04-01", kind="cash", amount="50",
             organizationId=org(john, "Food Bank")["id"], documentIds=[rid])  # fmt: skip
    refused(r, "documentIds", "document-read-only", words, 403)


def test_a_document_taken_off_a_gift_is_that_documents_link_to_that_gift_alone(server, jane):
    """S7.8.1, S9.6: a document taken off one gift stays on another, and another document stays
    on the first; each gift lists its own; each link names who kept it there and, taken off,
    who took it."""
    from test_gift_plan_save import gift, person

    lisa = person(jane, "Lisa Doe")
    g1, g2 = (gift(jane, people=[lisa], description=d) for d in ("Scarf", "Book"))
    a, b = (upload(jane, png(c)).json()["id"] for c in ((8, 4, 1), (8, 5, 2)))
    g1, g2 = keep(jane, g1, [a, b], []), keep(jane, g2, [a, b], [])
    # Taken off in both orders, so a link found by fewer than all three keys is the wrong one
    # in one of them, whichever the database lists first.
    g2 = keep(jane, g2, [], [a])
    g1 = keep(jane, g1, [], [b])
    assert [d["id"] for d in g1["documents"]] == [a]
    assert [d["id"] for d in g2["documents"]] == [b]
    me = user_id(server, "jane")
    with server.db.read(unscoped="test") as s:
        rows = s.query(DocumentLink).filter(DocumentLink.documentId.in_([a, b])).all()
        assert {(x.documentId, x.itemId): (x.kind, x.linkedById, x.deletedById) for x in rows} == {
            (a, g1["id"]): ("gift", me, None),
            (a, g2["id"]): ("gift", me, me),
            (b, g1["id"]): ("gift", me, me),
            (b, g2["id"]): ("gift", me, None),
        }


def in_both_row_orders(server, read):
    """`read()` twice: with SQLite's rows turned round where a query asks no order
    (`reverse_unordered_selects`), then as it gives them, so a result that leans on an order
    the store never promises differs in one of the two; the second leaves the connection as
    it was."""
    from sqlalchemy import event

    out = []
    for reverse in ("ON", "OFF"):

        def order(conn, reverse=reverse):
            conn.exec_driver_sql(f"PRAGMA reverse_unordered_selects = {reverse}")

        event.listen(server.db.engine, "begin", order)
        try:
            out.append(read())
        finally:
            event.remove(server.db.engine, "begin", order)
    return out


def test_a_gifts_documents_are_listed_in_the_order_they_were_uploaded(server, jane):
    """Oldest upload first, whatever order they were kept with the gift in, the rows were
    written in, or the store gives them in."""
    import datetime as dt

    from test_gift_plan_save import gift, person

    g = gift(
        jane, people=[person(jane, "Lisa Doe")], status="given", occasionYear=2026, cost="40.00"
    )
    a, b, c = (upload(jane, png(x)).json()["id"] for x in ((8, 6, 1), (8, 6, 2), (8, 6, 3)))
    for rid in (b, c, a):
        g = keep(jane, g, [rid], [])
    day = dt.datetime(2026, 10, 2, 9, tzinfo=dt.UTC)
    with server.db.tx(unscoped="test") as s:
        for rid, minutes in ((c, 0), (a, 1), (b, 2)):
            s.get(Document, rid).createdAt = day + dt.timedelta(minutes=minutes)

    def documents():
        [x] = [x for x in jane.get("/ui/api/gifts").json()["items"] if x["id"] == g["id"]]
        return [d["id"] for d in x["documents"]]

    # Whatever order the store gives three rows in, turned round it is another, so c, a, b
    # in both reads is the upload order and not the store's.
    assert in_both_row_orders(server, documents) == [[c, a, b], [c, a, b]]


def suggested(server, c, document_id: str) -> list[str]:
    """The transactions a document's dialog offers (S9.8.2.6), best first, the same whichever
    order the store gives its rows in."""
    first, again = in_both_row_orders(
        server,
        lambda: [
            m["transactionId"] for m in c.get(f"/ui/api/documents/{document_id}").json()["matches"]
        ],
    )
    assert first == again, "an order the store does not promise decided it"
    return first


def document(c, n: int, day: str, payee: str = "Blue Bottle Coffee", amount: str = "40.00") -> str:
    rid = upload(c, png((n, 90, 90))).json()["id"]
    saved(edit(c, "Docmt", f"/ui/api/documents/{rid}", date=day, amount=amount, payee=payee))
    return rid


def test_a_document_suggests_its_amount_within_5_days_either_side_or_up_to_a_quarter_more(
    server, jane
):
    """S9.8.2.6: transactions of its amount from 5 days before its date to 5 after, those days
    taken, and one up to 25% larger for a tip, 25% itself taken; never one it is attached to,
    nor one in an account the user only reads."""
    acct = new_account(jane)["id"]

    def txn(day, amount="-40.00", payee="Kroger"):
        return add(jane, acct, amount, day, payee=payee)["id"]

    rid = document(jane, 1, "2026-06-10")
    txn("2026-06-04")
    before = txn("2026-06-05")
    after = txn("2026-06-15", payee="Blue Market")
    txn("2026-06-16")
    assert suggested(server, jane, rid) == [after, before]
    # A tip of exactly a quarter, between a cent too little and a cent too much; one already
    # attached; and Jane's read share of John's account, of the same amount and day.
    rid = document(jane, 2, "2026-07-10", payee="Corner Market")
    tip = txn("2026-07-10", "-50.00")
    txn("2026-07-10", "-50.01")
    txn("2026-07-10", "-39.99")
    saved(attach(jane, rid, txn("2026-07-10")))
    make_user(server, "john", sex="male")
    john = sign_in(server, "john")
    his = new_account(john, name="John's")["id"]
    add(john, his, "-40.00", "2026-07-10", payee="Corner Market")
    users = {
        u["displayName"]: u["id"] for u in john.get(f"/ui/api/shares/account/{his}").json()["users"]
    }
    assert share(john, "account", his, users={users["Jane"]: "read"}).status_code == 200
    assert jane.get("/ui/api/transactions", params={"account": his}).json()["items"], (
        "Jane reads it"
    )
    assert suggested(server, jane, rid) == [tip]


def test_a_documents_suggestions_rank_by_days_apart_less_how_alike_the_payees_a_tip_counting_two(
    server, jane
):
    """S9.8.2.6: the best three, by days apart, a tipped amount counting as two days more,
    less how alike the payees are (0 to 1)."""
    acct = new_account(jane)["id"]

    def txn(day, amount="-40.00", payee="Kroger"):
        return add(jane, acct, amount, day, payee=payee)["id"]

    rid = document(jane, 1, "2026-08-10")
    same = txn("2026-08-10", payee="Blue Bottle Coffee")  # -1
    other = txn("2026-08-10")  # 0
    tipped = txn("2026-08-10", "-45.00")  # 2
    txn("2026-08-13")  # 3: a fourth, not offered
    assert suggested(server, jane, rid) == [same, other, tipped]
    rid = document(jane, 2, "2026-09-10")
    near = txn("2026-09-12", payee="Blue Market")  # 2 - 1/2
    tipped = txn("2026-09-10", "-45.00")  # 2
    far = txn("2026-09-13", payee="Blue Market")  # 3 - 1/2
    assert suggested(server, jane, rid) == [near, tipped, far]

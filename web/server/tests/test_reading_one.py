"""One document through the reading queue (requirements S9.8.4, S12.6): the document picked up,
its file read as its owner's, of its type, a document's or a statement's way, the picture the
upload couldn't draw drawn, how it was read kept, and its owner's screens told as the reading
starts and ends; what was read saved on it (S9.8.1, S9.8.2.5.3), a statement's way or a
document's; its text found by a search; and what came in while reading was off queued once it
is on. The worker process and the quick worker's drawing are the outside boundary: each is
replaced by a function that records what it is asked; the documents, their files and their rows
are real."""

import datetime as dt

import pytest
from conftest import make_user, sign_in
from test_documents import png, upload

from moolakata.documents import ocr, reading
from moolakata.documents.reading import Reader, Worker
from moolakata.ids import SYSTEM
from moolakata.store.entities.documents import Document

ENGINE = "RapidOCR 3.4.0 (ONNX Runtime 1.22.0)"


@pytest.fixture
def jane(server):
    make_user(server, "jane")
    return sign_in(server, "jane")


def row(server, rid):
    with server.db.read(unscoped="test") as s:
        r = s.get(Document, rid)
        s.expunge(r)
        return r


def asking(asked, lines, method="text", during=None):
    """A worker's read that records what it is asked and answers these lines."""

    def read(data, media, limit=reading.TIME_LIMIT, pages=None, *, user, check=False):
        asked.append((data, media, limit, pages, user, check))
        if during:
            during()
        return ("ok", lines, method, ENGINE, None)

    return read


PICTURE = b"RIFF\x10\x00\x00\x00WEBPVP8 drawn"


@pytest.fixture
def drawing(monkeypatch):
    """`drawing()`: from here on, the quick worker's drawing of a picture records what it is
    asked and draws PICTURE (the upload before it draws its own); the list of what it was
    asked."""
    from moolakata import parsing

    def start():
        drawn = []
        monkeypatch.setattr(
            parsing,
            "thumbnail",
            lambda data, media, user: drawn.append((data, media, user)) or PICTURE,
        )
        return drawn

    return start


def test_a_document_left_reading_is_read_its_owner_told_as_it_starts_and_ends(
    server, jane, monkeypatch
):
    """S9.8.4.1, S12.6: a document a stopped server left *Reading…* is read when it comes round
    again; its owner's streams are told that document changed as its reading starts (it shows
    *Reading…*) and again once it is read."""
    rid = upload(jane, png((21, 22, 23))).json()["id"]
    with server.db.tx(unscoped="test") as s:
        r = s.get(Document, rid)
        r.readStatus, owner = "reading", r.ownerId
    told = []
    monkeypatch.setattr(
        server.events,
        "publish",
        lambda kind, data=None, users=None, **kw: told.append((kind, data, users)),
    )
    seen = []

    def as_it_is_read():
        seen.append((list(told), row(server, rid).readStatus))

    w = Worker()
    w.read = asking([], ["TOTAL 4.00"], during=as_it_is_read)
    Reader(server, workers=1).read_one(rid, w)
    one = ("document", {"id": rid}, [owner])
    assert seen == [([one], "reading")], "told as it starts, before the file is read"
    assert told == [one, one]
    assert row(server, rid).readStatus == "read"


def test_a_document_is_read_and_drawn_as_its_owners_file_of_its_type(server, jane, drawing):
    """S9.8.4.2, S9.8.2.1.1: the document's own file, of its type, read in a worker for its
    owner, its total checked against the scan; one the upload couldn't draw (S9.5) is drawn
    from the same file; how it was read and by what is kept on it."""
    data = png((31, 32, 33))
    rid = upload(jane, data).json()["id"]
    with server.db.tx(unscoped="test") as s:
        r = s.get(Document, rid)
        r.thumbnail, owner = None, r.ownerId
    asked = []
    w = Worker()
    w.read = asking(asked, ["TOTAL 3.00"], method="both")
    drawn = drawing()
    Reader(server, workers=1).read_one(rid, w)
    assert asked == [(data, "image/png", reading.TIME_LIMIT, None, owner, True)]
    assert drawn == [(data, "image/png", owner)]
    r = row(server, rid)
    assert (r.readStatus, r.readMethod, r.readEngine) == ("read", "both", ENGINE)
    assert r.thumbnail == PICTURE


def test_a_document_the_upload_drew_is_not_drawn_again(server, jane, drawing):
    rid = upload(jane, png((41, 42, 43))).json()["id"]
    before = row(server, rid).thumbnail
    assert before is not None
    w = Worker()
    w.read = asking([], ["TOTAL 5.00"])
    drawn = drawing()
    Reader(server, workers=1).read_one(rid, w)
    assert drawn == [], "the upload's picture is kept, its file not drawn again"
    assert row(server, rid).thumbnail == before


def test_a_picture_drawn_while_it_was_read_is_kept(server, jane, drawing):
    """A document read twice at once (Read again while it is read, two jobs at a time): the
    picture the first reading put on it stays, never drawn over by the second's."""
    rid = upload(jane, png((51, 52, 53))).json()["id"]
    with server.db.tx(unscoped="test") as s:
        s.get(Document, rid).thumbnail = None
    first = b"RIFF\x10\x00\x00\x00WEBPVP8 first"

    def drawn_meanwhile():
        with server.db.tx(unscoped="test") as s:
            s.get(Document, rid).thumbnail = first

    w = Worker()
    w.read = asking([], ["TOTAL 6.00"], during=drawn_meanwhile)
    drawn = drawing()
    Reader(server, workers=1).read_one(rid, w)
    assert len(drawn) == 1, "drawn, as it had no picture when its reading started"
    assert row(server, rid).thumbnail == first


def test_a_document_pruned_while_it_was_read_is_not_drawn(server, jane, drawing):
    """S14.10.5: a pruned document keeps its row, amounts and links, and shows *File pruned*:
    its picture goes with its file, so one drawn from the file as it was pruned isn't kept
    (See GH #745)."""
    from moolakata.documents import retention

    rid = upload(jane, png((61, 62, 63))).json()["id"]
    with server.db.tx(unscoped="test") as s:
        s.get(Document, rid).thumbnail = None

    def pruned_meanwhile():
        with server.db.tx(unscoped="test") as s:
            r = s.get(Document, rid)
            files = retention.mark_pruned(s, [r], r.ownerId)
        retention.remove_pruned(server, files)

    w = Worker()
    w.read = asking([], ["TOTAL 7.00"], during=pruned_meanwhile)
    drawing()
    Reader(server, workers=1).read_one(rid, w)
    r = row(server, rid)
    assert r.filePrunedAt is not None
    assert r.thumbnail is None


def test_a_statement_is_read_as_its_owners_file_and_keeps_how_it_was_read(server, jane):
    """S1.3.3.2, S9.8.3: a statement kept on its account is read from its own file, of its
    type, for its owner, with a statement's pages and time and no total checked; how it was
    read and by what is kept on it, as a document's is."""
    from test_accounts import new_account

    from moolakata import documents

    acct = new_account(jane)
    data = png((71, 72, 73))
    rid = upload(jane, data).json()["id"]
    with server.db.tx(unscoped="test") as s:
        r = s.get(Document, rid)
        documents.attach_account(s, r.ownerId, r, acct["id"])
        r.date, r.filled, owner = dt.date(2026, 9, 30), "[]", r.ownerId
        reading.read_again(r)
    asked = []
    w = Worker()
    w.read = asking(asked, ["UMB BANK", "ENDING BALANCE 14,210.55"], method="ocr")
    Reader(server, workers=1).read_one(rid, w)
    assert asked == [
        (data, "image/png", reading.STATEMENT_TIME_LIMIT, ocr.STATEMENT_PAGES, owner, False)
    ]
    r = row(server, rid)
    assert (r.readStatus, r.readMethod, r.readEngine) == ("read", "ocr", ENGINE)


def read_as(server, rid, lines):
    """The document's reading saved as the worker gave it: these lines, read from its text."""
    with server.db.tx(unscoped="test") as s:
        reading.save_reading(s, s.get(Document, rid), lines, "text", "test")
    return row(server, rid)


def test_a_documents_date_is_none_before_its_owners_first_account_opened(server, jane):
    """A date on a document before the first of its owner's accounts opened is not its date
    (S9.8.1): the next date on it is, however early anyone else's accounts opened, and an
    account with no opening date sets no bound."""
    from test_accounts import new_account

    from moolakata import clock

    make_user(server, "john")
    john = sign_in(server, "john")
    today = clock.today()
    day = lambda n: (today - dt.timedelta(days=n)).isoformat()  # noqa: E731
    on_document = lambda n: (today - dt.timedelta(days=n)).strftime("%m/%d/%Y")  # noqa: E731
    new_account(john, openingBalance="0.00", openingDate=day(40))
    new_account(jane, openingBalance="0.00", openingDate=day(10))
    new_account(jane, openingBalance="0.00", openingDate=day(20))
    new_account(jane, name="Savings")
    rid = upload(jane, png((81, 82, 83))).json()["id"]
    got = read_as(server, rid, ["CORNER STORE", on_document(30), on_document(15), "TOTAL 8.00"])
    assert got.date == today - dt.timedelta(days=15)


def test_a_merchant_takes_the_payee_its_owner_uses_most_the_first_by_name_among_equals(
    server, jane
):
    """S9.8.2.5.3: of the owner's payees a merchant names equally, the one on the most of
    their transactions; on as many, the first by name."""
    from test_accounts import add, new_account

    acct = new_account(jane)["id"]
    for payee in ("WHOLE FOODS", "Whole Foods", "Whole Foods", "Blue Bottle", "BLUE BOTTLE"):
        add(jane, acct, "-5.00", payee=payee)
    most = upload(jane, png((91, 92, 93))).json()["id"]
    tied = upload(jane, png((94, 95, 96))).json()["id"]
    assert read_as(server, most, ["WHOLE FOODS MARKET", "TOTAL 5.00"]).payee == "Whole Foods"
    assert read_as(server, tied, ["BLUE BOTTLE COFFEE", "TOTAL 5.00"]).payee == "BLUE BOTTLE"


def test_a_merchant_never_takes_a_payee_only_deleted_records_have(server, jane):
    """S9.8.2.5.3: the payees offered are the live transactions' of the owner's live
    accounts; a deleted account's or a deleted transaction's names nothing."""
    from edits import drop, saved
    from test_accounts import add, new_account

    gone = new_account(jane, name="Closed")["id"]
    add(jane, gone, "-5.00", payee="Blue Bottle Coffee Oakland")
    saved(drop(jane, "Acct", f"/ui/api/accounts/{gone}", confirm=True))
    live = new_account(jane)["id"]
    tid = add(jane, live, "-5.00", payee="Kroger Fuel Center")["id"]
    saved(drop(jane, "Txn", f"/ui/api/transactions/{tid}"))
    coffee = upload(jane, png((101, 102, 103))).json()["id"]
    fuel = upload(jane, png((104, 105, 106))).json()["id"]
    # Read in capitals, a merchant is named in title case (S9.8.1).
    assert read_as(server, coffee, ["BLUE BOTTLE COFFEE", "TOTAL 5.00"]).payee == (
        "Blue Bottle Coffee"
    )
    assert read_as(server, fuel, ["KROGER FUEL", "TOTAL 5.00"]).payee == "Kroger Fuel"


def test_a_document_with_no_amount_on_it_is_read_with_none(server, jane):
    """S9.8.1: a document whose text has no amount is read, its amount left empty."""
    rid = upload(jane, png((111, 112, 113))).json()["id"]
    got = read_as(server, rid, ["Thank you for shopping"])
    assert (got.readStatus, got.amount, got.totalChecked) == ("read", None, None)


def test_a_statement_is_a_document_kept_on_an_account_while_it_is_kept_there(server, jane):
    """S1.3.3: a document is read as a statement while it is kept on an account: not another
    document's being so, not its being attached to a transaction, not once taken off."""
    from test_accounts import add, new_account

    from moolakata import documents
    from moolakata.ids import new_id

    acct = new_account(jane)["id"]
    tid = add(jane, acct, "-5.00", payee="Corner Store")["id"]
    kept, plain, on_txn, taken = (
        upload(jane, png((121 + i, 122, 123))).json()["id"] for i in range(4)
    )
    with server.db.tx(unscoped="test") as s:
        owner = s.get(Document, kept).ownerId
        for rid in (kept, taken):
            documents.attach_account(s, owner, s.get(Document, rid), acct)
        documents.link(s, owner, s.get(Document, on_txn), "transaction", tid, new_id("DcLnk"))
        (ln,) = documents.links(s, taken)
        documents.unlink(s, owner, ln)
    with server.db.read(unscoped="test") as s:
        got = {
            rid: reading.is_statement(s, s.get(Document, rid))
            for rid in (kept, plain, on_txn, taken)
        }
    assert got == {kept: True, plain: False, on_txn: False, taken: False}


def test_a_statement_kept_without_the_reader_keeps_how_its_text_was_had(server, jane):
    """S1.3.3.6: a statement kept with its text layer's lines is read from them, its method
    the one given, `text` when none is; with no lines it is not read and not queued."""
    rids = [upload(jane, png((131 + i, 132, 133))).json()["id"] for i in range(3)]
    with server.db.tx(unscoped="test") as s:
        given, none, empty = (s.get(Document, rid) for rid in rids)
        reading.kept_unread(s, given, ["UMB BANK", "ENDING BALANCE 14,210.55"], "ocr")
        reading.kept_unread(s, none, ["UMB BANK"], None)
        reading.kept_unread(s, empty, None, None)
    got = [(r.readStatus, r.readMethod, r.readEngine) for r in map(lambda i: row(server, i), rids)]
    assert got == [("read", "ocr", None), ("read", "text", None), ("off", None, None)]


def test_a_search_finds_every_word_of_its_query_quotes_or_not(server, jane):
    """A search of documents' text finds those with every word of the query, as typed with
    quotes or without (`"blue bottle"`, `142.18`), a quote left open too; a word is left out
    only when it is quotes alone (`XX` is a word), and a query of quotes alone finds none."""
    blue, shirt = (upload(jane, png((141 + i, 142, 143))).json()["id"] for i in range(2))
    read_as(server, blue, ["BLUE BOTTLE COFFEE", "TOTAL 142.18"])
    read_as(server, shirt, ["T-SHIRT SIZE XX", "TOTAL 12.00"])
    queries = ('"blue bottle"', '"bottle', "142.18", "XX", '" ""')
    with server.db.read(unscoped="test") as s:
        got = {q: reading.search(s, q) for q in queries}
    assert got == dict(zip(queries, [{blue}, {blue}, {blue}, {shirt}, set()], strict=True))


def test_reading_turned_on_queues_what_came_in_while_off_in_the_order_it_came(server, jane):
    """S9.8.4.1, S9.8.7: reading turned on queues every document uploaded while it was off, in
    the order they came, whatever their ids' order."""
    from moolakata import settings

    with server.db.tx(unscoped="test") as s:
        settings.put(s, "readReceipts", False, SYSTEM)
    rids = sorted(upload(jane, png((151 + i, 152, 153))).json()["id"] for i in range(3))
    start = dt.datetime(2026, 9, 1, tzinfo=dt.UTC)
    with server.db.tx(unscoped="test") as s:
        for n, rid in enumerate(rids):
            r = s.get(Document, rid)
            assert r.readStatus == "off"
            r.createdAt = start - dt.timedelta(minutes=n)  # the last id came first
    with server.db.tx(unscoped="test") as s:
        assert reading.turned_on(s) == rids[::-1]
    assert [row(server, rid).readStatus for rid in rids] == ["waiting"] * 3


@pytest.mark.parametrize(
    ("lines", "kind"),
    [(["Form 1099-INT 2025"], "tax-form"), (["Statement period 9/1-9/30"], "statement"),
     ([], "photo"), (["Dear Jane"], "other")],
)  # fmt: skip
def test_a_file_uploaded_as_not_a_receipt_has_its_kind_guessed_and_no_fields(
    server, jane, lines, kind
):
    """S9.8, S9.9.1: a file uploaded with Receipt(s)? off is read once, for its kind alone: no
    total checked, no field filled, its text kept for search; a kind a person gave meanwhile
    stays."""
    r = jane.post(
        "/ui/api/documents",
        files={"file": ("p.png", png((51, 52, len(lines))))},
        data={"receipt": "false"},
    ).json()
    asked = []
    w = Worker()
    w.read = asking(asked, [*lines, "TOTAL 9.00"] if lines else [])
    Reader(server, workers=1).read_one(r["id"], w)
    assert asked[0][5] is False  # no total checked against a scan
    got = row(server, r["id"])
    assert got.kind == kind and got.amount is None and got.readStatus == "read"
    assert got.suggested == "{}"


@pytest.mark.parametrize("kind", ["contract", "other", "appraisal"])
def test_a_kind_a_person_gave_is_never_guessed_over(server, jane, kind):
    """S9.9.1, S1.10.1: only a document uploaded with Receipt(s)? off naming no kind, still
    *other* and never read, has its kind guessed; a kind the upload named (an item's picker),
    Other among them, is kept."""
    r = jane.post(
        "/ui/api/documents",
        files={"file": ("c.png", png((61, 62, len(kind))))},
        data={"kind": kind},
    ).json()
    w = Worker()
    w.read = asking([], ["Form 1099-B"])
    Reader(server, workers=1).read_one(r["id"], w)
    assert row(server, r["id"]).kind == kind

"""One receipt through the reading queue (requirements S9.8.4, S12.6): the receipt picked up,
its file read as its owner's, of its type, a receipt's or a statement's way, the picture the
upload couldn't draw drawn, how it was read kept, and its owner's screens told as the reading
starts and ends; what was read saved on it (S9.8.1, S9.8.2.5.3), a statement's way or a
receipt's; its text found by a search; and what came in while reading was off queued once it
is on. The worker process and the quick worker's drawing are the outside boundary: each is
replaced by a function that records what it is asked; the receipts, their files and their rows
are real."""

import datetime as dt

import pytest
from conftest import make_user, sign_in
from test_receipts import png, upload

from moolakata.receipts import ocr, reading
from moolakata.receipts.reading import Reader, Worker
from moolakata.store.entities.receipts import Receipt

ENGINE = "RapidOCR 3.4.0 (ONNX Runtime 1.22.0)"


@pytest.fixture
def jane(server):
    make_user(server, "jane")
    return sign_in(server, "jane")


def row(server, rid):
    with server.db.read(unscoped="test") as s:
        r = s.get(Receipt, rid)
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


def test_a_receipt_left_reading_is_read_its_owner_told_as_it_starts_and_ends(
    server, jane, monkeypatch
):
    """S9.8.4.1, S12.6: a receipt a stopped server left *Reading…* is read when it comes round
    again; its owner's streams are told that receipt changed as its reading starts (it shows
    *Reading…*) and again once it is read."""
    rid = upload(jane, png((21, 22, 23))).json()["id"]
    with server.db.tx(unscoped="test") as s:
        r = s.get(Receipt, rid)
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
    one = ("receipt", {"id": rid}, [owner])
    assert seen == [([one], "reading")], "told as it starts, before the file is read"
    assert told == [one, one]
    assert row(server, rid).readStatus == "read"


def test_a_receipt_is_read_and_drawn_as_its_owners_file_of_its_type(server, jane, drawing):
    """S9.8.4.2, S9.8.2.1.1: the receipt's own file, of its type, read in a worker for its
    owner, its total checked against the scan; one the upload couldn't draw (S9.5) is drawn
    from the same file; how it was read and by what is kept on it."""
    data = png((31, 32, 33))
    rid = upload(jane, data).json()["id"]
    with server.db.tx(unscoped="test") as s:
        r = s.get(Receipt, rid)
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


def test_a_receipt_the_upload_drew_is_not_drawn_again(server, jane, drawing):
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
    """A receipt read twice at once (Read again while it is read, two jobs at a time): the
    picture the first reading put on it stays, never drawn over by the second's."""
    rid = upload(jane, png((51, 52, 53))).json()["id"]
    with server.db.tx(unscoped="test") as s:
        s.get(Receipt, rid).thumbnail = None
    first = b"RIFF\x10\x00\x00\x00WEBPVP8 first"

    def drawn_meanwhile():
        with server.db.tx(unscoped="test") as s:
            s.get(Receipt, rid).thumbnail = first

    w = Worker()
    w.read = asking([], ["TOTAL 6.00"], during=drawn_meanwhile)
    drawn = drawing()
    Reader(server, workers=1).read_one(rid, w)
    assert len(drawn) == 1, "drawn, as it had no picture when its reading started"
    assert row(server, rid).thumbnail == first


@pytest.mark.xfail(
    strict=True,
    reason="mutation bug: a receipt pruned while it is read gets a picture of its pruned file"
    " (See GH #745)",
)
def test_a_receipt_pruned_while_it_was_read_is_not_drawn(server, jane, drawing):
    """S14.10.5: a pruned receipt keeps its row, amounts and links, and shows *File pruned*:
    its picture goes with its file, so one drawn from the file as it was pruned isn't kept."""
    from moolakata.receipts import retention

    rid = upload(jane, png((61, 62, 63))).json()["id"]
    with server.db.tx(unscoped="test") as s:
        s.get(Receipt, rid).thumbnail = None

    def pruned_meanwhile():
        with server.db.tx(unscoped="test") as s:
            r = s.get(Receipt, rid)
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
    read and by what is kept on it, as a receipt's is."""
    from test_accounts import new_account

    from moolakata import receipts

    acct = new_account(jane)
    data = png((71, 72, 73))
    rid = upload(jane, data).json()["id"]
    with server.db.tx(unscoped="test") as s:
        r = s.get(Receipt, rid)
        receipts.attach_account(s, r.ownerId, r, acct["id"])
        r.date, r.filled, owner = dt.date(2026, 9, 30), "[]", r.ownerId
        reading.read_again(s, r)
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
    """The receipt's reading saved as the worker gave it: these lines, read from its text."""
    with server.db.tx(unscoped="test") as s:
        reading.save_reading(s, s.get(Receipt, rid), lines, "text", "test")
    return row(server, rid)


def test_a_receipts_date_is_none_before_its_owners_first_account_opened(server, jane):
    """A date on a receipt before the first of its owner's accounts opened is not its date
    (S9.8.1): the next date on it is, however early anyone else's accounts opened, and an
    account with no opening date sets no bound."""
    from test_accounts import new_account

    from moolakata import clock

    make_user(server, "john")
    john = sign_in(server, "john")
    today = clock.today()
    day = lambda n: (today - dt.timedelta(days=n)).isoformat()  # noqa: E731
    on_receipt = lambda n: (today - dt.timedelta(days=n)).strftime("%m/%d/%Y")  # noqa: E731
    new_account(john, openingBalance="0.00", openingDate=day(40))
    new_account(jane, openingBalance="0.00", openingDate=day(10))
    new_account(jane, openingBalance="0.00", openingDate=day(20))
    new_account(jane, name="Savings")
    rid = upload(jane, png((81, 82, 83))).json()["id"]
    got = read_as(server, rid, ["CORNER STORE", on_receipt(30), on_receipt(15), "TOTAL 8.00"])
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


def test_a_receipt_with_no_amount_on_it_is_read_with_none(server, jane):
    """S9.8.1: a receipt whose text has no amount is read, its amount left empty."""
    rid = upload(jane, png((111, 112, 113))).json()["id"]
    got = read_as(server, rid, ["Thank you for shopping"])
    assert (got.readStatus, got.amount, got.totalChecked) == ("read", None, None)


def test_a_statement_is_a_receipt_kept_on_an_account_while_it_is_kept_there(server, jane):
    """S1.3.3: a receipt is read as a statement while it is kept on an account: not another
    receipt's being so, not its being attached to a transaction, not once taken off."""
    from test_accounts import add, new_account

    from moolakata import receipts
    from moolakata.ids import new_id

    acct = new_account(jane)["id"]
    tid = add(jane, acct, "-5.00", payee="Corner Store")["id"]
    kept, plain, on_txn, taken = (
        upload(jane, png((121 + i, 122, 123))).json()["id"] for i in range(4)
    )
    with server.db.tx(unscoped="test") as s:
        owner = s.get(Receipt, kept).ownerId
        for rid in (kept, taken):
            receipts.attach_account(s, owner, s.get(Receipt, rid), acct)
        receipts.link(s, owner, s.get(Receipt, on_txn), "transaction", tid, new_id("RcLnk"))
        (ln,) = receipts.links(s, taken)
        receipts.unlink(s, owner, ln)
    with server.db.read(unscoped="test") as s:
        got = {
            rid: reading.is_statement(s, s.get(Receipt, rid))
            for rid in (kept, plain, on_txn, taken)
        }
    assert got == {kept: True, plain: False, on_txn: False, taken: False}


def test_a_statement_kept_without_the_reader_keeps_how_its_text_was_had(server, jane):
    """S1.3.3.6: a statement kept with its text layer's lines is read from them, its method
    the one given, `text` when none is; with no lines it is not read and not queued."""
    rids = [upload(jane, png((131 + i, 132, 133))).json()["id"] for i in range(3)]
    with server.db.tx(unscoped="test") as s:
        given, none, empty = (s.get(Receipt, rid) for rid in rids)
        reading.kept_unread(s, given, ["UMB BANK", "ENDING BALANCE 14,210.55"], "ocr")
        reading.kept_unread(s, none, ["UMB BANK"], None)
        reading.kept_unread(s, empty, None, None)
    got = [(r.readStatus, r.readMethod, r.readEngine) for r in map(lambda i: row(server, i), rids)]
    assert got == [("read", "ocr", None), ("read", "text", None), ("off", None, None)]


def test_a_search_finds_every_word_of_its_query_quotes_or_not(server, jane):
    """A search of receipts' text finds those with every word of the query, as typed with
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
    """S9.8.4.1, S9.8.7: reading turned on queues every receipt uploaded while it was off, in
    the order they came, whatever their ids' order."""
    from moolakata import settings

    with server.db.tx(unscoped="test") as s:
        settings.put(s, "readReceipts", False, None)
    rids = sorted(upload(jane, png((151 + i, 152, 153))).json()["id"] for i in range(3))
    start = dt.datetime(2026, 9, 1, tzinfo=dt.UTC)
    with server.db.tx(unscoped="test") as s:
        for n, rid in enumerate(rids):
            r = s.get(Receipt, rid)
            assert r.readStatus == "off"
            r.createdAt = start - dt.timedelta(minutes=n)  # the last id came first
    with server.db.tx(unscoped="test") as s:
        assert reading.turned_on(s) == rids[::-1]
    assert [row(server, rid).readStatus for rid in rids] == ["waiting"] * 3

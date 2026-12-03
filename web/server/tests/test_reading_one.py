"""One receipt through the reading queue (requirements S9.8.4, S12.6): the receipt picked up,
its file read as its owner's, of its type, a receipt's or a statement's way, the picture the
upload couldn't draw drawn, how it was read kept, and its owner's screens told as the reading
starts and ends. The worker process and the quick worker's drawing are the outside boundary:
each is replaced by a function that records what it is asked; the receipts, their files and
their rows are real."""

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
    reason="mutation bug: a receipt pruned while it is read gets a picture of its pruned file",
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

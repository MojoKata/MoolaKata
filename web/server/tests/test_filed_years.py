"""A filed year's gains move only when asked and recorded (requirements S2.8, S8.15): every way
of writing that can move realized gains, against every state a tax book's federal return can
be in, through the API.

Each case makes a small household (Jane and John, married since 2009, a 2025 book they file
jointly) whose 2025 sales gain $250 in all, puts the book's federal return in a state, and
writes one way. The invariant:

- a year **closed** (a return filed or accepted, an amended one filed, or the changes waived
  with *No amendment needed*): a write a person makes is refused, the year's gains as they
  were, until confirmed (`question.filed-gains-changed`); confirmed, or made by no one who can
  be asked (a file imported in the background), the book lists by how much the gains moved
  since filing, exactly the move;
- a year **open** (no return filed, or an amended one being prepared): nothing is asked and
  nothing is listed.

Left out, with where they are covered: *both real* and a matched transfer carrying basis (to
come with the commit-time check's own tests), a Connection's posted file (the same import
path as a file uploaded, `test_connector`).
"""

import datetime as dt
import re
from decimal import Decimal

import pytest
from conftest import make_user, sign_in
from edits import change, create, make, plain, remove, saved
from test_accounts import upload

from moolakata import clock, questions, words
from moolakata.ids import SYSTEM

T0 = dt.datetime(2026, 6, 15, 15, 0, tzinfo=dt.UTC)

STATES = ("none", "filed", "accepted", "amending", "amended", "waived")
CLOSED = {"filed", "accepted", "amended", "waived"}


def _ok(r):
    assert r.status_code == 200, r.text
    return r


class World:
    """Jane and John, married; Jane's Brokerage, Second and IRA, John's brokerage; a 2025 book
    they file jointly."""

    def __init__(self, server):
        clock.fix(T0)
        make_user(server, "jane")
        make_user(server, "john")
        self.server = server
        self.a, self.b = sign_in(server, "jane"), sign_in(server, "john")
        uid = {n: c.get("/ui/api/session").json()["user"]["id"] for n, c in (("a", self.a),
               ("b", self.b))}  # fmt: skip
        pa = self.a.get("/ui/api/profile").json()["personId"]
        pb = self.b.get("/ui/api/profile").json()["personId"]
        r = _ok(make(self.a, "Rltn", person1Id=pa, person2Id=pb, relation="spouse",
                     fromDate="2009-06-14"))  # fmt: skip
        _ok(self.b.post(f"/ui/api/relationships/{r.json()['id']}/confirm"))
        self.acct = {}
        accounts = (("a", "Brokerage", "brokerage"), ("a", "Second", "brokerage"),
                    ("a", "IRA", "ira"), ("b", "John's brokerage", "brokerage"))  # fmt: skip
        for who, name, kind in accounts:
            c = self.a if who == "a" else self.b
            self.acct[name] = _ok(make(c, "Acct", name=name, type=kind, institution="Example",
                                       mask=str(1000 + len(self.acct)))).json()  # fmt: skip
        self.sale = {}
        # A $200 loss in December, $250 and $200 gains: $250 for 2025.
        self.trade("Brokerage", "2024-01-08", "buy", "AAPL", 10, "100")
        self.sale["AAPL"] = self.trade("Brokerage", "2025-12-15", "sell", "AAPL", 10, "80")
        self.trade("Brokerage", "2024-02-05", "buy", "MSFT", 10, "100")
        self.trade("Brokerage", "2024-08-05", "buy", "MSFT", 10, "120")
        self.sale["MSFT"] = self.trade("Brokerage", "2025-06-02", "sell", "MSFT", 5, "150")
        self.trade("Second", "2024-03-04", "buy", "IBM", 10, "50")
        self.sale["IBM"] = self.trade("Second", "2025-09-02", "sell", "IBM", 10, "70")
        self.book = _ok(make(self.a, "TaxBk", year=2025, filers=[uid["a"], uid["b"]])).json()
        _ok(self.b.post(f"/ui/api/tax-books/{self.book['id']}/accept"))

    def trade(self, account, day, kind, symbol, qty, price, c=None):
        cents = qty * int(Decimal(price) * 100)
        amount = f"{'-' if kind == 'buy' else ''}{cents // 100}.{cents % 100:02d}"
        c = c or (self.b if account == "John's brokerage" else self.a)
        r = make(c, "Txn", accountId=self.acct[account]["id"], date=day, kind=kind,
                 symbol=symbol, quantity=str(qty), price=price, amount=amount)  # fmt: skip
        return _ok(r).json()

    def filing(self, **fields):
        r = make(self.a, "Filng", bookId=self.book["id"], jurisdiction="federal", **fields)
        return r.parent()["filings"]

    def state(self, state: str) -> None:
        """The book's federal return put in a state."""
        if state == "none":
            return
        progress = "accepted" if state == "accepted" else "filed"
        filed = self.filing(form="1040", progress=progress, filedOn="2026-04-10")
        original = next(f for f in filed if f["form"] == "1040")
        if state in ("amending", "amended"):
            progress = "in progress" if state == "amending" else "filed"
            extra = {"filedOn": "2026-05-20"} if state == "amended" else {}
            self.filing(form="1040-X", progress=progress, amendsId=original["id"], **extra)
        if state == "waived":
            # A change made anyway and waived: the year stays closed, the next change listed
            # afresh.
            sale = self.a.get(f"/ui/api/transactions/{self.sale['IBM']['id']}").json()
            self.sale["IBM"] = saved(change(self.a, "Txn", sale, confirm=True, amount="710.00"))
            _ok(self.a.post(f"/ui/api/tax-books/{self.book['id']}/no-amendment"))

    def gains(self) -> Decimal:
        p = _ok(self.a.get(f"/ui/api/tax-books/{self.book['id']}/panels")).json()
        return sum((Decimal(str(r["gain"])) for r in p["rows"]), Decimal(0))

    def issues(self, kind: str) -> list[str]:
        p = _ok(self.a.get(f"/ui/api/tax-books/{self.book['id']}/panels")).json()
        return [plain(i["text"]) for i in p["issues"] if i["kind"] == kind]

    def listed(self) -> Decimal | None:
        """By how much the book says the gains moved since filing, if it says so."""
        p = _ok(self.a.get(f"/ui/api/tax-books/{self.book['id']}/panels")).json()
        found = [plain(i["text"]) for i in p["issues"] if i["kind"] == "changed-after-filing"]
        if not found:
            return None
        m = re.search(r"changed by ([+−-])\$([\d,]+\.\d\d)", found[0])
        assert m, found
        amount = Decimal(m.group(2).replace(",", ""))
        return -amount if m.group(1) in "−-" else amount


def _asked(r) -> bool:
    """Refused for a closed year: the save's question, or a plain route's 409."""
    if r.status_code != 409:
        return False
    body = r.json()
    if body.get("code") == "confirmation-needed":
        return any(a["code"] == "question.filed-gains-changed" for a in body["confirm"])
    return body.get("code") == "question.filed-gains-changed"


# ---------- the ways of writing: each makes its change, confirmed or not ----------


def _edit(w: World, confirm: bool):
    sale = w.a.get(f"/ui/api/transactions/{w.sale['MSFT']['id']}").json()
    return change(w.a, "Txn", sale, confirm=confirm, amount="800.00")


def _delete(w: World, confirm: bool):
    sale = w.a.get(f"/ui/api/transactions/{w.sale['IBM']['id']}").json()
    return remove(w.a, "Txn", sale, confirm=confirm)


def _add(w: World, confirm: bool):
    return make(w.a, "Txn", confirm=confirm, accountId=w.acct["Brokerage"]["id"],
                date="2025-07-01", kind="sell", symbol="MSFT", quantity="5", price="160",
                amount="800.00")  # fmt: skip


def _ira_wash(w: World, confirm: bool):
    # A buy in the IRA within 30 days washes December's loss.
    return make(w.a, "Txn", confirm=confirm, accountId=w.acct["IRA"]["id"], date="2026-01-05",
                kind="buy", symbol="AAPL", quantity="10", price="82", amount="-820.00")  # fmt: skip


def _spouse_wash(w: World, confirm: bool):
    return make(w.b, "Txn", confirm=confirm, accountId=w.acct["John's brokerage"]["id"],
                date="2026-01-06", kind="buy", symbol="AAPL", quantity="10", price="82",
                amount="-820.00")  # fmt: skip


def _pick(w: World, confirm: bool):
    # Picking the $120 lot for the June sale: its basis $600, not $500.
    q = f"?date=2025-06-02&saleId={w.sale['MSFT']['id']}"
    lots = _ok(w.a.get(f"/ui/api/accounts/{w.acct['Brokerage']['id']}/lots{q}")).json()["items"]
    lot = next(x for x in lots if x["symbol"] == "MSFT" and x["acquiredOn"] == "2024-08-05")
    return create(w.a, "LotPk", confirm=confirm, saleId=w.sale["MSFT"]["id"],
                  lotId=lot["lotId"], quantity="5")  # fmt: skip


def _split(w: World, confirm: bool):
    held = {p["symbol"]: p["instrumentId"] for p in w.a.get("/ui/api/positions").json()["open"]}
    return create(w.a, "CorpA", confirm=confirm, accountId=w.acct["Brokerage"]["id"],
                  instrumentId=held["MSFT"], kind="split", date="2025-03-03",
                  ratio="2")  # fmt: skip


def _delete_account(w: World, confirm: bool):
    a = w.a.get(f"/ui/api/accounts/{w.acct['Second']['id']}").json()
    return remove(w.a, "Acct", a, confirm=confirm)


def _leave_out(w: World, confirm: bool):
    return create(w.a, "TxBkA", confirm=confirm, bookId=w.book["id"],
                  accountId=w.acct["Second"]["id"], counted=False)  # fmt: skip


OFX = (
    "OFXHEADER:100\nDATA:OFXSGML\nVERSION:102\nSECURITY:NONE\nENCODING:USASCII\nCHARSET:1252\n"
    "COMPRESSION:NONE\nOLDFILEUID:NONE\nNEWFILEUID:NONE\n\n<OFX>\n<SIGNONMSGSRSV1><SONRS><STATUS>"
    "<CODE>0<SEVERITY>INFO</STATUS><DTSERVER>20260601120000<LANGUAGE>ENG<FI><ORG>Example<FID>1"
    "</FI></SONRS></SIGNONMSGSRSV1>\n<INVSTMTMSGSRSV1><INVSTMTTRNRS><TRNUID>1<STATUS><CODE>0"
    "<SEVERITY>INFO</STATUS>\n<INVSTMTRS><DTASOF>20251231<CURDEF>USD<INVACCTFROM><BROKERID>"
    "example.com<ACCTID>X1</INVACCTFROM>\n<INVTRANLIST><DTSTART>20240101<DTEND>20251231\n"
    "<BUYSTOCK><INVBUY><INVTRAN><FITID>B9<DTTRADE>20240105</INVTRAN><SECID><UNIQUEID>922908769"
    "<UNIQUEIDTYPE>CUSIP</SECID><UNITS>10<UNITPRICE>200.00<COMMISSION>0<TOTAL>-2000.00"
    "<SUBACCTSEC>CASH<SUBACCTFUND>CASH</INVBUY><BUYTYPE>BUY</BUYSTOCK>\n"
    "<SELLSTOCK><INVSELL><INVTRAN><FITID>S9<DTTRADE>20251103</INVTRAN><SECID><UNIQUEID>922908769"
    "<UNIQUEIDTYPE>CUSIP</SECID><UNITS>-10<UNITPRICE>230.00<COMMISSION>0<TOTAL>2300.00"
    "<SUBACCTSEC>CASH<SUBACCTFUND>CASH</INVSELL><SELLTYPE>SELL</SELLSTOCK>\n"
    "</INVTRANLIST>\n</INVSTMTRS></INVSTMTTRNRS></INVSTMTMSGSRSV1>\n<SECLISTMSGSRSV1><SECLIST>\n"
    "<STOCKINFO><SECINFO><SECID><UNIQUEID>922908769<UNIQUEIDTYPE>CUSIP</SECID><SECNAME>Vanguard"
    " Total Stock Market ETF<TICKER>VTI</SECINFO></STOCKINFO>\n</SECLIST></SECLISTMSGSRSV1>\n"
    "</OFX>\n"
)


def _import(w: World, confirm: bool):
    # A file read in the background: a 2025 sale missed, $300 more gain. No one is there to
    # ask: kept, and listed on the book.
    job = upload(w.a, w.acct["Second"]["id"], "missed.ofx", OFX.encode())
    assert job["state"] == "done", job

    class Done:
        status_code = 200
        text = ""

    return Done()


WAYS = {"edit": _edit, "delete": _delete, "add": _add, "ira-wash": _ira_wash,
        "spouse-wash": _spouse_wash, "pick": _pick, "split": _split,
        "delete-account": _delete_account, "leave-out": _leave_out, "import": _import}  # fmt: skip
UNASKED = {"import"}  # written by no one who can be asked


def _cases():
    for way in WAYS:
        for state in STATES:
            yield pytest.param(way, state, id=f"{way}-{state}")


@pytest.fixture
def world(server):
    try:
        yield World(server)
    finally:
        clock.fix(None)


@pytest.mark.parametrize(("way", "state"), list(_cases()))
def test_a_filed_years_gains_move_only_asked_and_recorded(world, way, state):
    w = world
    w.state(state)
    before, listed_before = w.gains(), w.listed()
    closed = state in CLOSED
    if closed and way not in UNASKED:
        r = WAYS[way](w, False)
        assert _asked(r), (r.status_code, r.text)
        j = r.json()
        said = (
            plain({"text": j["confirm"][0]["text"]})
            if "confirm" in j
            else plain({"text": j["detail"]})
        )
        assert "realized gains of 2025 by " in said, said
        assert ("close the account instead" in said) == (way == "delete-account"), said
        assert w.gains() == before, "refused: the year as it was"
        assert w.listed() == listed_before
        r = WAYS[way](w, True)
    else:
        r = WAYS[way](w, False)
    assert r.status_code == 200, r.text
    after = w.gains()
    assert after != before, "each way moves 2025's gains"
    if closed:
        assert w.listed() == after - before, "the book lists exactly the move since filing"
    else:
        assert w.listed() is None, "an open year lists nothing"
    assert w.issues("differs-from-filed") == [], "every move is a change the book knows"


def test_a_difference_no_write_made_is_listed(world):
    # S8.15: the gains as filed, kept when the return closed the year; a change no write here
    # made (a figure changed behind the server's back, as a restored backup or a corrected rule
    # would) is listed beside the changes, never taken for one.
    from sqlalchemy import text

    w = world
    w.state("filed")
    assert w.issues("differs-from-filed") == []
    with w.server.db.tx(unscoped="test: a figure changed behind the server's back") as s:
        s.execute(
            text('UPDATE "Transaction" SET amount = 80000 WHERE id = :id'),
            {"id": w.sale["MSFT"]["id"]},
        )
    (text_,) = w.issues("differs-from-filed")
    assert text_.startswith("Realized gains differ by +$50.00 from those when the federal")
    assert w.listed() is None


def test_a_route_outside_the_save_refuses_until_its_request_confirms(server):
    # S2.8.2 for a route outside the save: John accepting a joint 2025 book whose return was
    # filed brings his sales into it. Refused with 409 confirmation-needed, its question
    # naming the year, until the request answers it by its header (the browser sends it again
    # so once the person confirms).
    from moolakata.store.commit_checks import HEADER

    clock.fix(T0)
    try:
        make_user(server, "jane")
        make_user(server, "john")
        a, b = sign_in(server, "jane"), sign_in(server, "john")
        ids_ = [c.get("/ui/api/session").json()["user"]["id"] for c in (a, b)]
        pa, pb = (c.get("/ui/api/profile").json()["personId"] for c in (a, b))
        r = _ok(make(a, "Rltn", person1Id=pa, person2Id=pb, relation="spouse",
                     fromDate="2009-06-14"))  # fmt: skip
        _ok(b.post(f"/ui/api/relationships/{r.json()['id']}/confirm"))
        acct = _ok(make(b, "Acct", name="John's brokerage", type="brokerage")).json()
        for day, kind, amount in (("2024-01-08", "buy", "-1000.00"), ("2025-05-05", "sell",
                                                                      "1300.00")):  # fmt: skip
            _ok(make(b, "Txn", accountId=acct["id"], date=day, kind=kind, symbol="IBM",
                     quantity="10", price=str(abs(float(amount)) / 10), amount=amount))  # fmt: skip
        book = _ok(make(a, "TaxBk", year=2025, filers=ids_)).json()
        _ok(make(a, "Filng", bookId=book["id"], jurisdiction="federal", form="1040",
                 progress="filed", filedOn="2026-04-10"))  # fmt: skip
        r = b.post(f"/ui/api/tax-books/{book['id']}/accept")
        assert r.status_code == 409 and r.json()["code"] == "confirmation-needed", r.text
        (ask,) = r.json()["confirm"]
        assert (ask["code"], ask["answers"][0]["code"]) == (
            "question.filed-gains-changed",
            "answer.change-them",
        )
        assert r.json()["years"] == [2025]
        r = b.post(
            f"/ui/api/tax-books/{book['id']}/accept",
            headers={HEADER: "question.filed-gains-changed"},
        )
        assert r.status_code == 200, r.text
        p = _ok(a.get(f"/ui/api/tax-books/{book['id']}/panels")).json()
        (listed,) = [plain(i["text"]) for i in p["issues"] if i["kind"] == "changed-after-filing"]
        assert listed.startswith("Realized gains changed by +$300.00 after the federal return")
    finally:
        clock.fix(None)


def test_the_check_works_out_only_the_closed_books_a_write_can_move(world, monkeypatch):
    # Kept quick: a write that moves no gains (a memo, a bank payment)
    # works out no book; one in a household with a closed book works out that book twice (as
    # committed and as written), and no other.
    from moolakata.taxes import closed

    w = world
    w.state("filed")
    counted: list[str] = []
    real = closed.book_gains

    def counting(s, book):
        counted.append(book.id)
        return real(s, book)

    monkeypatch.setattr(closed, "book_gains", counting)
    sale = w.a.get(f"/ui/api/transactions/{w.sale['MSFT']['id']}").json()
    saved(change(w.a, "Txn", sale, memo="rebalance"))
    assert counted == [], "a memo moves no gains"
    checking = _ok(make(w.a, "Acct", name="Checking", type="checking")).json()
    _ok(make(w.a, "Txn", accountId=checking["id"], date="2025-05-01", amount="-40.00",
             payee="Grocer"))  # fmt: skip
    assert counted == [], "no gains moved: no book worked out"
    w.trade("Brokerage", "2026-03-02", "buy", "IBM", 1, "50")
    assert counted == [w.book["id"]] * 2, "the household's one closed book, twice"


def test_a_closed_years_question_is_asked_of_the_whole_save_once_its_others_are_answered(
    world,
):
    """S13.8.11.5, S2.8: one save changes a sale in a reconciled period and another outside
    it. While the reconciled period's question waits, the closed year isn't asked of what is
    left; answered, it is asked of both sales' move, and that is the move recorded."""
    from edits import asked, reconcile

    w = world
    w.state("filed")
    second = w.acct["Second"]["id"]
    for t in w.a.get("/ui/api/transactions", params={"account": second}).json()["items"]:
        saved(change(w.a, "Txn", t, confirm=True, cleared=True))
    rec = reconcile(w.a, second, "2025-12-31", "200.00")
    saved(change(w.a, "Recon", rec, finished=True))
    before = w.gains()
    ibm = w.a.get(f"/ui/api/transactions/{w.sale['IBM']['id']}").json()
    msft = w.a.get(f"/ui/api/transactions/{w.sale['MSFT']['id']}").json()
    ops = [
        {"op": "update", "entity": "Txn", "id": x["id"], "version": x["version"],
         "fields": {"amount": amount}}
        for x, amount in ((ibm, "710.00"), (msft, "800.00"))
    ]  # fmt: skip

    def send(confirm=()):
        return w.a.post("/ui/api/save", json={"ops": ops, "confirmation": list(confirm)})

    r = send()
    assert asked(r) == ["question.reconciled-changed"]
    confirm = [
        {"recordId": x["recordId"], "code": x["code"], "answer": x["answers"][0]["code"]}
        for x in r.json()["confirm"]
    ]
    r = send(confirm)
    assert asked(r) == ["question.filed-gains-changed"]
    # IBM's sale gains $10 more and MSFT's $50: the question names both.
    ask = r.json()["confirm"][0]
    assert "realized gains of 2025 by +$60.00" in ask["text"], r.text
    # The year's move is data beside the words, its own piece of an entry of the list, which
    # the screen draws as an amount (S12.3, S17.3.11).
    [move] = ask["values"]["moves"]
    assert (move["code"], move["values"]) == ("entry.year-move", {"year": 2025, "move": 60})
    assert {"value": "move", "text": "+$60.00", "type": "money", "style": "signed"} in move["parts"]
    confirm += [
        {"recordId": x["recordId"], "code": x["code"], "answer": x["answers"][0]["code"]}
        for x in r.json()["confirm"]
    ]
    _ok(send(confirm))
    assert w.gains() - before == w.listed() == Decimal(60)


# ---------- the parts, read directly ----------


def test_a_book_closes_its_year_by_a_live_federal_return_filed_and_no_amendment_prepared(
    unscoped,
):
    """S2.8: a year is closed for a book once its federal return is filed or accepted and no
    amended federal return is being prepared for it. A state return filed closes nothing; a
    federal return that amends nothing (a gift tax return in progress beside the 1040) opens
    nothing; one book's amendment opens only that book, and a state return's amendment none; a
    deleted book or filing, an amendment too, counts for nothing (the commit check reads them as
    the server, so its own filters are what keep them out)."""
    from moolakata import ids
    from moolakata.store.entities.taxes import Filing, TaxBook
    from moolakata.taxes import closed

    s, uid = unscoped
    made: dict[str, TaxBook] = {}

    def book(name: str, *filings: tuple, deleted: bool = False) -> None:
        b = TaxBook(id=ids.new_id("TaxBk"), ownerId=uid, year=2025)
        if deleted:
            b.mark_deleted(uid)
        s.add(b)
        s.flush()
        original = None
        for where, form, progress, *rest in filings:
            f = Filing(id=ids.new_id("Filng"), bookId=b.id, jurisdiction=where, form=form,
                       place=None if where == "federal" else "Utah", progress=progress,
                       amendsId=original.id if "amends" in rest else None)  # fmt: skip
            if "deleted" in rest:
                f.mark_deleted(uid)
            s.add(f)
            s.flush()
            original = original or f
        made[name] = b

    book("filed", ("federal", "1040", "filed"))
    book("accepted", ("federal", "1040", "accepted"))
    book("amending", ("federal", "1040", "filed"), ("federal", "1040-X", "in progress", "amends"))
    book("amended", ("federal", "1040", "filed"), ("federal", "1040-X", "filed", "amends"))
    book("gift return beside", ("federal", "1040", "filed"), ("federal", "709", "in progress"))
    book("state filed", ("federal", "1040", "not started"), ("state", "TC-40", "filed"))
    book("filing deleted", ("federal", "1040", "filed", "deleted"))
    book("book deleted", ("federal", "1040", "filed"), deleted=True)
    book("open", ("federal", "1040", "in progress"))
    book(
        "state amending", ("federal", "1040", "filed"), ("state", "TC-40", "in progress", "amends")
    )
    book("amendment deleted", ("federal", "1040", "filed"),
         ("federal", "1040-X", "in progress", "amends", "deleted"))  # fmt: skip
    names = {b.id: n for n, b in made.items()}
    got = {names[b.id] for b in closed.closing_books(s) if b.id in names}
    assert got == {"filed", "accepted", "amended", "gift return beside", "state amending",
                   "amendment deleted"}  # fmt: skip


def test_a_closed_years_question_names_each_years_move_and_why_to_close_an_account_instead():
    """S2.8.2: the question names each year's move, in year order, its amount as data (S12.3),
    and, only when the write deletes an account, that closing it keeps its history."""
    from moolakata.errors import Problem
    from moolakata.taxes import closed

    entries = [
        words.entry("entry.year-move", year=2024, move=Decimal(-50)),
        words.entry("entry.year-move", year=2025, move=Decimal(60)),
    ]
    for deleted in (False, True):
        values = {"moves": entries, "n": 2, "deleted": "yes" if deleted else "no"}
        extra = {"moves": {"2025": "60", "2024": "-50"}, "accountDeleted": deleted}
        assert closed.values_of(Problem(409, "confirmation-needed", extra=extra)) == values
        said = words.text(closed.CODE, values)
        assert said.startswith("Change the realized gains of 2024 by −$50.00 and 2025 by +$60.00")
        assert ("close the account instead" in said) == deleted


def test_a_books_closing_return_is_its_latest_amendment_filed_else_its_latest_original(unscoped):
    """S8.15: the federal return that closes a book's year, whose gains as filed later changes
    are measured from, is an amended return filed, else the original; of several, the one filed
    last by the day it was filed, then the one entered last. Only the book's own live federal
    returns filed or accepted count: a state return, a return in progress or a deleted one
    closes nothing, and a book with none filed has none."""
    from moolakata import ids
    from moolakata.store.entities.taxes import Filing, TaxBook
    from moolakata.taxes import closed

    s, uid = unscoped
    entered = iter(T0 + dt.timedelta(minutes=n) for n in range(100))
    books: dict[str, TaxBook] = {}
    names: dict[str, str] = {}

    def book(name: str, *filings: tuple) -> None:
        b = TaxBook(id=ids.new_id("TaxBk"), ownerId=uid, year=2025)
        s.add(b)
        s.flush()
        original = None
        for label, where, progress, filed_on, *rest in filings:
            f = Filing(id=ids.new_id("Filng"), bookId=b.id, jurisdiction=where, form=label,
                       place=None if where == "federal" else "Utah", progress=progress,
                       filedOn=filed_on and dt.date.fromisoformat(filed_on),
                       amendsId=original.id if "amends" in rest else None,
                       createdAt=next(entered))  # fmt: skip
            if "deleted" in rest:
                f.mark_deleted(uid)
            s.add(f)
            s.flush()
            names[f.id] = label
            original = original or f
        books[name] = b

    book("nothing filed", ("1040", "federal", "in progress", None))
    book("state filed later", ("1040", "federal", "filed", "2026-04-10"),
         ("TC-40", "state", "filed", "2026-04-15"))  # fmt: skip
    book("amendment deleted", ("1040", "federal", "filed", "2026-04-10"),
         ("1040-X", "federal", "filed", "2026-05-20", "amends", "deleted"))  # fmt: skip
    book("gift return beside", ("1040", "federal", "accepted", "2026-04-10"),
         ("709", "federal", "in progress", None))  # fmt: skip
    book("amendment dated first", ("1040", "federal", "filed", "2026-04-10"),
         ("1040-X", "federal", "filed", "2026-04-01", "amends"))  # fmt: skip
    # Two amendments filed, entered in the order filed and against it: the day filed decides,
    # whichever the database returns first.
    book("amended twice", ("1040", "federal", "filed", "2026-04-10"),
         ("1040-X May", "federal", "filed", "2026-05-20", "amends"),
         ("1040-X July", "federal", "filed", "2026-07-01", "amends"))  # fmt: skip
    book("amended twice, entered late", ("1040", "federal", "filed", "2026-04-10"),
         ("1040-X July", "federal", "filed", "2026-07-01", "amends"),
         ("1040-X May", "federal", "filed", "2026-05-20", "amends"))  # fmt: skip
    book("amended twice the same day", ("1040", "federal", "filed", "2026-04-10"),
         ("1040-X first", "federal", "filed", "2026-05-20", "amends"),
         ("1040-X second", "federal", "filed", "2026-05-20", "amends"))  # fmt: skip

    def closing(b: TaxBook) -> str | None:
        f = closed.closing_filing(s, b)
        return f and names[f.id]

    assert {n: closing(b) for n, b in books.items()} == {
        "nothing filed": None,
        "state filed later": "1040",
        "amendment deleted": "1040",
        "gift return beside": "1040",
        "amendment dated first": "1040-X",
        "amended twice": "1040-X July",
        "amended twice, entered late": "1040-X July",
        "amended twice the same day": "1040-X second",
    }


def test_a_write_works_out_every_closed_book_it_touched_or_its_household_files(unscoped):
    """S2.8.2: a write works out each closed book it touched itself and each one a person in
    its households files, every one of them; a closed book of neither is left alone. The
    books list newest year first, so the touched one comes first: the books after it are
    still worked out."""
    from moolakata import ids
    from moolakata.store.entities.taxes import Filing, TaxBook, TaxBookFiler
    from moolakata.taxes import closed

    s, uid = unscoped
    made: dict[str, str] = {}
    for name, year, filed_by in (("touched", 2025, None), ("filed 2024", 2024, uid),
                                 ("filed 2023", 2023, uid), ("another's", 2022, None)):  # fmt: skip
        b = TaxBook(id=ids.new_id("TaxBk"), ownerId=uid, year=year)
        s.add(b)
        s.flush()
        s.add(Filing(id=ids.new_id("Filng"), bookId=b.id, jurisdiction="federal", form="1040",
                     progress="filed", filedOn=dt.date(year + 1, 4, 10)))  # fmt: skip
        if filed_by:
            s.add(TaxBookFiler(bookId=b.id, userId=filed_by, acceptedAt=T0))
        s.flush()
        made[b.id] = name
    touched = {i for i, n in made.items() if n == "touched"}
    got = [made[b.id] for b in closed._affected(s, {uid}, touched) if b.id in made]
    assert got == ["touched", "filed 2024", "filed 2023"]


def test_a_writes_households_are_each_owners_and_each_married_persons_with_their_spouses(world):
    """S2.8.2, S3.8: a write's households are those of everyone it touched, each with their
    spouses (whose trades wash theirs): an owner's, and a person's recorded as married (a
    marriage recorded) through their user; the books it touched itself are kept apart."""
    from moolakata.taxes import closed

    w = world
    make_user(w.server, "carol")
    carol = sign_in(w.server, "carol").get("/ui/api/session").json()["user"]["id"]
    jane = w.a.get("/ui/api/session").json()["user"]["id"]
    john = w.b.get("/ui/api/session").json()["user"]["id"]
    john_person = w.b.get("/ui/api/profile").json()["personId"]
    touched = {("person", john_person), ("owner", carol), ("book", w.book["id"])}
    with w.server.db.read(unscoped="test: a write's households") as s:
        household, book_ids = closed._households(s, touched)
    assert household == {jane, john, carol}
    assert book_ids == {w.book["id"]}


def test_a_homes_household_is_its_accounts_owners_whichever_order_the_homes_are_read(unscoped):
    """S1.10.4, S2.8.2: a home's time lived in is part of its sale, so a write to it moves its
    owner's household: the owner of the account the home is in, that home's and no other's,
    however the database returns the rows (#778)."""
    from sqlalchemy import text

    from moolakata import ids, people
    from moolakata.store.entities.accounts import Account
    from moolakata.store.entities.assets import Item
    from moolakata.store.entities.users import User
    from moolakata.taxes import closed

    s, uid = unscoped
    john = User(id=ids.new_id("User"), personId=people.make(s, "John", "male", SYSTEM).id,
                username="john", displayName="John", email="john@home.lan",
                passwordHash="unused")  # fmt: skip
    s.add(john)
    s.flush()
    homes = {}
    for owner in (uid, john.id):
        a = Account(
            id=ids.new_id("Acct"), ownerId=owner, name=f"Home of {owner}", type="real-estate"
        )
        s.add(a)
        s.flush()
        home = Item(id=ids.new_id("Item"), accountId=a.id, name="House",
                    acquiredOn=dt.date(2015, 5, 1), costBasis=Decimal("300000.00"),
                    createdById=owner)  # fmt: skip
        s.add(home)
        s.flush()
        homes[home.id] = owner
    got = []
    try:
        for reverse in (0, 1):
            s.execute(text(f"PRAGMA reverse_unordered_selects = {reverse}"))
            got += [closed._households(s, {("item", h)}) for h in homes]
    finally:
        s.execute(text("PRAGMA reverse_unordered_selects = 0"))
    assert got == [({o}, set()) for o in homes.values()] * 2


def test_a_difference_from_the_gains_as_filed_is_by_account_after_the_books_own_changes(world):
    """S8.15: by account, how far the gains differ from those filed with the book's own live
    changes since added: an account with gains filed and none now, and one with gains now and
    none filed, each differ by all of theirs; another book's change, or a deleted one, explains
    nothing."""
    from moolakata import ids
    from moolakata.store.entities.taxes import TaxBook, TaxBookChange
    from moolakata.taxes import closed

    w = world
    w.state("filed")
    brokerage, second, ira = (w.acct[n]["id"] for n in ("Brokerage", "Second", "IRA"))
    with w.server.db.tx(unscoped="test: the gains as filed and changes since") as s:
        book = s.get(TaxBook, w.book["id"])
        gains, known = closed.as_filed(s, book)
        assert gains == {brokerage: Decimal(50), second: Decimal(200)} and known == set()
        other = TaxBook(id=ids.new_id("TaxBk"), ownerId=book.ownerId, year=2024)
        s.add(other)
        s.flush()
        gone = TaxBookChange(madeById=SYSTEM,
                             id=ids.new_id("TxChg"), bookId=book.id, accountId=brokerage,
                             gains=Decimal(1000))  # fmt: skip
        gone.mark_deleted(SYSTEM)
        s.add_all([
            TaxBookChange(madeById=SYSTEM, id=ids.new_id("TxChg"), bookId=book.id, accountId=second,
                          gains=Decimal(10)),
            TaxBookChange(madeById=SYSTEM,
                          id=ids.new_id("TxChg"), bookId=other.id, accountId=brokerage,
                          gains=Decimal(7)),
            gone,
        ])  # fmt: skip
        s.flush()
        live = {brokerage: Decimal(50), ira: Decimal(5)}
        assert closed.unexplained(s, book, live) == {second: Decimal(-210), ira: Decimal(5)}
        s.rollback()


def test_a_closed_years_question_offers_the_answer_its_write_named(world):
    """S2.8.2: the question offers to make the change, `answer.change-them`, or the answer the
    write named (a statement's review: `answer.import-it`)."""
    from moolakata.errors import Problem
    from moolakata.store.entities.accounts import Transaction
    from moolakata.taxes import closed

    w = world
    w.state("filed")
    jane = w.a.get("/ui/api/session").json()["user"]["id"]
    for named, offered in ((None, "answer.change-them"), ("answer.import-it", "answer.import-it")):
        with pytest.raises(Problem) as e, w.server.db.tx(user=jane) as s:
            if named:
                closed.label(s, named)
            s.get(Transaction, w.sale["MSFT"]["id"]).amount = Decimal("800.00")
        assert (e.value.status, e.value.code) == (409, "confirmation-needed")
        (ask,) = e.value.extra["confirm"]
        assert [a["code"] for a in ask["answers"]] == [offered]


def test_a_routes_refusal_names_the_move_its_amounts_and_to_close_a_deleted_account_instead(
    world,
):
    """S2.8.2: a write outside the save that moves a filed year's gains is refused with 409
    `confirmation-needed`: its question's words, the years and each one's move, the amounts as
    data (S12.3), its answer, and, as the write deletes an account, that closing it keeps its
    history."""
    from moolakata.errors import Problem
    from moolakata.store.entities.accounts import Account
    from moolakata.taxes import closed

    w = world
    w.state("filed")
    jane = w.a.get("/ui/api/session").json()["user"]["id"]
    with pytest.raises(Problem) as e, w.server.db.tx(user=jane) as s:
        s.get(Account, w.acct["Second"]["id"]).mark_deleted(jane)
    p = e.value
    assert (p.status, p.code) == (409, "confirmation-needed")
    moves = [words.entry("entry.year-move", year=2025, move=Decimal("-200.00"))]
    values = {"moves": moves, "n": 1, "deleted": "yes"}
    (ask,) = p.extra.pop("confirm")
    assert ask == questions.asked("", closed.CODE, values, ("answer.change-them",))
    assert ask["text"].startswith("Change the realized gains of 2025 by −$200.00, a year")
    assert p.extra == {"years": [2025], "moves": {"2025": "-200.00"}, "accountDeleted": True}


def test_a_confirmed_move_is_recorded_on_each_book_it_moved_by_its_writer(world):
    """S2.8.3: a move confirmed is kept on each closed book it moved, by account, with who
    made it; a write moving two filed years records each on its own book. What the write
    made still reads once it has committed."""
    from sqlalchemy import select

    from moolakata.store.entities.accounts import Transaction
    from moolakata.store.entities.taxes import TaxBookChange
    from moolakata.taxes import closed

    w = world
    uid = {n: c.get("/ui/api/session").json()["user"]["id"] for n, c in (("a", w.a),
           ("b", w.b))}  # fmt: skip
    # 2024: a $100 gain on its own shares, on a book Jane and John file jointly, filed.
    w.trade("Brokerage", "2024-01-10", "buy", "NVDA", 10, "100")
    nvda = w.trade("Brokerage", "2024-07-01", "sell", "NVDA", 10, "110")
    b24 = _ok(make(w.a, "TaxBk", year=2024, filers=[uid["a"], uid["b"]])).json()
    _ok(w.b.post(f"/ui/api/tax-books/{b24['id']}/accept"))
    _ok(make(w.a, "Filng", bookId=b24["id"], jurisdiction="federal", form="1040",
             progress="filed", filedOn="2025-04-10"))  # fmt: skip
    w.state("filed")
    with w.server.db.tx(user=uid["a"]) as s:
        s.info[closed.MODE] = "confirmed"
        msft = s.get(Transaction, w.sale["MSFT"]["id"])
        msft.amount = Decimal("800.00")
        sold = s.get(Transaction, nvda["id"])
        sold.amount = Decimal("1130.00")
    assert (msft.amount, sold.amount) == (Decimal("800.00"), Decimal("1130.00"))
    brokerage = w.acct["Brokerage"]["id"]
    with w.server.db.read(unscoped="test: the moves recorded") as s:
        got = {
            (c.bookId, c.accountId): (c.gains, c.madeById, c.settled)
            for c in s.scalars(select(TaxBookChange))
        }
    assert got == {
        (w.book["id"], brokerage): (Decimal(50), uid["a"], None),
        (b24["id"], brokerage): (Decimal(30), uid["a"], None),
    }


def test_a_books_unsettled_changes_are_its_own_live_ones_in_the_order_made(world):
    """S8.15: the changes made anyway that a book lists until settled: its own, live and not
    yet settled, oldest first, whatever order they were stored in."""
    from moolakata import ids
    from moolakata.store.entities.taxes import TaxBook, TaxBookChange
    from moolakata.taxes import closed

    w = world
    brokerage = w.acct["Brokerage"]["id"]
    made: dict[str, str] = {}
    with w.server.db.tx(unscoped="test: a book's changes, stored out of order") as s:
        book = s.get(TaxBook, w.book["id"])
        other = TaxBook(id=ids.new_id("TaxBk"), ownerId=book.ownerId, year=2024)
        s.add(other)
        s.flush()

        def change(name: str, minutes: int, b: TaxBook = book, **kw) -> TaxBookChange:
            c = TaxBookChange(id=ids.new_id("TxChg"), bookId=b.id, accountId=brokerage,
                              gains=Decimal(minutes),
                              createdAt=T0 + dt.timedelta(minutes=minutes),
                              **{"madeById": SYSTEM, **kw})  # fmt: skip
            made[c.id] = name
            s.add(c)
            s.flush()
            return c

        change("later", 3)
        change("earlier", 1)
        change("another book's", 2, other)
        change("settled", 0, settled="not-needed", settledAt=T0, settledById=SYSTEM)
        change("deleted", 4).mark_deleted(SYSTEM)
        s.flush()
        assert [made[c.id] for c in closed.unsettled(s, book)] == ["earlier", "later"]
        s.rollback()


def test_a_record_gains_are_worked_out_from_moves_them_when_removed_whatever_its_fields(
    unscoped,
):
    """S2.8: a trade taken out of the store moves gains however its fields stand (no save
    removes one: a deletion is marked, and moves them by its `deletedAt`)."""
    from moolakata import ids
    from moolakata.store.entities.accounts import Account, Instrument, Transaction
    from moolakata.taxes import closed

    s, uid = unscoped
    a = Account(id=ids.new_id("Acct"), ownerId=uid, name="Brokerage", type="brokerage")
    i = Instrument(id=ids.new_id("Instr"), symbol="VTI", instrumentClass="etf")
    s.add_all([a, i])
    s.flush()
    t = Transaction(id=ids.new_id("Txn"), accountId=a.id, date=dt.date(2025, 3, 2), kind="buy",
                    amount=Decimal("-100.00"), instrumentId=i.id, quantity=Decimal(1),
                    price=Decimal(100), fees=Decimal(0), createdById=SYSTEM)  # fmt: skip
    s.add(t)
    s.flush()
    assert not closed._moves_gains(s, t, "Transaction"), "unchanged"
    s.delete(t)
    assert closed._moves_gains(s, t, "Transaction")

"""The navigation's count badges (requirements S12.1.1.1): Transactions, Documents and Taxes
count what waits on the person, as the Dashboard's lines and the Issues count it, each of what
the person may change; and a write that moves someone's counts sends them `badges` on the live
stream (S12.6), and no one else."""

import datetime as dt

import pytest
from conftest import make_user, sign_in
from edits import attach, change, detach, make, option_trade, plain, remove, saved, share
from test_accounts import add, new_account
from test_documents import png, upload
from test_taxbooks import book as tax_book
from test_taxbooks import couple, dependent, person  # noqa: F401 - couple, a fixture

from moolakata import clock

T0 = dt.datetime(2026, 12, 20, 12, tzinfo=dt.UTC)


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


@pytest.fixture
def two(server, frozen):
    """Jane and John, signed in: (clients, ids)."""
    users = {n: make_user(server, n, sex=sex) for n, sex in (("jane", "female"), ("john", "male"))}
    return {n: sign_in(server, n) for n in users}, {n: u.id for n, u in users.items()}


def badges(c) -> dict:
    r = c.get("/ui/api/badges")
    assert r.status_code == 200, r.text
    return r.json()


def attention(c, kind: str) -> list[int]:
    return [a["count"] for a in c.get("/ui/api/dashboard").json()["attention"] if a["kind"] == kind]


# ---- Transactions ----


def test_transactions_counts_those_to_categorize_in_accounts_the_person_may_change(two):
    """Her own accounts and one shared with her to write count; one shared to read is its
    owner's to categorize; a categorized one, a transfer and a deleted one never count; the
    badge and the Dashboard's line count the same."""
    from test_budgets import cats

    c, ids_ = two
    jane, john = c["jane"], c["john"]
    mine = new_account(jane, openingBalance="1000.00", openingDate="2026-01-01")
    add(jane, mine["id"], "-12.00", "2026-09-05", payee="Kiosk")
    gone = add(jane, mine["id"], "-3.00", "2026-09-06", payee="Mistake")
    add(jane, mine["id"], "-40.00", "2026-09-01", payee="Grocer",
        categoryId=cats(jane)["Food › Groceries"])  # fmt: skip
    savings = new_account(jane, name="Savings", type="savings")
    add(jane, mine["id"], "-300.00", "2026-09-03", payee="To savings")
    add(jane, savings["id"], "300.00", "2026-09-03", kind="deposit", payee="From checking")
    assert badges(jane)["transactions"] == 2 and attention(jane, "uncategorized") == [2]
    saved(remove(jane, "Txn", jane.get(f"/ui/api/transactions/{gone['id']}").json()))
    assert badges(jane)["transactions"] == 1
    writes = new_account(john, name="John's checking")
    reads = new_account(john, name="John's savings", type="savings")
    add(john, writes["id"], "-5.00", "2026-09-02", payee="Corner shop")
    add(john, reads["id"], "-7.00", "2026-09-02", payee="Bakery")
    share(john, "account", writes["id"], users={ids_["jane"]: "write"})
    share(john, "account", reads["id"], users={ids_["jane"]: "read"})
    assert badges(jane)["transactions"] == 2 and attention(jane, "uncategorized") == [2]
    assert badges(john)["transactions"] == 2


def test_nothing_to_categorize_leaves_the_entry_without_a_badge(two):
    c, _ = two
    new_account(c["jane"], openingBalance="1000.00", openingDate="2026-01-01")
    assert "transactions" not in badges(c["jane"])


# ---- Documents ----


def test_documents_counts_the_persons_own_inbox_and_never_anothers(two):
    """Her documents kept with nothing count, as the Dashboard's line and the Inbox list do;
    one attached leaves the inbox, and detached comes back; John's inbox is his alone, though
    his document is kept with nothing she can see."""
    c, _ = two
    jane, john = c["jane"], c["john"]
    t = add(jane, new_account(jane)["id"], "-12.00", "2026-10-02", payee="Shop")
    first = upload(jane, png((1, 2, 3))).json()["id"]
    upload(jane, png((4, 5, 6)))
    upload(john, png((7, 8, 9)))
    inbox = jane.get("/ui/api/documents", params={"show": "inbox"}).json()["items"]
    assert badges(jane)["documents"] == len(inbox) == 2
    [line] = [a for a in jane.get("/ui/api/dashboard").json()["attention"]
              if a["kind"] == "documents-inbox"]  # fmt: skip
    assert (line["count"], plain(line["text"]), line["link"]) == (
        2,
        "2 documents in the inbox",
        "/ui/documents?show=inbox",
    )
    assert badges(john)["documents"] == 1
    saved(attach(jane, first, t["id"]))
    assert badges(jane)["documents"] == 1 and attention(jane, "documents-inbox") == [1]
    saved(detach(jane, first, t["id"]))
    assert badges(jane)["documents"] == 2


def test_a_document_kept_on_a_tax_document_or_with_a_deleted_record_counts_as_the_inbox_does(
    two,
):
    """S9.3: a document filed on a tax document is out of the inbox; one kept only with a
    transaction since deleted is back in it."""
    c, ids_ = two
    jane = c["jane"]
    t = add(jane, new_account(jane)["id"], "-12.00", "2026-10-02", payee="Shop")
    kept = upload(jane, png((1, 1, 1))).json()["id"]
    filed = upload(jane, png((2, 2, 2))).json()["id"]
    saved(attach(jane, kept, t["id"]))
    book = make(jane, "TaxBk", year=2026, filers=[ids_["jane"]]).json()
    doc = make(jane, "TxDoc", bookId=book["id"], form="1099-INT", issuer="Bank",
               documentId=filed)  # fmt: skip
    assert doc.status_code == 200, doc.text
    assert "documents" not in badges(jane)
    saved(remove(jane, "Txn", jane.get(f"/ui/api/transactions/{t['id']}").json()))
    inbox = jane.get("/ui/api/documents", params={"show": "inbox"}).json()["items"]
    assert [r["id"] for r in inbox] == [kept] and badges(jane)["documents"] == 1


# ---- Taxes ----


def _trade(c, acct, day, kind, qty, price, symbol="MSFT"):
    amount = f"{float(qty) * float(price):.2f}"
    return add(c, acct, f"-{amount}" if kind == "buy" else amount, day, kind=kind, symbol=symbol,
        quantity=qty, price=price)  # fmt: skip


def _possible_wash(c):
    """A loss with an option on it bought near it: a possible wash sale left for the
    preparer (S3.8.5)."""
    brk = new_account(c, name="Brokerage", type="brokerage")
    add(c, brk["id"], "100000.00", "2026-01-02", kind="deposit")
    _trade(c, brk["id"], "2026-08-03", "buy", "100", "500")
    sale = _trade(c, brk["id"], "2026-09-01", "sell", "100", "450")
    saved(option_trade(c, brk["id"], "2026-08-20", "buy-to-open", "MSFT", "call", "455",
                       "2027-01-15", "1", "4.00"))  # fmt: skip
    return sale


def test_taxes_counts_overdue_filings_changes_after_filing_and_possible_wash_sales(two):
    """In the books she may change: a return past its due date, a year whose gains changed
    after its federal return was filed (as the Dashboard lists them), and a possible wash sale
    in a year no federal return has closed; a book shared with her to read counts nothing."""
    c, ids_ = two
    jane, john = c["jane"], c["john"]
    _possible_wash(jane)
    book = make(jane, "TaxBk", year=2026, filers=[ids_["jane"]]).json()
    assert badges(jane)["taxes"] == 1
    late = make(jane, "Filng", bookId=book["id"], jurisdiction="state", place="Ohio",
                form="IT 1040", dueDate="2026-12-01")  # fmt: skip
    assert late.status_code == 200, late.text
    assert badges(jane)["taxes"] == 2
    assert len(attention(jane, "filing-overdue")) == 1
    theirs = make(john, "TaxBk", year=2026, filers=[ids_["john"]]).json()
    make(john, "Filng", bookId=theirs["id"], jurisdiction="state", place="Ohio",
         form="IT 1040", dueDate="2026-12-01")  # fmt: skip
    share(john, "tax-book", theirs["id"], users={ids_["jane"]: "read"})
    assert badges(jane)["taxes"] == 2 and badges(john)["taxes"] == 1


def test_a_filed_federal_return_ends_the_wash_sales_count_and_a_change_after_it_counts(two):
    """Once the federal return closes the year, its possible wash sales were the preparer's to
    decide; a change made anyway after it counts until settled (S8.15)."""
    c, ids_ = two
    jane = c["jane"]
    sale = _possible_wash(jane)
    book = make(jane, "TaxBk", year=2026, filers=[ids_["jane"]]).json()
    assert badges(jane)["taxes"] == 1
    filed = make(jane, "Filng", bookId=book["id"], jurisdiction="federal", form="1040",
                 progress="filed", filedOn="2026-12-19")  # fmt: skip
    assert filed.status_code == 200, filed.text
    assert "taxes" not in badges(jane)
    sale = jane.get(f"/ui/api/transactions/{sale['id']}").json()
    assert change(jane, "Txn", sale, confirm=True, amount="46000.00").status_code == 200
    assert badges(jane)["taxes"] == 1 and len(attention(jane, "changed-after-filing")) == 1


def test_taxes_counts_each_issue_to_review_and_nothing_that_only_informs(monkeypatch):
    """S12.1.1.1: of a book's Issues, those a person acts on and that clear once acted on
    count, one each, and a sale once however many it has; lots without a basis, and what only
    informs, don't; a book whose year a
    federal return has closed, or one the person may only read, counts none."""
    from types import SimpleNamespace as NS

    from moolakata import badges as b
    from moolakata.store import scoping
    from moolakata.taxes import books, closed, panels

    every = ["changed-after-filing", "differs-from-filed", "carryover-share", "left-out",
             "option-unresolved", "sale-without-lot", "acquired-unknown", "acquired-missing",
             "basis-missing", "possible-wash-sale", "sale-acquired-missing", "sale-basis",
             "claimed-twice", "claimed-elsewhere", "form-8615", "gift-basis"]  # fmt: skip
    open_, filed, read = NS(id="open"), NS(id="filed"), NS(id="read")
    store = {x.id: x for x in (open_, filed, read)}
    monkeypatch.setattr(
        books,
        "visible",
        lambda s, u: [
            (open_, NS(writable=True)),
            (filed, NS(writable=True)),
            (read, NS(writable=False)),
        ],
    )
    monkeypatch.setattr(closed, "closing_filing", lambda s, x: "1040" if x is filed else None)
    monkeypatch.setattr(panels, "spouse_accounts", lambda s, x: [])
    monkeypatch.setattr(panels, "form_8949", lambda s, x, spouses: ([], []))
    # A sale's own issues count it once: two parts with no basis and its missing lot are one,
    # another sale's another; one not to review never counts, whatever sale it is of.
    of_sales = [("sale-basis", "Txn_a"), ("sale-basis", "Txn_a"), ("sale-without-lot", "Txn_a"),
                ("sale-acquired-missing", "Txn_b"), ("basis-missing", "Txn_c")]  # fmt: skip
    listed = [NS(kind=k, sale=None) for k in every] + [NS(kind=k, sale=i) for k, i in of_sales]
    monkeypatch.setattr(panels, "issues", lambda s, x, rows, washes: listed)
    monkeypatch.setattr(scoping, "as_server", lambda s, why: _Same(NS(get=lambda _, i: store[i])))
    assert b._to_review(None, "User_jane") == len(b.TO_REVIEW) + 2 == 10
    assert set(every) >= b.TO_REVIEW


class _Same:
    def __init__(self, s):
        self.s = s

    def __enter__(self):
        return self.s

    def __exit__(self, *_):
        return False


def _settle_expired(c, acct, expiry):
    [held] = c.get("/ui/api/positions", params={"kind": "options"}).json()["open"]
    r = c.post(f"/ui/api/accounts/{acct}/options/{held['instrumentId']}/settle",
               json={"how": "expired", "date": expiry, "contracts": "1"})  # fmt: skip
    assert r.status_code == 201, r.text


def test_a_sale_without_a_lot_an_options_end_and_a_moved_in_sales_day_count_until_given(two):
    """S8.4: each counts while it is listed, and goes once acted on: the shares the sale sold
    bought, the option's end recorded, the day the moved-in shares were bought typed."""
    c, ids_ = two
    jane = c["jane"]
    book = make(jane, "TaxBk", year=2026, filers=[ids_["jane"]]).json()
    assert book and "taxes" not in badges(jane)
    brk = new_account(jane, name="Brokerage", type="brokerage")
    add(jane, brk["id"], "10000.00", "2026-01-02", kind="deposit")
    _trade(jane, brk["id"], "2026-05-01", "sell", "3", "100")
    assert badges(jane)["taxes"] == 1
    saved(option_trade(jane, brk["id"], "2026-10-01", "buy-to-open", "AAPL", "put", "200",
                       "2026-11-20", "1", "3.00"))  # fmt: skip
    assert badges(jane)["taxes"] == 2
    moved = add(jane, brk["id"], "0.00", "2026-01-12", kind="transfer-in", symbol="VTI",
                quantity="5", costBasis="400")  # fmt: skip
    _trade(jane, brk["id"], "2026-03-02", "sell", "2", "120", symbol="VTI")
    assert badges(jane)["taxes"] == 3
    _trade(jane, brk["id"], "2026-04-01", "buy", "3", "90")
    assert badges(jane)["taxes"] == 2
    _settle_expired(jane, brk["id"], "2026-11-20")
    assert badges(jane)["taxes"] == 1
    moved = jane.get(f"/ui/api/transactions/{moved['id']}").json()
    saved(
        change(
            jane,
            "Txn",
            moved,
            transferLots=[{"acquiredOn": "2020-01-02", "quantity": "5", "costBasis": "400"}],
        )
    )
    assert "taxes" not in badges(jane)


def test_a_sale_with_no_basis_counts_once_and_a_held_lot_without_one_never(two):
    """S12.1.1.1: a sale with no cost basis counts once, though it took from two lots with
    none, or its shares moved in without their day bought too; a lot held without a basis is
    the Dashboard's, never the badge's; once the basis is typed, or the year's federal return
    filed, the sale stops counting."""
    c, ids_ = two
    jane = c["jane"]
    book = make(jane, "TaxBk", year=2026, filers=[ids_["jane"]]).json()
    brk = new_account(jane, name="Brokerage", type="brokerage")
    lots = [{"acquiredOn": "2020-01-02", "quantity": "4"},
            {"acquiredOn": "2021-01-04", "quantity": "6"}]  # fmt: skip
    moved = add(jane, brk["id"], "0.00", "2026-01-12", kind="transfer-in", symbol="VTI",
                quantity="10", transferLots=lots)  # fmt: skip
    assert "taxes" not in badges(jane) and attention(jane, "basis-missing") == [2]
    _trade(jane, brk["id"], "2026-03-02", "sell", "5", "120", symbol="VTI")
    assert badges(jane)["taxes"] == 1 and attention(jane, "basis-missing") == [1]
    # Shares moved in with neither their day bought nor their basis, sold: one sale, once.
    add(jane, brk["id"], "0.00", "2026-02-02", kind="transfer-in", symbol="KO", quantity="5")
    _trade(jane, brk["id"], "2026-04-01", "sell", "5", "60", symbol="KO")
    assert badges(jane)["taxes"] == 2
    moved = jane.get(f"/ui/api/transactions/{moved['id']}").json()
    typed = [{**lots[0], "costBasis": "300.00"}, {**lots[1], "costBasis": "500.00"}]
    saved(change(jane, "Txn", moved, transferLots=typed))
    assert badges(jane)["taxes"] == 1 and attention(jane, "basis-missing") == []
    filed = make(jane, "Filng", bookId=book["id"], jurisdiction="federal", form="1040",
                 progress="filed", filedOn="2026-12-19")  # fmt: skip
    assert filed.status_code == 200, filed.text
    assert "taxes" not in badges(jane)


def test_issues_to_review_stop_counting_once_the_years_federal_return_is_filed(two):
    c, ids_ = two
    jane = c["jane"]
    book = make(jane, "TaxBk", year=2026, filers=[ids_["jane"]]).json()
    brk = new_account(jane, name="Brokerage", type="brokerage")
    _trade(jane, brk["id"], "2026-05-01", "sell", "3", "100")
    assert badges(jane)["taxes"] == 1
    filed = make(jane, "Filng", bookId=book["id"], jurisdiction="federal", form="1040",
                 progress="filed", filedOn="2026-12-19")  # fmt: skip
    assert filed.status_code == 200, filed.text
    assert "taxes" not in badges(jane)


def test_a_person_claimed_on_two_books_counts_on_each_until_one_lets_them_go(couple):  # noqa: F811
    """S8.14.5: a child claimed on both spouses' books counts on each; a filer claimed on
    another's book counts on their own; each goes once the claim is taken away."""
    from edits import remove as drop_record

    jane, john, a_id, b_id = couple
    kid = person(jane, "Bart Doe", "male", birthDate="2012-01-01")
    mine = tax_book(jane, 2026, [a_id])
    theirs = tax_book(john, 2026, [b_id])
    assert dependent(jane, mine["id"], kid).status_code == 200
    assert "taxes" not in badges(jane)
    his = dependent(john, theirs["id"], kid).json()
    assert badges(jane)["taxes"] == 1 and badges(john)["taxes"] == 1
    saved(drop_record(john, "TxDep", his))
    assert "taxes" not in badges(jane) and "taxes" not in badges(john)
    pb = john.get("/ui/api/profile").json()["personId"]
    him = dependent(jane, mine["id"], pb, claimedAs="qualifying relative")
    assert him.status_code == 200, him.text
    assert badges(john)["taxes"] == 1
    saved(drop_record(jane, "TxDep", him.json()))
    assert "taxes" not in badges(john)


def test_a_joint_returns_carryover_counts_until_the_filer_types_their_share(server, frozen):
    """S8.17: their share of last year's joint carryover is theirs to type; once typed, it
    goes."""
    from test_last_year import Couple

    w = Couple(server)
    w.last_year("joint")
    b = w.book(2026, "jane", ())
    jane = w.c["jane"]
    assert badges(jane)["taxes"] == 1
    got = jane.get(f"/ui/api/tax-books/{b['id']}").json()
    saved(change(jane, "TaxBk", got, carryoverShareShort="40.00", carryoverShareLong="150.00"))
    assert "taxes" not in badges(jane)


# ---- Sent on the live stream (S12.6) ----


@pytest.fixture
def heard(server, two, monkeypatch):
    """Both with a page open, their counts as last sent; what the stream is asked to send of
    `badges`, and to whom, one list per write."""
    c, ids_ = two
    for n in ("jane", "john"):
        server.events.subscribe(ids_[n], f"page-{n}")
        badges(c[n])
    told: list = []
    monkeypatch.setattr(server.events, "publish",
                        lambda kind, data=None, users=None, **_: kind == "badges"
                        and told.append(sorted(users)))  # fmt: skip
    return told


def test_a_write_sends_badges_to_those_whose_counts_it_moved_and_no_one_else(two, heard):
    """A transaction to categorize moves its owner's count and that of whoever may change its
    account, never a reader's; one categorized moves them back; a memo changed moves nothing,
    so nothing is sent."""
    from test_budgets import cats

    c, ids_ = two
    jane, john = c["jane"], c["john"]
    joint = new_account(jane, name="Joint")
    share(jane, "account", joint["id"], users={ids_["john"]: "read"})
    heard.clear()
    t = add(jane, joint["id"], "-12.00", "2026-10-02", payee="Shop")
    assert heard == [[ids_["jane"]]]
    share(jane, "account", joint["id"], users={ids_["john"]: "write"})
    assert heard[-1] == [ids_["john"]]
    heard.clear()
    t = jane.get(f"/ui/api/transactions/{t['id']}").json()
    t = saved(change(jane, "Txn", t, memo="lunch"))
    assert heard == []
    saved(change(jane, "Txn", t, categoryId=cats(jane)["Food › Groceries"]))
    assert heard == [sorted([ids_["jane"], ids_["john"]])]
    assert "transactions" not in badges(john)


def test_documents_uploaded_attached_detached_and_deleted_send_badges_to_their_owner(two, heard):
    c, ids_ = two
    jane = c["jane"]
    t = add(jane, new_account(jane)["id"], "-12.00", "2026-10-02", payee="Shop")
    heard.clear()
    rid = upload(jane, png((3, 3, 3))).json()["id"]
    saved(attach(jane, rid, t["id"]))
    saved(detach(jane, rid, t["id"]))
    saved(remove(jane, "Docmt", jane.get(f"/ui/api/documents/{rid}").json()))
    assert heard == [[ids_["jane"]]] * 4


def test_a_filing_saved_and_a_change_after_filing_settled_send_badges(two, heard):
    c, ids_ = two
    jane = c["jane"]
    book = make(jane, "TaxBk", year=2026, filers=[ids_["jane"]]).json()
    heard.clear()
    late = make(jane, "Filng", bookId=book["id"], jurisdiction="state", place="Ohio",
                form="IT 1040", dueDate="2026-12-01").json()  # fmt: skip
    assert heard == [[ids_["jane"]]]
    saved(change(jane, "Filng", late, progress="filed", filedOn="2026-12-10"))
    assert heard == [[ids_["jane"]]] * 2


def test_no_one_with_a_page_open_is_counted_for_nothing(server, two, monkeypatch):
    """Without a stream open the counts aren't worked out at all: they are on the next
    page's hello."""
    from moolakata import badges as badges_mod

    c, _ = two
    asked = []
    monkeypatch.setattr(badges_mod, "counts", lambda *a: asked.append(a) or {})
    add(c["jane"], new_account(c["jane"])["id"], "-12.00", "2026-10-02", payee="Shop")
    assert asked == []


def test_the_broker_names_the_users_with_a_stream_open():
    from moolakata.events import Broker

    b = Broker()
    one = b.subscribe("User_a", "h1")
    b.subscribe("User_a", "h2")
    b.subscribe("User_b", "h3")
    assert b.users() == {"User_a", "User_b"}
    b.unsubscribe(one)
    assert b.users() == {"User_a", "User_b"}


def test_an_alert_raised_and_one_dismissed_send_badges(server, two, heard):
    """S12.11.4: an alert opened for her moves her Alerts count, and dismissing it moves it
    back; John's counts move with neither."""
    from test_alerts import _alert

    c, ids_ = two
    heard.clear()
    a = _alert("backups", ids_["jane"])
    with server.db.tx(unscoped="test") as s:
        s.add(a)
    assert heard == [[ids_["jane"]]] and badges(c["jane"])["alerts"] == 1
    assert c["jane"].post(f"/ui/api/alerts/{a.id}/dismiss").status_code == 204
    assert heard == [[ids_["jane"]]] * 2 and "alerts" not in badges(c["jane"])


def test_the_alerts_task_sends_the_counts_the_clock_alone_moved(server, two, heard):
    """S12.1.1.1: a filing falls due with nothing written: the alerts task, every quarter of
    an hour, sends the counts that moved, to their users only."""
    from moolakata import alerts, settings
    from moolakata.ids import SYSTEM

    c, ids_ = two
    jane = c["jane"]
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "sessionIdleMinutes", 10080, SYSTEM)  # her page stays open a while
    book = make(jane, "TaxBk", year=2026, filers=[ids_["jane"]]).json()
    due = make(jane, "Filng", bookId=book["id"], jurisdiction="state", place="Ohio",
               form="IT 1040", dueDate="2026-12-20")  # fmt: skip
    assert due.status_code == 200, due.text
    alerts.sweep(server)
    heard.clear()
    alerts.sweep(server)
    assert heard == []
    clock.fix(T0 + dt.timedelta(hours=13))  # past midnight: the 20th is gone
    alerts.sweep(server)
    assert [ids_["jane"]] in heard and all(ids_["john"] not in x for x in heard)
    assert badges(jane)["taxes"] == 1

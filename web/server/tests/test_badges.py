"""The navigation's count badges (requirements S12.1.1.1): Transactions, Receipts and Taxes
count what waits on the person, as the Dashboard's lines and the Issues count it, each of what
the person may change; and a write that moves someone's counts sends them `badges` on the live
stream (S12.6), and no one else."""

import datetime as dt

import pytest
from conftest import make_user, sign_in
from edits import attach, change, detach, make, option_trade, remove, saved, share
from test_accounts import add, new_account
from test_receipts import png, upload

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


def test_transactions_counts_those_to_categorise_in_accounts_the_person_may_change(two):
    """Her own accounts and one shared with her to write count; one shared to read is its
    owner's to categorise; a categorised one, a transfer and a deleted one never count; the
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
    assert badges(jane)["transactions"] == 2 and attention(jane, "uncategorised") == [2]
    saved(remove(jane, "Txn", jane.get(f"/ui/api/transactions/{gone['id']}").json()))
    assert badges(jane)["transactions"] == 1
    writes = new_account(john, name="John's checking")
    reads = new_account(john, name="John's savings", type="savings")
    add(john, writes["id"], "-5.00", "2026-09-02", payee="Corner shop")
    add(john, reads["id"], "-7.00", "2026-09-02", payee="Bakery")
    share(john, "account", writes["id"], users={ids_["jane"]: "write"})
    share(john, "account", reads["id"], users={ids_["jane"]: "read"})
    assert badges(jane)["transactions"] == 2 and attention(jane, "uncategorised") == [2]
    assert badges(john)["transactions"] == 2


def test_nothing_to_categorise_leaves_the_entry_without_a_badge(two):
    c, _ = two
    new_account(c["jane"], openingBalance="1000.00", openingDate="2026-01-01")
    assert "transactions" not in badges(c["jane"])


# ---- Receipts ----


def test_receipts_counts_the_persons_own_inbox_and_never_anothers(two):
    """Her receipts kept with nothing count, as the Dashboard's line and the Inbox list do;
    one attached leaves the inbox, and detached comes back; John's inbox is his alone, though
    his receipt is kept with nothing she can see."""
    c, _ = two
    jane, john = c["jane"], c["john"]
    t = add(jane, new_account(jane)["id"], "-12.00", "2026-10-02", payee="Shop")
    first = upload(jane, png((1, 2, 3))).json()["id"]
    upload(jane, png((4, 5, 6)))
    upload(john, png((7, 8, 9)))
    inbox = jane.get("/ui/api/receipts", params={"show": "inbox"}).json()["items"]
    assert badges(jane)["receipts"] == len(inbox) == 2
    [line] = [a for a in jane.get("/ui/api/dashboard").json()["attention"]
              if a["kind"] == "receipts-inbox"]  # fmt: skip
    assert (line["count"], line["text"], line["link"]) == (
        2,
        "2 receipts in the inbox",
        "/ui/receipts?show=inbox",
    )
    assert badges(john)["receipts"] == 1
    saved(attach(jane, first, t["id"]))
    assert badges(jane)["receipts"] == 1 and attention(jane, "receipts-inbox") == [1]
    saved(detach(jane, first, t["id"]))
    assert badges(jane)["receipts"] == 2


def test_a_receipt_kept_on_a_tax_document_or_with_a_deleted_record_counts_as_the_inbox_does(
    two,
):
    """S9.3: a receipt filed on a tax document is out of the inbox; one kept only with a
    transaction since deleted is back in it."""
    c, ids_ = two
    jane = c["jane"]
    t = add(jane, new_account(jane)["id"], "-12.00", "2026-10-02", payee="Shop")
    kept = upload(jane, png((1, 1, 1))).json()["id"]
    filed = upload(jane, png((2, 2, 2))).json()["id"]
    saved(attach(jane, kept, t["id"]))
    book = make(jane, "TaxBk", year=2026, filers=[ids_["jane"]]).json()
    doc = make(jane, "TxDoc", bookId=book["id"], form="1099-INT", issuer="Bank",
               receiptId=filed)  # fmt: skip
    assert doc.status_code == 200, doc.text
    assert "receipts" not in badges(jane)
    saved(remove(jane, "Txn", jane.get(f"/ui/api/transactions/{t['id']}").json()))
    inbox = jane.get("/ui/api/receipts", params={"show": "inbox"}).json()["items"]
    assert [r["id"] for r in inbox] == [kept] and badges(jane)["receipts"] == 1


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
    """A transaction to categorise moves its owner's count and that of whoever may change its
    account, never a reader's; one categorised moves them back; a memo changed moves nothing,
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


def test_receipts_uploaded_attached_detached_and_deleted_send_badges_to_their_owner(two, heard):
    c, ids_ = two
    jane = c["jane"]
    t = add(jane, new_account(jane)["id"], "-12.00", "2026-10-02", payee="Shop")
    heard.clear()
    rid = upload(jane, png((3, 3, 3))).json()["id"]
    saved(attach(jane, rid, t["id"]))
    saved(detach(jane, rid, t["id"]))
    saved(remove(jane, "Rcpt", jane.get(f"/ui/api/receipts/{rid}").json()))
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

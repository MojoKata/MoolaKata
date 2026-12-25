"""A closed account has no money moving after the day it closed (requirements S1.2; the
owner's decision, GH #863 item 1): a transaction dated later is refused at its date, a closing
day before the account's latest transaction is refused at it, naming that one's date, and a
file's new line dated later refuses the import, naming the line. Every other path that makes
a transaction refuses one dated later too (GH #872): a donation, a loan payment, a 529
contribution, an option settled, a corporate action; an automatic expiry and an adjustment
pass the account by."""

import datetime as dt
from decimal import Decimal as D

import pytest
from conftest import make_user, sign_in
from edits import create, drop, edit, giving_plan, loan_payment, make, saved, terms
from test_accounts import add, new_account
from test_corporate_actions import _holding
from test_education import plan
from test_positions import _option

from moolakata import clock, ids, options
from moolakata.ids import SYSTEM
from moolakata.importers.parsed import ParsedFile, ReadError, Row
from moolakata.store.entities.accounts import Account, Transaction
from moolakata.store.repos import ledger

T0 = dt.datetime(2026, 10, 24, 15, 0, tzinfo=dt.UTC)


@pytest.fixture
def jane(server):
    clock.fix(T0)
    make_user(server, "jane")
    yield sign_in(server, "jane")
    clock.fix(None)


def _refused(r) -> tuple:
    assert r.status_code == 422, r.text
    return tuple((e["field"], e["code"], e["message"]) for e in r.json()["errors"])


def test_a_transaction_dated_after_its_account_closed_is_refused_at_its_date(jane):
    """S1.2: a closed account's transaction is dated by the day it closed: that day is
    kept, a later one refused at the date, made or moved there; reopened, it is kept."""
    c = jane
    a = new_account(c, name="Checking")["id"]
    path = f"/ui/api/accounts/{a}"
    saved(edit(c, "Acct", path, closedOn="2026-10-15"))
    words = "A closed account's transaction cannot be dated after it closed (Oct 15, 2026)."
    late = make(c, "Txn", accountId=a, date="2026-10-16", amount="-1.00", payee="Late")
    assert _refused(late) == (("date", "date-after-closing", words),)
    t = add(c, a, "-1.00", "2026-10-15", payee="On the day")
    moved = edit(c, "Txn", f"/ui/api/transactions/{t['id']}", date="2026-10-16")
    assert _refused(moved) == (("date", "date-after-closing", words),)
    saved(edit(c, "Acct", path, closedOn=None))
    saved(edit(c, "Txn", f"/ui/api/transactions/{t['id']}", date="2026-10-16"))
    dates = [x["date"] for x in c.get(f"/ui/api/transactions?account={a}").json()["items"]]
    assert dates == ["2026-10-16"]


def test_a_closing_day_before_its_latest_transaction_is_refused_naming_its_date(jane):
    """S1.2: an account closes on or after its latest live transaction: an earlier day is
    refused at it, naming that transaction's date; the day itself is kept, and a deleted
    transaction counts for nothing."""
    c = jane
    a = new_account(c, name="Checking")["id"]
    path = f"/ui/api/accounts/{a}"
    add(c, a, "-1.00", "2026-10-10", payee="Earlier")
    latest = add(c, a, "-1.00", "2026-10-12", payee="Latest")
    words = "Must be on or after its latest transaction (Oct 12, 2026)."
    r = edit(c, "Acct", path, closedOn="2026-10-11")
    assert _refused(r) == (("closedOn", "closed-before-transaction", words),)
    assert c.get(path).json()["closedOn"] is None
    saved(edit(c, "Acct", path, closedOn="2026-10-12"))
    saved(edit(c, "Acct", path, closedOn=None))
    assert drop(c, "Txn", f"/ui/api/transactions/{latest['id']}").status_code == 200
    saved(edit(c, "Acct", path, closedOn="2026-10-11"))
    assert c.get(path).json()["closedOn"] == "2026-10-11"


@pytest.fixture
def closed(unscoped):
    """A session, its user and a checking account of theirs that closed on Oct 15, 2026."""
    s, uid = unscoped
    a = Account(id=ids.new_id("Acct"), ownerId=uid, name="Checking", type="checking",
                closedOn=dt.date(2026, 10, 15))  # fmt: skip
    s.add(a)
    s.flush()
    return s, uid, a


def _import(book, *rows: Row) -> ledger.Applied:
    s, uid, a = book
    parsed = ParsedFile("ofx", rows=list(rows), securities={}, positions=[])
    parsed.cover()
    return ledger.apply_import(s, a, uid, parsed, "f.ofx", ids.new_id("Imprt"))


def test_a_files_new_line_dated_after_the_account_closed_refuses_the_import(closed):
    """S1.2, S1.3.2: a file's lines up to the day the account closed are taken; a new one
    dated later refuses the file, naming its day and the closing, as the transaction save
    refuses it. A line already here, matched, is no new money moving."""
    s, uid, a = closed
    day = dt.date(2026, 10, 15)
    got = _import(closed, Row(day, "withdrawal", D("-5.00"), fitId="F1", payee="Shop"))
    assert got.added == 1
    late = Row(day + dt.timedelta(days=1), "deposit", D("0.00"), fitId="F2", payee="Interest")
    with pytest.raises(ReadError) as e:
        _import(closed, Row(day, "withdrawal", D("-5.00"), fitId="F1", payee="Shop"), late)
    assert str(e.value) == (
        "A line dated Oct 16, 2026 cannot be after the day the account closed (Oct 15, 2026): "
        "fix the file, or the day it closed."
    )
    # Here already (a row the owner deleted, kept so no file brings it back): matched.
    gone = Transaction(createdById=SYSTEM,
                       id=ids.new_id("Txn"), accountId=a.id, date=day + dt.timedelta(days=1),
                       kind="deposit", amount=D("0.00"), fitId="F2")  # fmt: skip
    s.add(gone)
    gone.mark_deleted(uid)
    s.flush()
    assert _import(closed, late).matched == 1


WORDS = "A closed account's transaction cannot be dated after it closed (Oct 15, 2026)."


def test_each_account_closed_in_one_save_is_checked_against_its_own_transactions(jane):
    """S1.2: a save closing two accounts checks each one's closing day: the second, closed
    before its latest transaction, is refused though the first's day is good."""
    c = jane
    first, second = (new_account(c, name=n)["id"] for n in ("Checking", "Savings"))
    for a in (first, second):
        add(c, a, "-1.00", "2026-10-12", payee="Latest")

    def closing(a: str, day: str) -> dict:
        x = c.get(f"/ui/api/accounts/{a}").json()
        return {"op": "update", "entity": "Acct", "id": a, "version": x["version"],
                "fields": {"closedOn": day}}  # fmt: skip

    r = c.post("/ui/api/save", json={"ops": [closing(first, "2026-10-12"),
                                             closing(second, "2026-10-11")]})  # fmt: skip
    words = "Must be on or after its latest transaction (Oct 12, 2026)."
    assert _refused(r) == (("closedOn", "closed-before-transaction", words),)
    assert [e["id"] for e in r.json()["errors"]] == [second]


def test_an_edit_leaving_the_closing_day_as_it_was_is_not_checked_against_it(server, jane):
    """S1.2: the closing day is checked when it is set: an edit of a closed account's name
    leaves it be, even beside a later transaction (no save keeps one; written here)."""
    c = jane
    a = new_account(c, name="Checking")["id"]
    _closed(c, a, "2026-10-11")
    with server.db.tx(unscoped="test: a later transaction, written straight in") as s:
        s.add(Transaction(id=ids.new_id("Txn"), accountId=a, date=dt.date(2026, 10, 12),
                          kind="withdrawal", amount=D("-1.00"), createdById=SYSTEM))  # fmt: skip
    assert saved(edit(c, "Acct", f"/ui/api/accounts/{a}", name="Old checking"))["name"] == (
        "Old checking"
    )


def _closed(c, a: str, day: str = "2026-10-15") -> None:
    saved(edit(c, "Acct", f"/ui/api/accounts/{a}", closedOn=day))


def _codes(r) -> set:
    assert r.status_code == 422, r.text
    return {(e["field"], e["code"]) for e in r.json()["errors"]}


def test_a_donation_from_a_closed_account_after_it_closed_is_refused_at_its_date(jane):
    """S1.2, S7.9.2: a donation paid from a closed account, or into a closed donor-advised
    fund, is dated by the day it closed: a later day is refused at its date."""
    c = jane
    bank = new_account(c, name="Checking")["id"]
    fund = new_account(c, name="Fund", type="daf")["id"]
    _closed(c, bank)
    saved(giving_plan(c, 2026, targetKind="amount", amount="5000"))
    org = make(c, "Orgzn", name="Food Bank").json()["id"]
    cash = {"kind": "cash", "organizationId": org, "amount": "50", "fromAccountId": bank}
    assert _refused(make(c, "Dnatn", date="2026-10-16", **cash)) == (
        ("date", "date-after-closing", WORDS),
    )
    assert make(c, "Dnatn", date="2026-10-15", **cash).status_code == 200
    _closed(c, fund)
    into = {"kind": "daf-contribution", "dafAccountId": fund, "amount": "50"}
    other = new_account(c, name="Savings", type="savings")["id"]
    r = make(c, "Dnatn", date="2026-10-16", fromAccountId=other, **into)
    assert _refused(r) == (("date", "date-after-closing", WORDS),)


def test_a_loan_payment_from_a_closed_account_after_it_closed_is_refused(jane):
    """S1.2, S1.9.3: a loan payment's bank half in a closed account is refused at its date."""
    c = jane
    bank = new_account(c, name="Checking")["id"]
    loan = new_account(c, name="Car", type="auto-loan", institution="Ally")["id"]
    saved(terms(c, loan, principal="1000", startDate="2026-09-01", termMonths=12, rate="6"))
    _closed(c, bank)
    r = loan_payment(c, loan, "2026-10-16", "100.00", from_account=bank)
    assert ("date", "date-after-closing") in _codes(r)
    saved(loan_payment(c, loan, "2026-10-15", "100.00", from_account=bank))


def test_a_529_contribution_from_a_closed_account_after_it_closed_is_refused(jane):
    """S1.2, S1.8.2: a contribution's bank half in a closed account, or one into a closed
    529, is refused at its date."""
    c = jane
    acct, _, _ = plan(c)
    bank = new_account(c, name="Checking")["id"]
    _closed(c, bank)
    paid = {"accountId": acct["id"], "amount": "100", "fromAccountId": bank}
    r = make(c, "Cntrb", date="2026-10-16", **paid)
    assert _refused(r) == (("date", "date-after-closing", WORDS),)
    assert make(c, "Cntrb", date="2026-10-15", **paid).status_code == 200
    _closed(c, acct["id"])
    r = make(c, "Cntrb", accountId=acct["id"], date="2026-10-16", amount="100")
    assert _refused(r) == (("date", "date-after-closing", WORDS),)


def _put(c, a: str) -> str:
    [row] = c.get("/ui/api/positions", params={"kind": "options"}).json()["open"]
    assert row["accountId"] == a
    return row["instrumentId"]


def test_an_option_settled_after_its_account_closed_is_refused_at_its_date(jane):
    """S1.2, S3.4: an option's end recorded in a closed account is dated by the day it
    closed: a later one is refused at its date."""
    c = jane
    brk = new_account(c, name="Brokerage", type="brokerage")["id"]
    _option(c, brk, "buy-to-open", "2026-09-01", "1.00")
    _closed(c, brk)
    url = f"/ui/api/accounts/{brk}/options/{_put(c, brk)}/settle"
    r = c.post(url, json={"how": "expired", "date": "2026-10-16", "contracts": "1"})
    assert _refused(r) == (("date", "date-after-closing", WORDS),)
    r = c.post(url, json={"how": "expired", "date": "2026-10-15", "contracts": "1"})
    assert r.status_code == 201, r.text


def test_an_automatic_expiry_passes_an_account_closed_before_it_by(server, jane):
    """S1.2, S3.6: an option out of the money at its expiry expires on its own, but not in
    an account closed before then: nothing moves there after it closed."""
    from moolakata.prices import refresh as pricing
    from moolakata.store.entities.accounts import Instrument
    from moolakata.store.entities.prices import Price

    pricing.install()
    c = jane
    closed_ = new_account(c, name="Closed", type="brokerage")["id"]
    still = new_account(c, name="Open", type="brokerage")["id"]
    for a in (closed_, still):
        _option(c, a, "sell-to-open", "2026-09-02", "6.40", expiry="2026-10-09")
    _closed(c, closed_, "2026-10-05")
    with server.db.tx(unscoped="test") as s:
        msft = s.query(Instrument).filter_by(symbol="MSFT").one()
        s.add(Price(instrumentId=msft.id, date=dt.date(2026, 10, 9), close=500, source="test",
                    fetchedAt=clock.now(), updatedAt=clock.now()))  # fmt: skip
    with server.db.tx(unscoped="test") as s:
        assert options.expire_due(s, dt.date(2026, 10, 13)) == 1
    held = c.get("/ui/api/positions", params={"kind": "options"}).json()["open"]
    assert [r["accountId"] for r in held] == [closed_]


def test_a_corporate_action_after_its_account_closed_is_refused_at_its_date(jane):
    """S1.2, S2.4: a corporate action in a closed account is dated by the day it closed."""
    c = jane
    a, fb = _holding(c)
    _closed(c, a)
    r = create(c, "CorpA", accountId=a, instrumentId=fb, kind="split", date="2026-10-16",
               ratio="2")  # fmt: skip
    assert _refused(r) == (("date", "date-after-closing", WORDS),)
    r = create(c, "CorpA", accountId=a, instrumentId=fb, kind="split", date="2026-10-15",
               ratio="2")  # fmt: skip
    assert r.status_code == 200, r.text


def test_an_adjustment_passes_an_account_closed_before_it_by(jane):
    """S1.2, S3.10.2: an adjustment carries the contracts of every account the caller may
    change, but not an account's that closed before its day."""
    c = jane
    closed_ = new_account(c, name="Closed", type="brokerage")["id"]
    still = new_account(c, name="Open", type="brokerage")["id"]
    for a in (closed_, still):
        _option(c, a, "buy-to-open", "2026-09-01", "1.00")
    _closed(c, closed_)
    [g] = c.get("/ui/api/options/adjustable").json()["items"]
    [cn] = g["contracts"]
    body = {"date": "2026-10-16", "contracts": [{"instrumentId": cn["instrumentId"],
            "root": "MSFT1", "strike": str(cn["strike"]),
            "deliverable": [{"symbol": "MSFT", "shares": "150"}]}]}  # fmt: skip
    r = c.post("/ui/api/options/adjust", json=body)
    assert r.status_code == 200, r.text
    assert r.json() == {"contracts": 1, "accounts": 1}
    held = c.get("/ui/api/positions", params={"kind": "options"}).json()["open"]
    assert sorted((r["accountId"], r["symbol"][:5]) for r in held) == sorted(
        [(closed_, "MSFT "), (still, "MSFT1")]
    )


def test_a_closed_wallets_read_leaves_out_what_came_after_it_closed(closed):
    """S1.2, S1.6.2.6: a wallet's read records what was confirmed up to the day it closed,
    and counts what it leaves out after."""
    from moolakata.bitcoin import sources, sync

    s, _, a = closed
    a.type = "crypto-wallet"
    s.flush()
    at = dt.datetime(2026, 10, 15, 12, tzinfo=dt.UTC)

    def tx(txid: str, when: dt.datetime) -> sources.Tx:
        return sources.Tx(txid * 64, when, 10_000, 0, set(), confirmations=sync.CONFIRMATIONS)

    got = sync.record(s, a.id, [tx("a", at), tx("b", at + dt.timedelta(days=1))])
    assert (got.made, got.afterClosing) == (1, 1)
    assert sync.record(s, a.id, [tx("a", at), tx("b", at + dt.timedelta(days=1))]) == (0, 1)


def test_each_transaction_of_one_save_is_held_to_its_account_closing(jane):
    """S1.2: a save making two transactions in a closed account checks each one's date: the
    second, dated after it closed, is refused though the first's day is good."""
    from edits import new_id

    c = jane
    a = new_account(c, name="Checking")["id"]
    _closed(c, a)
    later = new_id("Txn")
    ops = [{"op": "create", "entity": "Txn", "id": i,
            "fields": {"accountId": a, "date": day, "amount": "-1.00", "payee": "Shop"}}
           for i, day in ((new_id("Txn"), "2026-10-14"), (later, "2026-10-16"))]  # fmt: skip
    r = c.post("/ui/api/save", json={"ops": ops})
    words = "A closed account's transaction cannot be dated after it closed (Oct 15, 2026)."
    assert _refused(r) == (("date", "date-after-closing", words),)
    assert [e["id"] for e in r.json()["errors"]] == [later]

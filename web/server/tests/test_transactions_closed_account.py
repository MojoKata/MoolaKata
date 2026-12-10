"""A closed account has no money moving after the day it closed (requirements S1.2; the
owner's decision, GH #863 item 1): a transaction dated later is refused at its date, a closing
day before the account's latest transaction is refused at it, naming that one's date, and a
file's new line dated later refuses the import, naming the line."""

import datetime as dt
from decimal import Decimal as D

import pytest
from conftest import make_user, sign_in
from edits import drop, edit, make, saved
from test_accounts import add, new_account

from moolakata import clock, ids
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
    words = "A closed account's transaction can't be dated after it closed (Oct 15, 2026)."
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
    words = "It closed on or after its latest transaction (Oct 12, 2026)."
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
        "A line dated Oct 16, 2026 comes after the account closed (Oct 15, 2026). Fix the "
        "file, or the day it closed."
    )
    # Here already (a row the owner deleted, kept so no file brings it back): matched.
    gone = Transaction(createdById=SYSTEM,
                       id=ids.new_id("Txn"), accountId=a.id, date=day + dt.timedelta(days=1),
                       kind="deposit", amount=D("0.00"), fitId="F2")  # fmt: skip
    s.add(gone)
    gone.mark_deleted(uid)
    s.flush()
    assert _import(closed, late).matched == 1

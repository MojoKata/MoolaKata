"""An import's transactions are the rows it brought that are still there: not another
import's, nor one its owner has deleted since (requirements S1.3.2)."""

import datetime as dt
from decimal import Decimal as D

import pytest

from moolakata import ids
from moolakata.importers.parsed import ParsedFile, Row
from moolakata.store.entities.accounts import Account, Transaction
from moolakata.store.repos import ledger

DAY = dt.date(2026, 10, 1)


@pytest.fixture
def book(unscoped):
    """A session, its user and a checking account of theirs."""
    s, uid = unscoped
    a = Account(id=ids.new_id("Acct"), ownerId=uid, name="Checking", type="checking")
    s.add(a)
    s.flush()
    return s, uid, a


def _import(book, *fits: str) -> str:
    s, uid, a = book
    rows = [Row(DAY, "withdrawal", D(-10 - i), fitId=f, payee="Shop") for i, f in enumerate(fits)]
    return ledger.apply_import(s, a, uid, ParsedFile("ofx", rows=rows), "f.ofx", fits[0]).importId


def test_an_imports_transactions_are_its_rows_still_there(book):
    s, uid, a = book
    first = _import(book, "A1", "A2", "A3")
    second = _import(book, "B1")
    # A row typed by hand is no import's.
    s.add(Transaction(id=ids.new_id("Txn"), accountId=a.id, date=DAY, amount=D(-5),
                      kind="withdrawal", payee="Typed", createdById=uid))  # fmt: skip
    gone = s.query(Transaction).filter_by(accountId=a.id, fitId="A2").one()
    gone.mark_deleted(uid)
    s.flush()
    assert sorted(t.fitId for t in ledger.txns_made(s, first)) == ["A1", "A3"]
    assert [t.fitId for t in ledger.txns_made(s, second)] == ["B1"]

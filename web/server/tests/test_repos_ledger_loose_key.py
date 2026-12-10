"""A file's row without an id of its own is the row already there with its date, amount in
cents and payee, the payee's case and outer spaces aside (requirements S1.3.2): matched,
never added twice."""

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


def _import(book, payee: str, name: str) -> ledger.Applied:
    s, uid, a = book
    rows = [Row(DAY, "withdrawal", D("-42.10"), payee=payee)]
    return ledger.apply_import(s, a, uid, ParsedFile("csv", rows=rows), name, name)


def _rows(book) -> int:
    s, _, a = book
    return s.query(Transaction).filter_by(accountId=a.id).count()


@pytest.mark.parametrize(
    "again", ["CORNER STORE", "  corner store ", "Corner Store"], ids=["upper", "spaces", "same"]
)
def test_a_row_without_an_id_is_the_one_there_whatever_its_payees_case(book, again):
    _import(book, "Corner Store", "a.csv")
    got = _import(book, again, "b.csv")
    assert (got.added, got.matched, _rows(book)) == (0, 1, 1)


def test_a_row_without_an_id_with_another_payee_is_another_row(book):
    _import(book, "Corner Store", "a.csv")
    got = _import(book, "Corner Shop", "b.csv")
    assert (got.added, got.matched, _rows(book)) == (1, 0, 2)


def test_a_payee_written_with_ss_for_its_sharp_s_is_the_same_payee(book):
    # S1.3.2: payees are matched with their case aside, casefolded (#764).
    _import(book, "Bäckerei Hauptstraße", "a.csv")
    got = _import(book, "BÄCKEREI HAUPTSTRASSE", "b.csv")
    assert (got.added, got.matched, _rows(book)) == (0, 1, 1)

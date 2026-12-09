"""The rows an account's other live imports keep left out (store/repos/ledger.py `_keeping`,
S1.9.3): a new import matches its early rows only against those."""

import datetime as dt
from decimal import Decimal as D

from test_repos_ledger_apply_import import DAY, _account, _apply
from test_repos_ledger_loan_start import _terms

from moolakata.importers.parsed import Row
from moolakata.store.entities.accounts import Import
from moolakata.store.repos import ledger

EARLY = Row(DAY - dt.timedelta(days=8), "deposit", D(1500), fitId="E1", payee="PAYMENT")


def _mortgage(s, uid):
    a = _account(s, uid, "mortgage")
    _terms(s, a)
    return a


def test_a_deleted_import_keeps_nothing_out_for_the_next(unscoped):
    """No save deletes an import, so it's marked by hand: its rows are no one's to match."""
    s, uid = unscoped
    a = _mortgage(s, uid)
    s.get(Import, _apply(s, uid, a, EARLY).importId).mark_deleted(uid)
    s.flush()
    got = _apply(s, uid, a, EARLY, name="g.ofx")
    assert (got.matched, len(got.leftOut)) == (0, 1)


def test_a_kept_row_deleted_is_not_matched_again(unscoped):
    """A kept row is deleted when it's added; marked by hand here so the next file's row
    still falls before the start."""
    s, uid = unscoped
    a = _mortgage(s, uid)
    (x,) = ledger.left_out_of(s, [_apply(s, uid, a, EARLY).importId])
    x.mark_deleted(uid)
    s.flush()
    got = _apply(s, uid, a, EARLY, name="g.ofx")
    assert (got.matched, len(got.leftOut)) == (0, 1)


def test_an_import_s_own_kept_rows_are_not_among_the_others(unscoped):
    s, uid = unscoped
    a = _mortgage(s, uid)
    one = _apply(s, uid, a, EARLY).importId
    two = _apply(s, uid, a, Row(EARLY.date, "deposit", D(1700), payee="LATER"), name="g.ofx")
    assert [x.payee for x in ledger._keeping(s, a.id, two.importId)] == ["PAYMENT"]
    assert [x.payee for x in ledger._keeping(s, a.id, one)] == ["LATER"]

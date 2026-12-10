"""The rows imports keep left out (store/repos/ledger.py `left_out_of`, S1.9.3): only the named
imports' live ones, in the order they were kept, however the database returns them."""

import datetime as dt
from decimal import Decimal as D

from test_repos_ledger_apply_import import DAY, _account, _apply
from test_repos_ledger_loan_start import _terms

from moolakata.importers.parsed import Row
from moolakata.store.repos import ledger


def test_only_the_named_imports_live_rows_in_the_order_kept(unscoped):
    """SQLite's `reverse_unordered_selects` turns any read left without its order around (the
    store is this test's own)."""
    s, uid = unscoped
    s.connection().exec_driver_sql("PRAGMA reverse_unordered_selects = ON")
    a = _account(s, uid, "mortgage")
    _terms(s, a)
    early = DAY - dt.timedelta(days=7)
    first = _apply(s, uid, a, Row(early, "deposit", D(10), payee="A"))
    got = _apply(s, uid, a, Row(early, "deposit", D(20), payee="B"),
                 Row(early, "deposit", D(30), payee="C"), Row(early, "deposit", D(40), payee="D"),
                 name="g.ofx")  # fmt: skip
    gone = ledger.left_out_of(s, [got.importId])[1]
    gone.mark_deleted(uid)
    s.flush()
    assert [x.payee for x in ledger.left_out_of(s, [got.importId])] == ["B", "D"]
    both = ledger.left_out_of(s, [first.importId, got.importId])
    assert [x.payee for x in both] == ["A", "B", "D"]
    assert [x.id for x in both] == sorted(x.id for x in both)

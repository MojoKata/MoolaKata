"""A kept row as an import's result names it (store/repos/ledger.py `left_shown`, S1.9.3,
R1.9): its id, day, kind, exact amount, payee and why."""

import datetime as dt
from decimal import Decimal as D

from test_repos_ledger_apply_import import _account, _apply
from test_repos_ledger_loan_start import _terms

from moolakata import words as msg
from moolakata.importers.parsed import Row
from moolakata.store.repos import ledger


def test_an_import_names_each_row_it_left_out_whole(unscoped):
    s, uid = unscoped
    a = _account(s, uid, "mortgage")
    _terms(s, a)
    got = _apply(s, uid, a, Row(dt.date(2026, 9, 2), "deposit", D("1500.50"), payee="PAYMENT"))
    (x,) = ledger.left_out_of(s, [got.importId])
    assert got.leftOut == [{
        "id": x.id,
        "date": "2026-09-02",
        "kind": "deposit",
        "amount": "1500.50",
        "payee": "PAYMENT",
        "reason": msg.text("date-before-loan", {"what": "payment", "start": "2026-10-01"}),
    }]  # fmt: skip

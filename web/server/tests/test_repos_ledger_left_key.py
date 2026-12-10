"""A kept row is the same row again (store/repos/ledger.py `_left_key`, S1.9.3) by the file's
id, else by its day, amount and payee: two rows of a file without ids are two rows."""

import datetime as dt
from decimal import Decimal as D

from test_repos_ledger_apply_import import DAY, _account, _apply
from test_repos_ledger_loan_start import _terms

from moolakata.importers.parsed import Row


def test_rows_without_the_file_s_id_are_told_apart_by_day_amount_and_payee(unscoped):
    s, uid = unscoped
    a = _account(s, uid, "mortgage")
    _terms(s, a)
    early = DAY - dt.timedelta(days=6)
    first = Row(early, "deposit", D(1500), payee="PAYMENT")
    other = Row(early, "deposit", D(1600), payee="PAYMENT")
    _apply(s, uid, a, first, fmt="csv", name="f.csv")
    got = _apply(s, uid, a, other, first, fmt="csv", name="g.csv")
    assert (got.matched, [x["amount"] for x in got.leftOut]) == (1, ["1600"])

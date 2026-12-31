"""Why a loan's row dated before it starts is left out (store/repos/ledger.py `_before_start`,
S1.9.3): in the transaction save's words, a payment for money in, a draw for money out."""

import datetime as dt
from decimal import Decimal as D

from test_repos_ledger_apply_import import DAY, _account, _apply
from test_repos_ledger_loan_start import _terms

from moolakata import words as msg
from moolakata.importers.parsed import Row


def test_a_row_of_exactly_one_dollar_in_is_a_payment_and_one_out_a_draw(unscoped):
    s, uid = unscoped
    a = _account(s, uid, "heloc")
    _terms(s, a)
    early = DAY - dt.timedelta(days=5)
    got = _apply(s, uid, a, Row(early, "deposit", D(1), payee="IN"),
                 Row(early, "withdrawal", D(-1), payee="OUT"))  # fmt: skip
    assert [x["reason"] for x in got.leftOut] == [
        msg.text("date-before-loan", {"what": "payment", "start": "2026-10-01"}),
        msg.text("date-before-loan", {"what": "draw", "start": "2026-10-01"}),
    ]

"""A loan's row an import leaves out (store/repos/ledger.py `left_out`, S1.9.3) is kept whole,
its memo and the file's id included, so adding it once the start allows is the file's row."""

import datetime as dt
from decimal import Decimal as D

import kept_words as kept
from test_repos_ledger_apply_import import DAY, _account, _apply
from test_repos_ledger_loan_start import _terms

from moolakata import said
from moolakata.importers.parsed import Row
from moolakata.store.entities.accounts import Import, Transaction
from moolakata.store.repos import ledger


def test_a_row_left_out_is_kept_whole_and_added_as_the_file_s_row(unscoped):
    s, uid = unscoped
    a = _account(s, uid, "mortgage")
    terms = _terms(s, a)
    early = DAY - dt.timedelta(days=4)
    got = _apply(s, uid, a, Row(early, "deposit", D("1500.25"), fitId="F1", payee="PAYMENT",
                                memo="Escrow too"))  # fmt: skip
    (x,) = ledger.left_out_of(s, [got.importId])
    assert (x.importId, x.date, x.kind, x.amount, x.payee, x.memo, x.fitId) == (
        got.importId, early, "deposit", D("1500.25"), "PAYMENT", "Escrow too", "F1",
    )  # fmt: skip
    assert kept.told(said.read(x, "reason")) == (
        "date-before-loan", {"what": "payment", "start": "2026-10-01"}
    )  # fmt: skip
    terms.startDate = early
    s.flush()
    assert ledger.add_left_out(s, a, uid, s.get(Import, got.importId), [x.id]) == 1
    t = s.query(Transaction).filter_by(accountId=a.id).one()
    assert (t.date, t.amount, t.memo, t.fitId) == (early, D("1500.25"), "Escrow too", "F1")

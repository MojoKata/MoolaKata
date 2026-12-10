"""The day a loan starts (store/repos/ledger.py `loan_start`, S1.9.3): only a loan account has
one; any other account's rows are never held to a start."""

import datetime as dt
from decimal import Decimal as D

from test_repos_ledger_apply_import import DAY, _account, _apply

from moolakata import ids
from moolakata.importers.parsed import Row
from moolakata.store.entities.accounts import Loan
from moolakata.store.repos import ledger


def _terms(s, a, start=DAY) -> Loan:
    row = Loan(id=ids.new_id("Loan"), accountId=a.id, principal=D(300000), startDate=start,
               termMonths=360, rate=D("0.06"))  # fmt: skip
    s.add(row)
    s.flush()
    return row


def test_only_a_loan_account_has_a_start(unscoped):
    """A checking account carrying a loan's terms by hand (no save makes one) still has no
    start, and its file's early row is added, not left out; the mortgage beside it has one."""
    s, uid = unscoped
    checking, mortgage = _account(s, uid, "checking"), _account(s, uid, "mortgage")
    _terms(s, checking)
    _terms(s, mortgage)
    assert (ledger.loan_start(s, checking), ledger.loan_start(s, mortgage)) == (None, DAY)
    early = Row(DAY - dt.timedelta(days=3), "deposit", D(40), payee="EARLY")
    got = _apply(s, uid, checking, early)
    assert (got.added, got.leftOut) == (1, [])

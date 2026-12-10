"""A balance a file or statement reports, kept as an anchor (store/repos/ledger.py
`keep_anchor`, S1.11.2): one a day and source, carrying the import it came from and who made
it; a deleted one is not it."""

import datetime as dt
from decimal import Decimal as D

from moolakata import ids
from moolakata.store.entities.accounts import Account, Anchor, Import
from moolakata.store.repos import ledger

DAY = dt.date(2026, 10, 1)


def _live(s, a: Account) -> list[tuple]:
    return [
        (x.date, x.balance, x.source, x.importId, x.createdById)
        for x in s.query(Anchor).filter_by(accountId=a.id).all()
        if not x.deleted
    ]


def test_a_kept_balance_carries_its_import_and_who_made_it_and_a_deleted_one_isnt_it(unscoped):
    """S1.11.2: the anchor names the import it came from and who imported it (the audit
    trail). One deleted for the same day and source is not found again: the balance is kept
    anew, the deleted one left as it was."""
    s, uid = unscoped
    a = Account(id=ids.new_id("Acct"), ownerId=uid, name="Checking", type="checking")
    s.add(a)
    s.flush()
    imp = Import(id=ids.new_id("Imprt"), accountId=a.id, userId=uid, format="ofx",
                 fileName="f.ofx", fileHash="h")  # fmt: skip
    s.add(imp)
    s.flush()
    ledger.keep_anchor(s, a.id, DAY, D(7), "ofx", imp.id, uid)
    s.flush()
    assert _live(s, a) == [(DAY, D(7), "ofx", imp.id, uid)]
    (first,) = s.query(Anchor).filter_by(accountId=a.id).all()
    first.mark_deleted(uid)
    s.flush()
    ledger.keep_anchor(s, a.id, DAY, D(7), "ofx", imp.id, uid)
    s.flush()
    assert _live(s, a) == [(DAY, D(7), "ofx", imp.id, uid)]
    assert first.deleted and first.balance == D(7)

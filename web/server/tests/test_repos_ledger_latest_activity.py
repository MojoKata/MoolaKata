"""When an account was last updated (store/repos/ledger.py `latest_activity`, S12.2.2): its
newest live transaction's last change, for each account asked about and no other."""

import datetime as dt
from decimal import Decimal as D

from moolakata import ids
from moolakata.ids import SYSTEM
from moolakata.store.entities.accounts import Account, Transaction
from moolakata.store.repos import ledger

DAY = dt.date(2026, 10, 1)


def _at(hour: int) -> dt.datetime:
    return dt.datetime(2026, 10, 1, hour, tzinfo=dt.UTC)


def test_an_accounts_last_update_is_its_newest_live_transactions(unscoped):
    """A transaction deleted later than the newest live one doesn't count, and another
    account's newer one counts only for that account, when asked about."""
    s, uid = unscoped
    a, b, quiet = (Account(id=ids.new_id("Acct"), ownerId=uid, name=n, type="checking")
                   for n in ("A", "B", "Quiet"))  # fmt: skip
    s.add_all([a, b, quiet])
    s.flush()
    for acct, hour, gone in ((a, 9, False), (a, 11, False), (a, 15, True), (b, 13, False)):
        s.add(Transaction(createdById=SYSTEM,
                          id=ids.new_id("Txn"), accountId=acct.id, date=DAY, kind="deposit",
                          amount=D(1), createdAt=_at(8), updatedAt=_at(hour),
                          deletedAt=_at(hour) if gone else None,
                          deletedById=SYSTEM if gone else None))  # fmt: skip
    s.flush()
    assert ledger.latest_activity(s, [a.id, quiet.id]) == {a.id: _at(11)}
    assert ledger.latest_activity(s, [a.id, b.id]) == {a.id: _at(11), b.id: _at(13)}

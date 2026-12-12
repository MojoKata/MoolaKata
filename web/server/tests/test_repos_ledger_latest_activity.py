"""When an account was last updated (store/repos/ledger.py `latest_activity`, S12.2.2): its
newest live import, or its newest live transaction's last change, whichever is later, for each
account asked about and no other."""

import datetime as dt
from decimal import Decimal as D

from moolakata import ids
from moolakata.ids import SYSTEM
from moolakata.store.entities.accounts import Account, Import, Transaction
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


def test_an_import_that_added_nothing_still_updates_its_account(unscoped):
    """S12.2.2: a statement whose rows are all here already adds nothing, yet the account was
    brought up to date: its import, newer than its transactions, is its last update. A
    deleted import doesn't count, and an account with only an import is updated by it."""
    s, uid = unscoped
    a, only = (Account(id=ids.new_id("Acct"), ownerId=uid, name=n, type="checking")
               for n in ("A", "Only"))  # fmt: skip
    s.add_all([a, only])
    s.flush()
    s.add(Transaction(createdById=SYSTEM, id=ids.new_id("Txn"), accountId=a.id, date=DAY,
                      kind="deposit", amount=D(1), createdAt=_at(8), updatedAt=_at(9)))  # fmt: skip
    for acct, hour, gone in ((a, 12, False), (a, 16, True), (only, 10, False)):
        s.add(Import(id=ids.new_id("Imprt"), accountId=acct.id, userId=uid, format="ofx",
                     fileName="f.ofx", fileHash="h", matched=1, createdAt=_at(hour),
                     updatedAt=_at(hour), deletedAt=_at(hour) if gone else None,
                     deletedById=SYSTEM if gone else None))  # fmt: skip
    s.flush()
    assert ledger.latest_activity(s, [a.id, only.id]) == {a.id: _at(12), only.id: _at(10)}


def test_a_transaction_changed_after_the_newest_import_is_the_last_update(unscoped):
    """S12.2.2: whichever is later: a transaction changed at 14:00, after the import at
    12:00, is the account's last update."""
    s, uid = unscoped
    a = Account(id=ids.new_id("Acct"), ownerId=uid, name="A", type="checking")
    s.add(a)
    s.flush()
    s.add(
        Transaction(
            createdById=SYSTEM,
            id=ids.new_id("Txn"),
            accountId=a.id,
            date=DAY,
            kind="deposit",
            amount=D(1),
            createdAt=_at(8),
            updatedAt=_at(14),
        )
    )
    s.add(Import(id=ids.new_id("Imprt"), accountId=a.id, userId=uid, format="ofx",
                 fileName="f.ofx", fileHash="h", matched=1, createdAt=_at(12),
                 updatedAt=_at(12)))  # fmt: skip
    s.flush()
    assert ledger.latest_activity(s, [a.id]) == {a.id: _at(14)}

"""A split transaction's parts as the transactions API reads them (requirements S2.6): listed
in the order they were made, however the database returns the rows it isn't asked to order
(SQLite's reverse_unordered_selects)."""

import datetime as dt
from decimal import Decimal as D

from conftest import make_user
from sqlalchemy import select
from test_transactions_picks import in_both_orders

from moolakata import access, ids
from moolakata.ids import SYSTEM
from moolakata.store.entities.accounts import Account, Split, Transaction
from moolakata.ui import transactions as T


def test_a_transactions_parts_are_listed_in_the_order_made(server):
    """S2.6: a split's parts read in the order they were made (their ids), each with its own
    transaction's, never another's."""
    u = make_user(server, "ann").id
    with server.db.tx(unscoped="test: a split's parts") as s:
        a = ids.new_id("Acct")
        s.add(Account(id=a, ownerId=u, name="Checking", type="checking"))
        txns = [
            Transaction(
                createdById=SYSTEM,
                id=ids.new_id("Txn"),
                accountId=a,
                date=dt.date(2026, 3, 2),
                kind="withdrawal",
                amount=D("-90.00"),
                payee=payee,
            )
            for payee in ("Grocer", "Pharmacy")
        ]
        s.add_all(txns)
        s.flush()
        made = {t.id: [] for t in txns}
        for t, amount, memo in ((txns[0], "-60.00", "food"), (txns[1], "-90.00", "medicine"),
                                (txns[0], "-30.00", "soap")):  # fmt: skip
            sp = Split(id=ids.new_id("Split"), transactionId=t.id, amount=D(amount), memo=memo)
            s.add(sp)
            s.flush()
            made[t.id].append(memo)
        first, second = (t.id for t in txns)
    with server.db.read(user=u) as s:
        rows = list(s.scalars(select(Transaction).where(Transaction.accountId == a)))
        got = in_both_orders(
            s,
            lambda: {
                t.id: [x.memo for x in t.splits] for t in T.shape(s, u, rows, {a: access.OWNER})
            },
        )
    assert made == {first: ["food", "soap"], second: ["medicine"]}
    assert got == [made, made]

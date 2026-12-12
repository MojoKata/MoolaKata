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


def test_a_saves_parts_keep_the_order_they_were_sent_in_whatever_their_ids(server):
    """S2.6: the parts a save makes come back in the order the save sent them, here the
    opposite of their ids' order, so the parts read as they were typed."""
    from conftest import sign_in
    from edits import new_id
    from test_accounts import new_account

    make_user(server, "jane")
    c = sign_in(server, "jane")
    a = new_account(c, name="Checking")["id"]
    tid = new_id("Txn")
    parts = sorted(new_id("Split") for _ in range(3))[::-1]
    ops = [{"op": "create", "entity": "Txn", "id": tid,
            "fields": {"accountId": a, "date": "2026-03-02", "amount": "-90.00",
                       "payee": "Grocer"}}]  # fmt: skip
    for pid, amount in zip(parts, ("-30.00", "-20.00", "-40.00"), strict=True):
        ops.append({"op": "create", "entity": "Split", "id": pid,
                    "fields": {"transactionId": tid, "amount": amount}})  # fmt: skip
    r = c.post("/ui/api/save", json={"ops": ops})
    assert r.status_code == 200, r.text
    got = c.get(f"/ui/api/transactions/{tid}").json()["splits"]
    assert [(x["id"], x["amount"]) for x in got] == list(
        zip(parts, ("-30.00", "-20.00", "-40.00"), strict=True)
    )


def test_spending_paid_back_whole_may_be_split_into_parts_not_marked_themselves(server):
    """S2.9: spending is paid back whole or by its parts, never both: one marked whole may be
    split into parts none of which is marked; a part marked beside it is refused."""
    from conftest import sign_in
    from edits import new_id
    from test_accounts import new_account

    make_user(server, "jane")
    c = sign_in(server, "jane")
    a = new_account(c, name="Checking")["id"]

    def save(part_marked: str | None):
        tid = new_id("Txn")
        ops = [{"op": "create", "entity": "Txn", "id": tid,
                "fields": {"accountId": a, "date": "2026-03-02", "amount": "-90.00",
                           "payee": "Airline", "reimbursable": "90.00"}}]  # fmt: skip
        for amount, marked in (("-60.00", None), ("-30.00", part_marked)):
            ops.append({"op": "create", "entity": "Split", "id": new_id("Split"),
                        "fields": {"transactionId": tid, "amount": amount,
                                   "reimbursable": marked}})  # fmt: skip
        return c.post("/ui/api/save", json={"ops": ops})

    assert save(None).status_code == 200
    r = save("30.00")
    assert r.status_code == 422, r.text
    assert [(e["field"], e["code"]) for e in r.json()["errors"]] == [
        ("reimbursable", "reimbursable-twice")
    ]

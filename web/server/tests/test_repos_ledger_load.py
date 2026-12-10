"""An account's ledger as it is loaded (store/repos/ledger.py `load`, `_load`): its own live
records, its transactions by day and then as made, its anchors by day and its imports as made,
whatever order the database returns rows in; a deleted account's is the ledger it had when it
was deleted (schema.md §6.2), its lots its own and live."""

import datetime as dt
from decimal import Decimal as D

import pytest
from test_repos_ledger_replay import _wash_bought_before_the_sale

from moolakata import ids
from moolakata.ids import SYSTEM
from moolakata.store.entities.accounts import (
    Account,
    Anchor,
    Holding,
    Import,
    Lot,
    LotPick,
    Transaction,
)
from moolakata.store.repos import ledger

DAY = dt.date(2026, 10, 1)


def _lot(s, a: Account, txn: Transaction, qty) -> Lot:
    lot = Lot(id=ids.new_id("Lot"), accountId=a.id, instrumentId=txn.instrumentId,
              transactionId=txn.id, acquiredOn=DAY, quantity=D(qty), basisMissing=True)  # fmt: skip
    s.add(lot)
    s.flush()
    return lot


def test_a_deleted_accounts_ledger_reads_only_its_own_live_lots(unscoped):
    """schema.md §6.2: deleted, an account keeps its transactions and the lots they made. A
    lot deleted on its own before (one replaced) stays out, and so does a lot of another
    account, even one naming a transaction of this one (a second guard, tested by hand)."""
    s, uid = unscoped
    a, b = (Account(id=ids.new_id("Acct"), ownerId=uid, name=n, type="brokerage") for n in "AB")
    s.add_all([a, b])
    s.flush()
    aapl = ledger.instrument(s, "AAPL", None, "equity")
    into = Transaction(createdById=SYSTEM,
                       id=ids.new_id("Txn"), accountId=a.id, date=DAY, kind="transfer-in",
                       amount=D(0), instrumentId=aapl.id, quantity=D(10))  # fmt: skip
    s.add(into)
    s.flush()
    replaced = _lot(s, a, into, 10)
    replaced.mark_deleted(uid)
    kept = _lot(s, a, into, 10)
    _lot(s, b, into, 3)
    a.mark_deleted(uid)
    s.flush()
    got = ledger.load(s, a)
    assert [x.id for x in got.transactions] == [into.id]
    assert [x.id for x in got.lots] == [kept.id]


def test_a_raw_ledger_leaves_the_wash_sales_out(unscoped):
    """S3.8 (store/repos/ledger.py `load`): a raw ledger is the one wash sales are worked out
    from, so it has none, and its replacement keeps the basis it was bought at; the ledger as
    read has the sale's."""
    s, uid = unscoped
    a, sale = _wash_bought_before_the_sale(s, uid)
    assert [w.saleId for w in ledger.load(s, a).washes] == [sale.id]
    assert ledger.load(s, a, raw=True).washes == []
    assert [x.basis for x in ledger.load(s, a, raw=True).replay().open] == [D(900)]


def _made(minute: int) -> dt.datetime:
    return dt.datetime(2026, 10, 1, 12, minute, tzinfo=dt.UTC)


def _rows_reversed(s, on: bool) -> None:
    """SQLite's `reverse_unordered_selects` turns any read left without its order around (the
    store is this test's own)."""
    s.connection().exec_driver_sql(f"PRAGMA reverse_unordered_selects = {'ON' if on else 'OFF'}")


@pytest.mark.parametrize("reverse", [False, True])
def test_a_ledgers_transactions_go_by_day_then_as_made(unscoped, reverse):
    """S1.3: a day's transactions replay in the order they were made, whatever the order they
    were stored in; the days in order, whenever each was made."""
    s, uid = unscoped
    _rows_reversed(s, reverse)
    a = Account(id=ids.new_id("Acct"), ownerId=uid, name="A", type="checking")
    s.add(a)
    s.flush()
    made = {}
    for name, day, minute in (("next day", 1, 0), ("second", 0, 2), ("first", 0, 1)):
        on = DAY + dt.timedelta(days=day)
        made[name] = Transaction(createdById=SYSTEM,
                                 id=ids.new_id("Txn"), accountId=a.id, date=on, kind="deposit",
                                 amount=D(1), createdAt=_made(minute))  # fmt: skip
        s.add(made[name])
        s.flush()
    got = [x.id for x in ledger.load(s, a).transactions]
    assert got == [made[n].id for n in ("first", "second", "next day")]
    _rows_reversed(s, False)


@pytest.mark.parametrize("reverse", [False, True])
def test_a_ledger_reads_its_own_live_picks_snapshots_anchors_and_imports_in_order(
    unscoped, reverse
):
    """S1.3, S2.3: a ledger takes its own account's records and none deleted (a pick, holding,
    anchor or import replaced), its anchors by day and its imports in the order made, whatever
    order the database returns them in."""
    s, uid = unscoped
    _rows_reversed(s, reverse)
    a, b = (Account(id=ids.new_id("Acct"), ownerId=uid, name=n, type="brokerage") for n in "AB")
    s.add_all([a, b])
    s.flush()
    aapl = ledger.instrument(s, "AAPL", None, "equity")
    buy = Transaction(createdById=SYSTEM,
                      id=ids.new_id("Txn"), accountId=a.id, date=DAY, kind="buy",
                      amount=D(-100), instrumentId=aapl.id, quantity=D(1))  # fmt: skip
    sale = Transaction(createdById=SYSTEM,
                       id=ids.new_id("Txn"), accountId=a.id, date=DAY + dt.timedelta(days=1),
                       lotMethod="fifo", kind="sell", amount=D(120), instrumentId=aapl.id,
                       quantity=D(-1))  # fmt: skip
    s.add_all([buy, sale])
    s.flush()
    lot = _lot(s, a, buy, 1)
    picks = [LotPick(id=ids.new_id("LotPk"), saleId=sale.id, lotId=lot.id, quantity=D(1))
             for _ in range(2)]  # fmt: skip
    s.add(picks[0])
    s.flush()
    picks[0].mark_deleted(uid)
    s.add(picks[1])
    holdings = [Holding(id=ids.new_id("Hold"), accountId=a.id, instrumentId=aapl.id, asOf=DAY,
                        quantity=D(q)) for q in (1, 2)]  # fmt: skip
    s.add_all(holdings)
    s.flush()
    holdings[0].mark_deleted(uid)

    def anchor(acct, days) -> Anchor:
        x = Anchor(createdById=SYSTEM,
                   id=ids.new_id("Anchr"), accountId=acct.id, date=DAY + dt.timedelta(days=days),
                   balance=D(5), source="typed")  # fmt: skip
        s.add(x)
        s.flush()
        return x

    late, early, gone = anchor(a, 9), anchor(a, 3), anchor(a, 6)
    gone.mark_deleted(uid)
    anchor(b, 4)

    def kept(acct, minute) -> Import:
        x = Import(id=ids.new_id("Imprt"), accountId=acct.id, userId=uid, format="csv",
                   fileName=f"{minute}.csv", fileHash=str(minute),
                   createdAt=_made(minute))  # fmt: skip
        s.add(x)
        s.flush()
        return x

    second, first, dropped = kept(a, 5), kept(a, 1), kept(a, 3)
    dropped.mark_deleted(uid)
    kept(b, 2)
    got = ledger.load(s, a)
    assert [x.id for x in got.picks] == [picks[1].id]
    assert [x.id for x in got.snapshots] == [holdings[1].id]
    assert [x.id for x in got.anchors] == [early.id, late.id]
    assert [x.id for x in got.imports] == [first.id, second.id]
    _rows_reversed(s, False)


def test_a_sale_at_average_cost_averages_its_fund_in_an_account_going_first_in(unscoped):
    """S2.3: a sale can name its own lot method: one at average cost sells a fund's shares at
    the pool's average though the account goes first in."""
    s, uid = unscoped
    a = Account(id=ids.new_id("Acct"), ownerId=uid, name="A", type="brokerage", lotMethod="fifo")
    s.add(a)
    s.flush()
    fund = ledger.instrument(s, "FXAIX", None, "mutual-fund")
    for day, kind, amount, qty, method in (
        (0, "buy", -100, 10, None),
        (1, "buy", -200, 10, None),
        (2, "sell", 160, -10, "average"),
    ):
        s.add(Transaction(createdById=SYSTEM,
                          id=ids.new_id("Txn"), accountId=a.id, date=DAY + dt.timedelta(days=day),
                          kind=kind, amount=D(amount), instrumentId=fund.id, quantity=D(qty),
                          lotMethod=method))  # fmt: skip
        s.flush()
    got = ledger.load(s, a)
    assert got.averaged == frozenset({fund.id})
    assert [(d.basis, d.method) for d in got.replay().disposals] == [(D(150), "average")]

"""An account's lots replayed as they stood at a day's end (store/repos/ledger.py
`Ledger.replay`, S2.2, S2.3, S3.8): the trades, lots, picks and snapshots up to it, the wash
sales whose loss sale had happened, worked out as the whole account's replay is."""

import datetime as dt
from decimal import Decimal as D

import pytest

from moolakata import ids, washes
from moolakata.ids import SYSTEM
from moolakata.store.entities.accounts import Account, Holding, Lot, LotPick, Transaction
from moolakata.store.repos import ledger

DAY = dt.date(2026, 10, 1)


def _day(n: int) -> dt.date:
    return DAY + dt.timedelta(days=n)


def _account(s, uid: str, name: str, type_: str = "brokerage", method: str = "fifo") -> Account:
    a = Account(id=ids.new_id("Acct"), ownerId=uid, name=name, type=type_, lotMethod=method)
    s.add(a)
    s.flush()
    return a


def _txn(s, a: Account, day: dt.date, kind: str, amount, inst, qty) -> Transaction:
    t = Transaction(createdById=SYSTEM,
                    id=ids.new_id("Txn"), accountId=a.id, date=day, kind=kind, amount=D(amount),
                    lotMethod=a.lotMethod if kind in ("sell", "transfer-out") else None,
                    instrumentId=inst.id, quantity=D(qty))  # fmt: skip
    s.add(t)
    s.flush()
    return t


def _bought(s, a: Account, day: dt.date, inst, qty, basis, acquired: dt.date) -> Lot:
    """A buy and the lot it made, acquired on its own day (a lot row, not the buy's figures)."""
    t = _txn(s, a, day, "buy", -basis, inst, qty)
    lot = Lot(id=ids.new_id("Lot"), accountId=a.id, instrumentId=inst.id, transactionId=t.id,
              acquiredOn=acquired, quantity=D(qty), costBasis=D(basis))  # fmt: skip
    s.add(lot)
    s.flush()
    return lot


def _open(rp) -> list[tuple]:
    return [(x.lotId, x.quantity, x.basis) for x in rp.open]


def test_a_day_s_replay_takes_the_lots_and_picks_of_its_trades_up_to_it(unscoped):
    """S2.2, S2.3: at a day's end the lots are those its trades up to then made, as their
    rows say, and a sale up to then takes the lot it picked, whatever the account's method.
    A buy after the day and its lot are not yet there."""
    s, uid = unscoped
    a = _account(s, uid, "Trading")
    aapl = ledger.instrument(s, "AAPL", None, "equity")
    first = _bought(s, a, _day(0), aapl, 10, 1000, _day(-100))
    second = _bought(s, a, _day(1), aapl, 10, 1500, _day(-50))
    sale = _txn(s, a, _day(2), "sell", 1600, aapl, -10)
    s.add(LotPick(id=ids.new_id("LotPk"), saleId=sale.id, lotId=second.id, quantity=D(10)))
    s.flush()
    _bought(s, a, _day(5), aapl, 4, 800, _day(5))
    rp = ledger.load(s, a).replay(_day(3))
    assert _open(rp) == [(first.id, D(10), D(1000))]
    assert [(d.lotId, d.quantity, d.basis, d.proceeds) for d in rp.disposals] == [
        (second.id, D(10), D(1500), D(1600))
    ]


def test_a_day_s_replay_counts_snapshots_only_as_the_whole_account_does(unscoped):
    """S2.2: an account with trades of its own is not kept by snapshots, so a holding its file
    gave before the first trade counts at no day; an account with no trades counts it."""
    s, uid = unscoped
    aapl = ledger.instrument(s, "AAPL", None, "equity")
    traded, kept = _account(s, uid, "Traded"), _account(s, uid, "Kept")
    for a in (traded, kept):
        s.add(Holding(id=ids.new_id("Hold"), accountId=a.id, instrumentId=aapl.id, asOf=_day(0),
                      quantity=D(10)))  # fmt: skip
    _txn(s, traded, _day(5), "buy", -500, aapl, 5)
    s.flush()
    assert ledger.load(s, traded).replay(_day(3)).positions() == {}
    assert ledger.load(s, traded).replay(_day(5)).positions() == {aapl.id: D(5)}
    assert ledger.load(s, kept).replay(_day(3)).positions() == {aapl.id: D(10)}


def _wash_bought_before_the_sale(s, uid: str):
    """S3.8: 10 shares bought at $100, 10 more at $90 five days before the first ten are sold
    at $80 under highest cost first: the $200 loss is disallowed and goes to the shares bought
    at $90, which then cost more a share than the ones sold."""
    a = _account(s, uid, "Trading", method="hifo")
    aapl = ledger.instrument(s, "AAPL", None, "equity")
    _txn(s, a, _day(-60), "buy", -1000, aapl, 10)
    _txn(s, a, _day(-5), "buy", -900, aapl, 10)
    sale = _txn(s, a, _day(0), "sell", 800, aapl, -10)
    assert washes.recompute(s, uid) == 1
    return a, sale


def test_a_day_s_replay_settles_a_wash_sale_only_once_its_loss_sale_has_happened(unscoped):
    """S3.8: the replacement bought before the loss sale is a plain lot until the sale's day,
    so the sale takes the $100 shares, not the replacement by the loss it is about to take on;
    from the sale's own day on, the replacement carries the $200 and the sale's loss is
    disallowed. Its holding period takes in the 60 days the sold shares were held."""
    s, uid = unscoped
    a, sale = _wash_bought_before_the_sale(s, uid)
    before = ledger.load(s, a).replay(_day(-1))
    assert [(x.quantity, x.basis) for x in before.open] == [(D(10), D(1000)), (D(10), D(900))]
    for day in (_day(0), _day(1)):
        rp = ledger.load(s, a).replay(day)
        assert [(x.quantity, x.basis, x.heldFrom) for x in rp.open] == [(D(10), D(1100), _day(-65))]
        assert [(d.saleId, d.basis, d.proceeds, d.adjustment) for d in rp.disposals] == [
            (sale.id, D(1000), D(800), D(200))
        ]


@pytest.mark.parametrize(("type_", "basis"), [("brokerage", D(1100)), ("ira", D(900))])
def test_a_day_s_replay_adds_a_disallowed_loss_to_the_replacement_but_in_an_ira(
    unscoped, type_, basis
):
    """S3.8.3: a loss sale's replacement bought in another account takes the disallowed loss
    into its basis, except in an IRA, where the loss is lost for good; in both it takes in the
    sold shares' 60 days held."""
    s, uid = unscoped
    sold_in = _account(s, uid, "Trading")
    bought_in = _account(s, uid, "Other", type_=type_)
    aapl = ledger.instrument(s, "AAPL", None, "equity")
    _txn(s, sold_in, _day(-60), "buy", -1000, aapl, 10)
    _txn(s, sold_in, _day(0), "sell", 800, aapl, -10)
    _txn(s, bought_in, _day(5), "buy", -900, aapl, 10)
    assert washes.recompute(s, uid) == 1
    rp = ledger.load(s, bought_in).replay(_day(5))
    assert [(x.quantity, x.basis, x.heldFrom) for x in rp.open] == [(D(10), basis, _day(-55))]


def test_a_day_s_replay_sells_a_fund_at_its_average_cost(unscoped):
    """S2.3: an account at average cost sells fund shares at the pool's average, as at the
    whole account's replay."""
    s, uid = unscoped
    a = _account(s, uid, "Funds", method="average")
    fund = ledger.instrument(s, "FXAIX", None, "mutual-fund")
    _txn(s, a, _day(0), "buy", -100, fund, 10)
    _txn(s, a, _day(1), "buy", -200, fund, 10)
    _txn(s, a, _day(2), "sell", 160, fund, -10)
    rp = ledger.load(s, a).replay(_day(2))
    assert [(d.quantity, d.basis, d.proceeds) for d in rp.disposals] == [(D(10), D(150), D(160))]
    assert [(x.quantity, x.basis) for x in rp.open] == [(D(10), D(150))]


def test_a_day_s_replay_opens_the_lots_a_paired_transfer_carried_in(unscoped):
    """S1.7.1: shares moved in from another account by a pair carry that account's lots, day
    bought and basis, at any day after the move."""
    s, uid = unscoped
    src, dst = _account(s, uid, "From"), _account(s, uid, "Into")
    aapl = ledger.instrument(s, "AAPL", None, "equity")
    _txn(s, src, _day(-90), "buy", -1000, aapl, 10)
    out = _txn(s, src, _day(0), "transfer-out", 0, aapl, -10)
    into = _txn(s, dst, _day(0), "transfer-in", 0, aapl, 10)
    out.transferId, into.transferId = into.id, out.id
    s.flush()
    rp = ledger.load(s, dst).replay(_day(1))
    assert [(x.quantity, x.basis, x.acquiredOn) for x in rp.open] == [(D(10), D(1000), _day(-90))]


def _all_cash_merger(s, a, fund, method):
    s.add(
        Transaction(
            createdById=SYSTEM,
            id=ids.new_id("Txn"),
            accountId=a.id,
            date=_day(5),
            kind="merger",
            amount=D(400),
            instrumentId=fund.id,
            quantity=D(20),
            lotMethod=method,
        )
    )
    s.flush()


def test_an_all_cash_merger_sells_by_the_method_recorded_on_it(unscoped):
    """S2.3, S2.4: an all-cash merger sells by the method the account had when it was made,
    average cost included, which its row carries (corporate.py), on any day's replay as on the
    whole account's. Two fund lots bought at $10.00 and $20.00 a share: at average cost each
    sold share's basis is the pool's $15.00, where first in would give $100.00 then $200.00."""
    s, uid = unscoped
    a = _account(s, uid, "Funds", method="fifo")
    fund = ledger.instrument(s, "VFIAX", None, "mutual-fund")
    _txn(s, a, _day(0), "buy", -100, fund, 10)
    _txn(s, a, _day(1), "buy", -200, fund, 10)
    _all_cash_merger(s, a, fund, "average")
    led = ledger.load(s, a)
    for rp in (led.replay(), led.replay(_day(5))):
        assert [(d.quantity, d.basis, d.method) for d in rp.disposals] == [
            (D(10), D(150), "average"),
            (D(10), D(150), "average"),
        ]


def test_an_all_cash_merger_recording_no_method_is_a_data_fault_never_the_accounts(unscoped):
    """S2.3, R3.11 (owner, Dec 12): a merger's row without the method it sells by is no row a
    save makes; the replay refuses it loudly, on any day's as on the whole account's, never
    taking the account's method for it."""
    s, uid = unscoped
    a = _account(s, uid, "Funds", method="average")
    fund = ledger.instrument(s, "VFIAX", None, "mutual-fund")
    _txn(s, a, _day(0), "buy", -100, fund, 10)
    _all_cash_merger(s, a, fund, None)
    led = ledger.load(s, a)
    for day in (None, _day(5)):
        with pytest.raises(ValueError, match=r"merger \S+ on \S+ records no lot method"):
            led.replay(day)

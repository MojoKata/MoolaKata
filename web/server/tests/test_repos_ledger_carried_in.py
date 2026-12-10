"""Lots carried in by a transfer pair (store/repos/ledger.py `_carried_in`, S1.7, S2.3): a
transfer in paired with a transfer out of the same instrument in another account takes the
lots that one took, worked out from that account's own ledger, raw when the ledger asked for
is raw and the account is the household's own (S3.8.4)."""

import datetime as dt
from decimal import Decimal as D

import pytest

from moolakata import ids, people, washes
from moolakata.ids import SYSTEM
from moolakata.store.entities.accounts import Account, Transaction
from moolakata.store.entities.education import Relationship
from moolakata.store.entities.users import User
from moolakata.store.repos import ledger

DAY = dt.date(2026, 10, 1)


@pytest.fixture
def book(unscoped):
    """A session, its user and the brokerage account shares are moved into."""
    s, uid = unscoped
    return s, uid, _account(s, uid, "Into")


def _user(s, name: str) -> str:
    """A user of the server outside the test household: no marriage to its admin."""
    u = User(id=ids.new_id("User"), personId=people.make(s, name, "female", SYSTEM).id,
             username=name.lower(), displayName=name)  # fmt: skip
    s.add(u)
    s.flush()
    return u.id


def _account(s, uid: str, name: str) -> Account:
    a = Account(id=ids.new_id("Acct"), ownerId=uid, name=name, type="brokerage")
    s.add(a)
    s.flush()
    return a


def _txn(s, a: Account, day: dt.date, kind: str, amount, inst, qty, price=None) -> Transaction:
    t = Transaction(createdById=SYSTEM,
                    id=ids.new_id("Txn"), accountId=a.id, date=day, kind=kind, amount=D(amount),
                    lotMethod=a.lotMethod if kind in ("sell", "transfer-out") else None,
                    instrumentId=inst.id, quantity=D(qty), price=price)  # fmt: skip
    s.add(t)
    s.flush()
    return t


def _pair(s, src: Account, dst: Account, day: dt.date, out_inst, in_inst, qty) -> Transaction:
    """A transfer out of src paired with a transfer in to dst; the transfer in."""
    out = _txn(s, src, day, "transfer-out", 0, out_inst, -qty)
    into = _txn(s, dst, day, "transfer-in", 0, in_inst, qty)
    out.transferId, into.transferId = into.id, out.id
    s.flush()
    return into


def _carried(s, a: Account, raw: bool = False) -> dict:
    """Each transfer in's carried lots, by its id: quantity and basis of each."""
    return {
        k: [(x.quantity, x.basis) for x in lots]
        for k, lots in ledger.load(s, a, raw).carried_in.items()
    }


def test_a_pair_of_two_instruments_carries_nothing_though_the_shares_out_are_held(book):
    """S1.7: the lots go with a pair of one instrument only. Shares of MSFT moved out of an
    account that holds them, paired with AAPL moved in, carry none of MSFT's lots."""
    s, uid, into_acct = book
    src = _account(s, uid, "From")
    aapl = ledger.instrument(s, "AAPL", None, "equity")
    msft = ledger.instrument(s, "MSFT", None, "equity")
    _txn(s, src, DAY - dt.timedelta(days=9), "buy", -1000, msft, 10, D(100))
    _txn(s, src, DAY - dt.timedelta(days=9), "buy", -500, aapl, 5, D(100))
    wrong = _pair(s, src, into_acct, DAY, msft, aapl, 4)
    right = _pair(s, src, into_acct, DAY, aapl, aapl, 2)
    assert _carried(s, into_acct) == {right.id: [(D(2), D(200))]}
    assert wrong.id not in ledger.load(s, into_acct).carried_in


def test_a_deleted_source_account_carries_nothing_and_the_others_still_carry(book):
    """S1.7: of two accounts shares came from, the one deleted carries no lots; the other's
    still come in, whichever of the two is read first."""
    s, uid, into_acct = book
    aapl = ledger.instrument(s, "AAPL", None, "equity")
    first, second = _account(s, uid, "First"), _account(s, uid, "Second")
    _txn(s, first, DAY - dt.timedelta(days=9), "buy", -1000, aapl, 10, D(100))
    _txn(s, second, DAY - dt.timedelta(days=8), "buy", -600, aapl, 5, D(120))
    from_first = _pair(s, first, into_acct, DAY, aapl, aapl, 10)
    from_second = _pair(s, second, into_acct, DAY, aapl, aapl, 5)
    both = {from_first.id: [(D(10), D(1000))], from_second.id: [(D(5), D(600))]}
    assert _carried(s, into_acct) == both
    # Each deleted in turn, so the deleted one is read first in one of the two.
    for gone, kept in ((first, from_second), (second, from_first)):
        gone.mark_deleted(SYSTEM)
        s.flush()
        assert _carried(s, into_acct) == {kept.id: both[kept.id]}
        gone.restore()
        s.flush()


def test_a_raw_ledger_carries_its_pairs_lots_raw_too(book):
    """S3.8: a raw ledger, the one wash sales are worked out from, leaves them out of the lots
    it carries in as well as of its own. Shares bought back within 30 days of a loss sale take
    the loss into their basis (S3.8.3); moved to another account, they carry it there, and a
    raw ledger of that account sees the basis they were bought at."""
    s, uid, into_acct = book
    src = _account(s, uid, "From")
    aapl = ledger.instrument(s, "AAPL", None, "equity")
    _txn(s, src, DAY - dt.timedelta(days=20), "buy", -1000, aapl, 10, D(100))
    _txn(s, src, DAY - dt.timedelta(days=15), "sell", 800, aapl, -10, D(80))
    _txn(s, src, DAY - dt.timedelta(days=10), "buy", -850, aapl, 10, D(85))
    into = _pair(s, src, into_acct, DAY, aapl, aapl, 10)
    assert washes.recompute(s, uid) == 1
    assert _carried(s, into_acct) == {into.id: [(D(10), D(1050))]}
    assert _carried(s, into_acct, raw=True) == {into.id: [(D(10), D(850))]}


def test_lots_carried_in_from_outside_the_household_keep_that_accounts_wash_sales(book):
    """S3.8.4: the household's wash sales are worked out from its own trades; shares moved in
    from an account outside it (another owner's, shared with the user) keep the wash-sale
    adjustments that account's household worked out, raw or not. Ann's loss is deferred into
    the shares she bought back; moved into the household's account, they carry that basis
    into its raw ledger too, and working out the household's wash sales leaves Ann's alone."""
    s, uid, into_acct = book
    ann = _user(s, "Ann")
    src = _account(s, ann, "Ann's")
    aapl = ledger.instrument(s, "AAPL", None, "equity")
    _txn(s, src, DAY - dt.timedelta(days=20), "buy", -1000, aapl, 10, D(100))
    _txn(s, src, DAY - dt.timedelta(days=15), "sell", 800, aapl, -10, D(80))
    _txn(s, src, DAY - dt.timedelta(days=10), "buy", -850, aapl, 10, D(85))
    into = _pair(s, src, into_acct, DAY, aapl, aapl, 10)
    assert washes.recompute(s, ann) == 1
    assert washes.recompute(s, uid) == 0
    assert _carried(s, into_acct) == {into.id: [(D(10), D(1050))]}
    assert _carried(s, into_acct, raw=True) == {into.id: [(D(10), D(1050))]}


def test_lots_carried_in_from_a_spouses_account_are_carried_raw(book):
    """S3.8.4: a spouse's account is the household's own, worked out with it, so its lots
    come into a raw ledger raw, as the user's own accounts' do."""
    s, uid, into_acct = book
    ann = _user(s, "Ann")
    at = dt.datetime(2020, 1, 1, tzinfo=dt.UTC)
    s.add(Relationship(id=ids.new_id("Rltn"), person1Id=people.of_user(s, uid).id,
                       person2Id=people.of_user(s, ann).id, relation="spouse",
                       confirmed1At=at, confirmed2At=at))  # fmt: skip
    s.flush()
    src = _account(s, ann, "Ann's")
    aapl = ledger.instrument(s, "AAPL", None, "equity")
    _txn(s, src, DAY - dt.timedelta(days=20), "buy", -1000, aapl, 10, D(100))
    _txn(s, src, DAY - dt.timedelta(days=15), "sell", 800, aapl, -10, D(80))
    _txn(s, src, DAY - dt.timedelta(days=10), "buy", -850, aapl, 10, D(85))
    into = _pair(s, src, into_acct, DAY, aapl, aapl, 10)
    assert washes.recompute(s, uid) == 1
    assert _carried(s, into_acct) == {into.id: [(D(10), D(1050))]}
    assert _carried(s, into_acct, raw=True) == {into.id: [(D(10), D(850))]}

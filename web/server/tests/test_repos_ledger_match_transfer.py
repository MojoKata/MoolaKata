"""Linking a transfer's two halves (store/repos/ledger.py `match_transfer`, S1.7): a cash
transaction not yet linked finds the same amount the other way, cash and unlinked, in another
of its owner's live accounts, up to four days either side, and the two are linked."""

import datetime as dt
from decimal import Decimal as D

from moolakata import ids, people
from moolakata.ids import SYSTEM
from moolakata.store.entities.accounts import Account, Transaction
from moolakata.store.entities.users import User
from moolakata.store.repos import ledger

DAY = dt.date(2026, 10, 1)


def _account(s, owner: str, name: str) -> Account:
    a = Account(id=ids.new_id("Acct"), ownerId=owner, name=name, type="checking")
    s.add(a)
    s.flush()
    return a


def _cash(s, a: Account, amount, days: int = 0, kind: str = "", **kw) -> Transaction:
    kind = kind or ("deposit" if D(amount) > 0 else "withdrawal")
    t = Transaction(id=ids.new_id("Txn"), accountId=a.id, date=DAY + dt.timedelta(days=days),
                    kind=kind, amount=D(amount), **{"createdById": SYSTEM, **kw})  # fmt: skip
    s.add(t)
    s.flush()
    return t


def test_a_dollar_comes_in_linked_to_the_dollar_that_went_out(unscoped):
    """S1.7: any amount but 0 is a transfer's, $1.00 too."""
    s, uid = unscoped
    a, b = _account(s, uid, "A"), _account(s, uid, "B")
    out = _cash(s, a, "-1.00")
    into = _cash(s, b, "1.00", 1)
    assert ledger.match_transfer(s, into, uid) is out
    assert (into.transferId, out.transferId) == (out.id, into.id)


def test_a_transaction_already_linked_is_not_linked_again(unscoped):
    """S1.7: a half already linked keeps its other half, though another would match it."""
    s, uid = unscoped
    a, b, c = _account(s, uid, "A"), _account(s, uid, "B"), _account(s, uid, "C")
    first = _cash(s, a, "-50.00")
    into = _cash(s, b, "50.00")
    into.transferId, first.transferId = first.id, into.id
    other = _cash(s, c, "-50.00")
    s.flush()
    assert ledger.match_transfer(s, into, uid) is None
    assert (into.transferId, first.transferId, other.transferId) == (first.id, into.id, None)


def test_a_half_the_database_holds_linked_is_never_read_as_a_candidate(unscoped):
    """S1.7: the read of candidates takes only halves the database holds unlinked, as well as
    the check of each one read (`transfers.candidates`, a second guard): one linked by a write
    the session's copy never saw is not linked again."""
    from sqlalchemy import update

    s, uid = unscoped
    a, b, c = _account(s, uid, "A"), _account(s, uid, "B"), _account(s, uid, "C")
    linked = _cash(s, a, "-50.00")
    elsewhere = _cash(s, c, "50.00", 2)
    into = _cash(s, b, "50.00")
    s.execute(
        update(Transaction)
        .where(Transaction.id == linked.id)
        .values(transferId=elsewhere.id)
        .execution_options(synchronize_session=False)
    )
    assert linked.transferId is None, "the session's copy still reads it unlinked"
    assert ledger.match_transfer(s, into, uid) is None
    assert into.transferId is None


def test_the_other_half_is_four_days_away_at_most(unscoped):
    """S1.7: a few days apart is four at most: one four days before is the other half."""
    s, uid = unscoped
    a, b = _account(s, uid, "A"), _account(s, uid, "B")
    out = _cash(s, a, "-75.00", -4)
    _cash(s, a, "-75.00", -5)
    into = _cash(s, b, "75.00")
    assert ledger.match_transfer(s, into, uid) is out


def test_only_cash_in_the_owners_other_live_accounts_is_the_other_half(unscoped):
    """S1.7: the same amount the other way is no other half when it is a trade (shares
    bought), another user's, in a deleted account, or itself deleted; with only those, nothing
    is linked."""
    s, uid = unscoped
    jane = User(id=ids.new_id("User"), personId=people.make(s, "Jane", "female", SYSTEM).id,
                username="jane", displayName="Jane", email="jane@home.lan",
                passwordHash="unused")  # fmt: skip
    s.add(jane)
    s.flush()
    a, b = _account(s, uid, "A"), _account(s, uid, "B")
    gone_account = _account(s, uid, "Closed")
    into = _cash(s, a, "200.00")
    aapl = ledger.instrument(s, "AAPL", None, "equity")
    _cash(s, b, "-200.00", 1, kind="buy", instrumentId=aapl.id, quantity=D(2))
    _cash(s, _account(s, jane.id, "Jane's"), "-200.00", 1)
    _cash(s, gone_account, "-200.00", 1)
    gone_account.mark_deleted(uid)
    gone = _cash(s, b, "-200.00", 1)
    gone.mark_deleted(uid)
    s.flush()
    assert ledger.match_transfer(s, into, uid) is None
    assert into.transferId is None


def test_the_other_half_is_four_days_after_at_most(unscoped):
    """S1.7: a few days apart is four at most, after as before: one four days after is the
    other half, one five days after never."""
    s, uid = unscoped
    a, b = _account(s, uid, "A"), _account(s, uid, "B")
    out = _cash(s, a, "-75.00", 4)
    _cash(s, a, "-75.00", 5)
    into = _cash(s, b, "75.00")
    assert ledger.match_transfer(s, into, uid) is out


def test_a_trade_is_no_transfers_half_though_cash_the_other_way_would_be(unscoped):
    """S1.7: shares bought for $200.00 are a trade, never a transfer's half, though $200.00
    came into another of the owner's accounts that day."""
    s, uid = unscoped
    a, b = _account(s, uid, "A"), _account(s, uid, "B")
    aapl = ledger.instrument(s, "AAPL", None, "equity")
    buy = _cash(s, a, "-200.00", kind="buy", instrumentId=aapl.id, quantity=D(2))
    into = _cash(s, b, "200.00")
    assert ledger.match_transfer(s, buy, uid) is None
    assert (buy.transferId, into.transferId) == (None, None)

"""A position a file or statement reports (store/repos/ledger.py `keep_position`, S1.3.2): a
holdings check, and for a known instrument the day's holding, each kept once for its account,
day and instrument (or label), carrying its import; figures that differ replace those kept, a
deleted one is not it, and cash or no shares is no holding."""

import datetime as dt
from decimal import Decimal as D

import pytest

from moolakata import ids
from moolakata.ids import SYSTEM
from moolakata.store.entities.accounts import Account, Holding, HoldingCheck, Import
from moolakata.store.repos import ledger

DAY = dt.date(2026, 10, 1)
NEXT = DAY + dt.timedelta(days=1)


@pytest.fixture
def book(unscoped):
    """A session, a brokerage account, an import into it and a known instrument."""
    s, uid = unscoped
    a = Account(id=ids.new_id("Acct"), ownerId=uid, name="Brokerage", type="brokerage")
    s.add(a)
    s.flush()
    imp = Import(id=ids.new_id("Imprt"), accountId=a.id, userId=uid, format="ofx",
                 fileName="f.ofx", fileHash="h")  # fmt: skip
    s.add(imp)
    s.flush()
    return s, a, imp, ledger.instrument(s, "VTI", None, "etf")


def _checks(s, a: Account) -> list[tuple]:
    rows = s.query(HoldingCheck).filter_by(accountId=a.id).all()
    return sorted(
        (x.asOf, x.instrumentId or "", x.label, x.quantity, x.cash, x.importId)
        for x in rows
        if not x.deleted
    )


def _held(s, a: Account) -> list[tuple]:
    rows = s.query(Holding).filter_by(accountId=a.id).all()
    return sorted(
        (x.asOf, x.instrumentId, x.quantity, x.marketValue, x.importId)
        for x in rows
        if not x.deleted
    )


def test_a_check_is_kept_once_a_day_and_instrument_or_label(book):
    """S1.3.2: the same file again adds nothing and new figures replace the kept ones; another
    day, or another label of a security MoolaKata doesn't know, is another check."""
    s, a, imp, vti = book

    def keep(day, iid, label, qty):
        ledger.keep_position(s, a.id, imp.id, day, iid, label, check=True, quantity=D(qty))
        s.flush()

    keep(DAY, vti.id, "VTI", 10)
    keep(DAY, None, "TARGET 2045", 3)
    keep(DAY, None, "STABLE VALUE", 4)
    keep(NEXT, vti.id, "VTI", 11)
    keep(DAY, vti.id, "VTI", 12)
    keep(DAY, None, "TARGET 2045", 5)
    assert _checks(s, a) == sorted([
        (DAY, vti.id, "VTI", D(12), False, imp.id),
        (DAY, "", "TARGET 2045", D(5), False, imp.id),
        (DAY, "", "STABLE VALUE", D(4), False, imp.id),
        (NEXT, vti.id, "VTI", D(11), False, imp.id),
    ])  # fmt: skip


def test_a_holding_is_kept_once_a_day_and_instrument_and_never_for_cash_or_no_shares(book):
    """S1.3.2: a known instrument's position is the day's holding, carrying its import: kept
    once a day, new figures replacing the kept ones, another day another holding. Cash, or a
    position of no shares, is no holding (its check is still kept)."""
    s, a, imp, vti = book
    vxus = ledger.instrument(s, "VXUS", None, "etf")

    def keep(day, iid, qty, value, **more):
        ledger.keep_position(s, a.id, imp.id, day, iid, "x", check=False, quantity=D(qty),
                             marketValue=D(value), **more)  # fmt: skip
        s.flush()

    keep(DAY, vti.id, 10, 2500)
    keep(NEXT, vti.id, 11, 2800)
    keep(DAY, vti.id, 12, 3000)
    keep(DAY, vxus.id, 0, 0)
    keep(NEXT, vxus.id, 5, 300, cash=True)
    assert _held(s, a) == [
        (DAY, vti.id, D(12), D(3000), imp.id),
        (NEXT, vti.id, D(11), D(2800), imp.id),
    ]
    ledger.keep_position(s, a.id, imp.id, DAY, vxus.id, "VXUS", check=True, quantity=D(0))
    s.flush()
    assert _checks(s, a) == [(DAY, vxus.id, "VXUS", D(0), False, imp.id)]


def test_a_deleted_check_or_holding_is_not_found_again(book):
    """S1.3.2: a check or holding deleted is gone: the position reported again is kept anew,
    the deleted one left as it was."""
    s, a, imp, vti = book

    def keep(qty):
        ledger.keep_position(s, a.id, imp.id, DAY, vti.id, "VTI", check=True, quantity=D(qty))
        s.flush()

    keep(10)
    old_check = s.query(HoldingCheck).filter_by(accountId=a.id).one()
    old_held = s.query(Holding).filter_by(accountId=a.id).one()
    old_check.mark_deleted(SYSTEM)
    old_held.mark_deleted(SYSTEM)
    s.flush()
    keep(7)
    assert _checks(s, a) == [(DAY, vti.id, "VTI", D(7), False, imp.id)]
    assert _held(s, a) == [(DAY, vti.id, D(7), None, imp.id)]
    assert (old_check.quantity, old_held.quantity) == (D(10), D(10))

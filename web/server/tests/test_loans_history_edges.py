"""Loans (requirements S1.9): what a loan's payments are read from, as the server's own work
reads them (a budget's month is worked out unscoped, S7.3): no deleted terms, payment or part
of a split counts; where the record starts; the servicer's check of a loan secured by a
home; and a start checked against the loan's earliest payment."""

import datetime as dt
from decimal import Decimal as D

import pytest
from sqlalchemy import text
from test_loans_edges import _account, _category, _loan, _txn

from moolakata import ids
from moolakata import loans as L
from moolakata import words as msg
from moolakata.errors import Problem
from moolakata.ids import SYSTEM
from moolakata.store.entities.accounts import Anchor, Split
from moolakata.store.entities.assets import Item
from moolakata.ui import loans as UL
from moolakata.ui.save import Ctx

d = dt.date


def test_read_as_the_server_a_loans_deleted_terms_are_no_terms(unscoped):
    """S1.9.1: terms deleted are gone. Read with no access view to hide them, the loan has
    none, and its payment is read whole, as a loan's with no terms entered."""
    s, uid = unscoped
    a = _account(s, uid)
    row = _loan(s, a)
    paid = _txn(s, a, d(2026, 3, 1), "1000.00")
    row.mark_deleted(uid)
    s.flush()
    assert L.loan_of(s, a) is None
    assert L.history(s, a, d(2026, 10, 13)) == (
        [L.Payment(paid.date, D(1000), principal=D(1000), transactionId=paid.id)],
        [],
    )
    again = _loan(s, a)
    assert L.loan_of(s, a) is again


def test_read_as_the_server_a_deleted_payment_or_part_of_a_split_counts_for_nothing(unscoped):
    """S1.9.3: a payment, a draw or a part of a payment's split that was deleted pays and
    draws nothing, read with no access view to leave them out."""
    s, uid = unscoped
    a = _account(s, uid)
    kept = _txn(s, a, d(2026, 4, 1), "2000.00")
    for key, amount, gone in (("loans.interest", 1500, False), ("transfer.loan", 500, False),
                              ("loans.interest", 300, True)):  # fmt: skip
        sp = Split(id=ids.new_id("Split"), transactionId=kept.id, amount=D(amount),
                   categoryId=_category(s, key))  # fmt: skip
        s.add(sp)
        if gone:
            sp.mark_deleted(uid)
    for day, amount in ((d(2026, 3, 1), "700.00"), (d(2026, 3, 9), "-250.00")):
        _txn(s, a, day, amount).mark_deleted(uid)
    s.flush()
    pays, draws = L.history(s, a, d(2026, 10, 13))
    assert pays == [
        L.Payment(kept.date, D(2000), principal=D(500), interest=D(1500), transactionId=kept.id)
    ]
    assert draws == []


def test_a_record_starts_at_the_payment_day_of_its_first_payment_recorded():
    """S1.9.3: recorded here, the record starts at the payment day of the first payment
    recorded; one assumed as scheduled before it starts nothing."""
    t = L.Terms(principal=D(1000), start=d(2026, 1, 1), months=12, rate=D(6))
    assumed = L.Payment(d(2026, 2, 1), D(86), assumed=True)
    late = L.Payment(d(2026, 4, 20), D(86))
    assert L._record_starts(t, [assumed, late]) == d(2026, 5, 1)


def test_a_loan_secured_by_a_home_has_its_servicer_check(unscoped):
    """S1.9.4, S1.9.5: a loan secured by a home with no value typed reads the home's basis for
    PMI; its servicer's balance is still checked against the schedule's."""
    s, uid = unscoped
    estate = _account(s, uid, type="real-estate")
    home = Item(createdById=SYSTEM, id=ids.new_id("Item"), accountId=estate.id, name="House",
                acquiredOn=d(2026, 1, 1), costBasis=D(400000))  # fmt: skip
    s.add(home)
    s.flush()
    a = _account(s, uid)
    _loan(s, a, securedById=home.id, pmi=D(90))
    s.add(Anchor(createdById=SYSTEM, id=ids.new_id("Anchr"), accountId=a.id, date=d(2026, 1, 15),
                 balance=D("-299000.00"), source="typed"))  # fmt: skip
    s.flush()
    check = L.servicer_check(s, a)
    assert (check.date, check.servicer, check.computed) == (
        d(2026, 1, 15),
        D("299000.00"),
        D(300000),
    )
    assert check.difference == D(-1000)


def test_read_as_the_server_a_deleted_servicer_balance_is_no_check(unscoped):
    """S1.9.4: the servicer check reads the latest balance typed and still there; read as the
    server (the alerts are), a later one deleted is none, so the check stands on the one
    before it, and with that one deleted too there is no check."""
    s, uid = unscoped
    a = _account(s, uid)
    _loan(s, a)
    kept = Anchor(createdById=SYSTEM, id=ids.new_id("Anchr"), accountId=a.id,
                  date=d(2026, 1, 15), balance=D("-299000.00"), source="typed")  # fmt: skip
    gone = Anchor(createdById=SYSTEM, id=ids.new_id("Anchr"), accountId=a.id,
                  date=d(2026, 2, 15), balance=D("-1.00"), source="typed")  # fmt: skip
    s.add_all([kept, gone])
    s.flush()
    gone.mark_deleted(uid)
    s.flush()
    check = L.servicer_check(s, a)
    assert (check.date, check.servicer) == (d(2026, 1, 15), D("299000.00"))
    kept.mark_deleted(uid)
    s.flush()
    assert L.servicer_check(s, a) is None


def test_a_loans_start_is_checked_against_its_earliest_payment_or_draw(unscoped):
    """S1.9.3: a start moved past a payment or draw is refused naming the earliest of them,
    however the database happens to return the rows: SQLite's `reverse_unordered_selects`
    turns any read left without its order around (the store is this test's own)."""
    s, uid = unscoped
    s.execute(text("PRAGMA reverse_unordered_selects = ON"))
    a = _account(s, uid)
    _txn(s, a, d(2026, 1, 10), "-25.00")
    _txn(s, a, d(2026, 1, 20), "500.00")
    row = _loan(s, a, startDate=d(2026, 1, 15))
    ctx = Ctx(s, None, None, frozenset())
    UL._start_fits(ctx, row)
    with pytest.raises(Problem) as e:
        for _, check in ctx._verify.values():
            check()
    assert [(x.field, x.code, x.message) for x in e.value.errors] == [
        ("startDate", "start-after-payment",
         msg.text("start-after-payment", {"first": "2026-01-10"})),
    ]  # fmt: skip

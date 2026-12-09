"""What paired deposits have paid back of each spending, and how much of each deposit pays
spending back (requirements S2.9, S7.3.4): each sum is over the live pairings of the ids
asked, however many are asked at once."""

import datetime as dt
from decimal import Decimal

import pytest
from conftest import make_user, sign_in
from edits import make
from test_accounts import add, new_account

from moolakata import clock, reimbursements

T0 = dt.datetime(2026, 10, 24, 15, 0, tzinfo=dt.UTC)


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


def pair(c, spending, payback, amount):
    r = make(c, "Rmbrs", spendingId=spending["id"], paybackId=payback["id"], amount=amount)
    assert r.status_code == 200, r.text


def test_each_spending_and_deposit_sums_its_own_pairings_among_any_number_asked(server, frozen):
    """A spending paid back by two deposits has their sum, and a deposit paying two spendings
    back theirs; another's pairing isn't in it; and an id asked among more than a query takes
    at once is summed once."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    a = new_account(c)["id"]
    flight = add(c, a, "-100.00", "2026-10-02", payee="Delta", reimbursable="100.00")
    hotel = add(c, a, "-60.00", "2026-10-03", payee="Hilton", reimbursable="60.00")
    first = add(c, a, "30.00", "2026-10-09", payee="Acme part 1")
    second = add(c, a, "50.00", "2026-10-10", payee="Acme part 2")
    pair(c, flight, first, "30.00")
    pair(c, flight, second, "20.00")
    pair(c, hotel, second, "30.00")
    # Ids no pairing names ahead of the one that has some: it is the 501st asked.
    many = [f"txn_none{i:04}" for i in range(500)]
    with server.db.read(unscoped="test") as s:
        assert reimbursements.paid_back(s, [flight["id"]]) == {flight["id"]: Decimal("50.00")}
        assert reimbursements.paid_back(s, [*many, flight["id"]]) == {
            flight["id"]: Decimal("50.00")
        }
        assert reimbursements.paired_out(s, [first["id"], second["id"]]) == {
            first["id"]: Decimal("30.00"),
            second["id"]: Decimal("50.00"),
        }
        assert reimbursements.paired_out(s, []) == {}

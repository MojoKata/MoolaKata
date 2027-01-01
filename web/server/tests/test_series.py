"""An account's value day by day for its chart (`valuation.series`), for the kinds valued
apart from their transactions: a loan at minus what it owes, an item at its worth. Each step's
day is a point, and the last day always is."""

import datetime as dt
from decimal import Decimal as D

import pytest
from conftest import make_user, sign_in
from edits import make, saved, sell, terms
from test_accounts import add, new_account

from moolakata import valuation

d = dt.date


@pytest.fixture
def jane(server):
    make_user(server, "jane")
    return sign_in(server, "jane")


def series(server, account_id, first, last, step=1):
    from moolakata.store.entities.accounts import Account
    from moolakata.store.repos import ledger as repo

    with server.db.read(unscoped="test") as s:
        led = repo.load(s, s.get(Account, account_id))
        return valuation.series(s, led, True, first, last, step)


def test_a_loan_counts_minus_what_it_owes_each_step_and_on_the_last_day(server, jane):
    loan = new_account(jane, name="HELOC", type="mortgage")
    saved(terms(jane, loan["id"], principal="100000", startDate="2026-01-01", termMonths=120,
                rate="0"))  # fmt: skip
    add(jane, loan["id"], "10000.00", "2026-01-10", kind="deposit")  # paid down
    add(jane, loan["id"], "-2500.00", "2026-01-20", kind="withdrawal")  # drawn again
    got = series(server, loan["id"], d(2026, 1, 1), d(2026, 1, 25), step=7)
    # At no interest what is owed is the principal less payments plus draws.
    assert got == [
        (d(2026, 1, 1), D(-100000)),
        (d(2026, 1, 8), D(-100000)),
        (d(2026, 1, 15), D(-90000)),
        (d(2026, 1, 22), D(-92500)),
        (d(2026, 1, 25), D(-92500)),
    ]
    assert [x for x, _ in series(server, loan["id"], d(2026, 1, 1), d(2026, 1, 15), 7)] == [
        d(2026, 1, 1), d(2026, 1, 8), d(2026, 1, 15)
    ]  # fmt: skip


def test_a_loan_without_terms_has_no_series(server, jane):
    loan = new_account(jane, name="Car loan", type="auto-loan")
    assert series(server, loan["id"], d(2026, 1, 1), d(2026, 1, 31)) == []


def test_an_item_counts_its_worth_while_held(server, jane):
    coll = new_account(jane, name="Collectibles", type="collectibles")
    coin = make(jane, "Item", accountId=coll["id"], name="Coin", acquiredOn="2026-02-01",
                costBasis="1000").json()  # fmt: skip
    r = make(jane, "Valtn", itemId=coin["id"], date="2026-02-10", value="1200", source="guide")
    assert r.status_code == 200, r.text
    saved(sell(jane, coin["id"], "2026-02-20", "1300"))
    got = dict(series(server, coll["id"], d(2026, 1, 31), d(2026, 2, 25), step=5))
    assert got[d(2026, 1, 31)] == 0
    assert got[d(2026, 2, 5)] == D(1000)
    assert got[d(2026, 2, 15)] == D(1200)
    assert got[d(2026, 2, 25)] == 0


def test_the_markets_points_are_the_close_before_then_the_stored_history(monkeypatch):
    """A benchmark's line (`market_points`): the last close before `first`, then each stored
    close to `last`; no history read for a single day, nothing for no instruments."""
    from types import SimpleNamespace

    asked = []

    def history(s, ids, first, last):
        asked.append((tuple(ids), first, last))
        return {"I1": [(d(2026, 1, 5), D(11)), (d(2026, 1, 9), D(12))], "I2": []}

    monkeypatch.setattr(valuation, "closes", lambda s, ids, day: {
        "I1": SimpleNamespace(asOf=d(2025, 12, 31), price=D(10))})  # fmt: skip
    monkeypatch.setattr(valuation, "_history", [history])
    got = valuation.market_points(None, ["I1", "I2"], d(2026, 1, 2), d(2026, 1, 10))
    assert got == {"I1": [(d(2025, 12, 31), D(10)), (d(2026, 1, 5), D(11)),
                          (d(2026, 1, 9), D(12))], "I2": []}  # fmt: skip
    assert asked == [(("I1", "I2"), d(2026, 1, 2), d(2026, 1, 10))]
    assert valuation.market_points(None, ["I1"], d(2026, 1, 2), d(2026, 1, 2)) == {
        "I1": [(d(2025, 12, 31), D(10))]
    }
    assert len(asked) == 1
    assert valuation.market_points(None, [], d(2026, 1, 2), d(2026, 1, 10)) == {}


@pytest.mark.parametrize(
    ("rng", "first", "step"),
    [
        ("1M", d(2026, 9, 12), 1),  # 31 days back
        ("3M", d(2026, 7, 13), 1),
        ("YTD", d(2025, 12, 31), 1),  # the value the year began with
        ("1Y", d(2025, 10, 12), 1),
        ("5Y", d(2021, 10, 12), 5),  # past 400 days, a point every year's worth / 365
        ("All", d(2026, 3, 2), 1),  # the account's first transaction
    ],
)
def test_an_accounts_chart_starts_where_its_range_says(server, jane, rng, first, step):
    from moolakata import clock

    clock.fix(dt.datetime(2026, 10, 13, 12, tzinfo=dt.UTC))
    try:
        a = new_account(jane, openingBalance="0.00", openingDate="2026-03-01")
        add(jane, a["id"], "10.00", "2026-03-02", kind="deposit")
        pts = jane.get(f"/ui/api/accounts/{a['id']}/series", params={"range": rng}).json()
    finally:
        clock.fix(None)
    days = [d.fromisoformat(p["date"]) for p in pts["points"]]
    assert days[0] == first and days[-1] == d(2026, 10, 13)
    assert (days[1] - days[0]).days == step

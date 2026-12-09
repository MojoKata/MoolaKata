"""Shares moved in read back with the lots typed for them, as the transaction dialog loads
them, so a save from the dialog that changes something else keeps them (requirements S2.2;
GH #784)."""

import datetime as dt

import pytest
from conftest import make_user, sign_in
from edits import edit, saved
from test_accounts import _lots_made, add, new_account

from moolakata import clock

T0 = dt.datetime(2026, 10, 24, 15, 0, tzinfo=dt.UTC)


@pytest.fixture
def jane(server):
    clock.fix(T0)
    make_user(server, "jane")
    yield sign_in(server, "jane")
    clock.fix(None)


def test_a_transfer_ins_typed_lots_read_back_and_stay_through_another_change(server, jane):
    """S2.2: the lots typed for shares moved in are read with the transaction, oldest first,
    one listed or each, and a save from what was read that changes only the memo keeps them.
    One whose day bought is still missing reads none, as it was typed."""
    c = jane
    a = new_account(c, name="Brokerage", type="brokerage")["id"]
    t = add(c, a, "0.00", "2026-09-10", kind="transfer-in", symbol="KO", quantity="5")
    missing = add(c, a, "0.00", "2026-09-10", kind="transfer-in", symbol="KO", quantity="2")
    typed = [{"acquiredOn": "2021-01-04", "quantity": "3", "costBasis": "300.00"},
             {"acquiredOn": "2020-01-02", "quantity": "2", "costBasis": None}]  # fmt: skip
    path = f"/ui/api/transactions/{t['id']}"
    saved(edit(c, "Txn", path, transferLots=typed))
    # Read as the server writes them: a quantity's value, a basis to the cent.
    oldest_first = [
        {"acquiredOn": "2020-01-02", "quantity": 2.0, "costBasis": None},
        {"acquiredOn": "2021-01-04", "quantity": 3.0, "costBasis": "300.00"},
    ]
    assert c.get(path).json()["transferLots"] == oldest_first
    listed = c.get(f"/ui/api/transactions?account={a}").json()["items"]
    assert {x["id"]: x["transferLots"] for x in listed} == {
        t["id"]: oldest_first,
        missing["id"]: None,
    }
    saved(edit(c, "Txn", path, memo="from Schwab"))
    assert c.get(path).json()["transferLots"] == oldest_first
    assert _lots_made(server, t["id"]) == [
        ("2020-01-02", 2, None, True, False),
        ("2021-01-04", 3, 300, False, False),
    ]

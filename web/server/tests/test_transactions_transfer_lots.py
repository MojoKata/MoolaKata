"""Shares moved in read back with the lots typed for them, as the transaction dialog loads
them, so a save from the dialog that changes something else keeps them (requirements S2.2;
GH #784)."""

import datetime as dt

import pytest
from conftest import make_user, sign_in
from edits import edit, saved
from test_accounts import _lots_made, add, new_account

from moolakata import clock
from moolakata import words as msg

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


def test_contracts_moved_in_turned_to_moved_out_are_held_to_what_the_account_holds(jane):
    """S3.9.1, S3.2: no more contracts move out than the account holds that day: a move in of
    three, its kind alone changed to a move out where two are held, is refused at the count."""
    from edits import change
    from test_options import _moved, _refused, opt

    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    assert opt(jane, brk, "buy-to-open", "2026-09-01", "1.00", contracts="2").status_code == 200
    held = {r["symbol"]: r["instrumentId"] for r in jane.get("/ui/api/positions").json()["open"]}
    put = held["MSFT 20NOV26 480 P"]
    moved_in = saved(_moved(jane, brk, "2026-09-02", "transfer-in", put, "3"))
    assert _refused(change(jane, "Txn", moved_in, kind="transfer-out")) == [
        (
            "quantity",
            "contracts-above-held",
            msg.text("contracts-above-held", {"held": 2, "side": "long"}),
        )
    ]


def test_a_move_outs_count_is_checked_only_when_its_kind_count_or_day_changes(jane):
    """S3.9.1, S3.2: a move out is checked against what is held when its kind, count or day
    changes; an edit of its memo leaves it be, whatever has happened to what it moved."""
    from edits import change, remove
    from test_options import _moved, opt

    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    bought = opt(jane, brk, "buy-to-open", "2026-09-01", "1.00", contracts="2")
    assert bought.status_code == 200, bought.text
    held = {r["symbol"]: r["instrumentId"] for r in jane.get("/ui/api/positions").json()["open"]}
    put = held["MSFT 20NOV26 480 P"]
    out = saved(_moved(jane, brk, "2026-09-02", "transfer-out", put, "2"))
    buy = next(x for x in jane.get(f"/ui/api/transactions?account={brk}").json()["items"]
               if x["kind"] == "buy-to-open")  # fmt: skip
    assert remove(jane, "Txn", buy).status_code == 200  # what it moved is held no longer
    assert saved(change(jane, "Txn", out, memo="To the other broker"))["memo"] == (
        "To the other broker"
    )

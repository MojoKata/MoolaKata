"""A trade's lots and a sale's picks as the transactions API reads them (requirements S2.2,
S2.3, S7.9.3): a sale lists the lots picked for it and a gift of shares the lot it gave, each
in the order picked, and a trade's live lots come oldest first, then in the order made,
however the database returns the rows it isn't asked to order (SQLite's
reverse_unordered_selects)."""

import datetime as dt
from decimal import Decimal as D

import pytest
from conftest import make_user, sign_in
from edits import make, saved
from sqlalchemy import select, text
from test_accounts import new_account
from test_giving import donate, org
from test_taxpanels import lots_on, save_picks, trade

from moolakata import access, clock, ids
from moolakata import words as msg
from moolakata.ids import SYSTEM
from moolakata.store.entities.accounts import Account, Instrument, Lot, Transaction
from moolakata.ui import transactions as T

T0 = dt.datetime(2026, 10, 24, 15, 0, tzinfo=dt.UTC)


@pytest.fixture
def jane(server):
    clock.fix(T0)
    make_user(server, "jane")
    yield sign_in(server, "jane")
    clock.fix(None)


def in_both_orders(s, read):
    """What `read` gives with the rows the database isn't asked to order as stored, then
    turned round."""
    got = []
    try:
        for on in ("OFF", "ON"):
            s.execute(text(f"PRAGMA reverse_unordered_selects = {on}"))
            got.append(read())
    finally:
        s.execute(text("PRAGMA reverse_unordered_selects = OFF"))
    return got


def test_a_sale_and_a_gift_of_shares_list_their_lots_in_the_order_picked(server, jane):
    """S2.3: a sale's picks are listed in the order they were made (the later lot picked
    first here); a gift of shares from a lot (S7.9.3) lists the lot it gave, as a sale lists
    its picks (#863 item 2). A buy lists none."""
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    trade(jane, brk, "2024-01-05", "buy", "10", "100")
    trade(jane, brk, "2026-06-05", "buy", "10", "300")
    held = lots_on(jane, brk, "2026-09-01")
    first, second = held[("VTI", "2024-01-05")]["lotId"], held[("VTI", "2026-06-05")]["lotId"]
    # The later lot picked with the sale, the earlier one added after.
    sold = make(jane, "Txn", accountId=brk, date="2026-09-01", kind="sell", symbol="VTI",
                quantity="4", price="350", amount="1400.00",
                picks=[{"lotId": second, "quantity": "3"}])  # fmt: skip
    assert sold.status_code == 200, sold.text
    clock.fix(T0 + dt.timedelta(minutes=1))  # a pick's id is made from its moment
    saved(save_picks(jane, (sold.json()["id"], first, "1"))[0])
    food = org(jane, "Food Depository")
    donate(jane, date="2026-10-01", kind="securities", organizationId=food["id"],
           fromAccountId=brk, lotId=first, quantity="2", amount="700")  # fmt: skip
    me = jane.get("/ui/api/session").json()["user"]["id"]
    with server.db.read(user=me) as s:
        kinds = ("buy", "sell", "transfer-out")
        rows = list(s.scalars(select(Transaction).where(Transaction.accountId == brk,
                                                        Transaction.kind.in_(kinds))))  # fmt: skip
        got = in_both_orders(
            s,
            lambda: sorted(
                (t.kind, [(p.lotId, p.quantity) for p in t.picks])
                for t in T.shape(s, me, rows, {brk: access.OWNER})
            ),
        )
    picked = [
        ("buy", []),
        ("buy", []),
        ("sell", [(second, D(3)), (first, D(1))]),
        ("transfer-out", [(first, D(2))]),
    ]
    assert got == [picked, picked]


def test_a_trades_live_lots_come_oldest_first_then_in_the_order_made(server):
    """S2.2: a trade's lots (shares moved in carry one for each lot they came from) are read
    oldest first, and lots of one day in the order they were made (their ids)."""
    u = make_user(server, "ann").id
    with server.db.tx(unscoped="test: a trade's lots") as s:
        a = ids.new_id("Acct")
        s.add(Account(id=a, ownerId=u, name="Brokerage", type="brokerage"))
        inst = ids.new_id("Instr")
        s.add(Instrument(id=inst, symbol=f"VTI.{inst[-8:]}", instrumentClass="equity"))
        t = Transaction(createdById=SYSTEM,
                        id=ids.new_id("Txn"), accountId=a, date=dt.date(2026, 3, 2),
                        kind="transfer-in", amount=D(0), instrumentId=inst,
                        quantity=D(3))  # fmt: skip
        s.add(t)
        s.flush()
        earlier, later, oldest = (ids.new_id("Lot") for _ in range(3))
        for lot_id, day in ((earlier, dt.date(2025, 5, 1)), (later, dt.date(2025, 5, 1)),
                            (oldest, dt.date(2024, 1, 2))):  # fmt: skip
            s.add(Lot(id=lot_id, accountId=a, instrumentId=inst, acquiredOn=day,
                      quantity=D(1), transactionId=t.id, costBasis=D(100)))  # fmt: skip
            s.flush()
        got = [x.id for x in T._live_lots(s, t)]
    assert got == [oldest, earlier, later]


def test_the_lots_say_how_what_isnt_picked_goes_by_the_accounts_method(server, jane):
    """S2.3: a sale's lots say what its rest goes by: the account's method, first in for
    specific identification and for a listed share under average cost, and average cost for a
    fund's shares, which take no picks."""
    for method, symbol, want in (("fifo", "VTI", "fifo"), ("lifo", "VTI", "lifo"),
                                 ("hifo", "VTI", "hifo"),
                                 ("specific", "VTI", "first-in"), ("average", "VTI", "first-in"),
                                 ("average", "VFIAX", "average")):  # fmt: skip
        brk = new_account(jane, name=f"By {method} {symbol}", type="brokerage",
                          lotMethod=method)["id"]  # fmt: skip
        trade(jane, brk, "2025-01-05", "buy", "10", "100", symbol=symbol)
        [lot] = lots_on(jane, brk, "2026-09-01").values()
        assert lot["restBy"] == want, (method, symbol)


def test_a_funds_shares_sold_at_average_cost_take_no_picks(server, jane):
    """S2.3: under average cost a fund's shares are one pool: a sale naming a lot is refused,
    saying so, and nothing is saved."""
    brk = new_account(jane, name="Averaged", type="brokerage", lotMethod="average")["id"]
    trade(jane, brk, "2025-01-05", "buy", "10", "100", symbol="VFIAX")
    [lot] = lots_on(jane, brk, "2026-09-01").values()
    r = make(jane, "Txn", accountId=brk, date="2026-09-01", kind="sell", symbol="VFIAX",
             quantity="4", price="120", amount="480.00",
             picks=[{"lotId": lot["lotId"], "quantity": "4"}])  # fmt: skip
    assert r.status_code == 422, r.text
    assert [(e["code"], e["message"]) for e in r.json()["errors"]] == [
        ("lot-pick-unsupported", msg.text("lot-pick-unsupported"))
    ]
    items = jane.get("/ui/api/transactions", params={"account": brk}).json()["items"]
    assert [x["kind"] for x in items] == ["buy"]


def test_a_listed_share_in_an_average_cost_account_keeps_its_picks_the_rest_first_in(server, jane):
    """S2.3: average cost is for funds and coins: a share's sale picks its lots, and what
    isn't picked goes first in."""
    brk = new_account(jane, name="Averaged shares", type="brokerage", lotMethod="average")["id"]
    for day, price in (("2024-01-05", "100"), ("2025-01-05", "200"), ("2026-01-05", "300")):
        trade(jane, brk, day, "buy", "10", price, symbol="IBM")
    newest = lots_on(jane, brk, "2026-09-01")[("IBM", "2026-01-05")]["lotId"]
    r = make(jane, "Txn", accountId=brk, date="2026-09-01", kind="sell", symbol="IBM",
             quantity="15", price="250", amount="3750.00",
             picks=[{"lotId": newest, "quantity": "5"}])  # fmt: skip
    assert r.status_code == 200, r.text
    left = {k[1]: v["quantity"] for k, v in lots_on(jane, brk, "2026-09-02").items()}
    assert left == {"2025-01-05": "10.0", "2026-01-05": "5.0"}, "the oldest ten went"
    # The sale edited reads its lots by the method recorded on it.
    again = lots_on(jane, brk, "2026-09-01", r.json()["id"])
    assert {x["restBy"] for x in again.values()} == {"first-in"}

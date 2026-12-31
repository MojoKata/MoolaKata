"""Positions' rules one at a time (requirements S3.1, S3.9, S3.10): an open row's quantity, side
and realized gain; and an option trade's steps through buys, sales, contracts moved in and out,
and adjustments, with what it notes of them."""

import datetime as dt

import pytest
from conftest import make_user, sign_in
from edits import make, option_trade, remove, saved
from test_accounts import add, new_account
from test_adjusted import _split_msft
from test_positions import T0, _option, trade

from moolakata import clock


@pytest.fixture
def jane(server):
    clock.fix(T0)
    make_user(server, "jane")
    yield sign_in(server, "jane")
    clock.fix(None)


KEYS = ("symbol", "side", "contracts", "opened", "closed", "how", "premiumIn", "premiumOut",
        "pl", "capitalRequired", "adjustedFrom", "adjustedOn")  # fmt: skip


def _trades(c):
    rows = c.get("/ui/api/positions/option-trades").json()["items"]
    return sorted(tuple(r[k] for k in KEYS) for r in rows)


def _held(c):
    return {r["symbol"]: r["instrumentId"] for r in c.get("/ui/api/positions").json()["open"]}


def _instrument(c, acct, symbol):
    """An instrument's id from the account's transactions."""
    items = c.get("/ui/api/transactions", params={"account": acct}).json()["items"]
    return next(t["instrumentId"] for t in items if t.get("symbol") == symbol)


def _move(c, acct, day, kind, instrument_id, contracts="1"):
    """Contracts moved in or out as the transaction form records it (S2.2)."""
    add(c, acct, "0.00", day, kind=kind, instrumentId=instrument_id, quantity=contracts,
        fees="0")  # fmt: skip


def _adjust_to_msft1(c, day="2026-10-05"):
    """Every open MSFT contract adjusted to deliver 150 shares under the root MSFT1 (S3.10.2)."""
    [g] = c.get("/ui/api/options/adjustable").json()["items"]
    contracts = [
        {
            "instrumentId": cn["instrumentId"],
            "root": "MSFT1",
            "strike": str(cn["strike"]),
            "deliverable": [{"symbol": "MSFT", "shares": "150"}],
        }
        for cn in g["contracts"]
    ]
    r = c.post("/ui/api/options/adjust", json={"date": day, "contracts": contracts})
    assert r.status_code == 200, r.text


# ---- An open row (S3.1) ----


def test_an_open_rows_realized_gain_is_every_close_of_it_so_far(jane):
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    trade(jane, brk, "2026-01-05", "buy", "10", "100")
    trade(jane, brk, "2026-02-02", "sell", "2", "110")
    trade(jane, brk, "2026-03-02", "sell", "3", "130")
    [vti] = jane.get("/ui/api/positions").json()["open"]
    assert (vti["quantity"], vti["realized"]) == ("5.0", "110.00"), "20 and 90"


def test_a_fraction_of_a_share_held_is_long(jane):
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    trade(jane, brk, "2026-01-05", "buy", "0.5", "100")
    [vti] = jane.get("/ui/api/positions").json()["open"]
    assert (vti["side"], vti["quantity"], vti["averageCost"]) == ("long", "0.5", "100.0")


def test_a_contract_held_both_ways_at_once_is_no_row_and_the_rest_still_are(jane):
    """A put sold, adjusted onto a contract already held long as many times (S3.10.2), leaves a
    long and a short lot, none held in all: no row for it, whichever position comes after it."""
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    _option(jane, brk, "sell-to-open", "2026-09-01", "1.00")
    _option(jane, brk, "buy-to-open", "2026-09-02", "1.00", under="msft1")
    [old] = [i for s, i in _held(jane).items() if s == "MSFT 20NOV26 480 P"]
    r = jane.post("/ui/api/options/adjust", json={"date": "2026-10-05", "contracts": [
        {"instrumentId": old, "root": "MSFT1", "strike": "480",
         "deliverable": [{"symbol": "MSFT", "shares": "150"}]}]})  # fmt: skip
    assert r.status_code == 200, r.text
    trade(jane, brk, "2026-10-06", "buy", "10", "100")
    assert [r["symbol"] for r in jane.get("/ui/api/positions").json()["open"]] == ["VTI"]


# ---- An option trade's steps (S3.9.1) ----


def test_contracts_moved_in_open_a_long_trade_and_moved_out_end_it(jane):
    """S3.9.1, S2.2: contracts moved in open or add to a trade, long, with no premium paid, so
    a sale of every contract held closes it; contracts moved out take from it the same way.
    The trades agree with Positions, which holds none of them."""
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    _option(jane, brk, "buy-to-open", "2026-09-01", "1.00")
    _option(jane, brk, "buy-to-open", "2026-09-01", "1.00", right="call", strike="500")
    put, call = (_held(jane)[f"MSFT 20NOV26 {k}"] for k in ("480 P", "500 C"))
    _move(jane, brk, "2026-09-02", "transfer-in", put)
    _option(jane, brk, "sell-to-close", "2026-09-04", "2.00", contracts="2")
    _option(jane, brk, "sell-to-close", "2026-09-02", "1.00", right="call", strike="500")
    _move(jane, brk, "2026-09-03", "transfer-in", call)
    _move(jane, brk, "2026-09-05", "transfer-out", call)
    assert _trades(jane) == [
        ("MSFT 20NOV26 480 P", "long", "2.0", "2026-09-01", "2026-09-04", "sold", "399.35",
         "100.65", "298.70", "100.65", None, None),
        ("MSFT 20NOV26 500 C", "long", "1.0", "2026-09-01", "2026-09-02", "sold", "99.35",
         "100.65", "-1.30", "100.65", None, None),
        ("MSFT 20NOV26 500 C", "long", "1.0", "2026-09-03", "2026-09-05", "moved out",
         "0.00", "0.00", "0.00", "0.00", None, None),
    ]  # fmt: skip
    assert jane.get("/ui/api/positions").json()["open"] == []


def test_contracts_bought_or_sold_again_add_to_the_trade_and_its_premium(jane):
    """A second buy adds to a long trade and a second sale to a short one, each premium with
    it; a credit of a dollar is premium in."""
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    _option(jane, brk, "buy-to-open", "2026-09-01", "1.00")
    _option(jane, brk, "buy-to-open", "2026-09-02", "2.00")
    _option(jane, brk, "sell-to-close", "2026-09-03", "3.00", contracts="2")
    _option(jane, brk, "sell-to-open", "2026-09-01", "6.40", right="call", strike="500")
    _option(jane, brk, "sell-to-open", "2026-09-02", "5.00", right="call", strike="500")
    _option(jane, brk, "buy-to-close", "2026-09-03", "1.00", right="call", strike="500",
            contracts="2")  # fmt: skip
    r = option_trade(jane, brk, "2026-09-01", "sell-to-open", "msft", "put", "300",
                     "2026-11-20", "1", "0.01", "0")  # fmt: skip
    assert r.status_code == 200, r.text
    assert _trades(jane) == [
        ("MSFT 20NOV26 300 P", "short", "1.0", "2026-09-01", None, None, "1.00", "0.00",
         None, "30000.00", None, None),
        ("MSFT 20NOV26 480 P", "long", "2.0", "2026-09-01", "2026-09-03", "sold", "599.35",
         "301.30", "298.05", "301.30", None, None),
        ("MSFT 20NOV26 500 C", "short", "2.0", "2026-09-01", "2026-09-03", "bought back",
         "1138.70", "200.65", "938.05", "100000.00", None, None),
    ]  # fmt: skip


def _refused(r):
    assert r.status_code == 422, r.text
    return [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]]


@pytest.mark.parametrize(
    ("opened", "kind", "words"),
    [
        (
            "sell-to-open",
            "buy-to-open",
            "Not this way: this account is short 2 of these. Record Buy to Close.",
        ),
        (
            "buy-to-open",
            "sell-to-open",
            "Not this way: this account is long 2 of these. Record Sell to Close.",
        ),
    ],
)
def test_a_trade_to_open_against_the_contract_held_the_other_way_is_refused(
    jane, opened, kind, words
):
    """S3.2: a contract is held one way at a time: a buy to open while the account is short it,
    or a sale to open while long, is refused at its action, saying which close to record; the
    day after the account holds none of it, it opens."""
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    _option(jane, brk, opened, "2026-09-01", "1.00", contracts="2")
    r = option_trade(jane, brk, "2026-09-02", kind, "msft", "put", "480", "2026-11-20", "1",
                     "1.00", "0")  # fmt: skip
    assert _refused(r) == [("kind", "held-other-way", words)]
    close = "buy-to-close" if opened == "sell-to-open" else "sell-to-close"
    # Each typed after the one before, as the lots take a day's trades.
    clock.fix(T0 + dt.timedelta(hours=1))
    _option(jane, brk, close, "2026-09-02", "1.00", contracts="2")
    clock.fix(T0 + dt.timedelta(hours=2))
    r = option_trade(jane, brk, "2026-09-02", kind, "msft", "put", "480", "2026-11-20", "1",
                     "1.00", "0")  # fmt: skip
    assert r.status_code == 200, r.text
    # Another contract on the same stock is its own.
    _option(jane, brk, opened, "2026-09-03", "1.00", strike="500")
    [row] = [x for x in _trades(jane) if x[0] == "MSFT 20NOV26 480 P" and x[4] is None]
    assert row[1:4] == ("long" if kind == "buy-to-open" else "short", "1.0", "2026-09-02")


def test_a_trade_recorded_late_that_leaves_a_later_open_against_it_is_refused(jane):
    """S3.2: a sale to open recorded on a day before a buy to open of the same contract would
    leave that buy opening against it: refused, naming the buy's day; once the buy is sold,
    a sale to open after it opens."""
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    _option(jane, brk, "buy-to-open", "2026-09-05", "1.00")
    _option(jane, brk, "sell-to-close", "2026-09-06", "2.00")
    r = option_trade(jane, brk, "2026-09-01", "sell-to-open", "msft", "put", "480",
                     "2026-11-20", "2", "3.00", "0")  # fmt: skip
    assert _refused(r) == [("kind", "held-not-enough",
                            "Not enough held: this would leave the account short when it buys "
                            "these to open on "
                            "Sep 5, 2026.")]  # fmt: skip
    _option(jane, brk, "sell-to-open", "2026-09-07", "3.00")
    assert [x[1:6] for x in _trades(jane)] == [
        ("long", "1.0", "2026-09-05", "2026-09-06", "sold"),
        ("short", "1.0", "2026-09-07", None, None),
    ]


def test_a_move_in_that_leaves_a_later_open_against_it_is_refused(jane):
    """S3.2, S3.9.1: contracts moved in on a day before a sale to open would leave it opening
    against them: refused at the count moved."""
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    _option(jane, brk, "sell-to-open", "2026-09-05", "1.00")
    put = _held(jane)["MSFT 20NOV26 480 P"]
    r = make(jane, "Txn", accountId=brk, date="2026-09-02", amount="0.00", kind="transfer-in",
             instrumentId=put, quantity="1", fees="0")  # fmt: skip
    assert _refused(r) == [("quantity", "held-not-enough",
                            "Not enough held: this would leave the account long when it sells "
                            "these to open on "
                            "Sep 5, 2026.")]  # fmt: skip


def test_a_delete_that_leaves_a_later_open_against_the_contract_is_refused(jane):
    """S3.2: a contract is held one way at a time, a delete as much as a save: deleting the
    sale that closed a long put would leave a later sale to open meeting it, so it is refused,
    naming that sale; deleting the sale to open first, then the close, is accepted."""
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    _option(jane, brk, "buy-to-open", "2026-09-01", "1.00")
    close = saved(option_trade(jane, brk, "2026-09-02", "sell-to-close", "msft", "put", "480",
                               "2026-11-20", "1", "2.00", "0"))  # fmt: skip
    later = saved(option_trade(jane, brk, "2026-09-03", "sell-to-open", "msft", "put", "480",
                               "2026-11-20", "1", "3.00", "0"))  # fmt: skip
    r = remove(jane, "Txn", close)
    assert _refused(r) == [(None, "held-not-enough",
                            "Not enough held: this would leave the account long when it sells "
                            "these to open on "
                            "Sep 3, 2026.")]  # fmt: skip
    assert remove(jane, "Txn", later).status_code == 200
    close = jane.get(f"/ui/api/transactions/{close['id']}").json()
    assert remove(jane, "Txn", close).status_code == 200
    [row] = _trades(jane)
    assert row[1:5] == ("long", "1.0", "2026-09-01", None)


# ---- Through an adjustment (S3.10.4) ----


def test_an_adjusted_contract_takes_the_side_its_trades_left_so_its_close_ends_the_trade(jane):
    """S3.10.4: the adjusted contract is held on the side every trade of the old one left it,
    a buy back, a second buy, contracts moved in and out each counted, so closing the adjusted
    contracts ends the trade."""
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    sides = {
        # strike, right: each trade's action and contracts, and the side they leave
        ("480", "put"): ([("sell-to-open", "2"), ("buy-to-close", "2"), ("buy-to-open", "1")],
                         "sell-to-close"),
        ("500", "call"): ([("buy-to-open", "2"), ("buy-to-open", "1"), ("sell-to-close", "1")],
                          "sell-to-close"),
        ("300", "put"): ([("sell-to-open", "2"), ("buy-to-close", "1")], "buy-to-close"),
        ("520", "call"): ([("buy-to-open", "2"), ("sell-to-close", "2"), ("sell-to-open", "1")],
                          "buy-to-close"),
    }  # fmt: skip
    for (strike, right), (steps, _) in sides.items():
        for i, (action, contracts) in enumerate(steps):
            _option(jane, brk, action, f"2026-09-0{i + 1}", "1.00", right=right, strike=strike,
                    contracts=contracts)  # fmt: skip
    # Moved in and out: a put moved in is long; a call bought, moved out and sold is short.
    _option(jane, brk, "buy-to-open", "2026-09-01", "1.00", right="call", strike="540",
            contracts="2")  # fmt: skip
    _option(jane, brk, "buy-to-open", "2026-09-01", "1.00", strike="320")
    _option(jane, brk, "sell-to-close", "2026-09-02", "1.00", strike="320")
    held = _held(jane)
    _move(jane, brk, "2026-09-03", "transfer-out", held["MSFT 20NOV26 540 C"], "2")
    _option(jane, brk, "sell-to-open", "2026-09-04", "1.00", right="call", strike="540")
    _move(jane, brk, "2026-09-03", "transfer-in", _instrument(jane, brk, "MSFT 20NOV26 320 P"))
    sides[("540", "call")] = ([], "buy-to-close")
    sides[("320", "put")] = ([], "sell-to-close")
    _split_msft(jane, brk)
    for (strike, right), (_, close) in sides.items():
        new = f"{int(strike) // 2}"
        contracts = jane.get("/ui/api/positions").json()["open"]
        [row] = [r for r in contracts if r["symbol"] == f"MSFT 20NOV26 {new} {right[0].upper()}"]
        _option(jane, brk, close, "2026-10-10", "1.00", right=right, strike=new,
                contracts=str(abs(int(float(str(row["quantity"]))))))  # fmt: skip
    got = [(r[0], r[1], r[4], r[5]) for r in _trades(jane) if r[10] is not None]
    assert got == [
        ("MSFT 20NOV26 150 P", "short", "2026-10-10", "bought back"),
        ("MSFT 20NOV26 160 P", "long", "2026-10-10", "sold"),
        ("MSFT 20NOV26 240 P", "long", "2026-10-10", "sold"),
        ("MSFT 20NOV26 250 C", "long", "2026-10-10", "sold"),
        ("MSFT 20NOV26 260 C", "short", "2026-10-10", "bought back"),
        ("MSFT 20NOV26 270 C", "short", "2026-10-10", "bought back"),
    ]
    assert jane.get("/ui/api/positions", params={"kind": "options"}).json()["open"] == []


def test_a_trade_on_the_old_contract_the_day_it_is_adjusted_comes_before_the_adjustment(jane):
    """S3.10.4: the lots take every trade of the adjustment's day before it, so the adjusted
    contract's side counts them: a put sold, then on the day bought back and two bought, is
    adjusted long, and selling the adjusted ones ends the trade. One typed after the
    adjustment is taken before it too: a buy to open then meets the put still short."""
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    _option(jane, brk, "sell-to-open", "2026-09-01", "1.00")
    _option(jane, brk, "buy-to-close", "2026-10-05", "1.00")
    clock.fix(T0 + dt.timedelta(hours=1))
    _option(jane, brk, "buy-to-open", "2026-10-05", "1.00", contracts="2")
    clock.fix(T0 + dt.timedelta(hours=2))
    _adjust_to_msft1(jane)
    [row] = jane.get("/ui/api/positions", params={"kind": "options"}).json()["open"]
    assert (row["symbol"], row["side"], row["quantity"]) == ("MSFT1 20NOV26 480 P", "long", "2.0")
    _option(jane, brk, "sell-to-close", "2026-10-06", "1.00", under="msft1", contracts="2")
    [got] = [r for r in _trades(jane) if r[0] == "MSFT1 20NOV26 480 P"]
    assert got[:6] == ("MSFT1 20NOV26 480 P", "long", "2.0", "2026-10-05", "2026-10-06", "sold")
    other = new_account(jane, name="Other", type="brokerage")["id"]
    _option(jane, other, "sell-to-open", "2026-09-01", "1.00")
    _adjust_to_msft1(jane)
    clock.fix(T0 + dt.timedelta(hours=3))
    r = option_trade(jane, other, "2026-10-05", "buy-to-open", "msft", "put", "480",
                     "2026-11-20", "2", "1.00", "0")  # fmt: skip
    assert _refused(r) == [("kind", "held-other-way",
                            "Not this way: this account is short 1 of these. Record Buy to "
                            "Close.")]  # fmt: skip


def test_a_contract_adjusted_twice_is_one_trade_through_both(jane):
    """S3.10.4: a trade runs through every adjustment of its contract, each the next one's
    start, noting the contract it opened on and the latest adjustment's day."""
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    _option(jane, brk, "sell-to-open", "2026-09-01", "6.40")
    _split_msft(jane, brk, "2026-10-01")
    _split_msft(jane, brk, "2026-10-05")
    _option(jane, brk, "buy-to-close", "2026-10-10", "1.00", strike="120", contracts="4")
    assert _trades(jane) == [
        ("MSFT 20NOV26 120 P", "short", "4.0", "2026-09-01", "2026-10-10", "bought back",
         "639.35", "400.65", "238.70", "48000.00", "MSFT 20NOV26 480 P", "2026-10-05"),
    ]  # fmt: skip


def test_a_trade_that_ends_on_the_contract_it_opened_on_notes_no_adjustment(jane):
    """S3.10.4: the contract it opened on and the day it was adjusted come together, for a
    trade that ends on another contract: one ending on its own notes neither."""
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    _option(jane, brk, "sell-to-open", "2026-09-01", "1.00")
    _split_msft(jane, brk, "2026-10-01")
    _option(jane, brk, "sell-to-open", "2026-10-06", "1.00")
    _option(jane, brk, "buy-to-close", "2026-10-07", "1.00", strike="240", contracts="2")
    _option(jane, brk, "buy-to-close", "2026-10-08", "1.00")
    [got] = _trades(jane)
    assert got[:6] + got[10:] == (
        "MSFT 20NOV26 480 P", "short", "1.0", "2026-09-01", "2026-10-08", "bought back", None,
        None)  # fmt: skip


def test_a_trade_ends_at_an_adjustment_onto_a_contract_held_the_other_way(jane):
    """S3.10.4: a put sold, adjusted onto a contract already held long as many times, leaves
    none held: the trade ends there, adjusted."""
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    _option(jane, brk, "sell-to-open", "2026-09-01", "6.40")
    r = option_trade(jane, brk, "2026-09-02", "buy-to-open", "msft1", "put", "480",
                     "2026-11-20", "1", "2.00", "0")  # fmt: skip
    assert r.status_code == 200, r.text
    groups = jane.get("/ui/api/options/adjustable").json()["items"]
    [old] = [cn for g in groups for cn in g["contracts"] if cn["symbol"] == "MSFT 20NOV26 480 P"]
    r = jane.post("/ui/api/options/adjust", json={"date": "2026-10-05", "contracts": [
        {"instrumentId": old["instrumentId"], "root": "MSFT1", "strike": "480",
         "deliverable": [{"symbol": "MSFT", "shares": "150"}]}]})  # fmt: skip
    assert r.status_code == 200, r.text
    assert _trades(jane) == [
        ("MSFT1 20NOV26 480 P", "short", "1.0", "2026-09-01", "2026-10-05", "adjusted",
         "639.35", "200.00", "439.35", "48000.00", "MSFT 20NOV26 480 P", "2026-10-05"),
    ]  # fmt: skip


def test_two_contracts_adjusted_onto_one_are_one_trade(jane):
    """S3.10.4: a 480 put sold and a 500 put sold, both adjusted onto the same contract, hold
    it together: one trade through both, with both premiums."""
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    _option(jane, brk, "sell-to-open", "2026-09-01", "6.40")
    _option(jane, brk, "sell-to-open", "2026-09-02", "3.00", strike="500")
    [g] = jane.get("/ui/api/options/adjustable").json()["items"]
    onto = {"root": "MSFT1", "strike": "480", "deliverable": [{"symbol": "MSFT", "shares": "150"}]}
    both = [{"instrumentId": cn["instrumentId"], **onto} for cn in g["contracts"]]
    r = jane.post("/ui/api/options/adjust", json={"date": "2026-10-05", "contracts": both})
    assert r.status_code == 200, r.text
    [got] = _trades(jane)
    assert got[:8] == ("MSFT1 20NOV26 480 P", "short", "2.0", "2026-09-01", None, None,
                       "938.70", "0.00")  # fmt: skip
    _option(jane, brk, "buy-to-close", "2026-10-06", "1.00", contracts="2", under="msft1")
    [got] = _trades(jane)
    assert got[4:6] == ("2026-10-06", "bought back")


def test_a_close_dated_before_its_open_is_refused(jane):
    """S3.2: a trade to close takes what the account held at the end of its own day: on the
    day before the contract was opened it held none."""
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    _option(jane, brk, "sell-to-open", "2026-09-05", "6.40")
    r = option_trade(jane, brk, "2026-09-04", "buy-to-close", "msft", "put", "480",
                     "2026-11-20", "1", "1.00", "0")  # fmt: skip
    assert r.status_code == 422, r.text
    assert r.json()["errors"][0]["code"] == "nothing-to-close"
    r = option_trade(jane, brk, "2026-09-05", "buy-to-close", "msft", "put", "480",
                     "2026-11-20", "1", "1.00", "0")  # fmt: skip
    assert r.status_code == 200, r.text


@pytest.mark.parametrize(
    "path, params",
    [
        ("/ui/api/positions", {"kind": "bonds"}),
        ("/ui/api/positions", {"kind": ""}),
        ("/ui/api/positions/gains", {"by": "week"}),
        ("/ui/api/positions/gains", {"by": ""}),
        ("/ui/api/positions/gains", {"year": "0"}),
    ],
)
def test_a_kind_grouping_or_year_not_offered_is_refused(jane, path, params):
    """R3.11: a kind of position or a grouping the screen doesn't offer, a blank, or a year of
    0 is refused, not read as all or as the default."""
    assert jane.get(path, params=params).status_code == 422


# ---- Several changes in one save (S13.8.11): each checked, not only the first ----


def _trade_op(acct, day, kind, strike="480", contracts="1"):
    """An option trade as one op of a save, as its dialog's draft records it (S3.2)."""
    from decimal import Decimal

    from edits import _op

    from moolakata import options

    amount = options.cash(kind, Decimal(contracts), Decimal("1.00"), Decimal(0), 100)
    return _op("Txn", {"accountId": acct, "date": day, "kind": kind, "symbol": "msft",
                       "right": "put", "strike": strike, "expiry": "2026-11-20",
                       "quantity": contracts, "price": "1.00", "fees": "0",
                       "amount": str(amount)})  # fmt: skip


def _save(c, *ops):
    return c.post("/ui/api/save", json={"ops": list(ops)})


def test_each_trade_of_a_save_is_held_one_way_not_only_the_first(jane):
    """S3.2, S13.8.11: a save of two trades to open checks each: the 500 put opens, and the
    480 put, bought while the account is short it, is refused at its action."""
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    _option(jane, brk, "sell-to-open", "2026-09-01", "1.00")
    second = _trade_op(brk, "2026-09-02", "buy-to-open")
    r = _save(jane, _trade_op(brk, "2026-09-02", "buy-to-open", strike="500"), second)
    assert _refused(r) == [
        (
            "kind",
            "held-other-way",
            "Not this way: this account is short 1 of these. Record Buy to Close.",
        )
    ]
    assert r.json()["errors"][0]["id"] == second["id"]


def test_a_trade_meeting_a_conflict_it_didnt_make_is_not_refused_for_it(jane, server):
    """S3.2: a trade is refused for a contract held the other way that it makes, never for one
    already there (a row made by hand: a buy to open while short): a trade on another contract
    opens beside it."""
    from sqlalchemy import select

    from moolakata.store.entities.accounts import Transaction

    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    _option(jane, brk, "sell-to-open", "2026-09-01", "1.00")
    _option(jane, brk, "buy-to-close", "2026-09-02", "1.00")
    with server.db.tx(unscoped="test: a buy to open while short, as no save makes it") as s:
        s.scalars(
            select(Transaction).where(Transaction.kind == "buy-to-close")
        ).one().kind = "buy-to-open"
    r = option_trade(jane, brk, "2026-09-03", "buy-to-open", "msft", "put", "500",
                     "2026-11-20", "1", "1.00", "0")  # fmt: skip
    assert r.status_code == 200, r.text


def test_each_move_out_of_a_save_is_held_to_what_the_account_holds(jane):
    """S3.9.1, S13.8.11: a save moving out two contracts checks each against what the account
    holds: the 500 put's one moves, the 480 put's two, of one held, are refused."""
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    for strike in ("480", "500"):
        _option(jane, brk, "buy-to-open", "2026-09-01", "1.00", strike=strike)
    held = _held(jane)

    def out(symbol, contracts):
        from edits import _op

        return _op("Txn", {"accountId": brk, "date": "2026-09-02", "amount": "0.00",
                           "kind": "transfer-out", "instrumentId": held[symbol],
                           "quantity": contracts, "fees": "0"})  # fmt: skip

    r = _save(jane, out("MSFT 20NOV26 500 P", "1"), out("MSFT 20NOV26 480 P", "2"))
    assert _refused(r) == [
        ("quantity", "more-than-held", "Too many: the account holds 1 long contracts of it.")
    ]


def test_deletes_in_two_accounts_are_each_kept_one_way(jane):
    """S3.2, S13.8.11: a save deleting in two accounts checks each: deleting the close that
    let a later sale to open meet nothing is refused, though the other account's delete is
    harmless."""

    one = new_account(jane, name="One", type="brokerage")["id"]
    two = new_account(jane, name="Two", type="brokerage")["id"]
    harmless = saved(option_trade(jane, one, "2026-09-01", "buy-to-open", "msft", "put", "480",
                                  "2026-11-20", "1", "1.00", "0"))  # fmt: skip
    _option(jane, two, "buy-to-open", "2026-09-01", "1.00")
    close = saved(option_trade(jane, two, "2026-09-02", "sell-to-close", "msft", "put", "480",
                               "2026-11-20", "1", "2.00", "0"))  # fmt: skip
    _option(jane, two, "sell-to-open", "2026-09-03", "3.00")
    ops = [{"op": "delete", "entity": "Txn", "id": x["id"], "version": x["version"]}
           for x in (harmless, close)]  # fmt: skip
    r = _save(jane, *ops)
    assert _refused(r) == [(None, "held-not-enough",
                            "Not enough held: this would leave the account long when it sells "
                            "these to open on "
                            "Sep 3, 2026.")]  # fmt: skip


def test_an_adjusted_contract_takes_the_side_every_kind_of_step_left_its_old_one(jane):
    """S3.10.4, S3.9.1: the side an adjusted contract is held on counts every trade and move
    of the old one up to the adjustment's day, that day's too, and no other contract's: a put
    bought, sold, moved in, sold, sold short, then on the day bought back, bought twice and
    one sold, is long 1; another bought back, bought, sold, bought, moved out and sold short
    is short 1. So more opened on each adjusted contract adds to its trade, and closing them
    all ends it."""
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    # Cash first, so the ledger's first row names no contract.
    add(jane, brk, "100000.00", "2026-08-31", kind="deposit")
    long_steps = [("2026-09-01", "buy-to-open", "1"), ("2026-09-02", "sell-to-close", "1"),
                  ("2026-09-03", "transfer-in", "1"), ("2026-09-04", "sell-to-close", "1"),
                  ("2026-09-05", "sell-to-open", "1"), ("2026-10-01", "buy-to-close", "1"),
                  ("2026-10-01", "buy-to-open", "1"), ("2026-10-01", "buy-to-open", "1"),
                  ("2026-10-01", "sell-to-close", "1")]  # fmt: skip
    short_steps = [("2026-09-01", "sell-to-open", "1"), ("2026-09-02", "buy-to-close", "1"),
                   ("2026-09-03", "buy-to-open", "2"), ("2026-09-04", "sell-to-close", "2"),
                   ("2026-09-05", "buy-to-open", "2"), ("2026-09-06", "transfer-out", "2"),
                   ("2026-09-07", "sell-to-open", "1")]  # fmt: skip
    typed = 0
    for strike, steps in (("480", long_steps), ("500", short_steps)):
        for day, kind, contracts in steps:
            typed += 1  # each typed after the one before, as the lots take a day's trades
            clock.fix(T0 + dt.timedelta(minutes=typed))
            if kind.startswith("transfer"):
                put = _instrument(jane, brk, f"MSFT 20NOV26 {strike} P")
                _move(jane, brk, day, kind, put, contracts)
            else:
                _option(jane, brk, kind, day, "1.00", strike=strike, contracts=contracts)
    clock.fix(T0 + dt.timedelta(hours=1))
    _split_msft(jane, brk)
    clock.fix(T0 + dt.timedelta(hours=2))
    _option(jane, brk, "buy-to-open", "2026-10-02", "1.00", strike="240")
    _option(jane, brk, "sell-to-open", "2026-10-02", "1.00", strike="250")
    _option(jane, brk, "sell-to-close", "2026-10-03", "1.00", strike="240", contracts="3")
    _option(jane, brk, "buy-to-close", "2026-10-03", "1.00", strike="250", contracts="3")
    adjusted = [r[:6] for r in _trades(jane) if r[10] is not None]
    assert adjusted == [
        ("MSFT 20NOV26 240 P", "long", "3.0", "2026-10-01", "2026-10-03", "sold"),
        ("MSFT 20NOV26 250 P", "short", "3.0", "2026-09-07", "2026-10-03", "bought back"),
    ]


def _browser_ids(prefix: str, n: int) -> list[str]:
    """`n` ids made by the app's own `idMaker` (web/ui/app/draft.js), all in the millisecond
    the server's clock reads now, in the order made: run by the pinned Deno, as the app's unit
    tests run it."""
    import json
    import subprocess

    from moolakata import clock, paths

    # The web folder from the project's root finder, never a count of folders above this file:
    # a mutation run copies the tests a folder deeper (docs/mutation-testing.md).
    web = paths.WEB
    deno = next(web.glob(".tools/deno-*/deno"))
    ms = int(clock.now().timestamp() * 1000)
    code = (
        "import { idMaker } from './app/draft.js';"
        f"const make = idMaker({{ now: () => {ms} }});"
        f"console.log(JSON.stringify(Array.from({{ length: {n} }}, () => make('{prefix}'))));"
    )
    run = [str(deno), "eval", "--config", "deno.json", "--import-map", "tests/import_map.json"]
    out = subprocess.run([*run, code], cwd=web / "ui", capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_trades_saved_together_on_one_day_are_taken_in_the_order_made(jane):
    """S3.2, S13.8.11, schema.md §9 (owner, Dec 12): one save buying a put to open and selling
    it to close the same day is one trade, opened and sold that day. Rows alike in day and time
    (one save, one instant) are taken by their ids, which the browser makes in one millisecond
    in the order made (the id's 12-bit counter): the app's own id maker gives them here."""
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    first, second = _browser_ids("Txn", 2)
    buy, sell = (_trade_op(brk, "2026-09-02", k) for k in ("buy-to-open", "sell-to-close"))
    buy["id"], sell["id"] = first, second
    r = _save(jane, buy, sell)
    assert r.status_code == 200, r.text
    assert [x[:6] for x in _trades(jane)] == [
        ("MSFT 20NOV26 480 P", "long", "1.0", "2026-09-02", "2026-09-02", "sold")
    ]

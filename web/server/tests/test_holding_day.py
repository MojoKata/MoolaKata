"""A holding's Day, a portfolio's lots and a holding's trades (requirements S5.2.3): Day is the
change on the price's own day against the close or typed price before it, at most a week
older; a portfolio's holding opens to its lots across its accounts; a holding's chart marks
the buys and sells of the accounts in view."""

import datetime as dt
from decimal import Decimal as D

import pytest
from conftest import make_user, sign_in
from edits import create, saved
from test_accounts import add, new_account
from test_watchlist import closes

from moolakata import clock
from moolakata.prices import refresh as pricing
from moolakata.store.repos import ledger as repo

# A Wednesday: the last close Monday's, Tuesday's not stored.
NOW = dt.datetime(2026, 11, 18, 23, 0, tzinfo=dt.UTC)


@pytest.fixture
def fixed():
    pricing.install()  # stored closes value holdings, as the server's start installs them
    clock.fix(NOW)
    yield
    clock.fix(None)


def by_symbol(rows) -> dict[str, dict]:
    return {h["symbol"]: h for h in rows}


def test_day_is_the_change_against_the_price_before_it_at_most_a_week_older(server, fixed):
    make_user(server, "jane")
    c = sign_in(server, "jane")
    # Friday to Monday, a weekend between: a day's move.
    closes(
        server, "DAYA", "equity", [(dt.date(2026, 11, 13), "100"), (dt.date(2026, 11, 16), "105")]
    )
    # Fifteen days between its last two: a gap, not a day.
    closes(server, "GAPB", "equity", [(dt.date(2026, 11, 1), "50"), (dt.date(2026, 11, 16), "60")])
    with server.db.tx(unscoped="test") as s:
        repo.instrument(s, "MMKT", "A money-market fund", "money-market")
    a = new_account(c, name="Brokerage", type="brokerage")
    add(c, a["id"], "10000.00", "2026-10-01", kind="deposit")
    for sym in ("DAYA", "GAPB", "MMKT", "TRDC"):
        add(c, a["id"], "-100.00", "2026-10-02", kind="buy", symbol=sym, quantity="2", price="50")
    got = by_symbol(c.get(f"/ui/api/accounts/{a['id']}/holdings").json()["holdings"])
    assert got["DAYA"]["day"] == D("5.00") and got["DAYA"]["priceAsOf"] == "2026-11-16"
    assert got["GAPB"]["day"] is None
    assert got["MMKT"]["day"] == D("0.00")
    # Valued from its own trade: nothing the day before to compare.
    assert got["TRDC"]["priceSource"] == "trade" and got["TRDC"]["day"] is None
    # A typed price the day after the close: its change is against that close.
    daya = got["DAYA"]["instrumentId"]
    saved(create(c, "TyPrc", instrumentId=daya, date="2026-11-17", close="115.50"))
    got = by_symbol(c.get(f"/ui/api/accounts/{a['id']}/holdings").json()["holdings"])
    assert got["DAYA"]["priceSource"] == "manual" and got["DAYA"]["day"] == D("10.00")
    # The same in a portfolio's holdings.
    every = by_symbol(c.get("/ui/api/portfolios/all/holdings").json()["holdings"])
    assert {k: every[k]["day"] for k in ("DAYA", "GAPB", "MMKT", "TRDC")} == {
        "DAYA": D("10.00"),
        "GAPB": None,
        "MMKT": D("0.00"),
        "TRDC": None,
    }


def test_a_portfolios_holding_opens_to_its_lots_in_each_account(server, fixed):
    make_user(server, "jane")
    c = sign_in(server, "jane")
    one = new_account(c, name="One", type="brokerage")
    two = new_account(c, name="Two", type="brokerage", mask="2222")
    for a in (one, two):
        add(c, a["id"], "1000.00", "2026-01-02", kind="deposit")
    add(c, two["id"], "-100.00", "2026-02-02", kind="buy", symbol="LOTS", quantity="1", price="100")
    add(c, one["id"], "-200.00", "2026-02-02", kind="buy", symbol="LOTS", quantity="2", price="100")
    add(c, one["id"], "-300.00", "2026-01-05", kind="buy", symbol="LOTS", quantity="3", price="100")
    [h] = c.get("/ui/api/portfolios/all/holdings").json()["holdings"]
    assert [(x["acquiredOn"], x["quantity"], x["account"]) for x in h["lots"]] == [
        ("2026-01-05", "3.0", "One"),
        ("2026-02-02", "2.0", "One"),
        ("2026-02-02", "1.0", "Two"),
    ]
    assert {x["accountId"] for x in h["lots"]} == {one["id"], two["id"]}
    assert h["lots"][0]["basis"] == "300.00" and h["lots"][0]["longTerm"] is False


def test_a_holdings_chart_marks_the_buys_and_sells_of_the_accounts_in_view(server, fixed):
    make_user(server, "jane")
    make_user(server, "john")
    c, john = sign_in(server, "jane"), sign_in(server, "john")
    one = new_account(c, name="One", type="brokerage")
    two = new_account(c, name="Two", type="brokerage", mask="2222")
    for a in (one, two):
        add(c, a["id"], "1000.00", "2026-01-02", kind="deposit")
    add(c, one["id"], "-300.00", "2026-01-05", kind="buy", symbol="MRKS", quantity="3", price="100")
    add(c, two["id"], "-100.00", "2026-02-02", kind="buy", symbol="MRKS", quantity="1", price="100")
    add(c, one["id"], "240.00", "2026-03-02", kind="sell", symbol="MRKS", quantity="2", price="120")
    # Not a trade: none marked.
    add(c, one["id"], "5.00", "2026-03-10", kind="dividend", symbol="MRKS")
    [h] = c.get(f"/ui/api/accounts/{one['id']}/holdings").json()["holdings"]
    iid = h["instrumentId"]
    r = c.get(f"/ui/api/accounts/{one['id']}/holdings/{iid}/trades")
    assert r.status_code == 200, r.text
    assert [
        (x["date"], x["side"], x["quantity"], x["price"], x["account"]) for x in r.json()["items"]
    ] == [
        ("2026-01-05", "buy", D(3), D(100), "One"),
        ("2026-03-02", "sell", D(2), D(120), "One"),
    ]
    marks = c.get(f"/ui/api/portfolios/all/holdings/{iid}/trades").json()["items"]
    assert [(x["date"], x["account"]) for x in marks] == [
        ("2026-01-05", "One"),
        ("2026-02-02", "Two"),
        ("2026-03-02", "One"),
    ]
    # Nobody else's.
    assert john.get(f"/ui/api/accounts/{one['id']}/holdings/{iid}/trades").status_code == 404
    assert john.get(f"/ui/api/portfolios/all/holdings/{iid}/trades").json()["items"] == []


def test_day_reads_the_close_before_a_typed_price_on_the_same_day_as_the_close(server, fixed):
    """A typed price on a close's day wins that day (S4.10): its change is against the close
    of the day before, not the close it stands over."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    closes(server, "SAME", "equity", [(dt.date(2026, 11, 13), "80"), (dt.date(2026, 11, 16), "90")])
    a = new_account(c, name="Brokerage", type="brokerage")
    add(c, a["id"], "1000.00", "2026-10-01", kind="deposit")
    add(c, a["id"], "-100.00", "2026-10-02", kind="buy", symbol="SAME", quantity="2", price="50")
    [h] = c.get(f"/ui/api/accounts/{a['id']}/holdings").json()["holdings"]
    saved(create(c, "TyPrc", instrumentId=h["instrumentId"], date="2026-11-16", close="88"))
    [h] = c.get(f"/ui/api/accounts/{a['id']}/holdings").json()["holdings"]
    assert h["priceSource"] == "manual" and D(h["price"]) == D("88")
    assert h["day"] == D("10.00")

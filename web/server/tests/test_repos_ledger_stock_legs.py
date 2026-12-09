"""The stock trade a broker's file reports with an assignment or exercise (requirements S3.2.2):
the one its RELFITID names, when that is a stock trade, or else a buy or sell of the underlying
that day, of the contracts' shares, on the side the option's end makes; each trade goes with
one end alone, and an end with none has none."""

import datetime as dt
from decimal import Decimal as D

from moolakata.importers.parsed import Row
from moolakata.options import contract
from moolakata.store.repos import ledger

DAY = dt.date(2026, 10, 1)
EXPIRY = dt.date(2026, 12, 18)
CALL = "AAPL261218C00250000"
PUT = "AAPL261218P00250000"


def _trade(kind, fit, day=DAY, shares=100):
    sign = -1 if kind == "buy" else 1
    return Row(day, kind, D(250) * shares * sign, fitId=fit, security="AAPL",
               quantity=D(shares), price=D(250))  # fmt: skip


def _end(kind, fit, security, rel=None, contracts=1):
    return Row(DAY, kind, D(0), fitId=fit, security=security, quantity=D(contracts),
               relFitId=rel)  # fmt: skip


def test_an_options_end_takes_the_stock_trade_it_names_else_one_of_its_shares_that_day(unscoped):
    """S3.2.2: a RELFITID naming the dividend takes nothing by name; the trades of that day
    go one to each end, never a later day's or one already taken; an end finding none has
    none."""
    s, _ = unscoped
    call, _ = contract(s, "AAPL", "call", D(250), EXPIRY)
    put, _ = contract(s, "AAPL", "put", D(250), EXPIRY)
    aapl = ledger.instrument(s, "AAPL", None, "equity")
    instruments = {"AAPL": aapl, CALL: call, PUT: put}
    rows = [
        _trade("buy", "LATER", day=DAY + dt.timedelta(days=1)),  # another day: no one's
        _trade("buy", "B1"),
        _trade("buy", "B2"),
        _trade("sell", "S1", day=DAY - dt.timedelta(days=3)),  # named: its day doesn't matter
        _trade("buy", "B3", shares=200),  # two contracts' shares: no end of one takes it
        Row(DAY, "dividend", D(50), fitId="D1", security="AAPL"),
        _end("exercise", "X1", CALL),
        _end("exercise", "X2", CALL),
        _end("assign", "A1", CALL, rel="S1"),
        _end("assign", "A2", PUT, rel="D1"),  # names a dividend; the day's buys are taken
        _end("expire", "E1", CALL),
    ]
    legs = ledger._stock_legs(s, rows, instruments)
    by_fit = {r.fitId: legs[id(r)].fitId for r in rows if id(r) in legs}
    assert by_fit == {"X1": "B1", "X2": "B2", "A1": "S1"}

"""Looking an instrument up: by its symbol or its name, in any case, a typed query's outer
spaces aside, in symbol order; a deleted one is never found."""

import pytest
from sqlalchemy import text

from moolakata import ids
from moolakata.store.entities.accounts import Instrument
from moolakata.store.repos import ledger


def _add(s, symbol, name, cls="equity"):
    i = Instrument(id=ids.new_id("Instr"), symbol=symbol, name=name, instrumentClass=cls)
    s.add(i)
    s.flush()
    return i


def _found(s, query):
    # Read with the database's unordered rows both ways round, so the order is the search's
    # own, never the order the rows happen to come back in.
    got = []
    for reverse in ("OFF", "ON"):
        s.execute(text(f"PRAGMA reverse_unordered_selects = {reverse}"))
        got.append([i.symbol for i in ledger.search_instruments(s, query)])
    s.execute(text("PRAGMA reverse_unordered_selects = OFF"))
    assert got[0] == got[1]
    return got[0]


def test_an_instrument_is_found_by_its_symbol_or_name_in_symbol_order(unscoped):
    s, uid = unscoped
    _add(s, "VTI", "Vanguard Total Stock Market ETF", "etf")
    _add(s, "MSFT", "Microsoft Corp")
    _add(s, "AAPL", "Apple Inc")
    _add(s, "BTC", None, "crypto")
    _add(s, "XYZ", "Gone Holdings").mark_deleted(uid)
    assert _found(s, "apple") == ["AAPL"]
    assert _found(s, " vt ") == ["VTI"]
    assert _found(s, "o") == ["MSFT", "VTI"]
    assert _found(s, "T") == ["BTC", "MSFT", "VTI"]
    assert _found(s, "gone") == []
    assert _found(s, "xyz") == []


@pytest.mark.xfail(
    strict=True,
    reason="mutation bug: the query is upper-cased in Python (É) but SQLite's upper() leaves a "
    "name's other letters than A to Z as they are (é), so a name with one isn't found as written",
)
def test_a_name_with_a_letter_past_a_to_z_is_found_as_it_is_written(unscoped):
    s, _ = unscoped
    _add(s, "SCGLY", "Société Générale")
    assert _found(s, "Société") == ["SCGLY"]

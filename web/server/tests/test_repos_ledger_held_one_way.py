"""A file's rows leave each contract held one way at a time (requirements S3.2): a trade to
open meeting its contract held the other way refuses the file, naming the trade, its day and
how many are held which way; only what the file leaves so refuses it, and an option that is no
contract isn't held to it."""

import datetime as dt
from decimal import Decimal as D

import pytest

from moolakata import ids
from moolakata.importers.parsed import ParsedFile, ReadError, Row, Security
from moolakata.options import contract
from moolakata.store.entities.accounts import Account, Import, Transaction
from moolakata.store.repos import ledger

DAY = dt.date(2026, 10, 1)
CALL = "AAPL261218C00250000"  # AAPL 18 Dec 26 250 C
PUT = "AAPL261218P00250000"  # AAPL 18 Dec 26 250 P


@pytest.fixture
def book(unscoped):
    """A session, its user and a brokerage account of theirs."""
    s, uid = unscoped
    a = Account(id=ids.new_id("Acct"), ownerId=uid, name="Brokerage", type="brokerage")
    s.add(a)
    s.flush()
    return s, uid, a


def _import(book, *rows: Row, name: str) -> ledger.Applied:
    s, uid, a = book
    keys = {r.security for r in rows if r.security}
    securities = {k: Security(k, k, None, "option") for k in keys}
    parsed = ParsedFile("ofx", rows=list(rows), securities=securities)
    parsed.cover()
    return ledger.apply_import(s, a, uid, parsed, name, ids.new_id("Imprt"))


def _open(kind, day, security, contracts, fit):
    sign = -1 if kind == "buy-to-open" else 1
    return Row(day, kind, D(300) * contracts * sign, fitId=fit, security=security,
               quantity=D(contracts), price=D(3))  # fmt: skip


def test_a_files_buy_to_open_meeting_its_contract_held_short_refuses_the_file(book):
    """S3.2: the refusal names the trade as people read its contract, its day, and how many
    the account is short."""
    _import(book, _open("sell-to-open", DAY - dt.timedelta(days=30), CALL, 1, "O1"), name="a.ofx")
    with pytest.raises(ReadError) as refused:
        _import(book, _open("buy-to-open", DAY, CALL, 1, "O2"), name="b.ofx")
    assert (refused.value.code, refused.value.values) == (
        "import-trade-side-other",
        {"symbol": "AAPL 18 Dec 26 250 C", "did": "bought", "date": "2026-10-01",
         "side": "short", "count": "1"},
    )  # fmt: skip


def test_a_files_sell_to_open_meeting_its_contract_held_long_refuses_the_file(book):
    """S3.2: as a buy to open meeting a short, a sell to open meeting a long."""
    _import(book, _open("buy-to-open", DAY - dt.timedelta(days=30), PUT, 2, "O1"), name="a.ofx")
    with pytest.raises(ReadError) as refused:
        _import(book, _open("sell-to-open", DAY, PUT, 1, "O2"), name="b.ofx")
    assert (refused.value.code, refused.value.values) == (
        "import-trade-side-other",
        {"symbol": "AAPL 18 Dec 26 250 P", "did": "sold", "date": "2026-10-01",
         "side": "long", "count": "2"},
    )  # fmt: skip


def test_a_file_is_refused_only_for_what_it_leaves_meeting_the_other_way(book):
    """S3.2: a contract the account held both ways before the file (rows kept from before the
    rule, written here as they are kept) doesn't refuse a file that leaves another contract
    held one way."""
    s, uid, a = book
    imp = Import(id=ids.new_id("Imprt"), accountId=a.id, userId=uid, format="ofx",
                 fileName="old.ofx", fileHash="old")  # fmt: skip
    s.add(imp)
    s.flush()
    call, _ = contract(s, "AAPL", "call", D(250), dt.date(2026, 12, 18))
    for row in (_open("sell-to-open", DAY - dt.timedelta(days=30), CALL, 1, "O1"),
                _open("buy-to-open", DAY - dt.timedelta(days=20), CALL, 1, "O2")):  # fmt: skip
        ledger._add_row(s, a, uid, imp, row, call)
    got = _import(book, _open("buy-to-open", DAY, PUT, 1, "P1"), name="b.ofx")
    assert (got.added, got.warnings) == (1, [])
    assert s.query(Transaction).filter_by(accountId=a.id, fitId="P1").count() == 1


def test_an_option_the_file_names_that_is_no_contract_isnt_held_one_way(book):
    """S3.2: the rule is a contract's; a file's option without an OCC ticker is kept by its
    name, no contract, so its trades to open both ways are taken as they are."""
    s, _, a = book
    _import(book, _open("sell-to-open", DAY - dt.timedelta(days=30), "WEIRD", 1, "W1"),
            name="a.ofx")  # fmt: skip
    got = _import(book, _open("buy-to-open", DAY, "WEIRD", 1, "W2"), name="b.ofx")
    assert (got.added, got.warnings) == (1, [])
    assert s.query(Transaction).filter_by(accountId=a.id, fitId="W2").count() == 1

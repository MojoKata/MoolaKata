"""An option a file names by its OCC ticker (store/repos/ledger.py `_option`, S3.2, S3.10.3):
made a contract of the shares a contract the file gives (100 when it gives none); an adjusted
root is named against the held contract it adjusts only (same right and expiry, the root's
underlying, not an adjusted one itself), and a deleted contract is not it."""

import datetime as dt
from decimal import Decimal as D

import pytest

from moolakata import ids
from moolakata.ids import SYSTEM
from moolakata.importers.parsed import ParsedFile, Row, Security
from moolakata.options import adjust, contract, contract_of
from moolakata.said import Said
from moolakata.store.entities.accounts import Account, Instrument, Transaction
from moolakata.store.repos import ledger

DAY = dt.date(2026, 10, 1)
EXPIRY = dt.date(2026, 12, 18)


@pytest.fixture
def book(unscoped):
    """A session, its user and a brokerage account of theirs."""
    s, uid = unscoped
    a = Account(id=ids.new_id("Acct"), ownerId=uid, name="Brokerage", type="brokerage")
    s.add(a)
    s.flush()
    return s, uid, a


def _import(book, *rows: Row, securities=(), name="f.ofx") -> ledger.Applied:
    s, uid, a = book
    parsed = ParsedFile("ofx", rows=list(rows), securities={x.key: x for x in securities})
    parsed.cover()
    return ledger.apply_import(s, a, uid, parsed, name, ids.new_id("Imprt"))


def _option(key: str, multiplier: int | None = None) -> Security:
    return Security(key, key, None, "option", multiplier=multiplier)


def _hold(book, inst: Instrument) -> None:
    """One contract of it bought into the account."""
    s, _, a = book
    s.add(Transaction(createdById=SYSTEM,
                      id=ids.new_id("Txn"), accountId=a.id, date=DAY, kind="buy-to-open",
                      amount=D(-300), instrumentId=inst.id, quantity=D(1), price=D(3)))  # fmt: skip
    s.flush()


def _contract_named(s, symbol: str):
    inst = s.query(Instrument).filter_by(symbol=symbol, deletedAt=None).one()
    return contract_of(s, inst.id)


def test_a_contract_holds_the_shares_the_file_gives_else_100(book):
    """S3.2: a mini contract the file says is of 10 shares is made of 10; one the file says
    nothing of, of 100."""
    s, _, _ = book
    _import(book, securities=[_option("AAPL261218C00250000", 10),
                              _option("MSFT261218C00480000")])  # fmt: skip
    assert _contract_named(s, "AAPL 18DEC26 250 C").multiplier == 10
    assert _contract_named(s, "MSFT 18DEC26 480 C").multiplier == 100


def test_an_adjusted_root_is_named_only_against_the_contract_it_adjusts(book):
    """S3.10.3: held, a put of the same expiry, a call of another expiry and an adjusted call
    of the same root are none of them the contract `AAPL1 … C` adjusts: no warning. A root
    whose underlying's symbol ends in X keeps it: `FDX1` adjusts the FDX call held."""
    s, _, _ = book
    put, _ = contract(s, "AAPL", "put", D(250), EXPIRY)
    later, _ = contract(s, "AAPL", "call", D(250), dt.date(2027, 1, 15))
    _, old = contract(s, "AAPL", "call", D(240), EXPIRY)
    adjusted, made = adjust.adjusted_contract(s, old, "AAPL1", D(240))
    assert made.root == "AAPL1"
    for inst in (put, later, adjusted):
        _hold(book, inst)
    got = _import(book, securities=[_option("AAPL1261218C00250000")])
    assert got.warnings == []
    fdx, _ = contract(s, "FDX", "call", D(250), EXPIRY)
    _hold(book, fdx)
    got = _import(book, securities=[_option("FDX1261218C00250000")], name="g.ofx")
    assert got.warnings == [
        Said(
            "note.import-option-adjusted",
            {"option": "FDX1 18 Dec 26 250 C", "of": "FDX 18 Dec 26 250 C"},
        )
    ]


def test_a_deleted_adjusted_contract_is_not_the_one_a_file_names(book):
    """S3.10.3: an adjusted contract deleted is gone: a file naming it trades another."""
    s, _, a = book
    gone, _ = contract(s, "AAPL1", "call", D(250), EXPIRY)
    gone.mark_deleted(SYSTEM)
    s.flush()
    row = Row(DAY, "sell", D(10), fitId="Z1", security="AAPL1261218C00250000", quantity=D(-1),
              price=D("0.1"))  # fmt: skip
    _import(book, row, securities=[_option("AAPL1261218C00250000")])
    sold = s.query(Transaction).filter_by(accountId=a.id, fitId="Z1").one()
    assert sold.instrumentId != gone.id

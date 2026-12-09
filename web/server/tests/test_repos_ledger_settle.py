"""An option's end from a file, settled as one recorded on Positions (requirements S3.2.2,
S3.4): the contracts the file gives, the end and its stock trade made by who imported it, and
the broker's stock trade giving that trade its cash, fees (0 when it gives none) and id, a
buy's lot taking the fees into its basis; an end that can't be settled is named in a warning,
and its stock trade kept as the file's own."""

import datetime as dt
from decimal import Decimal as D

import pytest

from moolakata import ids
from moolakata.importers.parsed import ParsedFile, Row, Security
from moolakata.store.entities.accounts import Account, Instrument, Lot, Transaction
from moolakata.store.repos import ledger

DAY = dt.date(2026, 10, 1)
CALL = "AAPL261218C00250000"  # AAPL 18 Dec 26 250 C
CALL_240 = "AAPL261218C00240000"
PUT = "AAPL261218P00250000"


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
    securities = {k: Security(k, k, None, "equity" if k == "AAPL" else "option") for k in keys}
    parsed = ParsedFile("ofx", rows=list(rows), securities=securities)
    parsed.cover()
    return ledger.apply_import(s, a, uid, parsed, name, ids.new_id("Imprt"))


def _open(kind, security, contracts, fit):
    sign = -1 if kind == "buy-to-open" else 1
    return Row(DAY - dt.timedelta(days=30), kind, D(300) * contracts * sign, fitId=fit,
               security=security, quantity=D(contracts), price=D(3))  # fmt: skip


def _stock(kind, amount, fit, fees=None, day=DAY):
    return Row(day, kind, D(amount), fitId=fit, security="AAPL", quantity=D(100),
               price=D(250), fees=fees)  # fmt: skip


def _row(t):
    return (t.kind, t.date, t.amount, t.fitId, t.quantity, t.fees, t.memo)


def test_an_options_end_is_settled_with_the_brokers_stock_trade_its_cash_fees_and_id(book):
    """S3.2.2, S3.4: one of two short puts assigned buys the shares at the broker's cash, its
    fees in the lot's basis; a short call assigned sells them, its fees 0 as the file gives
    none; a long call exercised with no stock trade in the file buys them at the strike. All
    made by who imported the file, on that import."""
    s, uid, a = book
    _import(book, _open("sell-to-open", PUT, 2, "O1"), _open("sell-to-open", CALL, 1, "O2"),
            _open("buy-to-open", CALL_240, 1, "O3"), name="a.ofx")  # fmt: skip
    got = _import(
        book,
        _stock("buy", "-25004.95", "B1", fees=D("4.95")),
        _stock("sell", "25000.00", "S1"),
        Row(DAY, "assign", D(0), fitId="A1", security=PUT, quantity=D(1), relFitId="B1",
            memo="Assigned put"),
        Row(DAY, "assign", D(0), fitId="A2", security=CALL, quantity=D(1), relFitId="S1"),
        Row(DAY + dt.timedelta(days=1), "exercise", D(0), fitId="X1", security=CALL_240,
            quantity=D(1)),
        name="b.ofx",
    )  # fmt: skip
    assert (got.added, got.warnings) == (6, [])
    made = s.query(Transaction).filter(Transaction.importId == got.importId).all()
    assert {t.createdById for t in made} == {uid}
    by_fit = {t.fitId: t for t in made}
    assert [_row(by_fit[f]) for f in ("A1", "B1", "A2", "S1", "X1")] == [
        ("assign", DAY, D(0), "A1", D(1), None, "Assigned put"),
        ("buy", DAY, D("-25004.95"), "B1", D(100), D("4.95"), None),
        ("assign", DAY, D(0), "A2", D(1), None, None),
        ("sell", DAY, D("25000.00"), "S1", D(100), D(0), None),
        ("exercise", DAY + dt.timedelta(days=1), D(0), "X1", D(1), None, None),
    ]
    # The exercise's shares bought at the strike, $240 on each, the file giving no trade.
    (bought,) = s.query(Transaction).filter_by(optionTransactionId=by_fit["X1"].id).all()
    assert (bought.kind, bought.amount, bought.quantity, bought.fitId, bought.createdById) == (
        "buy",
        D("-24000.00"),
        D(100),
        None,
        uid,
    )
    lots = {x.transactionId: x.costBasis for x in s.query(Lot).filter_by(accountId=a.id)}
    assert lots[by_fit["B1"].id] == D("25004.95")
    # One of the two puts is still held short.
    put = s.query(Instrument).filter_by(symbol="AAPL 18DEC26 250 P").one()
    assert ledger.load(s, a).replay().quantity(put.id) == D(-1)


def test_an_exercise_the_file_doesnt_describe_is_a_warning_and_its_trade_kept_as_the_files(book):
    """S3.2.2: an exercise naming no security can't be settled: a warning names it, to settle
    on Positions, and the stock trade it names is kept as the file's buy, with its shares'
    lot, made by who imported it."""
    s, uid, a = book
    got = _import(book, _stock("buy", "-25000.00", "B1"),
                  Row(DAY, "exercise", D(0), fitId="X1", quantity=D(1), relFitId="B1"),
                  name="a.ofx")  # fmt: skip
    assert got.warnings == [
        "An option exercised on Oct 1, 2026 wasn't recorded: The file doesn't describe the "
        "option. Settle it on Positions."
    ]
    aapl = s.query(Instrument).filter_by(symbol="AAPL").one()
    kept = s.query(Transaction).filter_by(accountId=a.id).one()
    assert (kept.fitId, kept.kind, kept.instrumentId, kept.createdById) == (
        "B1",
        "buy",
        aapl.id,
        uid,
    )
    (lot,) = s.query(Lot).filter_by(transactionId=kept.id).all()
    assert (lot.instrumentId, lot.quantity, lot.costBasis) == (aapl.id, D(100), D("25000.00"))


@pytest.mark.xfail(
    strict=True,
    reason="mutation bug: an option's end that can't be settled names its contract in its "
    "stored form (AAPL 18DEC26 250 C), not as people read it (S2.1) (#873)",
)
def test_an_options_end_the_account_doesnt_hold_is_named_as_people_read_its_contract(book):
    """S3.2.2, S2.1: the warning names the contract as the server's words do everywhere,
    `AAPL 18 Dec 26 250 C`, with why it wasn't recorded."""
    got = _import(book, Row(DAY, "expire", D(0), fitId="E1", security=CALL, quantity=D(1)),
                  name="a.ofx")  # fmt: skip
    assert got.warnings == [
        "AAPL 18 Dec 26 250 C expired on Oct 1, 2026 wasn't recorded: Nothing of it is open in "
        "this account. Settle it on Positions."
    ]


@pytest.mark.xfail(
    strict=True,
    reason="mutation bug: an assignment or exercise a file settles without the broker's stock "
    "trade makes that trade outside the import (no importId), so it isn't one of the import's "
    "transactions and the import can't be undone whole (S1)",
)
def test_the_stock_trade_an_imports_settling_makes_is_the_imports(book):
    """S1: undoing an import undoes it whole, the stock trade its settling made included; with
    the broker's trade in the file or without it, the end and the trade are the import's."""
    s = book[0]
    _import(book, _open("buy-to-open", CALL, 1, "O1"), _open("buy-to-open", CALL_240, 1, "O2"),
            name="a.ofx")  # fmt: skip
    got = _import(
        book,
        _stock("buy", "-25000.00", "B1"),
        Row(DAY, "exercise", D(0), fitId="X1", security=CALL, quantity=D(1), relFitId="B1"),
        Row(DAY, "exercise", D(0), fitId="X2", security=CALL_240, quantity=D(1)),
        name="b.ofx",
    )
    assert (got.added, got.warnings) == (4, [])
    made = {t.id for t in ledger.txns_made(s, got.importId)}
    ends = s.query(Transaction).filter(Transaction.fitId.in_(("X1", "X2"))).all()
    trades = (
        s.query(Transaction).filter(Transaction.optionTransactionId.in_([t.id for t in ends])).all()
    )
    assert len(trades) == 2
    assert {t.id for t in ends + trades} <= made

"""A file's import applied to its account (store/repos/ledger.py `_apply_import`, S1.3.2): the
import kept with its file's name, each security made an instrument of the class it is, the
rows matched to what is there (a live row before a deleted one, a typed transfer half, rows
the owner deleted counted and left so) or added by the importer, a loan's rows before its start
kept out once, an option's ends settled, a split taking the options with it, the file's
balances and positions kept, transfers linked, the import on the account's Activity, and the
household's wash sales and pairs worked out again."""

import datetime as dt
import json
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from moolakata import ids
from moolakata.ids import SYSTEM
from moolakata.importers.parsed import ParsedFile, Position, Row, Security
from moolakata.options import contract_of
from moolakata.store.entities.accounts import (
    Account,
    Anchor,
    Holding,
    HoldingCheck,
    Import,
    Instrument,
    Loan,
    Transaction,
    TransferMatch,
    WashSale,
)
from moolakata.store.entities.core import Activity
from moolakata.store.repos import ledger

DAY = dt.date(2026, 10, 1)
NEXT = DAY + dt.timedelta(days=1)
CALL = "AAPL261218C00250000"  # AAPL 18 Dec 26 250 C
PUT = "AAPL261218P00250000"  # AAPL 18 Dec 26 250 P


@pytest.fixture
def book(unscoped):
    """A session, its user and a brokerage account of theirs."""
    s, uid = unscoped
    return s, uid, _account(s, uid)


def _account(s, uid: str, type: str = "brokerage") -> Account:
    a = Account(id=ids.new_id("Acct"), ownerId=uid, name=type.title(), type=type)
    s.add(a)
    s.flush()
    return a


def _apply(s, uid, a, *rows, fmt="ofx", securities=(), positions=(), balances=(), name="f.ofx"):
    parsed = ParsedFile(
        fmt,
        rows=list(rows),
        securities={x.key: x for x in securities},
        positions=list(positions),
        balances=list(balances),
    )
    parsed.cover()
    return ledger.apply_import(s, a, uid, parsed, name, ids.new_id("Imprt"))


def _txn(s, a: Account, amount, *, deleted_by=None, day=DAY, **kw) -> Transaction:
    """A row typed by hand, deleted by its owner when `deleted_by` is given."""
    t = Transaction(id=ids.new_id("Txn"), accountId=a.id, date=day, kind=kw.pop("kind", "fee"),
                    amount=D(amount), **{"createdById": SYSTEM, **kw})  # fmt: skip
    if deleted_by:
        t.mark_deleted(deleted_by)
    s.add(t)
    s.flush()
    return t


def _equity(symbol: str, name: str | None = None) -> Security:
    return Security(symbol, symbol, name, "equity")


def _option(key: str) -> Security:
    return Security(key, key, None, "option")


def _class(s, symbol: str) -> str:
    return s.query(Instrument).filter_by(symbol=symbol).one().instrumentClass


def _row(s, a: Account, fit: str) -> Transaction:
    return s.query(Transaction).filter_by(accountId=a.id, fitId=fit).one()


def test_an_import_keeps_its_file_name_to_200_characters(book):
    s, uid, a = book
    name = "statement-" * 20 + "past-the-limit.ofx"
    got = _apply(s, uid, a, name=name)
    assert s.get(Import, got.importId).fileName == name[:200]


def test_what_an_exchange_s_file_calls_other_is_a_coin(unscoped):
    """S2.1: in an exchange's or a wallet's account a security the file can't class is a coin;
    in a brokerage the same class stays what the file says."""
    s, uid = unscoped
    _apply(s, uid, _account(s, uid, "crypto-exchange"),
           securities=[Security("ZZC", "ZZC", "Zed coin", "other")])  # fmt: skip
    _apply(s, uid, _account(s, uid), securities=[Security("ZZO", "ZZO", None, "other")])
    assert (_class(s, "ZZC"), _class(s, "ZZO")) == ("crypto", "other")


def test_only_a_csv_s_unclassed_security_is_classed_by_its_symbol(book):
    """S2.1: a CSV names a security by its symbol alone, so a fund's symbol makes it a fund
    there; an OFX file's class is its own, the same shape of symbol and all."""
    s, uid, a = book
    _apply(s, uid, a, securities=[Security("FXAIX", "FXAIX", None, "other")])
    _apply(s, uid, a, fmt="csv", name="f.csv",
           securities=[Security("VTSAX", "VTSAX", None, "other")])  # fmt: skip
    assert (_class(s, "FXAIX"), _class(s, "VTSAX")) == ("other", "mutual-fund")


def test_a_security_the_file_doesnt_call_an_option_is_no_contract_whatever_its_ticker(book):
    """S3.2: only a security the file says is an option is made a contract; the class it
    gives is kept, even for a ticker shaped like an OCC one."""
    s, uid, a = book
    buy = Row(DAY, "buy", D(-100), fitId="Q1", security=CALL, quantity=D(1), price=D(100))
    _apply(s, uid, a, buy, securities=[_equity(CALL)])
    inst = s.get(Instrument, _row(s, a, "Q1").instrumentId)
    assert (inst.symbol, inst.instrumentClass) == (CALL, "equity")
    assert contract_of(s, inst.id) is None


def test_a_new_instrument_carries_the_file_s_name_and_cusip(book):
    """S2.1: an instrument made from a file is named and found by what the file gives."""
    s, uid, a = book
    sec = Security("123456789", "ZZQ", "Zed Q Corp", "equity", cusip="123456789")
    _apply(s, uid, a, securities=[sec])
    inst = s.query(Instrument).filter_by(symbol="ZZQ").one()
    assert (inst.name, inst.cusip) == ("Zed Q Corp", "123456789")


def test_a_live_row_is_the_one_found_beside_a_deleted_one_of_the_same_id(unscoped):
    """S1.3.2: a row the owner deleted and a live one with the file's id: the file's new
    amount goes to the live one, whichever was kept first."""
    s, uid = unscoped
    for live_first in (True, False):
        a = _account(s, uid, "checking")
        if live_first:
            live = _txn(s, a, "-10.00", fitId="F1")
        gone = _txn(s, a, "-10.00", fitId="F1", deleted_by=uid)
        if not live_first:
            live = _txn(s, a, "-10.00", fitId="F1")
        got = _apply(s, uid, a, Row(DAY, "fee", D("-12.00"), fitId="F1"))
        assert (got.changed, got.matched, got.added) == (1, 0, 0)
        assert (live.amount, gone.amount) == (D("-12.00"), D("-10.00"))


def test_a_stock_trade_the_owner_deleted_is_not_one_imported_before(book):
    """S3.4: an assignment whose stock trade the owner deleted since it came in is settled
    with the file's trade again, not left to settle by hand."""
    s, uid, a = book
    opened = Row(DAY - dt.timedelta(days=30), "sell-to-open", D(300), fitId="O1", security=CALL,
                 quantity=D(-1), price=D(3))  # fmt: skip
    shares = Row(DAY - dt.timedelta(days=30), "buy", D(-20000), fitId="S0", security="AAPL",
                 quantity=D(100), price=D(200))  # fmt: skip
    sold = Row(DAY, "sell", D(25000), fitId="B1", security="AAPL", quantity=D(-100),
               price=D(250))  # fmt: skip
    _apply(s, uid, a, opened, shares, sold, securities=[_equity("AAPL"), _option(CALL)])
    _row(s, a, "B1").mark_deleted(uid)
    s.flush()
    assign = Row(DAY, "assign", D(0), fitId="A1", security=CALL, quantity=D(1), relFitId="B1")
    got = _apply(s, uid, a, sold, assign, securities=[_equity("AAPL"), _option(CALL)],
                 name="g.ofx")  # fmt: skip
    assert got.warnings == []
    assert _row(s, a, "A1").kind == "assign"


def test_a_typed_transfer_half_is_a_live_row_typed_as_a_transfer(unscoped):
    """S1.7: a file's row is the transfer half typed by hand of its amount within days, which
    takes the file's id; a deleted half, or a live row that isn't a transfer, is not it."""
    s, uid = unscoped
    a, other = _account(s, uid, "checking"), _account(s, uid, "savings")

    def half(amount, deleted=False):
        mine, theirs = _txn(s, a, f"-{amount}", kind="transfer"), _txn(s, other, amount)
        mine.transferId, theirs.transferId = theirs.id, mine.id
        if deleted:
            mine.mark_deleted(uid)
        s.flush()
        return mine

    kept = half("301.17")
    half("503.29", deleted=True)
    _txn(s, a, "-707.41")
    rows = [Row(NEXT, "withdrawal", D(f"-{x}"), fitId=f"T{n}", payee="BANK TRANSFER")
            for n, x in enumerate(("301.17", "503.29", "707.41"))]  # fmt: skip
    got = _apply(s, uid, a, *rows)
    assert (got.matched, got.added) == (1, 2)
    assert kept.fitId == "T0"


def test_a_typed_transfer_half_is_one_files_row_and_the_next_of_its_amount_is_added(unscoped):
    """S1.7, S1.3.2: a transfer half typed by hand is the row of one file line; a second line
    of its amount within the days is another transaction, added, never the same half again."""
    s, uid = unscoped
    a, other = _account(s, uid, "checking"), _account(s, uid, "savings")
    mine, theirs = _txn(s, a, "-301.17", kind="transfer"), _txn(s, other, "301.17")
    mine.transferId, theirs.transferId = theirs.id, mine.id
    s.flush()
    rows = [Row(NEXT + dt.timedelta(days=n), "withdrawal", D("-301.17"), fitId=f"T{n}",
                payee="BANK TRANSFER") for n in range(2)]  # fmt: skip
    got = _apply(s, uid, a, *rows)
    assert (got.matched, got.added) == (1, 1)
    assert mine.fitId == "T0"
    assert _row(s, a, "T1").id != mine.id


def test_rows_the_owner_deleted_are_counted_matched_and_the_rest_still_read(book):
    """S1.3.2: a file never brings a deleted row back: each is matched and left deleted, and
    the file's rows after them are read on."""
    s, uid, a = book
    gone = [_txn(s, a, "-1.00", fitId=f"D{n}", deleted_by=uid) for n in (1, 2)]
    rows = [Row(DAY, "fee", D("-1.00"), fitId=f) for f in ("D1", "D2", "N1")]
    got = _apply(s, uid, a, *rows)
    assert (got.matched, got.added) == (2, 1)
    assert all(x.deleted for x in gone)


def test_amounts_changed_are_counted_and_a_running_balance_taken(book):
    """S1.11.3: each amount that changed between imports is updated and counted; the file's
    running balance replaces the one kept."""
    s, uid, a = book
    first = [Row(DAY, "fee", D(f"-{n}0"), fitId=f"F{n}", runningBalance=D(n)) for n in (1, 2)]
    _apply(s, uid, a, *first)
    again = [Row(DAY, "fee", D(f"-{n}1"), fitId=f"F{n}", runningBalance=D(n + 50)) for n in (1, 2)]
    got = _apply(s, uid, a, *again, name="g.ofx")
    assert (got.changed, got.matched, got.added) == (2, 0, 0)
    assert [(x.amount, x.runningBalance) for x in (_row(s, a, "F1"), _row(s, a, "F2"))] == [
        (D(-11), D(51)),
        (D(-21), D(52)),
    ]


def test_a_loan_s_row_another_import_keeps_out_is_matched_once(unscoped):
    """S1.9.3: a row dated before the loan starts that an earlier import keeps is that row,
    once: the same row twice in a file is the kept one and another, kept on this import."""
    s, uid = unscoped
    a = _account(s, uid, "mortgage")
    s.add(Loan(id=ids.new_id("Loan"), accountId=a.id, principal=D(300000), startDate=DAY,
               termMonths=360, rate=D("0.06")))  # fmt: skip
    s.flush()
    early = Row(DAY - dt.timedelta(days=10), "deposit", D(1500), payee="PAYMENT")
    assert len(_apply(s, uid, a, early).leftOut) == 1
    got = _apply(s, uid, a, early, early, name="g.ofx")
    assert (got.matched, len(got.leftOut), got.added) == (1, 1, 0)


def test_rows_an_import_adds_are_made_by_its_importer(book):
    """Who made a row is kept with it (S10.8)."""
    s, uid, a = book
    _apply(s, uid, a, Row(DAY, "fee", D(-3), fitId="M1"))
    assert _row(s, a, "M1").createdById == uid


def _hold_calls(s, uid, a):
    """A short AAPL call, 100 AAPL shares and a long AAPL put, from an earlier file."""
    rows = [
        Row(DAY - dt.timedelta(days=30), "sell-to-open", D(300), fitId="O1", security=CALL,
            quantity=D(-1), price=D(3)),
        Row(DAY - dt.timedelta(days=30), "buy", D(-300), fitId="O2", security=PUT,
            quantity=D(1), price=D(3)),
        Row(DAY - dt.timedelta(days=30), "buy", D(-25000), fitId="B1", security="AAPL",
            quantity=D(100), price=D(250)),
    ]  # fmt: skip
    _apply(s, uid, a, *rows, securities=[_equity("AAPL"), _option(CALL), _option(PUT)])


def test_an_end_left_to_settle_by_hand_leaves_the_next_one_settled(book):
    """S3.4: an assignment whose stock trade came before is named in a warning, and the
    file's next option end is still settled."""
    s, uid, a = book
    _hold_calls(s, uid, a)
    buy = Row(DAY - dt.timedelta(days=30), "buy", D(-25000), fitId="B1", security="AAPL",
              quantity=D(100), price=D(250))  # fmt: skip
    ends = [Row(DAY, "assign", D(0), fitId="A1", security=CALL, quantity=D(1), relFitId="B1"),
            Row(DAY, "expire", D(0), fitId="E1", security=PUT, quantity=D(1))]  # fmt: skip
    got = _apply(s, uid, a, buy, *ends, securities=[_equity("AAPL"), _option(CALL),
                                                   _option(PUT)], name="g.ofx")  # fmt: skip
    assert len(got.warnings) == 1 and "its stock trade was imported before" in got.warnings[0]
    assert _row(s, a, "E1").kind == "expire"


def test_an_end_settled_is_counted_with_the_rows_added_and_made_by_the_importer(book):
    """S3.4: an expiry settled from the file is one of the rows the import added, made by
    its importer as any other."""
    s, uid, a = book
    _hold_calls(s, uid, a)
    rows = [Row(DAY, "interest", D("1.23"), fitId="I1"),
            Row(DAY, "expire", D(0), fitId="E1", security=PUT, quantity=D(1))]  # fmt: skip
    got = _apply(s, uid, a, *rows, securities=[_option(PUT)], name="g.ofx")
    end = _row(s, a, "E1")
    assert (got.added, end.kind, end.createdById) == (2, "expire", uid)


def _held_contracts(s, a: Account) -> list[tuple]:
    held = ledger.load(s, a).replay().positions()
    return sorted(
        (c.right, c.strike, held[i]) for i in held if (c := contract_of(s, i)) is not None
    )


def _hold_one_call(s, uid, a):
    buy = Row(DAY - dt.timedelta(days=30), "buy", D(-300), fitId="C1", security=CALL,
              quantity=D(1), price=D(3))  # fmt: skip
    _apply(s, uid, a, buy, securities=[_option(CALL)])
    assert _held_contracts(s, a) == [("call", D(250), D(1))]


def test_a_whole_number_split_imported_takes_the_account_s_options_with_it(book):
    """S3.10.1: a 2:1 split of the stock makes the call held two at half the strike, its
    carrying rows made by the importer."""
    s, uid, a = book
    _hold_one_call(s, uid, a)
    split = Row(DAY, "split", D(0), fitId="SP1", security="AAPL", splitRatio=D(2))
    _apply(s, uid, a, split, securities=[_equity("AAPL")], name="g.ofx")
    assert _held_contracts(s, a) == [("call", D(125), D(2))]
    moved = s.query(Transaction).filter_by(accountId=a.id, kind="option-adjust").all()
    assert len(moved) == 2 and {x.createdById for x in moved} == {uid}


def test_an_ofx_file_s_balance_is_kept_as_the_file_s_with_its_import(book):
    """S1.11.2: an OFX file's balance is an anchor of the file's source, carrying its import."""
    s, uid, a = book
    got = _apply(s, uid, a, balances=[(DAY, D("1234.56"))])
    (x,) = s.query(Anchor).filter_by(accountId=a.id).all()
    assert (x.date, x.balance, x.source, x.importId) == (DAY, D("1234.56"), "ofx", got.importId)


def test_an_account_kept_by_snapshots_holds_the_file_s_positions_without_a_check(unscoped):
    """S1.3.3.8.2: an account with no trades of its own (one deleted is none; another
    account's are not its) holds what its file reports, carrying the import, and has no
    holdings check."""
    s, uid = unscoped
    snap, traded = _account(s, uid), _account(s, uid)
    zzs = ledger.instrument(s, "ZZS", None, "equity")
    for x, gone in ((snap, uid), (traded, None)):
        _txn(s, x, -100, kind="buy", instrumentId=zzs.id, quantity=D(1), price=D(100),
             fees=D(0), deleted_by=gone)  # fmt: skip
    got = _apply(s, uid, snap, securities=[_equity("ZZS")],
                 positions=[Position("ZZS", DAY, D(10), D(1000))])  # fmt: skip
    assert s.query(HoldingCheck).filter_by(accountId=snap.id).count() == 0
    held = s.query(Holding).filter_by(accountId=snap.id).all()
    assert [(x.asOf, x.instrumentId, x.quantity, x.marketValue, x.importId) for x in held] == [
        (DAY, zzs.id, D(10), D(1000), got.importId)
    ]


def test_a_traded_account_checks_each_position_by_its_symbol_past_one_unknown(book):
    """S1.3.3.8.2: a position of a security the file doesn't describe is a warning, and the
    rest are each a holdings check labelled with the instrument's symbol (to 200 characters)
    and carrying the import."""
    s, uid, a = book
    long_name = "Long Named Holdings Trust " * 10
    secs = [_equity("ZZT", "Zed T Holdings"), Security("LONG", None, long_name, "other")]
    buy = Row(DAY, "buy", D(-100), fitId="T1", security="ZZT", quantity=D(1), price=D(100))
    positions = [Position("NOPE", DAY, D(1)), Position("ZZT", DAY, D(5)),
                 Position("LONG", DAY, D(3))]  # fmt: skip
    got = _apply(s, uid, a, buy, securities=secs, positions=positions)
    assert got.warnings == ["a position names a security the file doesn't describe"]
    checks = s.query(HoldingCheck).filter_by(accountId=a.id).all()
    assert sorted((x.label, x.quantity, x.importId) for x in checks) == [
        (long_name.upper()[:200], D(3), got.importId),
        ("ZZT", D(5), got.importId),
    ]


def test_rows_that_are_transfers_are_linked_and_counted(unscoped):
    """S1.7: each new row is linked to its other half in another of the owner's accounts, and
    the import counts them."""
    s, uid = unscoped
    a, other = _account(s, uid, "checking"), _account(s, uid, "savings")
    halves = [_txn(s, other, x, kind="deposit") for x in ("512.34", "701.17")]
    rows = [Row(DAY, "withdrawal", D(f"-{x.amount}"), fitId=f"X{n}") for n, x in enumerate(halves)]
    got = _apply(s, uid, a, *rows)
    assert got.transfers == 2
    assert [x.transferId for x in halves] == [_row(s, a, "X0").id, _row(s, a, "X1").id]


def test_an_import_is_on_the_account_s_activity_whole(book):
    """S10.8, S7.1.5: the import is recorded as done by its importer on the account, for its
    owner, with what it added, matched and changed, and the file's format."""
    s, uid, a = book
    _apply(s, uid, a, *[Row(DAY, "fee", D(-n), fitId=f"F{n}") for n in range(1, 6)])
    before = set(s.scalars(select(Activity.id)))
    rows = [Row(DAY, "fee", D(-n if n < 3 else -n - 1), fitId=f"F{n}") for n in range(1, 6)]
    _apply(s, uid, a, *rows, Row(DAY, "fee", D(-9), fitId="N1"), name="g.ofx")
    (x,) = [x for x in s.scalars(select(Activity)) if x.id not in before]
    assert (x.kind, x.actorId, x.via, x.subjectKind, x.subjectId, x.ownerId, x.forAdmins) == (
        "account.imported",
        uid,
        None,
        "account",
        a.id,
        a.ownerId,
        False,
    )
    assert json.loads(x.detail) == {"added": 1, "matched": 2, "changed": 3, "format": "ofx"}


def test_an_import_of_trades_works_the_household_s_wash_sales_out_again(book):
    """S3.8.5: shares bought back within 30 days of a sale at a loss, brought by a later
    file, make that sale a wash sale."""
    s, uid, a = book
    first = [
        Row(dt.date(2026, 1, 5), "buy", D(-1000), fitId="W1", security="ZZW", quantity=D(10),
            price=D(100)),
        Row(dt.date(2026, 3, 2), "sell", D(800), fitId="W2", security="ZZW", quantity=D(-10),
            price=D(80)),
    ]  # fmt: skip
    _apply(s, uid, a, *first, securities=[_equity("ZZW")])
    again = Row(dt.date(2026, 3, 10), "buy", D(-850), fitId="W3", security="ZZW", quantity=D(10),
                price=D(85))  # fmt: skip
    _apply(s, uid, a, again, securities=[_equity("ZZW")], name="g.ofx")
    sale = _row(s, a, "W2").id
    washes = s.query(WashSale).filter_by(saleId=sale).all()
    assert [(x.ownerId, x.replacementId) for x in washes] == [(uid, _row(s, a, "W3").id)]


def test_shares_moved_between_the_owner_s_accounts_are_offered_as_a_pair(unscoped):
    """S1.7.1: shares a file brings into one account, moved out of another of the owner's
    within days, are proposed as a pair."""
    s, uid = unscoped
    src, dst = _account(s, uid), _account(s, uid)
    out = [Row(DAY, "buy", D(-1000), fitId="P0", security="ZZP", quantity=D(10), price=D(100)),
           Row(DAY, "transfer-out", D(0), fitId="P1", security="ZZP", quantity=D(10))]  # fmt: skip
    _apply(s, uid, src, *out, securities=[_equity("ZZP")])
    into = Row(NEXT, "transfer-in", D(0), fitId="P2", security="ZZP", quantity=D(10))
    _apply(s, uid, dst, into, securities=[_equity("ZZP")], name="g.ofx")
    moved = _row(s, src, "P1").id
    pairs = s.query(TransferMatch).filter_by(outId=moved).all()
    assert [(m.ownerId, m.inId, m.state) for m in pairs] == [
        (uid, _row(s, dst, "P2").id, "proposed")
    ]

"""The ledger's calculations, on plain objects (no database)."""

import ast
import datetime as dt
import itertools
from dataclasses import dataclass, field, replace
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace

from moolakata import paths
from moolakata.ledger import balances, lots, reconcile, transfers

T0 = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
_n = itertools.count(1)  # unbounded: a process running many tests draws more than any range


@dataclass
class Txn:
    date: dt.date
    kind: str
    amount: D
    instrumentId: str | None = None
    quantity: D | None = None
    lotMethod: str | None = None
    splitRatio: D | None = None
    accountId: str = "A"
    transferId: str | None = None
    payee: str | None = None
    payeeRaw: str | None = None
    runningBalance: D | None = None
    amountWas: D | None = None
    duplicateAnswer: str | None = None
    fitId: str | None = None  # the id a file gave it
    id: str = field(default_factory=lambda: f"Txn{next(_n)}")
    createdAt: dt.datetime = field(default_factory=lambda: T0 + dt.timedelta(seconds=next(_n)))


@dataclass
class Lot:
    id: str
    instrumentId: str
    acquiredOn: dt.date
    quantity: D
    costBasis: D | None
    transactionId: str | None = None
    basisMissing: bool = False
    acquiredMissing: bool = False  # shares moved in whose day bought isn't known (S2.2)
    createdAt: dt.datetime = T0


def bought(made: list) -> list:
    """The transaction that made each lot given without one (every lot is made by its
    transaction, S2.2): a transfer in on its day, which opens the lot as it is given (a short
    lot too), made when the lot was. A lot keeps its transaction from one replay to the next."""
    out = []
    for lot in made:
        t = getattr(lot, "made_by", None)
        if t is None and lot.transactionId is None:
            t = Txn(lot.acquiredOn, "transfer-in", D(0), lot.instrumentId, lot.quantity,
                    createdAt=lot.createdAt)  # fmt: skip
            lot.made_by, lot.transactionId = t, t.id
        if t is not None:
            out.append(t)
    return out


def replay(method, txns, made, *rest, **kw):
    """lots.replay with each lot given without its buy given one first, and each sale, move out
    or merger that names no lot method given the account's `method`, as a save records it on
    the row (S2.3)."""
    stamped = [
        replace(t, lotMethod=method)
        if t.lotMethod is None and t.kind in ("sell", "transfer-out", *lots.CORPORATE)
        else t
        for t in txns
    ]
    return lots.replay([*bought(made), *stamped], made, *rest, **kw)


@dataclass
class Pick:
    saleId: str
    lotId: str
    quantity: D


@dataclass
class Snap:
    instrumentId: str
    asOf: dt.date
    quantity: D
    id: str = "H1"
    createdAt: dt.datetime = T0


def buy(day, qty, cost, inst="VTI"):
    t = Txn(day, "buy", -D(cost), inst, D(qty))
    return t, Lot(f"L{t.id}", inst, day, D(qty), D(cost), t.id)


def d(y, m, day):
    return dt.date(y, m, day)


def book():
    b1, l1 = buy(d(2024, 1, 5), 10, 1000)  # $100 a share
    b2, l2 = buy(d(2025, 3, 5), 10, 3000)  # $300 a share
    b3, l3 = buy(d(2025, 6, 1), 10, 2000)  # $200 a share
    return [b1, b2, b3], [l1, l2, l3]


SOLD = dt.date(2025, 8, 1)


def sell(qty, proceeds, day=SOLD, method=None):
    return Txn(day, "sell", D(proceeds), "VTI", D(qty), lotMethod=method)


def test_fifo_lifo_hifo():
    txns, lots_ = book()
    for method, basis, long_term in (
        ("fifo", D(2500), True),
        ("lifo", D(3500), False),
        ("hifo", D(4000), False),
    ):
        s = sell(15, 3750, method=method)
        r = replay("fifo", [*txns, s], lots_, [], [])
        assert sum(x.basis for x in r.disposals) == basis, method
        assert sum(x.proceeds for x in r.disposals) == D(3750)
        assert r.disposals[0].longTerm is long_term
        assert r.quantity("VTI") == D(15)


def test_the_method_recorded_on_the_sale_wins():
    txns, lots_ = book()
    r = replay("fifo", [*txns, sell(10, 2500, method="lifo")], lots_, [], [])
    assert r.disposals[0].lotId == lots_[2].id


def test_specific_identification_and_average_cost():
    txns, lots_ = book()
    s = sell(5, 1250, method="specific")
    r = replay("fifo", [*txns, s], lots_, [Pick(s.id, lots_[1].id, D(5))], [])
    assert r.disposals[0].lotId == lots_[1].id and r.disposals[0].basis == D(1500)
    r = replay("average", [*txns, sell(15, 3750)], lots_, [], [], averaged=frozenset({"VTI"}))
    assert sum(x.basis for x in r.disposals) == D(3000)  # $200 average
    assert sum(x.basis for x in r.open) == D(3000)
    # Average cost is for funds and coins (S2.3): a share goes first in.
    r = replay("average", [*txns, sell(15, 3750)], lots_, [], [])
    assert [x.method for x in r.disposals] == ["fifo", "fifo"]


def test_splits_return_of_capital_and_problems():
    txns, lots_ = book()
    split = Txn(d(2025, 7, 1), "split", D(0), "VTI", splitRatio=D(2))
    roc = Txn(d(2025, 7, 2), "return-of-capital", D(60), "VTI")
    r = replay("fifo", [*txns, split, roc], lots_, [], [])
    assert r.quantity("VTI") == D(60)
    assert sum(x.basis for x in r.open) == D(5940)
    r = replay("fifo", [*txns, sell(40, 8000)], lots_, [], [])
    assert r.problems[0].kind == "sale-without-lot" and r.problems[0].quantity == D(10)
    assert r.disposals[-1].basis is None


def test_return_of_capital_over_every_lot_and_its_excess_a_gain():
    # A lot without a basis keeps its share; what exceeds a lot's basis is a gain, held
    # as long as the lot.
    b1, l1 = buy(d(2024, 1, 5), 10, 100)
    t2 = Txn(d(2025, 3, 5), "transfer-in", D(0), "VTI", D(10))
    l2 = Lot(f"L{t2.id}", "VTI", t2.date, D(10), None, t2.id, basisMissing=True)
    roc = Txn(d(2025, 7, 2), "return-of-capital", D(300), "VTI")
    r = replay("fifo", [b1, t2, roc], [l1, l2], [], [])
    first, second = sorted(r.open, key=lambda x: x.acquiredOn)
    assert first.basis == 0 and second.basis is None
    (gain,) = r.disposals
    assert gain.proceeds == D(50) and gain.basis == 0 and gain.quantity == 0
    assert gain.acquiredOn == d(2024, 1, 5) and gain.longTerm
    l2.costBasis, l2.basisMissing = D(1000), False  # its basis entered: its share applies
    r = replay("fifo", [b1, t2, roc], [l1, l2], [], [])
    assert sorted(x.basis for x in r.open) == [0, D(850)]


def test_a_snapshot_is_the_holdings_only_of_an_account_kept_by_snapshots():
    # In an account with trades of its own, a file's positions are a check and change no
    # lot; an account with none is kept by its snapshots, which stand in for its history.
    txns, lots_ = book()
    r = replay("fifo", txns, lots_, [], [Snap("VTI", d(2025, 9, 30), D(45))])
    assert not any(x.standIn for x in r.open) and r.quantity("VTI") == D(30)
    assert r.problems == []
    r = replay("fifo", [], [], [], [Snap("VTI", d(2025, 9, 30), D(45))])
    stand = [x for x in r.open if x.standIn]
    assert stand and stand[0].quantity == D(45) and stand[0].basisMissing
    assert r.problems[0].kind == "history-missing"
    r = replay(
        "fifo",
        [],
        [],
        [],
        [Snap("VTI", d(2025, 9, 30), D(45)), Snap("VTI", d(2025, 12, 31), D(40))],
    )
    assert r.quantity("VTI") == D(40)


def test_income_on_a_holding_is_not_a_trade():
    """A cash dividend, interest or a fee naming the holding leaves the account kept by
    its snapshots; a buy, a reinvestment or shares moved in end it (R3.2)."""
    snap = [Snap("VTI", d(2025, 9, 30), D(100))]
    for kind in ("dividend", "interest", "fee", "return-of-capital", "split"):
        income = [Txn(d(2025, 9, 15), kind, D(12), "VTI")]
        assert lots.kept_by_snapshots(income), kind
        assert replay("fifo", income, [], [], snap).quantity("VTI") == D(100), kind
    for kind in ("buy", "reinvest", "transfer-in", "sell"):
        assert not lots.kept_by_snapshots([Txn(d(2025, 9, 15), kind, D(-12), "VTI", D(1))])


@dataclass
class Acct:
    openingBalance: D | None = None
    openingDate: dt.date | None = None


@dataclass
class Anchor:
    date: dt.date
    balance: D
    source: str = "ofx"
    id: str = "An1"


def test_opening_balance_typed_or_worked_out():
    txns = [Txn(d(2026, 9, 1), "deposit", D(100)), Txn(d(2026, 9, 3), "withdrawal", D(-30))]
    o = balances.opening(Acct(D(500), d(2026, 8, 31)), txns, [])
    assert o.balance == D(500) and not o.standIn
    o = balances.opening(Acct(), txns, [Anchor(d(2026, 9, 3), D(1070))])
    assert o.balance == D(1000) and o.standIn
    assert balances.balance_on(d(2026, 9, 2), o, txns) == D(1100)
    days = balances.daily(o, txns, d(2026, 9, 1), d(2026, 9, 4))
    assert [b for _, b in days] == [D(1100), D(1100), D(1070), D(1070)]


def test_an_opening_balance_typed_keeps_its_day_and_one_worked_out_starts_at_the_first_row():
    """R3.2: one typed, even of zero, is the account's with its day, whatever was reported;
    one worked out is the earliest reported balance less what came in by its day (not after),
    dated from the first transaction, or the balance's own day when there are none; with
    nothing reported it is zero, undated and typed by no one."""
    txns = [
        Txn(d(2026, 9, 1), "deposit", D(100)),
        Txn(d(2026, 9, 3), "withdrawal", D(-30)),
        Txn(d(2026, 9, 5), "deposit", D(50)),
    ]
    reported = [Anchor(d(2026, 9, 3), D(1070))]
    o = balances.opening(Acct(D(0), d(2026, 8, 31)), txns, reported)
    assert o == balances.Opening(D(0), d(2026, 8, 31), False)
    assert balances.opening(Acct(), txns, reported) == balances.Opening(
        D(1000), d(2026, 9, 1), True
    )
    o = balances.opening(Acct(), [], [Anchor(d(2026, 9, 3), D(500))])
    assert o == balances.Opening(D(500), d(2026, 9, 3), True)
    assert balances.opening(Acct(), txns, []) == balances.Opening(D(0), None, False)


def test_the_balances_reported_leave_out_a_statements_value_and_keep_a_days_order():
    """S1.3.3.8.1: a statement's ending value is checked apart, not as a balance; the rest
    oldest first, a day's anchors before the file's running balance that day (S1.11.2)."""
    rb = Txn(d(2026, 9, 1), "deposit", D(100), runningBalance=D(400))
    anchors = [
        Anchor(d(2026, 9, 8), D(900), "typed", "b"),
        Anchor(d(2026, 9, 1), D(500), "ofx", "a"),
        Anchor(d(2026, 9, 5), D(700), "statement-value", "v"),
    ]
    assert balances.points(anchors, [rb]) == [
        (d(2026, 9, 1), D(500), "ofx", "a"),
        (d(2026, 9, 1), D(400), "running-balance", rb.id),
        (d(2026, 9, 8), D(900), "typed", "b"),
    ]


def test_a_days_balance_is_zero_before_the_accounts_opening_day_though_it_has_transactions():
    """R3.2: before an account's history begins, its opening date when it has one (else its
    first transaction), there is nothing to count; from then the opening balance and the
    transactions."""
    o = balances.Opening(D(500), d(2026, 9, 2), False)
    txns = [Txn(d(2026, 9, 4), "deposit", D(100))]
    days = balances.daily(o, txns, d(2026, 8, 31), d(2026, 9, 4))
    assert [b for _, b in days] == [D(0), D(0), D(500), D(500), D(600)]


def test_transfers_match_the_closest_and_refuse_ties():
    t = Txn(d(2026, 9, 15), "withdrawal", D(-500), accountId="A")
    near = Txn(d(2026, 9, 16), "deposit", D(500), accountId="B")
    far = Txn(d(2026, 9, 18), "deposit", D(500), accountId="C")
    same = Txn(d(2026, 9, 15), "deposit", D(500), accountId="A")
    assert transfers.best(t, [far, near, same]) is near
    tie = Txn(d(2026, 9, 14), "deposit", D(500), accountId="C")
    assert transfers.best(t, [near, tie]) is None
    assert transfers.best(t, [Txn(d(2026, 9, 25), "deposit", D(500), accountId="B")]) is None


def test_the_closest_half_is_the_same_whichever_way_the_rows_come():
    """S1.7, #778: the candidates are put in a declared order (nearest first, then oldest
    first, ending on the id), never left as the rows came: the closest is found either way,
    and two equally close are none either way."""
    t = Txn(d(2026, 9, 15), "withdrawal", D(-500), accountId="A")
    near = Txn(d(2026, 9, 16), "deposit", D(500), accountId="B")
    far = Txn(d(2026, 9, 12), "deposit", D(500), accountId="C")
    also_far = Txn(d(2026, 9, 18), "deposit", D(500), accountId="B")
    rows = [far, also_far, near]
    assert transfers.best(t, rows) is near and transfers.best(t, rows[::-1]) is near
    before = Txn(d(2026, 9, 14), "deposit", D(500), accountId="C")
    rows = [near, far, before]
    assert transfers.best(t, rows) is None and transfers.best(t, rows[::-1]) is None


@dataclass
class Imp:
    id: str
    coveredFrom: dt.date
    coveredTo: dt.date


def test_coverage_gaps_and_overlaps():
    c = reconcile.coverage(
        [
            Imp("I1", d(2026, 7, 1), d(2026, 8, 2)),
            Imp("I2", d(2026, 8, 15), d(2026, 9, 10)),
            Imp("I3", d(2026, 9, 5), d(2026, 9, 30)),
        ]
    )
    assert c.gaps == [(d(2026, 8, 3), d(2026, 8, 14))]
    assert c.overlaps == [(d(2026, 9, 5), d(2026, 9, 10))]
    assert [(p.start, p.end) for p in c.periods] == [
        (d(2026, 7, 1), d(2026, 8, 2)),
        (d(2026, 8, 15), d(2026, 9, 30)),
    ]


def test_coverage_counts_whole_days_at_its_edges():
    """S1.11.1: an import starting the day after the last ends carries on its period, one
    starting on that last day overlaps it by that day, and a single day missed is a gap."""
    c = reconcile.coverage(
        [
            Imp("I1", d(2026, 7, 1), d(2026, 7, 31)),
            Imp("I2", d(2026, 8, 1), d(2026, 8, 31)),
            Imp("I3", d(2026, 8, 31), d(2026, 9, 30)),
            Imp("I4", d(2026, 10, 2), d(2026, 10, 31)),
        ]
    )
    assert [(p.start, p.end, p.importIds) for p in c.periods] == [
        (d(2026, 7, 1), d(2026, 9, 30), ["I1", "I2", "I3"]),
        (d(2026, 10, 2), d(2026, 10, 31), ["I4"]),
    ]
    assert c.gaps == [(d(2026, 10, 1), d(2026, 10, 1))]
    assert c.overlaps == [(d(2026, 8, 31), d(2026, 8, 31))]


def test_checks_name_the_suspects_between_matching_balances():
    txns = [
        Txn(d(2026, 9, 1), "deposit", D(100), payee="Pay"),
        Txn(d(2026, 9, 5), "withdrawal", D(-20), payee="Cafe"),
        Txn(d(2026, 9, 5), "withdrawal", D(-20), payee="Cafe"),
        Txn(d(2026, 9, 7), "withdrawal", D(-55), payee="Shop", amountWas=D(-50)),
    ]
    start = balances.Opening(D(1000), None, False)
    anchors = [Anchor(d(2026, 9, 1), D(1100), id="a"), Anchor(d(2026, 9, 8), D(1025), id="b")]
    cks = reconcile.checks(start, txns, anchors, reconcile.Coverage([], [], []))
    assert cks[0].ok and not cks[1].ok
    assert cks[1].difference == D(20) and cks[1].windowFrom == d(2026, 9, 1)
    assert len(cks[1].suspects.duplicates) == 1
    assert cks[1].suspects.changed == [txns[3].id]
    txns[2].duplicateAnswer = txns[1].duplicateAnswer = "both-real"
    assert reconcile.duplicates(txns) == []


def test_a_mismatch_names_only_what_lies_after_the_last_match_up_to_its_day():
    """S1.11.4: each check names the balance it compares; a mismatch's suspects are the rows
    after the last matching balance's day and on or before its own, and the coverage gaps that
    end after that day and start by its own. A mismatch with no match before it looks from the
    start."""
    last_ok, day = d(2026, 9, 1), d(2026, 9, 8)
    on_ok = [
        Txn(last_ok, "deposit", D(100), payee="Pay", amountWas=D(90)),
        Txn(last_ok, "withdrawal", D(-5), payee="Cafe"),
        Txn(last_ok, "withdrawal", D(-5), payee="Cafe"),
    ]
    changed = Txn(day, "withdrawal", D(-20), payee="Shop", amountWas=D(-25))
    twice = [Txn(day, "withdrawal", D(-7), payee="Cafe") for _ in range(2)]
    after = Txn(d(2026, 9, 9), "withdrawal", D(-1), payee="Late", amountWas=D(-2))
    txns = [*on_ok, changed, *twice, after]
    start = balances.Opening(D(1000), None, False)
    anchors = [Anchor(last_ok, D(1090), id="a"), Anchor(day, D(1063), id="b")]
    gaps = [
        (d(2026, 8, 20), last_ok),  # ends on the match's day
        (d(2026, 9, 2), d(2026, 9, 3)),
        (day, d(2026, 9, 10)),  # starts on the mismatch's day
        (d(2026, 9, 9), d(2026, 9, 12)),  # starts after it
    ]
    ok, off = reconcile.checks(start, txns, anchors, reconcile.Coverage([], gaps, []))
    assert (ok.ref, ok.ok, ok.windowFrom, ok.suspects) == ("a", True, None, None)
    assert (off.ref, off.source, off.difference, off.windowFrom) == ("b", "ofx", D(7), last_ok)
    assert off.suspects == reconcile.Suspects(
        duplicates=[[twice[0].id, twice[1].id]],
        changed=[changed.id],
        gaps=[(d(2026, 9, 2), d(2026, 9, 3)), (day, d(2026, 9, 10))],
        firstParting=None,
    )
    cover = reconcile.Coverage([], gaps, [])
    (first,) = reconcile.checks(start, txns, [Anchor(day, D(1))], cover)
    assert first.windowFrom is None
    assert first.suspects == reconcile.Suspects(
        duplicates=[[on_ok[1].id, on_ok[2].id], [twice[0].id, twice[1].id]],
        changed=[on_ok[0].id, changed.id],
        gaps=gaps[:3],
        firstParting=None,
    )


def test_a_running_balance_that_parts_names_its_first_row_and_an_anchor_none():
    """S1.11.3: a file's running balance that parts from MoolaKata's names the first row where
    they part; an anchor's mismatch has no such row."""
    txns = [
        Txn(d(2026, 9, 1), "deposit", D(100), runningBalance=D(1100)),
        Txn(d(2026, 9, 2), "withdrawal", D(-10), runningBalance=D(1085)),
    ]
    start = balances.Opening(D(1000), None, False)
    anchors = [Anchor(d(2026, 9, 3), D(1000), id="a")]
    ok, rb, anchor = reconcile.checks(start, txns, anchors, reconcile.Coverage([], [], []))
    assert (ok.ok, ok.source, ok.ref) == (True, "running-balance", txns[0].id)
    assert (rb.source, rb.ref, rb.difference) == ("running-balance", txns[1].id, D(-5))
    assert rb.suspects.firstParting == txns[1].id
    assert (anchor.ref, anchor.suspects.firstParting) == ("a", None)


def test_first_parting_running_balance_row():
    txns = [
        Txn(d(2026, 9, 1), "deposit", D(100), runningBalance=D(1100)),
        Txn(d(2026, 9, 2), "withdrawal", D(-10), runningBalance=D(1080)),
        Txn(d(2026, 9, 3), "withdrawal", D(-10), runningBalance=D(1070)),
    ]
    start = balances.Opening(D(1000), None, False)
    assert reconcile.first_parting(start, txns) == txns[1].id


def test_needs_an_anchor_once_the_next_statement_is_overdue():
    # A monthly statement ending Aug 31 is overdue from Oct 15 (S1.11.7.3).
    acct = SimpleNamespace(type="checking", statementInterval=None, keptBy='["file"]')
    imports = [SimpleNamespace(coveredFrom=d(2026, 8, 1), coveredTo=d(2026, 8, 31))]
    assert reconcile.needs_anchor(acct, imports, d(2026, 10, 14)) is False
    assert reconcile.needs_anchor(acct, imports, d(2026, 10, 15)) is True
    assert reconcile.needs_anchor(acct, [], d(2027, 1, 1)) is False


def test_an_account_is_reconciled_on_its_reconcile_tab_and_a_loan_on_its_overview():
    """S1.11, S1.9.4: the Dashboard's and the alerts' link to where an account's balance is
    checked: a checking account's Reconcile tab, a mortgage's Overview."""
    bank = SimpleNamespace(id="Acct1", type="checking")
    loan = SimpleNamespace(id="Acct2", type="mortgage")
    assert reconcile.page(bank) == "/ui/accounts/Acct1/reconcile"
    assert reconcile.page(loan) == "/ui/accounts/Acct2"


def test_calculations_never_import_sqlalchemy():
    """Business logic stays apart from the tables (requirements S14.1.2)."""
    for folder in ("ledger",):
        for path in (paths.PACKAGE / folder).glob("*.py"):
            tree = ast.parse(Path(path).read_text())
            for node in ast.walk(tree):
                names = (
                    [a.name for a in node.names]
                    if isinstance(node, ast.Import)
                    else ([node.module or ""] if isinstance(node, ast.ImportFrom) else [])
                )
                assert not any(n.startswith("sqlalchemy") for n in names), path


def test_the_mapping_maps_no_relationships():
    """What a record belongs to is read by queries, never an ORM relationship (S14.1.2)."""
    from moolakata.store import mapping

    mapping.map_all()
    mappers = list(mapping.mapper_registry.mappers)
    assert len(mappers) > 50
    assert [m.class_.__name__ for m in mappers if m.relationships] == []


def test_possible_duplicates_are_one_day_amount_payee_and_instrument_or_one_file_id():
    """S1.11.5: rows alike in day, amount, payee (case aside, the bank's words when no payee)
    and instrument are possible duplicates, and so are rows a file gave one id (`X` and
    `X#2`, a number after the #); a row in two such groups is named once in each, and a
    different payee, instrument or id is no duplicate."""
    day = d(2026, 9, 5)

    def t(payee="Cafe", amount=-20, **kw):
        return Txn(day, "withdrawal", D(amount), payee=payee, **kw)

    def ids(*txns):
        return [
            [txns.index(x) for x in txns if x.id in g] for g in reconcile.duplicates(list(txns))
        ]

    assert ids(t(), t(payee="CAFE")) == [[0, 1]]
    assert ids(t(payee=None, payeeRaw="POS CAFE"), t(payee=None, payeeRaw="pos cafe")) == [[0, 1]]
    assert ids(t(payee=None, payeeRaw="POS CAFE"), t(payee=None, payeeRaw="POS BAKERY")) == []
    # A letter's compatibility form (the Kelvin sign some exports write for K) is the letter.
    assert ids(t(payee="\u212aiosk"), t(payee="kiosk")) == [[0, 1]]
    # Case aside in full: a letter whose capital is two letters (ß, SS) is alike too; an
    # accent is not case, so it still tells two payees apart.
    assert ids(t(payee="Straße Bakery"), t(payee="STRASSE BAKERY")) == [[0, 1]]
    assert ids(t(payee="Café"), t(payee="CAFE")) == []
    # Rows with no words at all are alike only with each other.
    assert ids(t(payee=None), t(payee=None), t(payee="xxxx")) == [[0, 1]]
    assert ids(t(), t(payee="Bakery"), t(amount=-21), t(instrumentId="I1")) == []
    assert ids(t(fitId="F1", amount=-1), t(fitId="F1#2", amount=-2)) == [[0, 1]]
    assert ids(t(fitId="F1", amount=-1), t(fitId="F1#a", amount=-2)) == []
    assert ids(t(fitId="F1#2", amount=-1), t(fitId="F1#3", amount=-2)) == [[0, 1]]
    # The number is after the last #: an id with a # of its own keeps it.
    assert ids(t(fitId="A#B", amount=-1), t(fitId="A#B#2", amount=-2)) == [[0, 1]]
    # Alike and from one id at once: one group, named once.
    assert ids(t(fitId="F1"), t(fitId="F1#2")) == [[0, 1]]


def test_a_transfers_other_half_is_up_to_four_days_away_and_of_some_amount():
    """S1.7: a half four days off is a match, five isn't; a dollar matches, nothing doesn't."""
    t = Txn(d(2026, 9, 15), "withdrawal", D(-1), accountId="A")
    four = Txn(d(2026, 9, 19), "deposit", D(1), accountId="B")
    five = Txn(d(2026, 9, 10), "deposit", D(1), accountId="B")
    assert transfers.best(t, [four, five]) is four
    zero = Txn(d(2026, 9, 15), "withdrawal", D(0), accountId="A")
    assert transfers.best(zero, [Txn(d(2026, 9, 15), "deposit", D(0), accountId="B")]) is None


def test_an_import_without_its_dates_covers_nothing():
    """S1.3.3.6: an import that covers no known days, or a statement kept without reading, is
    no period."""
    c = reconcile.coverage([Imp("I1", None, d(2026, 8, 2)), Imp("I2", d(2026, 7, 1), None),
                            SimpleNamespace(id="I3", coveredFrom=d(2026, 7, 1),
                                            coveredTo=d(2026, 7, 31), format="kept")])  # fmt: skip
    assert (c.periods, c.gaps, c.overlaps) == ([], [], [])


def test_the_days_before_an_accounts_history_begins_are_zero():
    """A balance counts from the opening date when there is one, the opening balance itself
    from that day; without one, from the first transaction."""
    opened = balances.Opening(D(100), d(2026, 9, 2), False)
    txns = [Txn(d(2026, 9, 4), "deposit", D(10))]
    got = balances.daily(opened, txns, d(2026, 9, 1), d(2026, 9, 4))
    assert [b for _, b in got] == [D(0), D(100), D(100), D(110)]
    got = balances.daily(balances.Opening(D(0), None, False), txns, d(2026, 9, 1), d(2026, 9, 4))
    assert [b for _, b in got] == [D(0), D(0), D(0), D(10)]


def test_a_loans_mismatch_is_its_servicers_balance_against_the_schedules(unscoped):
    """S1.9.4: a loan's balance is checked against its servicer's, not the cash reconcile's
    reported balances: a typed balance off the schedule's is a mismatch on its day."""
    from test_loans_edges import _account, _loan

    from moolakata import ids
    from moolakata.ids import SYSTEM
    from moolakata.store.entities.accounts import Anchor
    from moolakata.store.repos import ledger as repo

    s, uid = unscoped
    a = _account(s, uid)
    _loan(s, a)
    s.add(Anchor(createdById=SYSTEM, id=ids.new_id("Anchr"), accountId=a.id,
                 date=dt.date(2026, 1, 15), balance=D("-299000.00"), source="typed"))  # fmt: skip
    s.flush()
    assert reconcile.mismatch(s, a, repo.load(s, a)) == dt.date(2026, 1, 15)

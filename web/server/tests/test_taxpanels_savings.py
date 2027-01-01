"""The tax panels' figures at the edges each rule draws (requirements S8.5–S8.12): income by
kind and payer, retirement limits by age and coverage with their notes, movements between
accounts, RMDs and Form 8606's pro rata rule, deductions and estimated payments, giving,
education, students, gifts, loans, and the spouses whose accounts count for wash sales. Rows are
written straight to the database and each panel is called as a function."""

import datetime as dt
from decimal import Decimal as D

import pytest
from edits import plain
from sqlalchemy import select

from moolakata import clock, ids, valuation
from moolakata.ids import SYSTEM
from moolakata.prices import refresh as pricing
from moolakata.store.entities.accounts import (
    Account,
    Category,
    Instrument,
    Lot,
    Split,
    Transaction,
)
from moolakata.store.entities.documents import Document, DocumentLink
from moolakata.store.entities.prices import Price
from moolakata.store.entities.taxes import (
    EstimatedPayment,
    Filing,
    TaxBook,
    TaxBookAccount,
    TaxBookFiler,
    TaxDocument,
)
from moolakata.store.entities.users import User
from moolakata.taxes import panels

d = dt.date
YEAR = 2026
ACCEPTED = dt.datetime(2026, 1, 2, tzinfo=dt.UTC)


@pytest.fixture(autouse=True)
def stored_closes(monkeypatch):
    """Stored closes value holdings on a fixed today; both put back after."""
    monkeypatch.setattr(valuation, "_closes", [])
    monkeypatch.setattr(valuation, "_history", [])
    pricing.install()
    clock.fix(dt.datetime(2026, 12, 20, 12, tzinfo=dt.UTC))
    yield
    clock.fix(None)


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    """One database for the module: each test makes its own users, so books, accounts and
    people never meet; names that must be unique (usernames, symbols) are made so."""
    from moolakata.config import Config
    from moolakata.keys import master
    from moolakata.store.maintenance import open_store
    from moolakata.store.repos.ledger import ensure_categories

    tmp = tmp_path_factory.mktemp("taxpanels")
    config = Config(name="test", mode="proxy", data_dir=tmp / "data",
                    backup_dir=tmp / "backups", socket_path=tmp / "run" / "sock")  # fmt: skip
    key = b"\x07" * 16
    master.create_keyring(config, key)
    store = open_store(config, key)
    with store.db.tx(unscoped="test") as s:
        ensure_categories(s)
    yield store.db
    store.db.dispose()


# ---------- rows written straight to the database ----------


def _user(s, name: str, born: int | None = None) -> str:
    from moolakata import people

    p = people.make(s, name, "female", birth_date=born and dt.date(born, 1, 1), owner_id=SYSTEM)
    uid = ids.new_id("User")
    u = User(id=uid, username=uid.lower(), displayName=name, personId=p.id)
    s.add(u)
    s.flush()
    return u.id


def _unique(symbol: str) -> str:
    """A symbol no other test's instrument has: the database is the module's."""
    return f"{symbol}.{ids.new_id('Instr')[-8:]}"


def _book(s, *filers: str, year: int = YEAR, pending=()) -> TaxBook:
    """A book of the filers, in the order named; those pending haven't accepted it."""
    b = TaxBook(id=ids.new_id("TaxBk"), ownerId=filers[0], year=year)
    s.add(b)
    s.flush()
    for i, u in enumerate(filers):
        s.add(TaxBookFiler(bookId=b.id, userId=u, acceptedAt=None if u in pending else ACCEPTED,
                           createdAt=ACCEPTED + dt.timedelta(seconds=i)))  # fmt: skip
    s.flush()
    return b


def _leave_out(s, book: TaxBook, account_id: str) -> None:
    s.add(TaxBookAccount(addedById=SYSTEM, bookId=book.id, accountId=account_id, counted=False))
    s.flush()


def _acct(s, owner: str, name: str, type_: str, **kw) -> str:
    a = Account(id=ids.new_id("Acct"), ownerId=owner, name=name, type=type_, **kw)
    s.add(a)
    s.flush()
    return a.id


def _txn(s, account: str, day, kind: str, amount, **kw) -> Transaction:
    t = Transaction(
        id=ids.new_id("Txn"),
        accountId=account,
        date=day,
        lotMethod="fifo" if kind in ("sell", "transfer-out") else None,
        kind=kind,
        amount=D(amount),
        **{"createdById": SYSTEM, **kw},
    )
    s.add(t)
    s.flush()
    return t


def _transfer(s, out_of: str, into: str, day, amount) -> None:
    """A matched transfer: money out of one account and into another, each half naming the
    other."""
    a = _txn(s, out_of, day, "transfer", -D(amount))
    b = _txn(s, into, day, "transfer", D(amount), transferId=a.id)
    a.transferId = b.id
    s.flush()


def _holding(s, account: str, symbol: str, day, qty, price, close) -> None:
    """Shares bought on a day, and their close on that day."""
    i = Instrument(id=ids.new_id("Instr"), symbol=_unique(symbol), instrumentClass="equity")
    s.add(i)
    s.flush()
    _txn(s, account, day, "buy", -D(qty) * D(price), instrumentId=i.id, quantity=D(qty),
         price=D(price))  # fmt: skip
    s.add(Price(instrumentId=i.id, date=day, close=D(close), source="test"))
    s.flush()


def _retirement(db, book):
    with db.tx(unscoped="test") as s:
        return panels.retirement(s, s.get(TaxBook, book.id))


# ---------- the year's span ----------


def test_a_year_runs_from_its_first_day_to_its_last():
    assert panels._span(2024) == (d(2024, 1, 1), d(2024, 12, 31))


# ---------- retirement: limits, notes and what counts against them (S8.6) ----------

CATCH_50 = "with the catch-up at 50 and over"
ROTH = "Roth eligibility waits: type the return's MAGI"


@pytest.mark.parametrize(
    "type_, age, limit, note",
    [
        ("ira", None, "7500", ""),
        ("ira", 49, "7500", ""),
        ("ira", 50, "8600", CATCH_50),
        ("roth-ira", 49, "7500", ROTH),
        ("roth-ira", 50, "8600", f"{CATCH_50}; {ROTH}"),
        ("401k", None, "24500", ""),
        ("401k", 49, "24500", ""),
        ("401k", 50, "32500", CATCH_50),
        ("401k", 59, "32500", CATCH_50),
        ("401k", 60, "35750", "with the catch-up at 60–63"),
        ("403b", 63, "35750", "with the catch-up at 60–63"),
        ("457b", 64, "32500", CATCH_50),
    ],
)
def test_a_limit_takes_the_catch_up_its_owners_age_reaches(db, type_, age, limit, note):
    """The IRA catch-up from 50; the deferral catch-up from 50, and its larger one from 60
    through 63 (S8.6). The ages are on December 31 of the book's year."""
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", None if age is None else YEAR - age)
        _acct(s, u, "Plan", type_)
        b = _book(s, u)
    [c] = _retirement(db, b).contributions
    assert (c.limit, plain(c.note), c.contributed) == (D(limit), note, 0)
    label = panels.atypes.LABELS[type_]
    assert (c.account, c.kind, c.owner, c.ownerId) == ("Plan", label, "Ann", u)


@pytest.mark.parametrize(
    "coverage, age, limit, note",
    [
        ("self", 54, "4400", "self-only coverage"),
        ("self", 55, "5400", "self-only coverage; with the catch-up at 55 and over"),
        ("family", 54, "8750", "family coverage"),
        (None, 54, "8750", "the family limit: set the coverage"),
        (None, None, "8750", "the family limit: set the coverage"),
    ],
)
def test_an_hsas_limit_is_its_coverages_with_1000_more_at_55(db, coverage, age, limit, note):
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", None if age is None else YEAR - age)
        _acct(s, u, "HSA", "hsa", hsaCoverage=coverage)
        b = _book(s, u)
    [c] = _retirement(db, b).contributions
    assert (c.limit, plain(c.note), c.group) == (D(limit), note, "hsa")


def test_the_hsa_catch_up_is_the_years_figure_as_corrected(db):
    """An admin's correction of the HSA catch-up is the one held against (S8.6). A year no
    other test reads: the database is the module's."""
    from moolakata.store.entities.projections import TaxFigure

    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", 2024 - 60)
        _acct(s, u, "HSA", "hsa", hsaCoverage="self")
        s.add(
            TaxFigure(
                changedById=SYSTEM,
                id=ids.new_id("TaxFg"),
                year=2024,
                key="hsaCatchUp",
                value="1250",
            )
        )
        b = _book(s, u, year=2024)
    [c] = _retirement(db, b).contributions
    assert c.limit == D("5400"), "2024's self-only 4,150 and the corrected 1,250"


@pytest.mark.parametrize(
    "magi, allowed",
    [
        ("100000", "7500"),
        ("153000", "7500"),  # the phase-out's start: the whole limit
        ("160000", "4000"),  # 7,500 × 8,000 / 15,000
        ("160001", "4000"),  # 3,999.50, raised to the next $10
        ("167950", "200"),  # 25, raised to the next $10, and to $200
        ("168000", "0"),  # the phase-out's end: none
        ("-5000", "7500"),  # a loss on the return
    ],
)
def test_a_roth_ira_takes_what_the_magi_allows_in_the_phase_out(magi, allowed):
    """S8.6, IRS Pub. 590-A worksheet 2-2: 2026's single phase-out, $153,000 to $168,000."""
    got = panels.roth_allowed(D("7500"), D(magi), D("153000"), D("168000"))
    assert got == D(allowed)


@pytest.mark.parametrize(
    "status, magi, roth, note, allowed, over",
    [
        (None, None, "1000", "Roth eligibility waits: type the return's MAGI", None, False),
        (None, "90000", "1000", "Roth eligibility waits: choose the federal filing's status",
         None, False),
        ("Single", "90000", "7500", "Roth eligible at the MAGI typed ($90,000.00)", "7500",
         False),
        ("Head of household", "160000", "4500", "partly eligible for a Roth IRA at the MAGI "
         "typed ($160,000.00): at most $4,000.00, the phase-out running $153,000 to $168,000",
         "4000", True),
        ("Married filing separately", "9000", "1000", "partly eligible for a Roth IRA at the "
         "MAGI typed ($9,000.00): at most $750.00, the phase-out running $0 to $10,000", "750",
         True),
        ("Qualifying surviving spouse", "250000", "100", "partly eligible for a Roth IRA at the "
         "MAGI typed ($250,000.00): at most $1,500.00, the phase-out running $242,000 to "
         "$252,000", "1500", False),
        ("Single", "170000", "100", "not eligible for a Roth IRA at the MAGI typed "
         "($170,000.00): the phase-out ends at $168,000", "0", True),
    ],
)  # fmt: skip
def test_a_roth_contribution_is_read_against_the_magi_by_the_filing_status(
    db, status, magi, roth, note, allowed, over
):
    """S8.6: the MAGI typed on the book and the federal return's filing status pick the
    year's phase-out; either unknown, the reading waits, saying for what (R3.11). What the
    owner put in their Roth IRAs is held against what the MAGI allows."""
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", YEAR - 40)
        r = _acct(s, u, "Roth", "roth-ira")
        _txn(s, r, d(2026, 3, 1), "deposit", roth)
        b = _book(s, u)
        b.magi = None if magi is None else D(magi)
        if status:
            s.add(Filing(id=ids.new_id("Filng"), bookId=b.id, jurisdiction="federal",
                         form="Form 1040", filingStatus=status))  # fmt: skip
        s.flush()
    [c] = _retirement(db, b).contributions
    got = (plain(c.note), c.rothAllowed, c.rothTotal > c.rothAllowed if c.rothAllowed is not None
           else False)  # fmt: skip
    assert got == (note, None if allowed is None else D(allowed), over)


def test_a_backdoor_roth_is_its_steps_and_its_conversion_no_roth_contribution(db):
    """S8.6's backdoor steps, each on its row: the non-deductible contribution to the
    traditional IRA, counted against the IRA limit and in the Form 8606 basis; the conversion,
    listed apart with its taxed part; and nothing held against the Roth phase-out, which the
    MAGI passes."""
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", YEAR - 40)
        ira, roth = _acct(s, u, "IRA", "ira"), _acct(s, u, "Roth", "roth-ira")
        put = _txn(s, ira, d(2026, 1, 5), "deposit", "7500")
        put.deductible = False
        _transfer(s, ira, roth, d(2026, 1, 12), "7500")
        b = _book(s, u)
        b.magi = D("400000")
        s.add(Filing(id=ids.new_id("Filng"), bookId=b.id, jurisdiction="federal",
                     form="Form 1040", filingStatus="Single", carried="{}"))  # fmt: skip
        s.flush()
    r = _retirement(db, b)
    c = {x.account: x for x in r.contributions}
    assert (c["IRA"].contributed, c["IRA"].personTotal) == (D(7500), D(7500))
    assert (c["Roth"].contributed, c["Roth"].rothAllowed, c["Roth"].rothTotal) == (0, 0, 0)
    [conv] = r.conversions
    assert (conv.fromAccount, conv.toAccount, conv.amount) == ("IRA", "Roth", D(7500))
    [basis] = r.bases
    assert basis.nondeductible == D(7500)


def test_a_joint_books_roth_iras_read_the_joint_phase_out_each_owner_apart(db):
    """S8.6: a joint return's MAGI against the joint phase-out, whatever status is typed; each
    owner's Roth IRAs held against what it allows them, never the other's."""
    with db.tx(unscoped="test") as s:
        ann, bob = _user(s, "Ann", YEAR - 40), _user(s, "Bob", YEAR - 40)
        a1, a2 = _acct(s, ann, "Ann Roth 1", "roth-ira"), _acct(s, ann, "Ann Roth 2", "roth-ira")
        bb = _acct(s, bob, "Bob Roth", "roth-ira")
        _acct(s, ann, "Ann IRA", "ira")
        _txn(s, a1, d(2026, 3, 1), "deposit", "2000")
        _txn(s, a2, d(2026, 4, 1), "deposit", "2000")
        _txn(s, bb, d(2026, 3, 1), "deposit", "3500")
        b = _book(s, ann, bob)
        b.magi = D("246000")
        s.flush()
    got = {c.account: (c.rothAllowed, c.rothTotal) for c in _retirement(db, b).contributions}
    # 7,500 × 6,000 / 10,000 = 4,500 each, of 2026's joint $242,000 to $252,000.
    assert got == {
        "Ann Roth 1": (D("4500"), D("4000")),
        "Ann Roth 2": (D("4500"), D("4000")),
        "Bob Roth": (D("4500"), D("3500")),
        "Ann IRA": (None, D(0)),
    }


def test_what_counts_is_the_contribution_years_and_the_owners_alone_but_in_an_hsa(db):
    """A contribution counts in the year it is for, which may be the next year's first months;
    an employer's money counts against an HSA's limit, never a 401(k)'s employee deferral; the
    note says how much of an HSA's came from the employer (S8.6). A deleted row counts nothing."""
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", YEAR - 40)
        k = _acct(s, u, "A 401k", "401k")
        _txn(s, k, d(2026, 2, 1), "deposit", "1000")
        _txn(s, k, d(2026, 3, 1), "deposit", "250")
        _txn(s, k, d(2027, 3, 1), "deposit", "400", contributionYear=2026)
        _txn(s, k, d(2026, 1, 15), "deposit", "700", contributionYear=2025)
        _txn(s, k, d(2026, 5, 1), "deposit", "8000", deletedAt=ACCEPTED, deletedById=SYSTEM)
        _txn(s, k, d(2026, 4, 1), "deposit", "5000", contributionSource="employer")
        h = _acct(s, u, "B HSA", "hsa", hsaCoverage="self")
        _txn(s, h, d(2026, 2, 1), "deposit", "1000")
        _txn(s, h, d(2026, 5, 1), "deposit", "1234.50", contributionSource="employer")
        _txn(s, h, d(2026, 6, 1), "deposit", "100", contributionSource="employer")
        _txn(s, h, d(2025, 6, 1), "deposit", "999", contributionSource="employer")
        b = _book(s, u)
    c = {x.account: x for x in _retirement(db, b).contributions}
    assert c["A 401k"].contributed == D("1650") and plain(c["A 401k"].note) == ""
    assert c["B HSA"].contributed == D("2334.50")
    assert plain(c["B HSA"].note) == "self-only coverage; $1,334.50 of it from the employer"


def test_an_account_with_no_contributions_still_shows_its_limit(db):
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", YEAR - 40)
        _acct(s, u, "IRA", "ira")
        b = _book(s, u)
    [c] = _retirement(db, b).contributions
    assert (c.contributed, c.limit, c.personTotal) == (0, D("7500"), 0)


def test_the_limits_are_the_books_years_and_its_retirement_accounts_alone(db):
    """A 2025 book holds 2025's IRA limit, whatever today's year; a brokerage account has no
    limit and no row."""
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", 2025 - 40)
        _acct(s, u, "IRA", "ira")
        _txn(s, _acct(s, u, "Brokerage", "brokerage"), d(2025, 3, 1), "deposit", "100")
        b = _book(s, u, year=2025)
    [c] = _retirement(db, b).contributions
    assert (c.account, c.limit) == ("IRA", D("7000"))


def test_a_limit_is_held_against_a_persons_accounts_of_its_group(db):
    """IRAs, traditional and Roth, share one limit; 401(k) and 403(b) deferrals share one; a
    457(b) and an HSA each have their own; and each person has their own (S8.6)."""
    with db.tx(unscoped="test") as s:
        ann, john = _user(s, "Ann", YEAR - 40), _user(s, "John", YEAR - 40)
        for owner, name, type_, amount in (
            (ann, "Ann IRA", "ira", "1000"),
            (ann, "Ann Roth", "roth-ira", "2000"),
            (ann, "Ann 401k", "401k", "300"),
            (ann, "Ann 403b", "403b", "400"),
            (ann, "Ann 457b", "457b", "500"),
            (ann, "Ann HSA", "hsa", "600"),
            (john, "John IRA", "ira", "4000"),
        ):
            _txn(s, _acct(s, owner, name, type_), d(2026, 3, 1), "deposit", amount)
        b = _book(s, ann, john)
    c = {x.account: (x.personTotal, x.group) for x in _retirement(db, b).contributions}
    assert c == {
        "Ann IRA": (D("3000"), "ira"),
        "Ann Roth": (D("3000"), "ira"),
        "Ann 401k": (D("700"), "deferral"),
        "Ann 403b": (D("700"), "deferral"),
        "Ann 457b": (D("500"), "457b"),
        "Ann HSA": (D("600"), "hsa"),
        "John IRA": (D("4000"), "ira"),
    }


def test_distributions_are_the_years_money_out_on_its_first_and_last_days_too(db):
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", YEAR - 40)
        a = _acct(s, u, "IRA", "ira")
        _txn(s, a, d(2025, 1, 1), "deposit", "90000")
        _txn(s, a, d(2025, 12, 31), "withdrawal", "-1")
        _txn(s, a, d(2026, 1, 1), "withdrawal", "-100")
        _txn(s, a, d(2026, 12, 31), "withdrawal", "-20")
        _txn(s, a, d(2027, 1, 1), "withdrawal", "-3")
        _acct(s, u, "Roth", "roth-ira")
        b = _book(s, u)
    assert _retirement(db, b).distributions == [("IRA", D("120"))]


# ---------- retirement: rollovers and conversions (S8.6) ----------


def _moves(ms):
    return [(m.kind, m.date, m.fromAccount, m.toAccount, m.amount) for m in ms]


def test_money_in_by_its_source_is_a_movement_from_another_account(db):
    """A rollover or conversion set on money in, with no other half here, comes from another
    account; it is no contribution, and only the year's are listed."""
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", YEAR - 40)
        ira = _acct(s, u, "IRA", "ira")
        roth = _acct(s, u, "Roth", "roth-ira")
        _txn(s, ira, d(2026, 5, 1), "deposit", "1.00", contributionSource="rollover")
        _txn(s, roth, d(2026, 6, 1), "deposit", "2.00", contributionSource="conversion")
        _txn(s, ira, d(2025, 12, 31), "deposit", "3.00", contributionSource="rollover")
        b = _book(s, u)
    r = _retirement(db, b)
    assert _moves(r.rollovers) == [("rollover", d(2026, 5, 1), "another account", "IRA", 1)]
    assert _moves(r.conversions) == [("conversion", d(2026, 6, 1), "another account", "Roth", 2)]
    assert [c.contributed for c in r.contributions] == [0, 0]


def test_money_out_to_an_account_the_book_leaves_out_is_still_a_movement(db):
    """The half going out tells a conversion or a rollover by its other half's account, though
    that account isn't counted (S8.6)."""
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", YEAR - 40)
        ira = _acct(s, u, "IRA", "ira")
        roth = _acct(s, u, "Roth", "roth-ira")
        plan = _acct(s, u, "401k", "401k")
        ira2 = _acct(s, u, "Old IRA", "ira")
        _transfer(s, ira, roth, d(2026, 3, 2), "500")
        _transfer(s, plan, ira2, d(2026, 4, 2), "700")
        b = _book(s, u)
        _leave_out(s, b, roth)
        _leave_out(s, b, ira2)
    r = _retirement(db, b)
    assert _moves(r.conversions) == [("conversion", d(2026, 3, 2), "IRA", "Roth", 500)]
    assert _moves(r.rollovers) == [("rollover", d(2026, 4, 2), "401k", "Old IRA", 700)]
    assert r.distributions == []


def test_a_transfer_both_halves_of_which_are_counted_is_one_movement_listed_by_date(db):
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", YEAR - 40)
        a_ira = _acct(s, u, "A IRA", "ira")
        b_ira = _acct(s, u, "B IRA", "ira")
        roth = _acct(s, u, "Roth", "roth-ira")
        k = _acct(s, u, "K", "401k")
        _transfer(s, a_ira, roth, d(2026, 9, 1), "300")
        _transfer(s, b_ira, roth, d(2026, 2, 1), "200")
        _transfer(s, k, a_ira, d(2026, 8, 1), "50")
        _transfer(s, k, b_ira, d(2026, 7, 1), "60")
        b = _book(s, u)
    r = _retirement(db, b)
    assert _moves(r.conversions) == [
        ("conversion", d(2026, 2, 1), "B IRA", "Roth", 200),
        ("conversion", d(2026, 9, 1), "A IRA", "Roth", 300),
    ]
    assert _moves(r.rollovers) == [
        ("rollover", d(2026, 7, 1), "K", "B IRA", 60),
        ("rollover", d(2026, 8, 1), "K", "A IRA", 50),
    ]


# ---------- retirement: RMDs (S8.6) ----------


def test_an_rmd_is_due_from_73_on_last_years_closing_value_holdings_and_all(db):
    """From the RMD age (73), each traditional IRA and plan account owes its value at the end
    of last year over the Uniform Lifetime Table's period for the owner's age, the table's
    whole run (an owner of 101 at 6.0, S6.5.3); a Roth IRA and an HSA owe none."""
    with db.tx(unscoped="test") as s:
        old, young, oldest = (
            _user(s, "Old", YEAR - 73),
            _user(s, "Young", YEAR - 72),
            _user(s, "Oldest", YEAR - 101),
        )
        ira = _acct(s, old, "IRA", "ira")
        _txn(s, ira, d(2025, 6, 1), "deposit", "50000")
        _txn(s, ira, d(2025, 12, 31), "deposit", "1000")
        _txn(s, ira, d(2026, 1, 1), "deposit", "5000")
        _holding(s, ira, "VTI", d(2025, 6, 1), "10", "100", "120")
        for owner, name, type_ in (
            (old, "401k", "401k"),
            (old, "403b", "403b"),
            (old, "457b", "457b"),
            (old, "Roth", "roth-ira"),
            (old, "HSA", "hsa"),
            (young, "Young IRA", "ira"),
            (oldest, "Oldest IRA", "ira"),
        ):
            _txn(s, _acct(s, owner, name, type_), d(2025, 1, 1), "deposit", "2650")
        b = _book(s, old, young, oldest)
    rmds = {r.account: r for r in _retirement(db, b).rmds}
    assert set(rmds) == {"IRA", "401k", "403b", "457b", "Oldest IRA"}
    r = rmds["IRA"]
    assert (r.owner, r.age, r.balance, r.factor) == ("Old", 73, D("51200"), 26.5)
    assert r.due == D("1932.08"), "51,200 / 26.5"
    assert rmds["401k"].due == D("100.00")
    assert (rmds["Oldest IRA"].age, rmds["Oldest IRA"].due) == (101, D("441.67")), "2,650 / 6.0"


def _retirement_in(db, year: int, *owners):
    """The Retirement panel of a book of `year` whose filers (name, birth year, birth month;
    born on the month's first) each hold an IRA of $10,000 at the end of the year before."""
    from moolakata import people

    with db.tx(unscoped="test") as s:
        filers = []
        for name, born, month in owners:
            u = _user(s, name)
            people.of_user(s, u).birthDate = dt.date(born, month, 1)
            _txn(s, _acct(s, u, f"{name} IRA", "ira"), d(year - 1, 1, 2), "deposit", "10000")
            filers.append(u)
        s.flush()
        b = _book(s, *filers, year=year)
    return _retirement(db, b)


def _rmds_in(db, year: int, *owners) -> dict:
    """Such a book's RMDs by owner, (age, period, due), none said waived."""
    r = _retirement_in(db, year, *owners)
    assert r.rmdWaived is None
    return {x.owner: (x.age, x.factor, x.due) for x in r.rmds}


def test_a_2020_book_owes_no_rmd_and_says_it_was_waived(db):
    """S8.6: the CARES Act §2203 waived 2020's RMDs, the tax tables' RMDs waived for 2020:
    born 1945, 75 in 2020, owes none, and the panel says so where the RMD would show."""
    r = _retirement_in(db, 2020, ("Ann", 1945, 2))
    assert r.rmds == []
    assert (r.rmdWaived.code, r.rmdWaived.values) == ("note.rmd-waived", {"year": "2020"})
    assert r.rmdWaived.plain() == "No RMD for 2020: waived"
    # No one of the age: nothing to waive, nothing said.
    assert _retirement_in(db, 2020, ("Bea", 1980, 1)).rmdWaived is None


def test_a_waiver_corrected_onto_another_year_takes_its_rmds_away(db):
    """S16.11: RMDs waived is a figure of each year, corrected as the others are: switched on
    for 2021, a 2021 book owes none; 2019's, not corrected, still does."""
    from moolakata.projections import taxtables
    from moolakata.store.entities.projections import TaxFigure

    fid = ids.new_id("TaxFg")
    with db.tx(unscoped="test") as s:
        s.add(TaxFigure(id=fid, year=2021, key="rmdWaived", value="true", changedById=SYSTEM))
    try:
        r = _retirement_in(db, 2021, ("Ann", 1945, 2))
        assert (r.rmds, r.rmdWaived.values) == ([], {"year": "2021"})
        assert _rmds_in(db, 2019, ("Bea", 1945, 2)) == {"Bea": (74, 23.8, D("420.17"))}
        with db.read(unscoped="test: the waived years") as s:
            assert taxtables.waived(s) == {2020, 2021}
    finally:
        # The tax tables are the household's, and this module's database is shared: the
        # correction goes, so no other test's 2021 book reads it.
        with db.tx(unscoped="test") as s:
            s.get(TaxFigure, fid).mark_deleted(SYSTEM)
    with db.read(unscoped="test: the waived years") as s:
        assert taxtables.waived(s) == {2020}


def test_a_2019_book_reads_70_and_a_half_and_the_2002_table(db):
    """S8.6, S16.11: through 2019 RMDs start the year the owner reaches 70½, six months after
    their 70th birthday. Born January 1948, 71 in 2019: due, at the 2002 table's 26.5 (2022's
    would have none below 72). Born March 1949: 70½ in September, due at 70.
    Born July 1949: 70½ in January 2020, none yet."""
    got = _rmds_in(db, 2019, ("Ann", 1948, 1), ("Bea", 1949, 3), ("Cy", 1949, 7))
    assert got == {"Ann": (71, 26.5, D("377.36")), "Bea": (70, 27.4, D("364.96"))}


def test_a_2021_book_reads_72_and_the_2002_tables_periods(db):
    """S8.6: in 2021 the age is 72 for those born July 1, 1949 or later, and the table is
    still 2002's: at 76 the period is 22.0 (2022's is 23.7). Born 1950, 71: none yet."""
    got = _rmds_in(db, 2021, ("Ann", 1945, 2), ("Bea", 1950, 1))
    assert got == {"Ann": (76, 22.0, D("454.55"))}


def test_a_2023_book_reads_73_and_the_2022_table(db):
    """S8.6: from 2023, 73 for those born 1951 to 1959; born 1950, 72 in 2022, still owes;
    born 1951, 72 in 2023, owes none yet. The table is 2022's: 26.5 at 73, 25.5 at 74."""
    got = _rmds_in(db, 2023, ("Ann", 1950, 12), ("Bea", 1951, 1), ("Cy", 1949, 5))
    assert got == {"Ann": (73, 26.5, D("377.36")), "Cy": (74, 25.5, D("392.16"))}


# ---------- retirement: the 8606 basis and the pro rata rule (S8.6) ----------


def _carried(monkeypatch, *figures):
    """Last year's federal figures as carried, each a return's (`basis8606` by filer)."""
    monkeypatch.setattr(
        panels.books, "federal_figures", lambda s, book: [(f, None) for f in figures]
    )


def _basis(owner, amount) -> dict:
    return {"basis8606": {owner: amount}}


def test_each_filers_8606_basis_is_their_own(db, monkeypatch):
    """S8.17: a joint return carries each filer's basis apart, and separate returns each
    theirs: none is summed into another's, and a filer with none typed has none."""
    with db.tx(unscoped="test") as s:
        ann, john, cy = (_user(s, n, YEAR - 40) for n in ("Ann", "John", "Cy"))
        for u in (ann, john, cy):
            _acct(s, u, "IRA", "ira")
        b = _book(s, ann, john, cy)
    _carried(monkeypatch, {"basis8606": {ann: "6500", john: "100"}}, {"capitalLossShort": "10"})
    got = {x.owner: (x.carried, x.nondeductible, x.undecided) for x in _retirement(db, b).bases}
    assert got == {"Ann": (D("6500"), 0, 0), "John": (D("100"), 0, 0), "Cy": (None, 0, 0)}


def test_a_conversion_is_taxed_but_for_its_share_of_the_basis(db, monkeypatch):
    """Form 8606 Part I: the basis over the traditional IRAs' year-end value (holdings too)
    plus what left them in the year, distributions and conversions; a plan account's money is
    not in it, and its conversion has no such share."""
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", YEAR - 40)
        ira = _acct(s, u, "IRA", "ira")
        ira2 = _acct(s, u, "IRA 2", "ira")
        roth = _acct(s, u, "Roth", "roth-ira")
        k = _acct(s, u, "401k", "401k")
        _txn(s, ira, d(2025, 1, 2), "deposit", "100000")
        _txn(s, ira2, d(2025, 1, 2), "deposit", "400")
        _txn(s, k, d(2025, 1, 2), "deposit", "50000")
        _transfer(s, ira, roth, d(2026, 3, 2), "30000")
        _txn(s, ira, d(2026, 4, 1), "withdrawal", "-10000")
        _holding(s, ira, "VTI", d(2026, 2, 1), "10", "100", "150")
        _txn(s, ira, d(2026, 12, 31), "interest", "50")
        _txn(s, ira, d(2027, 1, 5), "interest", "1000")
        _txn(s, k, d(2026, 4, 1), "withdrawal", "-7000")
        _transfer(s, k, roth, d(2026, 5, 2), "5000")
        b = _book(s, u)
    _carried(monkeypatch, _basis(u, "6500"))
    by_from = {m.fromAccount: m.taxable for m in _retirement(db, b).conversions}
    # 30,000 − 6,500 × 30,000 / (60,550 + 400 + 30,000 + 10,000)
    assert by_from == {"IRA": D("28068.35"), "401k": None}


def test_a_conversion_waits_for_last_years_basis_typed(db, monkeypatch):
    """R3.11: with none carried for its owner, the basis isn't read as 0: the taxed part waits
    for it, saying so."""
    _carried(monkeypatch)
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", YEAR - 40)
        ira = _acct(s, u, "IRA", "ira")
        roth = _acct(s, u, "Roth", "roth-ira")
        _txn(s, ira, d(2025, 1, 2), "deposit", "1000")
        _transfer(s, ira, roth, d(2026, 3, 2), "1000")
        b = _book(s, u)
    [m] = _retirement(db, b).conversions
    assert (m.taxable, m.waiting) == (None, "type Ann's Form 8606 basis carried from 2025")


def test_a_basis_past_what_the_iras_held_leaves_nothing_of_a_conversion_taxed(db, monkeypatch):
    """Form 8606 line 10: the basis's share is at most the whole (1.000), so a conversion of
    everything the IRAs held is untaxed when the basis is larger, never taxed less than nothing,
    and the rest of the basis carries on."""
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", YEAR - 40)
        ira = _acct(s, u, "IRA", "ira")
        roth = _acct(s, u, "Roth", "roth-ira")
        _txn(s, ira, d(2025, 1, 2), "deposit", "6000")
        _transfer(s, ira, roth, d(2026, 3, 2), "6000")
        b = _book(s, u)
    _carried(monkeypatch, _basis(u, "6500"))
    [m] = _retirement(db, b).conversions
    assert m.taxable == 0


@pytest.mark.parametrize("deposit, taxable", [("100", None), ("101", D("0.00"))])
def test_iras_worth_nothing_in_all_give_the_basis_no_share(db, monkeypatch, deposit, taxable):
    """When the IRAs' year-end value and what left them come to nothing (a fee took what was
    left), there is no share to take; above nothing there is."""
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", YEAR - 40)
        ira = _acct(s, u, "IRA", "ira")
        roth = _acct(s, u, "Roth", "roth-ira")
        _txn(s, ira, d(2025, 1, 2), "deposit", deposit)
        _txn(s, ira, d(2025, 2, 2), "fee", "-100")
        _transfer(s, ira, roth, d(2026, 3, 2), "50")
        b = _book(s, u)
    _carried(monkeypatch, _basis(u, "6500"))
    [m] = _retirement(db, b).conversions
    assert m.taxable == taxable


def test_a_joint_books_conversion_takes_its_owners_iras_and_basis_alone(db, monkeypatch):
    """Form 8606 is a person's own (S8.6): Ann's conversion is taxed by her basis over her
    IRAs, not over John's too; John's by his. Each IRA is named "IRA": they are told apart by
    account, never by name."""
    with db.tx(unscoped="test") as s:
        ann, john = _user(s, "Ann", YEAR - 40), _user(s, "John", YEAR - 40)
        hers, his = _acct(s, ann, "IRA", "ira"), _acct(s, john, "IRA", "ira")
        roth_a, roth_b = _acct(s, ann, "Roth", "roth-ira"), _acct(s, john, "Roth", "roth-ira")
        _txn(s, hers, d(2025, 1, 2), "deposit", "50000")
        _txn(s, his, d(2025, 1, 2), "deposit", "450000")
        _transfer(s, hers, roth_a, d(2026, 3, 2), "50000")
        _transfer(s, his, roth_b, d(2026, 3, 2), "45000")
        b = _book(s, ann, john)
    _carried(monkeypatch, {"basis8606": {ann: "6500", john: "9000"}})
    by_to = {m.toAccount + m.fromId: m.taxable for m in _retirement(db, b).conversions}
    # Ann: 50,000 − 6,500 (all of hers converted); John: 45,000 − 9,000 × 45,000 / 450,000.
    assert by_to == {"Roth" + hers: D("43500.00"), "Roth" + his: D("44100.00")}


def test_this_years_nondeductible_contributions_add_to_the_basis(db, monkeypatch):
    """Form 8606 line 1 (S8.6): a backdoor Roth, 7,000 put in an IRA and not deducted, then
    converted, is taxed nothing with no basis carried; a split contribution counts its
    nondeductible part, the year's by its contribution year."""
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", YEAR - 40)
        ira = _acct(s, u, "IRA", "ira")
        roth = _acct(s, u, "Roth", "roth-ira")
        _txn(s, ira, d(2026, 1, 10), "deposit", "7000", deductible=False)
        part = _txn(s, ira, d(2027, 3, 1), "deposit", "1000", contributionYear=2026)
        for amount, mark in (("400", True), ("600", False)):
            s.add(Split(id=ids.new_id("Split"), transactionId=part.id, amount=D(amount),
                        deductible=mark))  # fmt: skip
        _txn(s, ira, d(2025, 6, 1), "deposit", "500", deductible=False)  # last year's
        _transfer(s, ira, roth, d(2026, 2, 1), "7000")
        b = _book(s, u)
    _carried(monkeypatch, _basis(u, "0"))
    ret = _retirement(db, b)
    [basis] = ret.bases
    assert (basis.carried, basis.nondeductible, basis.undecided) == (0, D("7600"), 0)
    [m] = ret.conversions
    # 7,600 × 7,000 / (500 at the year's end + 7,000 converted) is past the whole: none taxed.
    assert (m.taxable, m.waiting) == (0, None)


def test_a_conversion_waits_while_a_contribution_is_undecided(db, monkeypatch):
    """R3.11: a contribution not yet marked is never read as deductible: its owner's
    conversion waits, saying for what; another owner's goes on."""
    with db.tx(unscoped="test") as s:
        ann, john = _user(s, "Ann", YEAR - 40), _user(s, "John", YEAR - 40)
        hers, his = _acct(s, ann, "IRA", "ira"), _acct(s, john, "IRA", "ira")
        roth = _acct(s, ann, "Roth", "roth-ira")
        roth_b = _acct(s, john, "Roth", "roth-ira")
        _txn(s, hers, d(2026, 1, 10), "deposit", "7000")
        _txn(s, his, d(2025, 1, 10), "deposit", "1000")
        _transfer(s, hers, roth, d(2026, 2, 1), "7000")
        _transfer(s, his, roth_b, d(2026, 2, 1), "1000")
        b = _book(s, ann, john)
    _carried(monkeypatch, {"basis8606": {ann: "0", john: "0"}})
    got = {m.fromId: (m.taxable, m.waiting) for m in _retirement(db, b).conversions}
    assert got == {
        hers: (None, "mark whether each of Ann's IRA contributions was deductible"),
        his: (D("1000.00"), None),
    }


def test_a_filers_undecided_contributions_are_counted_and_a_deleted_parts_mark_is_not(
    db, monkeypatch
):
    """S8.6: each contribution, or live part of a split one, still to decide is counted; a part
    taken away leaves no mark behind."""
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", YEAR - 40)
        ira = _acct(s, u, "IRA", "ira")
        _txn(s, ira, d(2026, 1, 10), "deposit", "1000")
        _txn(s, ira, d(2026, 2, 10), "deposit", "2000")
        split = _txn(s, ira, d(2026, 3, 10), "deposit", "3000")
        s.add(Split(id=ids.new_id("Split"), transactionId=split.id, amount=D(3000),
                    deductible=False))  # fmt: skip
        gone = Split(id=ids.new_id("Split"), transactionId=split.id, amount=D(3000))
        s.add(gone)
        s.flush()
        gone.mark_deleted(u)
        b = _book(s, u)
    _carried(monkeypatch, _basis(u, "0"))
    [basis] = _retirement(db, b).bases
    assert (basis.nondeductible, basis.undecided) == (D("3000"), 2)


def test_a_conversion_is_its_iras_whichever_half_is_read_first(db, monkeypatch):
    """The Roth account read first (made first, named first), its half of the transfer is
    read before the IRA's: the conversion still leaves the IRA, and takes its owner's basis."""
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", YEAR - 40)
        roth = _acct(s, u, "A Roth", "roth-ira")
        ira = _acct(s, u, "Z IRA", "ira")
        _txn(s, ira, d(2025, 1, 2), "deposit", "6000")
        _transfer(s, ira, roth, d(2026, 3, 2), "6000")
        b = _book(s, u)
    _carried(monkeypatch, _basis(u, "6500"))
    [m] = _retirement(db, b).conversions
    assert (m.fromId, m.taxable) == (ira, 0)


# ---------- income (S8.4, S8.5) ----------


def _income(db, book):
    with db.tx(unscoped="test") as s:
        return panels.income(s, s.get(TaxBook, book.id))


def _instrument(s, symbol: str, cls: str = "equity") -> str:
    i = Instrument(id=ids.new_id("Instr"), symbol=_unique(symbol), instrumentClass=cls)
    s.add(i)
    s.flush()
    return i.id


def _reward(s, account: str, iid: str, day, value) -> None:
    """Coins received as income, and the lot they make at their value (its basis), if known."""
    t = _txn(s, account, day, "reward", "0", instrumentId=iid, quantity=D("0.01"))
    s.add(Lot(id=ids.new_id("Lot"), accountId=account, instrumentId=iid, acquiredOn=day,
              quantity=D("0.01"), transactionId=t.id, basisMissing=value is None,
              costBasis=None if value is None else D(value)))  # fmt: skip
    s.flush()


def test_interest_is_summed_by_payer_largest_first_over_the_years_days(db):
    """A payer is an account, named with its institution, or its name alone without one; the
    year runs from its first day through its last; a payer whose interest nets to nothing isn't
    listed; deleted rows and accounts not taxed count nothing (S8.5)."""
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", 1980)
        ally = _acct(s, u, "A savings", "savings", institution="Ally")
        own = _acct(s, u, "Credit union", "checking")
        none = _acct(s, u, "Netted", "checking", institution="Netted Bank")
        ira = _acct(s, u, "IRA", "ira", institution="Ira Bank")
        _txn(s, ally, d(2026, 1, 1), "interest", "10.25")
        _txn(s, ally, d(2026, 12, 31), "interest", "5.00")
        _txn(s, ally, d(2025, 12, 31), "interest", "1000")
        _txn(s, ally, d(2027, 1, 1), "interest", "1000")
        _txn(s, ally, d(2026, 6, 1), "interest", "1000", deletedAt=ACCEPTED, deletedById=SYSTEM)
        _txn(s, own, d(2026, 6, 1), "interest", "20.00")
        _txn(s, none, d(2026, 6, 1), "interest", "7.00")
        _txn(s, none, d(2026, 7, 1), "interest", "-7.00")
        _txn(s, ira, d(2026, 6, 1), "interest", "99")
        b = _book(s, u)
    inc = _income(db, b)
    assert [(p.label, p.interest) for p in inc.payers] == [
        ("Ally · A savings", D("15.25")),
        ("Credit union", D("20.00")),
    ]
    assert inc.interest == D("35.25")


def test_dividends_by_kind_and_by_payer(db):
    """Ordinary dividends include qualified ones and those untyped; a reinvested dividend's income
    is its dividend row, the buy counting none (S2.5.1); each account is a payer, its figures by
    box; a return of capital is its own box (3), no dividend (S8.5)."""
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", 1980)
        small = _acct(s, u, "A small", "brokerage", institution="Alpha Co")
        big = _acct(s, u, "B big", "brokerage", institution="Zed Co")
        x = _instrument(s, "SCHD")
        _txn(s, small, d(2026, 3, 1), "dividend", "10", instrumentId=x)
        _txn(s, small, d(2026, 4, 1), "dividend", "20", instrumentId=x, dividendType="qualified")
        _txn(s, small, d(2026, 5, 1), "return-of-capital", "500", instrumentId=x)
        _txn(s, small, d(2026, 5, 2), "return-of-capital", "-25", instrumentId=x)
        _txn(s, big, d(2026, 3, 1), "dividend", "100", instrumentId=x, dividendType="ordinary")
        _txn(s, big, d(2026, 3, 2), "dividend", "200", instrumentId=x, dividendType="qualified")
        _txn(s, big, d(2026, 6, 1), "dividend", "40", instrumentId=x)
        _txn(s, big, d(2026, 6, 1), "reinvest", "-40", instrumentId=x, quantity=D(1),
             price=D(40))  # fmt: skip
        _txn(s, big, d(2026, 7, 1), "capital-gain", "30", instrumentId=x)
        _txn(s, big, d(2026, 8, 1), "capital-gain", "3", instrumentId=x)
        b = _book(s, u)
    inc = _income(db, b)
    assert (inc.ordinary, inc.qualified) == (D("370"), D("220"))
    assert (inc.capitalGainDistributions, inc.returnOfCapital) == (D("33"), D("525"))
    # Each account its own payer, by its label, its figures by box (S8.5).
    assert [
        (p.label, p.form, p.ordinary, p.qualified, p.capitalGain, p.returnOfCapital)
        for p in inc.payers
    ] == [
        ("Alpha Co · A small", "1099-DIV", D("30"), D("20"), D("0"), D("525")),
        ("Zed Co · B big", "1099-DIV", D("340"), D("200"), D("33"), D("0")),
    ]


def test_foreign_tax_by_payer_and_coins_received_by_account_largest_first(db):
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", 1980)
        small = _acct(s, u, "A small", "brokerage", institution="Alpha Co")
        big = _acct(s, u, "B big", "brokerage", institution="Zed Co")
        # A name that already says its institution isn't named twice.
        joint = _acct(s, u, "Zed Co joint", "brokerage", institution="ZED CO")
        x = _instrument(s, "VXUS")
        _txn(s, joint, d(2026, 6, 1), "foreign-tax", "-1.00", instrumentId=x)
        _txn(s, small, d(2026, 6, 1), "foreign-tax", "-2.00", instrumentId=x)
        _txn(s, big, d(2026, 6, 1), "foreign-tax", "-3.00", instrumentId=x)
        _txn(s, big, d(2026, 9, 1), "foreign-tax", "-4.50", instrumentId=x)
        _txn(s, big, d(2026, 10, 1), "dividend", "40", instrumentId=x)
        one = _acct(s, u, "A Exchange", "crypto-exchange", institution="Ex")
        two = _acct(s, u, "B Exchange", "crypto-exchange", institution="Ex")
        eth = _instrument(s, "ETH", "crypto")
        _reward(s, one, eth, d(2026, 4, 1), "10.00")
        _reward(s, two, eth, d(2026, 4, 1), "20.00")
        _reward(s, two, eth, d(2026, 5, 1), "25.00")
        _reward(s, two, eth, d(2026, 5, 2), None)
        b = _book(s, u)
    inc = _income(db, b)
    assert inc.foreignTax == [
        ("Zed Co · B big", D("7.50")),
        ("Alpha Co · A small", D("2.00")),
        ("Zed Co joint", D("1.00")),
    ]
    assert inc.crypto == [("B Exchange", D("45.00")), ("A Exchange", D("10.00"))]


# ---------- deductions and estimated payments (S8.7) ----------


def _deductions(db, book):
    with db.tx(unscoped="test") as s:
        tags, quarters = panels.deductions(s, s.get(TaxBook, book.id))
    return {t.tag: (t.label, t.total, t.count, t.withDocuments) for t in tags}, tags, quarters


def _category(s, key: str) -> str:
    return s.scalars(select(Category.id).where(Category.builtIn == key)).one()


def _custom_category(s, name: str, tag: str | None) -> str:
    c = Category(createdById=SYSTEM, id=ids.new_id("Cat"), name=name, kind="expense", taxTag=tag)
    s.add(c)
    s.flush()
    return c.id


def _split(s, txn: Transaction, category: str | None, amount, deleted=False) -> None:
    s.add(Split(id=ids.new_id("Split"), transactionId=txn.id, categoryId=category,
                amount=D(amount), deletedAt=ACCEPTED if deleted else None,
                deletedById=SYSTEM if deleted else None))  # fmt: skip
    s.flush()


def _document(s, owner: str, item: str, kind="transaction", deleted=False) -> None:
    r = Document(id=ids.new_id("Docmt"), ownerId=owner, fileName="r.pdf",
                mediaType="application/pdf", size=1, sha256="0" * 64, fileId="f")  # fmt: skip
    s.add(r)
    s.flush()
    s.add(DocumentLink(linkedById=SYSTEM, documentId=r.id, kind=kind, itemId=item,
                      deletedAt=ACCEPTED if deleted else None,
                      deletedById=SYSTEM if deleted else None))  # fmt: skip
    s.flush()


def test_a_tagged_categorys_spending_counts_positive_over_the_years_days(db):
    """Each tax tag's total over the year, its first and last days too, spending counting
    positive and a refund against it; how many rows, and how many with a document; a tag with no
    label of its own shows as itself; largest first (S8.7)."""
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", 1980)
        card = _acct(s, u, "Card", "credit-card")
        doctor = _category(s, "health.doctor")
        gifts = _custom_category(s, "Gifts", "charitable")
        odd = _custom_category(s, "Odd", "odd-tag")
        plain = _custom_category(s, "Plain", None)
        a = _txn(s, card, d(2026, 1, 1), "withdrawal", "-240", categoryId=doctor)
        _txn(s, card, d(2026, 12, 31), "deposit", "40", categoryId=doctor)
        _txn(s, card, d(2025, 12, 31), "withdrawal", "-1000", categoryId=doctor)
        _txn(s, card, d(2027, 1, 1), "withdrawal", "-1000", categoryId=doctor)
        _txn(
            s,
            card,
            d(2026, 6, 1),
            "withdrawal",
            "-1000",
            categoryId=doctor,
            deletedAt=ACCEPTED,
            deletedById=SYSTEM,
        )
        g = _txn(s, card, d(2026, 6, 1), "withdrawal", "-300", categoryId=gifts)
        _txn(s, card, d(2026, 6, 2), "withdrawal", "-5", categoryId=odd)
        _txn(s, card, d(2026, 6, 3), "withdrawal", "-77", categoryId=plain)
        _document(s, u, a.id)
        _document(s, u, g.id, deleted=True)
        _document(s, u, g.id, kind="account")
        b = _book(s, u)
    got, tags, _ = _deductions(db, b)
    assert got == {
        "medical": ("Medical and dental", D("200"), 2, 1),
        "charitable": ("Charitable gifts", D("300"), 1, 0),
        "odd-tag": ("odd-tag", D("5"), 1, 0),
    }
    assert [t.tag for t in tags] == ["charitable", "medical", "odd-tag"]


def test_a_split_counts_as_its_transaction_does_but_not_in_a_loan(db):
    """A spending split counts positive under its own category's tag; a deleted split counts
    nothing, nor a split of a loan's payment, which its schedule splits (S8.7, S1.9.3)."""
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", 1980)
        card = _acct(s, u, "Card", "credit-card")
        loan = _acct(s, u, "Loan", "mortgage")
        doctor = _category(s, "health.doctor")
        t = _txn(s, card, d(2026, 4, 2), "withdrawal", "-100")
        _split(s, t, doctor, "-60")
        _split(s, t, None, "-40")
        _split(s, t, doctor, "-9", deleted=True)
        _document(s, u, t.id)
        p = _txn(s, loan, d(2026, 4, 3), "transfer", "500")
        _split(s, p, doctor, "-11")
        _txn(s, loan, d(2026, 4, 4), "transfer", "-12", categoryId=doctor)
        b = _book(s, u)
    got, _, _ = _deductions(db, b)
    assert got == {"medical": ("Medical and dental", D("60"), 1, 1)}


def test_a_loans_payments_count_their_tagged_parts_as_recorded_in_the_year(db, monkeypatch):
    """A loan's payments, split by its schedule: the parts filed under a tax-tagged category
    count (interest, property tax from escrow); untagged parts (principal, PMI) and parts of
    nothing don't; a payment only assumed as scheduled, or outside the year, isn't one made
    (S8.7, S1.9.3)."""
    from moolakata.loans import Payment

    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", 1980)
        loan = _acct(s, u, "Mortgage", "mortgage")
        paid = _txn(s, loan, d(2026, 2, 1), "transfer", "640")
        _document(s, u, paid.id)
        b = _book(s, u)
    pays = [
        Payment(d(2026, 2, 1), D(640), principal=D(500), interest=D(100), escrowTax=D(30),
                pmi=D(10), transactionId=paid.id),
        Payment(d(2026, 3, 1), D(99), interest=D(99), assumed=True),
        Payment(d(2025, 12, 31), D(1000), interest=D(1000)),
        Payment(d(2027, 1, 1), D(1000), interest=D(1000)),
        Payment(d(2026, 6, 1), D(20), escrowTax=D(20)),
        Payment(d(2026, 12, 31), D(1), interest=D(1)),
        Payment(d(2026, 1, 1), D(2), interest=D(2)),
    ]  # fmt: skip
    monkeypatch.setattr(panels.loans, "history", lambda s, a: (pays, []))
    got, _, _ = _deductions(db, b)
    assert got == {
        "loan-interest": ("Loan interest", D("103"), 3, 1),
        "property-tax": ("Property tax", D("50"), 2, 1),
    }


def test_a_book_without_accounts_has_no_deductions_but_its_estimated_payments(db):
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", 1980)
        b = _book(s, u)
        _payments(s, b)
    got, _, quarters = _deductions(db, b)
    assert got == {}
    assert quarters == QUARTERS


def _payments(s, book) -> None:
    fed = Filing(id=ids.new_id("Filng"), bookId=book.id, jurisdiction="federal", form="1040")
    il = Filing(id=ids.new_id("Filng"), bookId=book.id, jurisdiction="state", form="IL-1040",
                place="IL")  # fmt: skip
    st = Filing(id=ids.new_id("Filng"), bookId=book.id, jurisdiction="state", form="X")
    s.add_all([fed, il, st])
    s.flush()
    for f, q, amount, gone in (
        (fed, 2, "200", False),
        (fed, 1, "100", False),
        (fed, 1, "50", False),
        (fed, 3, "999", True),
        (il, 4, "40", False),
        (st, 1, "10", False),
    ):
        s.add(EstimatedPayment(id=ids.new_id("EstPy"), filingId=f.id, quarter=q,
                               amount=D(amount), deletedAt=ACCEPTED if gone else None,
                               deletedById=SYSTEM if gone else None))  # fmt: skip
    s.flush()


# By where, then quarter, then amount: a quarter may be paid in parts.
QUARTERS = [
    ("Federal", 1, D("50")),
    ("Federal", 1, D("100")),
    ("Federal", 2, D("200")),
    ("IL", 4, D("40")),
    ("State", 1, D("10")),
]


# ---------- giving, education, students, gifts, loans (S8.9–S8.12, S8.14.5.3) ----------


def test_giving_is_the_accepted_filers_donations_in_the_books_year(db, monkeypatch):
    asked = []
    monkeypatch.setattr(panels.giving, "donations", lambda s, who, y: asked.append((who, y)))
    with db.tx(unscoped="test") as s:
        ann, john = _user(s, "Ann", 1980), _user(s, "John", 1980)
        b = _book(s, john, ann, pending={john})
        panels.giving_panel(s, b)
    assert asked == [([ann], YEAR)]


def _plans(monkeypatch, by_account: dict) -> None:
    """Each 529's plan, beneficiary, contributions and withdrawals, by account name."""
    ed = panels.education
    monkeypatch.setattr(ed, "plan_of", lambda s, a: by_account[a.name].get("plan"))
    monkeypatch.setattr(ed, "beneficiary", lambda s, plan: plan and plan.beneficiary)
    monkeypatch.setattr(ed, "contributions", lambda s, a: by_account[a.name].get("rows", []))
    monkeypatch.setattr(ed, "withdrawals", lambda s, a: by_account[a.name].get("years", []))


def _plan(name: str | None, person_id="p", deduction=None):
    from types import SimpleNamespace as NS

    who = None if name is None else NS(id=person_id, name=name)
    return NS(beneficiary=who, stateDeduction=deduction)


def _row(name: str, day, amount, five_year=False):
    from moolakata.education import ContributionRow

    return ContributionRow("t", day, D(amount), "owner", name, None, five_year)


def _year(year: int, taken, expenses="0", not_covered="0", rolled="0"):
    from moolakata.education import WithdrawalYear

    return WithdrawalYear(year, D(taken), D(expenses), D(not_covered), D(rolled))


def test_education_lists_each_529_with_the_years_contributions_and_withdrawals(db, monkeypatch):
    """Contributions summed by contributor, in the book's year only; the year's withdrawals
    with their expenses and what they don't cover; a plan without a beneficiary or a
    deduction shows neither (S8.10)."""
    _plans(monkeypatch, {
        "Kid 529": {
            "plan": _plan("Kid", deduction=D("500")),
            "rows": [
                _row("Grandma", d(2026, 1, 1), "100"),
                _row("Grandma", d(2026, 12, 31), "50"),
                _row("Ann", d(2026, 6, 1), "70"),
                _row("Ann", d(2025, 12, 31), "1000"),
                _row("Zed", d(2027, 1, 1), "1000"),
            ],
            "years": [_year(2025, "9"), _year(2026, "800", "600", "50", "150"), _year(2027, "8")],
        },
        "Spare 529": {"plan": _plan(None), "years": [_year(2025, "9")]},
        "No plan 529": {},
    })  # fmt: skip
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", 1980)
        for name in ("Kid 529", "Spare 529", "No plan 529"):
            _acct(s, u, name, "529")
        _acct(s, u, "Brokerage", "brokerage")
        b = _book(s, u)
        rows = {r.account: r for r in panels.education_panel(s, b)}
    assert set(rows) == {"Kid 529", "Spare 529", "No plan 529"}
    kid = rows["Kid 529"]
    assert (kid.beneficiary, kid.stateDeduction) == ("Kid", D("500"))
    assert kid.contributions == [("Ann", D("70")), ("Grandma", D("150"))]
    assert (kid.distributions, kid.expenses, kid.notCovered) == (D(800), D(600), D(50))
    assert kid.rolledOver == D(150), "a rollover covers its part (S1.8.3)"
    spare = rows["Spare 529"]
    assert (spare.beneficiary, spare.stateDeduction, spare.contributions) == ("—", None, [])
    assert (spare.distributions, spare.expenses, spare.notCovered) == (0, 0, 0)
    assert (rows["No plan 529"].beneficiary, rows["No plan 529"].stateDeduction) == ("—", None)


def _dependents(monkeypatch, *people) -> None:
    from types import SimpleNamespace as NS

    deps = [NS(row=NS(student=student), person=NS(id=pid, name=name))
            for pid, name, student in people]  # fmt: skip
    monkeypatch.setattr(panels.dependents, "listed", lambda s, book: deps)


def _tax_document(s, book, form: str, direction="received") -> None:
    filing = None
    if direction == "filed":
        filing = Filing(id=ids.new_id("Filng"), bookId=book.id, jurisdiction="federal",
                        form="1040")  # fmt: skip
        s.add(filing)
        s.flush()
    s.add(TaxDocument(id=ids.new_id("TxDoc"), bookId=book.id, direction=direction, form=form,
                      filingId=filing and filing.id))  # fmt: skip
    s.flush()


def test_students_take_the_1098ts_received_in_turn_and_their_529_withdrawals(db, monkeypatch):
    """1098-Ts name the college, not the student: as many students have theirs as arrived, in
    the order listed; each student's withdrawals are the year's from 529s naming them
    (S8.14.5.3)."""
    _dependents(monkeypatch, ("p1", "Kim", True), ("p0", "Tod", False), ("p2", "Lee", True),
                ("p3", "Max", True))  # fmt: skip
    _plans(monkeypatch, {
        "Kim 529": {"plan": _plan("Kim", "p1"), "years": [_year(2025, "5"), _year(2026, "300")]},
        "Kim 529 b": {"plan": _plan("Kim", "p1"), "years": [_year(2026, "25")]},
        "Lee 529": {"plan": _plan("Lee", "p2"), "years": [_year(2027, "7")]},
        "Nobody 529": {"plan": _plan(None), "years": [_year(2026, "9")]},
    })  # fmt: skip
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", 1980)
        for name in ("Kim 529", "Kim 529 b", "Lee 529", "Nobody 529"):
            _acct(s, u, name, "529")
        _acct(s, u, "Brokerage", "brokerage")
        b = _book(s, u)
        _tax_document(s, b, "1098-T")
        _tax_document(s, b, "1098-T")
        _tax_document(s, b, "1098-T", direction="filed")
        _tax_document(s, b, "1099-INT")
        got = panels.students(s, b)
    assert [(x.name, x.received1098T, x.withdrawals529) for x in got] == [
        ("Kim", True, D("325")),
        ("Lee", True, 0),
        ("Max", False, 0),
    ]


def test_a_529_and_its_student_as_stored(db):
    """The plan, its beneficiary, the year's deposits and withdrawals, a five-year election,
    the student claimed and their 1098-T, a loan's payment and the giving, all read from the
    book's own rows: the panels each read them in the session given."""
    from moolakata import people
    from moolakata.store.entities.education import Contribution, EducationPlan
    from moolakata.store.entities.taxes import TaxBookDependent

    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", 1980)
        kid = people.make(s, "Kid", "male", birth_date=dt.date(2006, 1, 1), owner_id=SYSTEM).id
        a = _acct(s, u, "Kid 529", "529")
        s.add(EducationPlan(id=ids.new_id("EdPln"), accountId=a, beneficiaryId=kid,
                            stateDeduction=D("500")))  # fmt: skip
        t = _txn(s, a, d(2026, 2, 1), "deposit", "10000")
        s.add(Contribution(id=ids.new_id("Cntrb"), transactionId=t.id, fiveYear=True))
        _txn(s, a, d(2026, 8, 1), "withdrawal", "-200")
        _txn(s, _acct(s, u, "Mortgage", "mortgage"), d(2025, 3, 1), "transfer", "1000")
        b = _book(s, u)
        s.add(TaxBookDependent(id=ids.new_id("TxDep"), bookId=b.id, personId=kid,
                               claimedAs="qualifying child", student=True))  # fmt: skip
        _tax_document(s, b, "1098-T")
        [row] = panels.education_panel(s, b)
        [student] = panels.students(s, b)
        flagged, elections = panels.gifts_panel(s, b)
        [loan] = panels.loans_panel(s, b)
        given = panels.giving_panel(s, b)
    assert (row.account, row.beneficiary, row.contributions, row.stateDeduction) == (
        "Kid 529",
        "Kid",
        [("Ann", D("10000"))],
        D("500"),
    )
    assert (row.distributions, row.expenses, row.notCovered) == (D(200), 0, D(200))
    assert (student.name, student.received1098T, student.withdrawals529) == ("Kid", True, 200)
    assert flagged == []
    assert [plain(e) for e in elections] == [
        "Ann's 2026 five-year election to Kid 529: year 1 of 5, $2,000 a year"
    ]
    assert (loan.account, loan.interest, loan.pmi, loan.propertyTax) == ("Mortgage", 0, 0, 0)
    # Money, even with no payment in the year: exact amounts (S13.8.2), never a bare 0.
    assert {type(v) for v in (loan.interest, loan.pmi, loan.propertyTax)} == {D}
    assert given == []


def test_no_students_means_no_rows(db, monkeypatch):
    _dependents(monkeypatch, ("p0", "Tod", False))
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", 1980)
        b = _book(s, u)
        assert panels.students(s, b) == []


def test_gifts_over_the_exclusion_and_the_five_year_elections_still_running(db, monkeypatch):
    """Each person given more than the exclusion by an accepted filer; and each five-year 529
    election of the filers' own 529s in its five years, the book's year counted from the
    contribution's (S8.11)."""
    from types import SimpleNamespace as NS

    monkeypatch.setattr(panels.gifts, "spending", lambda s, uid, y: NS(
        flagged=[(NS(name=f"Kid of {uid[-4:]}"), D("20000"), D("19000"))] if y == YEAR else []
    ))  # fmt: skip
    _plans(monkeypatch, {
        "Ann 529": {"rows": [
            _row("Ann", d(2022, 12, 31), "10003", five_year=True),
            _row("Ann", d(2021, 6, 1), "5000", five_year=True),
            _row("Gran", d(2026, 1, 1), "95000", five_year=True),
            _row("Gran", d(2027, 1, 1), "95000", five_year=True),
            _row("Ann", d(2026, 3, 1), "500"),
        ]},
        "Gone 529": {"rows": [_row("Ann", d(2026, 3, 1), "50000", five_year=True)]},
        "John 529": {"rows": [_row("John", d(2026, 3, 1), "50000", five_year=True)]},
    })  # fmt: skip
    with db.tx(unscoped="test") as s:
        ann, john = _user(s, "Ann", 1980), _user(s, "John", 1980)
        _acct(s, ann, "Ann 529", "529")
        _acct(s, ann, "Gone 529", "529", deletedAt=ACCEPTED, deletedById=SYSTEM)
        _acct(s, ann, "Brokerage", "brokerage")
        _acct(s, john, "John 529", "529")
        b = _book(s, john, ann, pending={john})
        flagged, elections = panels.gifts_panel(s, b)
    assert [(g.giver, g.person, g.given, g.exclusion) for g in flagged] == [
        ("Ann", f"Kid of {ann[-4:]}", D("20000"), D("19000"))
    ]
    assert [plain(e) for e in elections] == [
        "Ann's 2022 five-year election to Ann 529: year 5 of 5, $2,001 a year",
        "Gran's 2026 five-year election to Ann 529: year 1 of 5, $19,000 a year",
    ]


def test_a_loans_row_sums_the_years_recorded_payments_and_names_what_secures_it(db, monkeypatch):
    """A mortgage's or HELOC's 1098 and a student loan's 1098-E: the interest, PMI and escrowed
    property tax of the year's payments made, never those only assumed as scheduled; other
    loans have no such form (S8.12)."""
    from types import SimpleNamespace as NS

    from moolakata.loans import Payment
    from moolakata.store.entities.assets import Item

    pays = [
        Payment(d(2026, 1, 1), D(0), interest=D(100), pmi=D(10), escrowTax=D(30)),
        Payment(d(2026, 12, 31), D(0), interest=D(1), pmi=D(2), escrowTax=D(3)),
        Payment(d(2026, 6, 1), D(0), interest=D(500), pmi=D(50), escrowTax=D(70), assumed=True),
        Payment(d(2025, 12, 31), D(0), interest=D(900)),
        Payment(d(2027, 1, 1), D(0), interest=D(900)),
    ]
    monkeypatch.setattr(panels.loans, "history", lambda s, a: (pays, []))
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", 1980)
        house = _acct(s, u, "House", "real-estate")
        it = Item(createdById=SYSTEM, id=ids.new_id("Item"), accountId=house, name="12 Elm St",
                  acquiredOn=d(2020, 1, 1), costBasis=D(1))  # fmt: skip
        s.add(it)
        for name, type_ in (("Mortgage", "mortgage"), ("HELOC", "heloc"),
                            ("School", "student-loan"), ("Car", "auto-loan")):  # fmt: skip
            _acct(s, u, name, type_)
        b = _book(s, u)
        secured = {"Mortgage": it.id, "HELOC": None}
        monkeypatch.setattr(panels.loans, "loan_of", lambda s, a: (
            NS(securedById=secured[a.name], points=None) if a.name in secured else None
        ))  # fmt: skip
        rows = {r.account: r for r in panels.loans_panel(s, b)}
    assert set(rows) == {"Mortgage", "HELOC", "School"}
    m = rows["Mortgage"]
    assert (m.kind, m.interest, m.pmi, m.propertyTax, m.securedBy) == (
        "1098",
        D(101),
        D(12),
        D(33),
        "12 Elm St",
    )
    assert (rows["HELOC"].kind, rows["HELOC"].securedBy) == ("1098", None)
    assert (rows["School"].kind, rows["School"].securedBy) == ("1098-E", None)
    assert (m.points, m.pointsPurpose) == (0, None)


@pytest.mark.parametrize(
    ("purpose", "year", "points"),
    [
        ("purchase", 2025, D(0)),  # paid in 2026: none the year before
        ("purchase", 2026, D(2400)),  # all in the year paid
        ("refinance", 2026, D(220)),  # 11 of the 120 payments (Feb to Dec): 2,400 x 11/120
        ("refinance", 2027, D(240)),  # a whole year's 12
        ("refinance", 2028, D(1940)),  # paid off on Mar 1: the 23 before counted, the rest
        ("refinance", 2029, D(0)),  # after the payoff, none
    ],
)
def test_a_mortgages_points_on_its_row_by_purpose(db, monkeypatch, purpose, year, points):
    """S1.9.6, S8.12: points that bought the home in the year paid; a refinance's spread
    evenly over its payments, what's left in the year it was paid off, then none."""
    from types import SimpleNamespace as NS

    from moolakata import loans as L

    t = L.Terms(D(100000), d(2026, 1, 1), 120, D(6))
    paid_off = L.Payment(d(2028, 3, 1), D(100000), principal=D(100000))
    monkeypatch.setattr(panels.loans, "history", lambda s, a: ([paid_off], []))
    monkeypatch.setattr(panels.loans, "terms_of", lambda s, row: t)
    row = NS(securedById=None, points=D(2400), pointsPaidOn=d(2026, 1, 1), pointsPurpose=purpose)
    monkeypatch.setattr(panels.loans, "loan_of", lambda s, a: row)
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", 1980)
        _acct(s, u, "Mortgage", "mortgage")
        b = _book(s, u, year=year)
        [m] = panels.loans_panel(s, b)
    assert (m.points, m.pointsPurpose) == (points, purpose if points else None)


# ---------- the spouses whose accounts count for wash sales (S3.8) ----------


def _marry(s, a: str, b: str, start=None, end=None, confirmed=True) -> None:
    from moolakata import people
    from moolakata.store.entities.education import Relationship

    at = ACCEPTED if confirmed else None
    s.add(Relationship(id=ids.new_id("Rltn"), person1Id=people.of_user(s, a).id,
                       person2Id=people.of_user(s, b).id, relation="spouse", fromDate=start,
                       toDate=end, confirmed1At=at, confirmed2At=at))  # fmt: skip
    s.flush()


def test_a_spouse_at_any_time_in_the_year_brings_their_accounts(db):
    """Filing separately, a filer's wash sales reach the accounts of whoever was married to
    them on the year's first day, its last, or from a day in it; a spouse who is a filer too,
    or one married before or after the year only, brings none (S3.8)."""
    with db.tx(unscoped="test") as s:
        ann = _user(s, "Ann", 1980)
        jan = _user(s, "Jan", 1980)  # until March: married on January 1
        dec = _user(s, "Dec", 1980)  # from November: married on December 31
        mid = _user(s, "Mid", 1980)  # March to September: married from a day in the year
        old = _user(s, "Old", 1980)  # ended on the year's first day
        new = _user(s, "New", 1980)  # from the next year
        unconfirmed = _user(s, "Unconfirmed", 1980)
        _marry(s, ann, jan, d(2010, 1, 1), d(2026, 3, 1))
        _marry(s, ann, mid, d(2026, 3, 1), d(2026, 9, 1))
        _marry(s, ann, dec, d(2026, 11, 1))
        _marry(s, ann, old, d(2000, 1, 1), d(2026, 1, 1))
        _marry(s, ann, new, d(2027, 1, 1))
        _marry(s, ann, unconfirmed, d(2026, 2, 1), confirmed=False)
        accounts = {}
        for who, name in ((jan, "Jan"), (dec, "Dec"), (mid, "Mid"), (old, "Old"),
                          (new, "New"), (unconfirmed, "Unconfirmed")):  # fmt: skip
            accounts[name] = _acct(s, who, f"{name} brokerage", "brokerage")
            _acct(s, who, f"{name} closed", "brokerage", deletedAt=ACCEPTED, deletedById=SYSTEM)
        _acct(s, dec, "Dec IRA", "ira")
        b = _book(s, ann)
        got = [a.name for a in panels.spouse_accounts(s, b)]
    order = sorted([(jan, "Jan"), (dec, "Dec"), (mid, "Mid")])
    assert sorted(got) == sorted(["Jan brokerage", "Dec brokerage", "Dec IRA", "Mid brokerage"])
    # Spouse by spouse, in a fixed order.
    assert [n.split()[0] for n in got if n != "Dec IRA"] == [n for _, n in order]


def test_a_spouse_filing_on_the_same_book_brings_nothing_more(db):
    with db.tx(unscoped="test") as s:
        ann, john = _user(s, "Ann", 1980), _user(s, "John", 1980)
        _marry(s, ann, john, d(2010, 1, 1))
        _acct(s, john, "John brokerage", "brokerage")
        b = _book(s, ann, john)
        assert panels.spouse_accounts(s, b) == []


# ---------- the panels as sent: each panel's figures carried to the page (S8.5–S8.17) ----------


def _panels(db, book):
    """The book's panels as the page gets them, worked out over its rows."""
    from moolakata.ui import taxpanels

    with db.tx(unscoped="test") as s:
        return taxpanels._build(s, s.get(TaxBook, book.id))


def test_the_panels_interest_total_is_its_payers_sum(db):
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", 1980)
        ally = _acct(s, u, "A savings", "savings", institution="Ally")
        own = _acct(s, u, "Credit union", "checking")
        _txn(s, ally, d(2026, 6, 30), "interest", "15.25")
        _txn(s, own, d(2026, 6, 1), "interest", "20.00")
        b = _book(s, u)
    p = _panels(db, b).income
    assert ([(x.label, x.form, x.interest) for x in p.payers], p.interestTotal) == (
        [("Ally · A savings", "1099-INT", D("15.25")), ("Credit union", "1099-INT", D("20.00"))],
        D("35.25"),
    )


def test_a_limit_met_exactly_is_not_passed_and_names_no_other_account(db):
    """S8.6: what a person put in up to their limit, or the Roth IRA amount their MAGI allows,
    exactly, is not over it; one account alone under a limit names no others it is held
    across."""
    with db.tx(unscoped="test") as s:
        ann, bob = _user(s, "Ann", YEAR - 40), _user(s, "Bob", YEAR - 40)
        _txn(s, _acct(s, ann, "Ann Roth", "roth-ira"), d(2026, 3, 1), "deposit", "4500")
        _txn(s, _acct(s, bob, "Bob IRA", "ira"), d(2026, 3, 1), "deposit", "7500")
        b = _book(s, ann, bob)
        b.magi = D("246000")  # 4,500 each, of 2026's joint $242,000 to $252,000
        s.flush()
    got = {
        c.account: (c.contributed, c.limit, c.personTotal, c.across, c.over, c.rothAllowed,
                    c.rothOver)
        for c in _panels(db, b).retirement.contributions
    }  # fmt: skip
    assert got == {
        "Ann Roth": (D(4500), D(7500), D(4500), None, False, D(4500), False),
        "Bob IRA": (D(7500), D(7500), D(7500), None, False, None, False),
    }


def test_the_panels_carry_each_filers_8606_basis_and_a_conversions_taxed_part_or_its_wait(db):
    """S8.6, S8.17: the basis last year's return carried for one filer, none for the other;
    a conversion taxed but for its share of the basis, and one waiting for the basis."""
    import json

    with db.tx(unscoped="test") as s:
        ann, bob = _user(s, "Ann", YEAR - 40), _user(s, "Bob", YEAR - 40)
        last = _book(s, ann, year=YEAR - 1)
        carried = json.dumps({"basis8606": {ann: "1000"}})
        s.add(Filing(id=ids.new_id("Filng"), bookId=last.id, jurisdiction="federal",
                     form="Form 1040", carried=carried))  # fmt: skip
        for who, name in ((ann, "Ann"), (bob, "Bob")):
            ira = _acct(s, who, f"{name} IRA", "ira")
            roth = _acct(s, who, f"{name} Roth", "roth-ira")
            _txn(s, ira, d(2025, 1, 2), "deposit", "4000")
            _transfer(s, ira, roth, d(2026, 3, 2), "1000")
        b = _book(s, ann, bob)
    r = _panels(db, b).retirement
    assert {x.owner: (x.carried, x.nondeductible, x.undecided) for x in r.bases} == {
        "Ann": (D(1000), 0, 0),
        "Bob": (None, 0, 0),
    }
    got = {
        m.fromAccount: (m.date, m.toAccount, m.amount, m.taxable, m.waiting) for m in r.conversions
    }
    assert got == {
        # 1,000 of the 3,000 left and the 1,000 converted: 250 of it untaxed.
        "Ann IRA": (d(2026, 3, 2), "Ann Roth", D(1000), D("750.00"), None),
        "Bob IRA": (d(2026, 3, 2), "Bob Roth", D(1000), None,
                    "type Bob's Form 8606 basis carried from 2025"),
    }  # fmt: skip


def test_the_panels_name_each_dependents_relation_and_age(db):
    """S8.14.5.3: a dependent's relation to the filers and their age on Dec 31, either
    unknown when the household doesn't say."""
    from moolakata import people
    from moolakata.store.entities.education import Relationship
    from moolakata.store.entities.taxes import TaxBookDependent

    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", 1980)
        kid = people.make(s, "Kid", "male", birth_date=dt.date(2014, 1, 1), owner_id=SYSTEM).id
        pat = people.make(s, "Pat", "female", owner_id=SYSTEM).id
        s.add(Relationship(id=ids.new_id("Rltn"), person1Id=people.of_user(s, u).id,
                           person2Id=kid, relation="child", confirmed1At=ACCEPTED,
                           confirmed2At=ACCEPTED))  # fmt: skip
        b = _book(s, u)
        for pid, claim in ((kid, "qualifying child"), (pat, "qualifying relative")):
            s.add(TaxBookDependent(id=ids.new_id("TxDep"), bookId=b.id, personId=pid,
                                   claimedAs=claim))  # fmt: skip
        s.flush()
    got = [(x.name, x.relation, x.age, x.under17, x.under13) for x in _panels(db, b).dependents]
    assert got == [("Kid", "son", 12, True, True), ("Pat", None, None, False, False)]


def test_the_panels_list_each_estimated_payment_by_where_quarter_and_amount(db):
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", 1980)
        b = _book(s, u)
        _payments(s, b)
    got = [(q.jurisdiction, q.quarter, q.amount) for q in _panels(db, b).estimated]
    assert got == QUARTERS


def test_the_giving_panel_sets_apart_what_isnt_deductible_and_counts_acknowledgments_missing(
    db,
):
    """S8.9: gifts to deductible organizations, totaled; a QCD apart; a written
    acknowledgment wanted for each deductible gift of $250 or more, missing until marked."""
    from moolakata.store.entities.giving import Donation, Organization

    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", 1980)
        org = Organization(id=ids.new_id("Orgzn"), ownerId=u, name="Food bank")
        s.add(org)
        s.flush()
        for day, kind, amount, acked in (
            (d(2026, 2, 1), "cash", "300", False),
            (d(2026, 3, 1), "cash", "400", False),
            (d(2026, 4, 1), "cash", "500", True),
            (d(2026, 5, 1), "cash", "100", False),
            (d(2026, 6, 1), "qcd", "1000", False),
        ):
            s.add(Donation(id=ids.new_id("Dnatn"), ownerId=u, date=day, kind=kind,
                           amount=D(amount), organizationId=org.id,
                           acknowledged=acked))  # fmt: skip
        s.flush()
        b = _book(s, u)
    g = _panels(db, b).giving
    row = lambda x: (x.date, x.name, x.kindLabel, x.amount, x.deductible, x.needsAck,  # noqa: E731
                     x.acknowledged)  # fmt: skip
    assert [row(x) for x in g.apart] == [
        (d(2026, 6, 1), "Food bank", "QCD from an IRA", D(1000), False, False, False)
    ]
    assert [x.amount for x in g.deductible] == [D(100), D(500), D(400), D(300)]
    assert (g.deductibleTotal, g.missingAcks) == (D(1300), 2)


def test_the_panels_carry_a_529s_state_deduction(db):
    from moolakata.store.entities.education import EducationPlan

    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", 1980)
        a = _acct(s, u, "Kid 529", "529")
        s.add(EducationPlan(id=ids.new_id("EdPln"), accountId=a, stateDeduction=D("500")))
        s.flush()
        b = _book(s, u)
    [e] = _panels(db, b).education
    assert (e.account, e.beneficiary, e.stateDeduction) == ("Kid 529", "—", D(500))


def test_the_panels_name_what_secures_a_loan_and_its_points_purpose(db):
    """S1.9.6, S8.12: the home a mortgage names, and the points that bought it, deducted in
    the year paid."""
    from moolakata.store.entities.accounts import Loan
    from moolakata.store.entities.assets import Item

    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", 1980)
        house = _acct(s, u, "House", "real-estate")
        it = Item(createdById=SYSTEM, id=ids.new_id("Item"), accountId=house, name="12 Elm St",
                  acquiredOn=d(2026, 1, 1), costBasis=D(1))  # fmt: skip
        s.add(it)
        m = _acct(s, u, "Mortgage", "mortgage")
        s.add(Loan(id=ids.new_id("Loan"), accountId=m, principal=D(300000),
                   startDate=d(2026, 1, 1), termMonths=360, rate=D(6), points=D(2400),
                   pointsPaidOn=d(2026, 1, 1), pointsPurpose="purchase",
                   securedById=it.id))  # fmt: skip
        s.flush()
        b = _book(s, u)
    [x] = _panels(db, b).loans
    assert (x.account, x.form, x.securedBy, x.points, x.pointsPurpose) == (
        "Mortgage",
        "1098",
        "12 Elm St",
        D(2400),
        "purchase",
    )

"""The Dashboard (requirements S12.2.1): the allocation by asset class (with a portfolio's,
S5.2.4), the recurring transactions coming up, and what needs attention beyond what
test_figures covers: giving behind its pace, stale valuations, and sources that need
attention."""

import datetime as dt
from decimal import Decimal

import pytest
from conftest import make_user, sign_in
from edits import giving_plan, make, saved, share
from kept_words import told
from test_accounts import add, new_account

from moolakata import clock, ids
from moolakata.ids import SYSTEM
from moolakata.store.entities.accounts import Account, Holding, Instrument
from moolakata.store.entities.connector import Connection, Connector
from moolakata.store.entities.prices import PriceSource

T0 = dt.datetime(2026, 9, 20, 12, tzinfo=dt.UTC)


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


@pytest.fixture
def jane(server, frozen):
    make_user(server, "jane")
    return sign_in(server, "jane")


def dash(c) -> dict:
    r = c.get("/ui/api/dashboard")
    assert r.status_code == 200, r.text
    return r.json()


def made(r) -> dict:
    assert r.status_code == 200, r.text
    return r.json()


def _worded(a: dict) -> dict:
    """A Needs Attention line with its headline by its code and values (N6, S17.3.11): the
    words are test_messages' to check."""
    return {**a, "text": told(a["text"])}


def _behind(a: dict) -> tuple:
    """A giving-behind headline: its code, how far behind, and its share as a number."""
    code, values = told(a["text"])
    return code, values["behind"], Decimal(values["share"])


def attention(c, kind: str) -> list[dict]:
    return [_worded(a) for a in dash(c)["attention"] if a["kind"] == kind]


# ---- Allocation (S5.2.4) ----


def test_an_allocation_puts_each_part_in_its_class_and_shares_what_is_held():
    """Each holding in the class a projection grows it by (S6.4.2.2); a real-estate item real
    estate, any other item and an option other; what is owed and a part with no price take no
    share; the classes in their order, each with its share to a tenth."""
    from decimal import Decimal as D
    from types import SimpleNamespace as NS

    from moolakata import projections

    insts = {
        "vxus": NS(instrumentClass="etf", symbol="VXUS", name="Total International Stock"),
        "bnd": NS(instrumentClass="etf", symbol="BND", name="Total Bond Market"),
        "vti": NS(instrumentClass="etf", symbol="VTI", name="Total Stock Market"),
    }
    s = NS(get=lambda _cls, i: insts[i])

    def part(kind, value, iid=None, metal=None, type=""):
        return NS(kind=kind, value=None if value is None else D(value), accountType=type,
                  position=NS(instrumentId=iid), item=NS(metal=metal))  # fmt: skip

    parts = [
        part("security", "500", "vti"),
        part("security", "200", "vxus"),
        part("security", "100", "bnd"),
        part("security", None, "vti"),  # no price: counts nothing
        part("cash", "150"),
        part("cash", "-250", type="credit-card"),  # a card's balance owed: no share
        part("option", "-30"),  # a short option: no share
        part("item", "300", type="real-estate"),
        part("item", "40", metal="gold", type="precious-metals"),
        part("item", "60", type="vehicle"),
        part("option", "10"),
        part("loan", "-900", type="mortgage"),
    ]
    assert projections.allocation(s, parts) == [
        ("usStocks", D(500), D("36.8")),
        ("intlStocks", D(200), D("14.7")),
        ("bonds", D(100), D("7.4")),
        ("cash", D(150), D("11.0")),
        ("realEstate", D(300), D("22.1")),
        ("metals", D(40), D("2.9")),
        ("other", D(70), D("5.1")),
    ]
    assert projections.allocation(s, [part("cash", "-5"), part("loan", "-9")]) == []
    # A dollar held is held: anything worth more than nothing takes its share.
    assert projections.allocation(s, [part("cash", "1"), part("cash", "0")]) == [
        ("cash", D(1), D("100.0"))
    ]
    # Each part's class, a loan none whatever its account (S5.2.4).
    assert [projections.allocation_class(s, p) for p in parts] == [
        "usStocks", "intlStocks", "bonds", "usStocks", "cash", "cash", "other", "realEstate",
        "metals", "other", "other", None,
    ]  # fmt: skip
    assert projections.allocation_class(s, part("loan", "5", type="real-estate")) is None


def test_the_dashboard_and_a_portfolio_show_the_allocation_of_what_they_hold(server, jane):
    new_account(jane, openingBalance="1000.00", openingDate="2026-01-01")
    new_account(
        jane, name="Card", type="credit-card", mask="5555", openingBalance="-200.00",
        openingDate="2026-01-01",
    )  # fmt: skip
    home = new_account(jane, name="Home", type="real-estate")
    made(make(jane, "Item", accountId=home["id"], name="House", acquiredOn="2024-01-10",
              costBasis="3000"))  # fmt: skip
    want = [
        {"assetClass": "cash", "value": "1000.00", "weight": "25.0"},
        {"assetClass": "realEstate", "value": "3000.00", "weight": "75.0"},
    ]
    assert dash(jane)["allocation"] == want
    got = jane.get("/ui/api/portfolios/all/holdings")
    assert got.status_code == 200, got.text
    assert got.json()["allocation"] == want


# ---- Upcoming (S7.5, S12.2.1) ----


def test_upcoming_lists_each_series_next_date_in_the_coming_month_soonest_first(jane):
    bank = new_account(jane, openingBalance="5000.00", openingDate="2026-01-01")
    card = new_account(
        jane, name="Card", type="credit-card", mask="5555", openingBalance="0.00",
        openingDate="2026-01-01",
    )  # fmt: skip
    for m in (6, 7, 8, 9):
        add(jane, bank["id"], "-2410.77", f"2026-{m:02d}-01", payee="Rocket Mortgage")
        add(jane, card["id"], "-15.49", f"2026-{m:02d}-05", payee="Netflix")
        add(jane, bank["id"], "-80.00", f"2026-{m - 4:02d}-10", payee="Gym")  # ended in May
    for day in ("2026-08-14", "2026-08-28", "2026-09-11"):
        add(jane, bank["id"], "4820.00", day, kind="deposit", payee="Acme Corp Payroll")
    got = dash(jane)["upcoming"]
    assert [(u["payee"], u["date"], u["every"], u["amount"]) for u in got] == [
        ("Acme Corp Payroll", "2026-09-25", "2 weeks", "4820.00"),
        ("Rocket Mortgage", "2026-10-01", "month", "-2410.77"),
        ("Netflix", "2026-10-05", "month", "-15.49"),
    ]


def test_upcoming_leaves_out_investing_accounts_and_keeps_five(jane):
    from moolakata.ui import dashboard

    bank = new_account(jane, openingBalance="5000.00", openingDate="2026-01-01")
    broker = new_account(jane, name="Broker", type="brokerage")
    for m in (6, 7, 8, 9):
        add(jane, broker["id"], "-5.00", f"2026-{m:02d}-02", payee="Fee")
        for k in range(dashboard.UPCOMING_ROWS + 1):
            add(
                jane, bank["id"], "-1.00", f"2026-{m:02d}-{k + 2:02d}", payee=f"Sub {'ABCDEFGH'[k]}"
            )
    got = dash(jane)["upcoming"]
    assert [u["payee"] for u in got] == [
        f"Sub {'ABCDEFGH'[k]}" for k in range(dashboard.UPCOMING_ROWS)
    ]


def test_a_cash_accounts_transfer_out_is_upcoming_and_the_cards_side_is_not(server, jane):
    """S7.6.1: a card payment from checking is money out of checking; the card's side of it,
    a transfer in, is not counted again."""
    from moolakata.store.entities.accounts import Transaction

    bank = new_account(jane, openingBalance="5000.00", openingDate="2026-01-01")
    card = new_account(jane, name="Card", type="credit-card", mask="5555")
    with server.db.tx(unscoped="test") as s:
        for m in (6, 7, 8, 9):
            pair = [
                Transaction(createdById=SYSTEM,
                            id=ids.new_id("Txn"), accountId=aid, date=dt.date(2026, m, 12),
                            kind="transfer", amount=amount, payee="Card payment")
                for aid, amount in ((bank["id"], -300), (card["id"], 300))
            ]  # fmt: skip
            s.add_all(pair)
            s.flush()
            pair[0].transferId, pair[1].transferId = pair[1].id, pair[0].id
    got = dash(jane)["upcoming"]
    assert [(u["payee"], u["amount"]) for u in got] == [("Card payment", "-300.00")]


def test_upcoming_finds_a_series_in_the_last_fifteen_months_of_live_transactions(server, jane):
    """S7.5.1: a series is found in the last 15 months (15 calendar months back, that day
    counted) of
    the account's transactions, deleted ones aside. A payment older counts toward nothing,
    so not toward the usual amount either. Read as the server, where only `_upcoming`'s own
    filter keeps a deleted transaction out."""
    from moolakata.budgets import recurring
    from moolakata.store.entities.accounts import Transaction
    from moolakata.ui import dashboard

    today = T0.date()
    edge = recurring.since(today)
    accts = [new_account(jane, name=n, openingBalance="100.00", openingDate="2025-01-01")
             for n in ("Club", "Gym", "Pool")]  # fmt: skip

    def txn(acct, day, amount, payee, deleted=False):
        return Transaction(createdById=SYSTEM,
                           id=ids.new_id("Txn"), accountId=acct["id"], date=day, kind="withdrawal",
                           amount=Decimal(amount), payee=payee,
                           deletedAt=T0 if deleted else None,
                           deletedById=SYSTEM if deleted else None)  # fmt: skip

    with server.db.tx(unscoped="test") as s:
        for acct, oldest in zip(accts, (edge, edge - dt.timedelta(days=1), None), strict=True):
            payee = acct["name"]
            # $10, $10 and $12 on the 25th, the usual $10; $14 more makes the usual $11.
            for m, amount in ((6, "-10"), (7, "-10"), (8, "-12")):
                s.add(txn(acct, dt.date(2026, m, 25), amount, payee, deleted=oldest is None))
            if oldest:
                s.add(txn(acct, oldest, "-14", payee))
        s.flush()
        mine = [s.get(Account, a["id"]) for a in accts]
        got = dashboard._upcoming(s, mine, today)
    assert [(u.payee, u.date, u.amount) for u in got] == [
        ("Club", dt.date(2026, 9, 25), Decimal("-11")),  # its oldest on the window's first day
        ("Gym", dt.date(2026, 9, 25), Decimal("-10")),  # its oldest a day before that
    ]  # Pool's, all deleted: none


# ---- To categorize and lots without a basis (S12.2.1) ----


def _kinds(c, *kinds: str) -> list[dict]:
    return [_worded(a) for a in dash(c)["attention"] if a["kind"] in kinds]


def test_to_categorize_counts_each_money_in_or_out_left_without_a_category(server, jane):
    """S12.2.1: what needs a category is each deposit or withdrawal in an account the reader
    may change, with no category, not a transfer and not split into categorized parts; one
    the reader may only read is another's to categorize."""
    from test_budgets import cats

    make_user(server, "john", sex="male")
    john = sign_in(server, "john")
    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    theirs = new_account(john, name="John's")
    add(john, theirs["id"], "-5.00", "2026-09-02", payee="Corner shop")
    share(john, "account", theirs["id"], users={jane_id: "read"})
    bank = new_account(jane, openingBalance="1000.00", openingDate="2026-01-01")
    savings = new_account(jane, name="Savings", type="savings")
    cat = cats(jane)
    add(
        jane, bank["id"], "-40.00", "2026-09-01", payee="Grocer", categoryId=cat["Food › Groceries"]
    )
    add(jane, bank["id"], "-300.00", "2026-09-03", payee="To savings")
    moved = add(jane, savings["id"], "300.00", "2026-09-03", kind="deposit", payee="From checking")
    assert moved["transferId"], "the two sides of a move between her accounts, paired"
    add(jane, bank["id"], "-175.00", "2026-09-04", payee="City Utilities",
        splits=[{"amount": "-100.00", "categoryId": cat["Food › Dining out"]},
                {"amount": "-75.00", "categoryId": cat["Food › Groceries"]}])  # fmt: skip
    assert _kinds(jane, "uncategorized") == []
    add(jane, bank["id"], "-12.00", "2026-09-05", payee="Kiosk")
    assert _kinds(jane, "uncategorized") == [
        {"kind": "uncategorized", "count": 1, "text": ("headline.uncategorized", {"n": 1}),
         "link": "/ui/transactions?category=none"},
    ]  # fmt: skip
    add(jane, bank["id"], "25.00", "2026-09-06", kind="deposit", payee="Refund")
    assert _kinds(jane, "uncategorized") == [
        {"kind": "uncategorized", "count": 2, "text": ("headline.uncategorized", {"n": 2}),
         "link": "/ui/transactions?category=none"},
    ]  # fmt: skip


def _listed_to_categorize(c) -> list[str]:
    r = c.get("/ui/api/transactions", params={"filter": '{"category": null}'})
    assert r.status_code == 200, r.text
    return sorted(t["payee"] for t in r.json()["items"])


def test_to_categorize_counts_interest_left_without_a_category_as_its_list_does(jane):
    """S7.3.1, S12.2.1: the Dashboard's count is of what its link lists: interest left
    without a category is to categorize as a withdrawal is (GH #852)."""
    bank = new_account(jane, openingBalance="1000.00", openingDate="2026-01-01")
    add(jane, bank["id"], "1.25", "2026-09-01", kind="interest", payee="Interest paid")
    assert _listed_to_categorize(jane) == ["Interest paid"]
    assert [a["count"] for a in _kinds(jane, "uncategorized")] == [1]


def test_to_categorize_counts_a_split_with_a_part_left_without_a_category(jane):
    """S7.3.1: a transaction is uncategorized while a split of it has no category (GH #852)."""
    from test_budgets import cats

    bank = new_account(jane, openingBalance="1000.00", openingDate="2026-01-01")
    cat = cats(jane)
    add(jane, bank["id"], "-175.00", "2026-09-04", payee="City Utilities",
        splits=[{"amount": "-100.00", "categoryId": cat["Food › Dining out"]},
                {"amount": "-75.00"}])  # fmt: skip
    assert _listed_to_categorize(jane) == ["City Utilities"]
    assert [a["count"] for a in _kinds(jane, "uncategorized")] == [1]


def test_to_categorize_and_a_missing_basis_leave_out_what_was_deleted(server, jane):
    """What needs a category or a basis counts nothing deleted: a deleted transaction, a
    deleted lot; and a transaction whose parts were all deleted needs its category again.
    Read as the server, where only `_attention`'s own filters keep deleted rows out and an
    account the reader may only read is left to its writers; a cash line holding an
    instrument is never to categorize, whatever its kind."""
    from types import SimpleNamespace

    from moolakata.store.entities.accounts import Lot, Split, Transaction
    from moolakata.ui import dashboard

    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    bank = new_account(jane, openingBalance="1000.00", openingDate="2026-01-01")
    other = new_account(jane, name="Read only", openingBalance="0.00", openingDate="2026-01-01")
    gone = dt.datetime(2026, 9, 10, tzinfo=dt.UTC)

    def txn(day, acct=bank, **kw):
        return Transaction(id=ids.new_id("Txn"), accountId=acct["id"], payee="Shop",
                           date=dt.date(2026, 9, day), amount=Decimal("-10"),
                           **{"createdById": SYSTEM, "kind": "withdrawal", **kw})  # fmt: skip

    def lot(held, **kw):
        return Lot(id=ids.new_id("Lot"), accountId=held.accountId, instrumentId=held.instrumentId,
                   acquiredOn=held.date, quantity=Decimal(1), transactionId=held.id,
                   basisMissing=True, **kw)  # fmt: skip

    with server.db.tx(unscoped="test") as s:
        fund = Instrument(id=ids.new_id("Instr"), symbol="XDASHZ", instrumentClass="mutual-fund")
        s.add(fund)
        s.flush()
        live, deleted, unsplit = (
            txn(1),
            txn(2, deletedAt=gone, deletedById=SYSTEM if gone is not None else None),
            txn(3),
        )
        # A buy: its lot is held, as the line counts only lots still held.
        held = txn(4, instrumentId=fund.id, kind="buy", quantity=Decimal(1))
        elsewhere = txn(5, other, instrumentId=fund.id)
        s.add_all([live, deleted, unsplit, held, elsewhere])
        s.flush()
        s.add(Split(id=ids.new_id("Split"), transactionId=unsplit.id, amount=Decimal("-10"),
                    deletedAt=gone, deletedById=SYSTEM if gone is not None else None))  # fmt: skip
        s.add_all(
            [
                lot(held),
                lot(held, deletedAt=gone, deletedById=SYSTEM if gone is not None else None),
                lot(elsewhere),
            ]
        )
        s.flush()
        caller = SimpleNamespace(id=jane_id, admin=False)
        got = dashboard._attention(s, caller, [], [bank["id"]], T0.date(), False)
    assert [(a.kind, a.count) for a in got if a.kind in ("uncategorized", "basis-missing")] == [
        ("uncategorized", 2),  # `live` and `unsplit`
        ("basis-missing", 1),  # `held`'s live one
    ]


# ---- Reconciled accounts (S1.11, S1.9.4) ----


def test_each_open_checked_account_out_of_step_needs_its_reconcile_tab(server, jane):
    """S1.11.3, S1.11.7.3: an open account whose balance is checked, read by name, needs
    attention once a balance it reported disagrees, or else once its next statement is
    overdue; one closed needs nothing, and doesn't stop those after it."""
    from moolakata.store.entities.accounts import Import

    def made(name, **kw):
        a = new_account(jane, name=name, openingBalance="100.00", openingDate="2026-01-01", **kw)
        return a["id"]

    closed, off, late = made("A Closed"), made("B Off"), made("C Late")
    for aid in (closed, off):  # the bank says 150.00 where MoolaKata has 100.00
        assert (
            make(jane, "Anchr", accountId=aid, date="2026-09-01", balance="150.00").status_code
            == 200
        )
    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    with server.db.tx(unscoped="test") as s:
        s.get(Account, closed).closedOn = dt.date(2026, 9, 10)
        s.get(Account, late).keptBy = '["file"]'
        # Its last statement ended Jul 25: August's was due Aug 25, overdue from Sep 9.
        s.add(Import(id=ids.new_id("Imprt"), accountId=late, userId=jane_id, format="ofx",
                     fileName="jul.ofx", fileHash="x", coveredFrom=dt.date(2026, 6, 26),
                     coveredTo=dt.date(2026, 7, 25)))  # fmt: skip
    assert _kinds(jane, "mismatch", "anchor") == [
        {"kind": "mismatch", "count": 1, "text": ("headline.mismatch", {"account": "B Off"}),
         "link": f"/ui/accounts/{off}/reconcile"},
        {"kind": "anchor", "count": 1,
         "text": ("headline.anchor-overdue",
                  {"account": "C Late", "statement": "the August statement"}),
         "link": f"/ui/accounts/{late}/reconcile"},
    ]  # fmt: skip


# ---- Occasions coming up (S7.7.3) ----


def test_an_occasion_inside_its_reminder_with_nothing_bought_needs_a_gift(jane):
    """S7.7.3: a plan's occasion inside its lead time needs attention until something for each
    receiver is bought: a planned gift isn't enough; one further off needs nothing yet."""

    def plan(name, sex, day, month=9):
        r = make(jane, "GfPln", name=name, sex=sex, birthDate=f"2000-{month:02d}-{day:02d}")
        assert r.status_code == 200, r.text
        return r.json()

    def gift(p, status="planned", **kw):
        r = make(jane, "Gift", description="Book", planId=p["id"], people=p["receivers"],
                 status=status, occasionYear=2026, **kw)  # fmt: skip
        assert r.status_code == 200, r.text

    lisa = plan("Lisa Doe", "female", 29)
    ann = plan("Ann Roe", "female", 27)
    gift(ann)
    gift(plan("Cy Lee", "male", 28), status="bought", cost="35")
    plan("Bob Ray", "male", 1, month=11)  # 42 days off: not yet
    assert _kinds(jane, "occasion") == [
        {"kind": "occasion", "count": 1,
         "text": ("headline.gift-due", {"name": f"{who}'s birthday", "days": n,
                                        "missing": missing}),
         "link": f"/ui/gifts/plans/{p['id']}"}
        for who, n, missing, p in (("Ann Roe", 7, "1 planned, nothing bought", ann),
                                   ("Lisa Doe", 9, "no gift yet", lisa))
    ]  # fmt: skip


# ---- Tax returns (S8.15) ----


def test_a_return_past_its_due_date_and_gains_changed_after_filing_need_the_books_writer(
    server, jane
):
    """S8.15: each return of a book the reader may change that is past its due date, not
    filed, needs attention, named by its place (Federal, or its state's), and so does a year
    whose realized gains changed after its federal return was filed; a book shared to read is
    another's to settle, and doesn't stop those after it (books newest first)."""
    from edits import change

    make_user(server, "john", sex="male")
    john = sign_in(server, "john")
    me = jane.get("/ui/api/session").json()["user"]["id"]
    him = john.get("/ui/api/session").json()["user"]["id"]
    theirs = make(john, "TaxBk", year=2026, filers=[him]).json()
    assert share(john, "tax-book", theirs["id"], users={me: "read"}).status_code == 200
    brk = new_account(jane, name="Brokerage", type="brokerage")
    add(jane, brk["id"], "10000.00", "2024-01-02", kind="deposit")
    add(jane, brk["id"], "-1000.00", "2024-01-05", kind="buy", symbol="VTI", quantity="10",
        price="100")  # fmt: skip
    sale = add(jane, brk["id"], "1500.00", "2025-03-03", kind="sell", symbol="VTI",
               quantity="10", price="150")  # fmt: skip
    older = make(jane, "TaxBk", year=2024, filers=[me]).json()
    assert make(jane, "Filng", bookId=older["id"], form="Form 1040").status_code == 200
    book = make(jane, "TaxBk", year=2025, filers=[me]).json()
    filed = make(jane, "Filng", bookId=book["id"], jurisdiction="federal", form="1040",
                 progress="filed", filedOn="2026-04-10")  # fmt: skip
    assert filed.status_code == 200, filed.text
    state = make(jane, "Filng", bookId=book["id"], jurisdiction="state", place="Ohio",
                 form="IT 1040", dueDate="2026-04-15")  # fmt: skip
    assert state.status_code == 200, state.text
    assert change(jane, "Txn", sale, confirm=True, amount="1600.00").status_code == 200
    assert _kinds(jane, "filing-overdue", "changed-after-filing") == [
        {"kind": "filing-overdue", "count": 1,
         "text": ("headline.filing-overdue", {"place": "Ohio", "where": "state", "year": 2025}),
         "link": "/ui/taxes/filings"},
        {"kind": "changed-after-filing", "count": 1,
         "text": ("headline.changed-after-filing", {"year": 2025}),
         "link": "/ui/taxes/issues"},
        {"kind": "filing-overdue", "count": 1,
         "text": ("headline.filing-overdue", {"place": "", "where": "federal", "year": 2024}),
         "link": "/ui/taxes/filings"},
    ]  # fmt: skip


# ---- Giving against its target (S7.9.6) ----


def _plan(c, **fields):
    return saved(giving_plan(c, 2026, **{"targetKind": "amount", "amount": "1200", **fields}))


def test_giving_behind_its_even_pace_needs_attention(jane):
    _plan(jane)
    (a,) = [x for x in dash(jane)["attention"] if x["kind"] == "giving-behind"]
    # Sep 20 is day 263 of 365: the pace is $865, and nothing given is 0% of the target.
    assert _behind(a) == ("headline.giving-behind", "865.00", 0)
    # Sent as its digits, never a Decimal's exponent form: 0/1200 is 0E+2 to str() (S14.3).
    assert a["text"]["values"]["share"] == "0"
    # Its words by their code, the amount as data and its own piece, never formatted (S12.3).
    assert a["text"]["code"] == "headline.giving-behind"
    behind = a["text"]["values"]["behind"]
    assert "$" not in str(behind) and round(Decimal(str(behind))) == 865
    assert {"value": "behind", "text": "$865", "type": "money", "style": "whole"} in a["text"][
        "parts"
    ]
    assert a["link"] == "/ui/giving"


def test_giving_on_pace_or_without_a_plan_needs_nothing(server, jane):
    assert attention(jane, "giving-behind") == []
    _plan(jane, amount="100")
    org = made(make(jane, "Orgzn", name="Food Bank"))
    made(make(jane, "Dnatn", organizationId=org["id"], date="2026-09-01", kind="cash",
                amount="80"))  # fmt: skip
    assert attention(jane, "giving-behind") == []


def test_giving_a_dollar_behind_its_pace_needs_attention_and_on_it_nothing(jane):
    """S7.9.6: a dollar behind the even pace is behind; given exactly the pace is not. The
    share of the target is what was given of it, rounded to a whole percent."""
    _plan(jane)
    org = made(make(jane, "Orgzn", name="Food Bank"))

    def give(amount):
        made(make(jane, "Dnatn", organizationId=org["id"], date="2026-09-01", kind="cash",
                  amount=amount))  # fmt: skip

    give("864")  # the pace on Sep 20 is $865
    (a,) = attention(jane, "giving-behind")
    assert (a["count"], a["text"], a["link"]) == (
        1, ("headline.giving-behind", {"behind": "1.00", "share": "0.72"}), "/ui/giving"
    )  # fmt: skip
    give("1")
    assert attention(jane, "giving-behind") == []


def test_a_target_of_one_dollar_is_a_target(jane):
    """S7.9.6: any target above $0 is paced: $1 by Sep 20 is a dollar due."""
    _plan(jane, amount="1")
    (a,) = attention(jane, "giving-behind")
    assert _behind(a) == ("headline.giving-behind", "1.00", 0)


def test_giving_behind_counts_a_fund_as_its_plan_says(jane):
    """S7.9.4: a plan counting a donor-advised fund when it grants counts nothing paid into
    the fund: $864 paid in leaves the whole pace behind."""
    _plan(jane, dafCounted="granted")
    fund = new_account(jane, name="Giving fund", type="daf")
    made(make(jane, "Dnatn", date="2026-03-01", kind="daf-contribution", dafAccountId=fund["id"],
              amount="864"))  # fmt: skip
    (a,) = attention(jane, "giving-behind")
    assert _behind(a) == ("headline.giving-behind", "865.00", 0)


def test_a_percentage_target_is_of_the_income_the_plan_types(jane):
    """S7.9.1: a plan's typed gross income is what its percentage is of, though no income
    transaction says so: 10% of $12,000 is $1,200, $865 by Sep 20."""
    saved(giving_plan(jane, 2026, targetKind="percent", percent="10", incomeBasis="gross",
                      income="12000"))  # fmt: skip
    (a,) = attention(jane, "giving-behind")
    assert _behind(a) == ("headline.giving-behind", "865.00", 0)


# ---- A lot without a cost basis ----


def test_a_lot_moved_in_without_its_basis_needs_its_accounts_writer(jane):
    from test_accounts import FIX, upload

    a = new_account(jane, name="Schwab", type="brokerage", institution="Charles Schwab")
    data = (FIX / "imports" / "schwab-transfer-in.ofx").read_bytes()
    assert upload(jane, a["id"], "transfer.ofx", data)["state"] == "done"
    (got,) = attention(jane, "basis-missing")
    assert (got["text"], got["count"], got["link"]) == (
        ("headline.basis-missing", {"n": 1}), 1, "/ui/positions?basis=none"
    )  # fmt: skip


def test_a_lot_without_its_basis_counts_while_any_of_it_is_held(jane):
    """S12.2.1: a lot still held, whole or in part, counts; one sold whole is gone from the
    line, its sale the Taxes badge's (S12.1.1.1); the line opens Positions, where they are."""
    brk = new_account(jane, name="Brokerage", type="brokerage")
    add(jane, brk["id"], "0.00", "2026-03-02", kind="transfer-in", symbol="VTI", quantity="10",
        transferLots=[{"acquiredOn": "2020-01-02", "quantity": "4"},
                      {"acquiredOn": "2021-01-04", "quantity": "6"}])  # fmt: skip
    assert [(a["count"], a["link"]) for a in attention(jane, "basis-missing")] == [
        (2, "/ui/positions?basis=none")
    ]
    add(jane, brk["id"], "1200.00", "2026-04-01", kind="sell", symbol="VTI", quantity="5",
        price="240")  # fmt: skip
    assert [a["count"] for a in attention(jane, "basis-missing")] == [1]
    add(jane, brk["id"], "1250.00", "2026-05-01", kind="sell", symbol="VTI", quantity="5",
        price="250")  # fmt: skip
    assert attention(jane, "basis-missing") == []


# ---- Stale valuations (S4.3, S1.10.2) ----


def test_a_holding_valued_from_a_stale_statement_needs_its_owner(server, jane):
    acct = new_account(jane, name="Kept", type="brokerage")
    with server.db.tx(unscoped="test") as s:
        s.get(Account, acct["id"]).statementInterval = "none"
        fund = Instrument(id=ids.new_id("Instr"), symbol="XKEPTZ", instrumentClass="mutual-fund")
        s.add(fund)
        s.flush()
        s.add(Holding(id=ids.new_id("Hold"), accountId=acct["id"], instrumentId=fund.id,
                      asOf=dt.date(2025, 7, 1), quantity=10, marketValue=1000))  # fmt: skip
    (a,) = attention(jane, "statement-value-old")
    assert a["text"] == ("headline.statement-value-old", {"account": "Kept"})
    assert a["link"] == f"/ui/accounts/{acct['id']}/holdings"


def test_items_valued_over_a_year_ago_need_their_owner(jane):
    coll = new_account(jane, name="Collectibles", type="collectibles")
    for name, day in (("Watch", "2025-06-01"), ("Pen", "2025-09-01"), ("Coin", "2026-01-01")):
        it = made(make(jane, "Item", accountId=coll["id"], name=name, acquiredOn="2024-01-10",
                        costBasis="1000"))  # fmt: skip
        made(make(jane, "Valtn", itemId=it["id"], date=day, value="1200", source="appraisal"))
    (a,) = attention(jane, "valuation-old")
    assert (
        a["text"] == ("headline.valuation-old", {"account": "Collectibles", "n": 2})
        and a["count"] == 2
    )
    assert a["link"] == f"/ui/accounts/{coll['id']}/items"


def _statement_holding(s, account_id: str, symbol: str) -> None:
    """A holding valued from a statement of Jul 1, 2025: stale on Sep 20, 2026 (S4.3)."""
    fund = Instrument(id=ids.new_id("Instr"), symbol=symbol, instrumentClass="mutual-fund")
    s.add(fund)
    s.flush()
    s.add(Holding(id=ids.new_id("Hold"), accountId=account_id, instrumentId=fund.id,
                  asOf=dt.date(2025, 7, 1), quantity=10, marketValue=1000))  # fmt: skip


def _statement_to(s, account_id: str, owner_id: str, end: dt.date) -> None:
    from moolakata.store.entities.accounts import Import

    s.add(Import(id=ids.new_id("Imprt"), accountId=account_id, userId=owner_id, format="ofx",
                 fileName="st.ofx", fileHash="x", coveredFrom=end - dt.timedelta(days=30),
                 coveredTo=end))  # fmt: skip


def test_stale_valuations_need_the_owner_of_an_open_account_each_once(server, jane):
    """S4.3, S1.10.2: each of the reader's own open accounts, read by name, needs attention
    once for a holding still valued from a stale statement, unless its next statement is
    overdue (its own line says that), and once for its items valued over a year ago. An
    account closed, or another's shared to read, needs nothing and doesn't stop those after
    it; an account with nothing held needs nothing."""
    make_user(server, "john", sex="male")
    john = sign_in(server, "john")
    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    johns = new_account(john, name="B John's", type="brokerage")
    share(john, "account", johns["id"], users={jane_id: "read"})
    closed, late, empty, kept = (
        new_account(jane, name=name, type="brokerage")["id"]
        for name in ("A Closed", "C Late", "D Empty", "E Kept")
    )
    coins = new_account(jane, name="F Coins", type="collectibles")
    it = made(make(jane, "Item", accountId=coins["id"], name="Coin", acquiredOn="2024-01-10",
                   costBasis="100"))  # fmt: skip
    made(make(jane, "Valtn", itemId=it["id"], date="2025-06-01", value="120", source="appraisal"))
    with server.db.tx(unscoped="test") as s:
        for aid in (closed, johns["id"], late, empty, kept):
            s.get(Account, aid).statementInterval = "monthly"
        s.get(Account, closed).closedOn = dt.date(2026, 9, 1)
        for n, aid in enumerate((closed, johns["id"], late, kept)):
            _statement_holding(s, aid, f"XVAL{n}Z")
        # Late's last statement ended Jul 25: overdue from Sep 9. Empty's and Kept's ended
        # Aug 31: the next is due Oct 15.
        _statement_to(s, late, jane_id, dt.date(2026, 7, 25))
        for aid in (empty, kept):
            _statement_to(s, aid, jane_id, dt.date(2026, 8, 31))
    assert _kinds(jane, "statement-value-old", "valuation-old") == [
        {"kind": "statement-value-old", "count": 1,
         "text": ("headline.statement-value-old", {"account": "E Kept"}),
         "link": f"/ui/accounts/{kept}/holdings"},
        {"kind": "valuation-old", "count": 1,
         "text": ("headline.valuation-old", {"account": "F Coins", "n": 1}),
         "link": f"/ui/accounts/{coins['id']}/items"},
    ]  # fmt: skip


def test_a_statement_value_is_judged_stale_on_the_day_asked(server, jane):
    """S4.3: a holding valued from a statement of Jul 1, 2025 is still current on Jul 2,
    2025, whatever the clock says: what needs attention is judged on the day given."""
    from types import SimpleNamespace

    from moolakata.ui import dashboard

    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    acct = new_account(jane, name="Kept", type="brokerage")
    with server.db.tx(unscoped="test") as s:
        s.get(Account, acct["id"]).statementInterval = "none"
        _statement_holding(s, acct["id"], "XDAYZ")
    with server.db.read(user=jane_id) as s:
        caller = SimpleNamespace(id=jane_id, admin=False)
        visible = [s.get(Account, acct["id"])]
        got = {
            day: [a.kind for a in dashboard._valuations(s, caller, visible, day)]
            for day in (dt.date(2025, 7, 2), T0.date())
        }
    assert got == {dt.date(2025, 7, 2): [], T0.date(): ["statement-value-old"]}


# ---- Stale prices (S12.5) ----


def _held_from_an_old_statement(server, c, symbol: str) -> None:
    acct = new_account(c, name="Kept", type="brokerage")
    with server.db.tx(unscoped="test") as s:
        s.get(Account, acct["id"]).statementInterval = "none"
        fund = Instrument(id=ids.new_id("Instr"), symbol=symbol, instrumentClass="mutual-fund")
        s.add(fund)
        s.flush()
        s.add(Holding(id=ids.new_id("Hold"), accountId=acct["id"], instrumentId=fund.id,
                      asOf=dt.date(2025, 7, 1), quantity=10, marketValue=1000))  # fmt: skip


def test_stale_prices_of_what_the_reader_holds_lead_an_admin_to_prices_and_others_to_accounts(
    server, admin_client, jane
):
    """S12.5: a price stale among what the reader holds needs attention once: an admin, who
    keeps the price sources, is led to them; anyone else to their accounts."""
    assert _kinds(jane, "stale-prices") == [] and _kinds(admin_client, "stale-prices") == []
    _held_from_an_old_statement(server, jane, "XJANEZ")
    assert _kinds(jane, "stale-prices") == [
        {"kind": "stale-prices", "count": 1, "text": ("headline.prices-stale", {}),
         "link": "/ui/accounts"}
    ]  # fmt: skip
    assert _kinds(admin_client, "stale-prices") == [], "the admin holds none of it"
    _held_from_an_old_statement(server, admin_client, "XADMINZ")
    assert _kinds(admin_client, "stale-prices") == [
        {"kind": "stale-prices", "count": 1, "text": ("headline.prices-stale", {}),
         "link": "/ui/settings/prices"}
    ]  # fmt: skip


def test_a_failing_dev_only_source_needs_the_admins_of_a_dev_server(server, admin_client, frozen):
    """S16.16: a dev server's own price source (the stub) failing past the threshold needs the
    admins as any source does; a server not in dev mode doesn't run it."""
    from types import SimpleNamespace

    from moolakata.ui import dashboard

    admin_id = admin_client.get("/ui/api/session").json()["user"]["id"]
    with server.db.tx(unscoped="test") as s:
        ok = clock.now() - dt.timedelta(days=3)
        s.add(PriceSource(createdById=SYSTEM,
                          id=ids.new_id("Src"), name="stub", enabled=True, lastOkAt=ok,
                          lastErrorText="refused"))  # fmt: skip
    with server.db.read(user=admin_id) as s:
        admin = SimpleNamespace(id=admin_id, admin=True)
        got = {
            dev: [(a.text.code, a.text.values)
                  for a in dashboard._attention(s, admin, [], [], T0.date(), dev)
                  if a.kind == "source-failing"]
            for dev in (True, False)
        }  # fmt: skip
    assert got == {True: [("headline.source-failing", {"source": "Dev stub"})], False: []}


# ---- Sources that need attention (S18.5.3, S16.16) ----


def _connection(server, owner_id: str, state: str, label: str) -> str:
    with server.db.tx(unscoped="test") as s:
        row = Connector(pairedById=SYSTEM, id=ids.new_id("Cnctr"), state="paired")
        s.add(row)
        s.flush()
        conn = Connection(id=ids.new_id("Conn"), ownerId=owner_id, connectorId=row.id,
                          driver="ofx-direct", label=label, state=state)  # fmt: skip
        s.add(conn)
        return conn.id


def test_a_connection_failing_needs_its_owner_and_the_owner_of_an_account_it_keeps(server, jane):
    john = make_user(server, "john")
    mine = new_account(jane, name="Joint")
    conn = _connection(server, john.id, "needs-sign-in", "John's bank login")
    johns = sign_in(server, "john")
    (a,) = attention(johns, "connection-failing")
    assert (
        a["text"] == ("headline.connection-failing", {"label": "John's bank login", "needs": "yes"})
        and a["link"] == "/ui/profile"
    )
    assert attention(jane, "connection-failing") == []
    with server.db.tx(unscoped="test") as s:
        s.get(Account, mine["id"]).connectionId = conn
        s.get(Connection, conn).state = "failing"
    assert [a["text"] for a in attention(jane, "connection-failing")] == [
        ("headline.connection-failing", {"label": "John's bank login", "needs": "no"})
    ]
    with server.db.tx(unscoped="test") as s:
        s.get(Connection, conn).state = "ok"
    assert attention(jane, "connection-failing") == []


def test_a_price_source_failing_past_the_threshold_needs_the_admins(server, admin_client, frozen):
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    with server.db.tx(unscoped="test") as s:
        ok = clock.now() - dt.timedelta(hours=47)
        s.add(PriceSource(createdById=SYSTEM,
                          id=ids.new_id("Src"), name="tiingo", enabled=True, lastOkAt=ok,
                          lastErrorText="HTTP 401"))  # fmt: skip
    assert attention(admin_client, "source-failing") == []
    clock.fix(T0 + dt.timedelta(hours=2))
    (a,) = attention(admin_client, "source-failing")
    assert (
        a["text"] == ("headline.source-failing", {"source": "Tiingo"})
        and a["link"] == "/ui/settings/prices"
    )
    assert attention(jane, "source-failing") == []


def test_a_price_source_failing_for_exactly_the_threshold_needs_nothing_yet(
    server, admin_client, frozen
):
    """S16.16: a source needs the admins once it has failed for longer than the threshold
    (two days by default); for exactly the threshold it doesn't yet, and a second more it
    does, once."""
    with server.db.tx(unscoped="test") as s:
        s.add(PriceSource(createdById=SYSTEM, id=ids.new_id("Src"), name="tiingo", enabled=True,
                          lastOkAt=T0 - dt.timedelta(days=2),
                          lastErrorText="HTTP 401"))  # fmt: skip
    assert attention(admin_client, "source-failing") == []
    clock.fix(T0 + dt.timedelta(seconds=1))
    assert attention(admin_client, "source-failing") == [
        {"kind": "source-failing", "count": 1,
         "text": ("headline.source-failing", {"source": "Tiingo"}),
         "link": "/ui/settings/prices"}
    ]  # fmt: skip


@pytest.mark.parametrize("reverse", [False, True], ids=["as-stored", "reversed"])
def test_connections_needing_attention_are_the_readers_live_ones_by_label(server, jane, reverse):
    """S18.5.3: the reader's own Connections, and another's keeping a live account of the
    reader's, each once, by label, however the database returns their rows (SQLite's
    `reverse_unordered_selects` turns that order round); a deleted Connection needs nothing,
    nor one keeping only a deleted account of the reader's or another's own account."""
    from sqlalchemy import event

    john = make_user(server, "john")
    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    gone = new_account(jane, name="Gone")
    johns = sign_in(server, "john")
    his = new_account(johns, name="His")
    for state, label in (("failing", "B bank"), ("needs-sign-in", "A bank")):
        _connection(server, jane_id, state, label)
    deleted = _connection(server, jane_id, "failing", "C deleted")
    keeps_gone = _connection(server, john.id, "failing", "D keeps a deleted account")
    keeps_his = _connection(server, john.id, "failing", "E keeps John's")
    with server.db.tx(unscoped="test") as s:
        s.get(Connection, deleted).mark_deleted(SYSTEM, T0)
        s.get(Account, gone["id"]).connectionId = keeps_gone
        s.get(Account, gone["id"]).mark_deleted(SYSTEM, T0)
        s.get(Account, his["id"]).connectionId = keeps_his

    def order(conn):
        conn.exec_driver_sql(f"PRAGMA reverse_unordered_selects = {'ON' if reverse else 'OFF'}")

    event.listen(server.db.engine, "begin", order)
    try:
        got = attention(jane, "connection-failing")
    finally:
        event.remove(server.db.engine, "begin", order)
    assert got == [
        {"kind": "connection-failing", "count": 1,
         "text": ("headline.connection-failing", {"label": "A bank", "needs": "yes"}),
         "link": "/ui/profile"},
        {"kind": "connection-failing", "count": 1,
         "text": ("headline.connection-failing", {"label": "B bank", "needs": "no"}),
         "link": "/ui/profile"},
    ]  # fmt: skip

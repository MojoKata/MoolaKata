"""A budget's monthly totals (requirements S7.3.10, S11.3.1.2): kept by month, account and
category, one set the source's own screens and a linked copy work their figures out from, so
both show the same: a month and its categories, the envelopes and a card's amount owed, the plan's
lines, cash flow and trends. A plan from history stays at the source."""

import datetime as dt
from decimal import Decimal

import pytest
from sqlalchemy import select

from moolakata import clock, exactjson, ids
from moolakata.budgets import add_months, cash_flow_of, figures, trends_of
from moolakata.budgets import totals as bt
from moolakata.ids import SYSTEM
from moolakata.links import records
from moolakata.store.entities.accounts import Account, Category, Split, Transaction
from moolakata.store.entities.budgets import (
    Budget,
    BudgetAccount,
    BudgetLeaveOut,
    BudgetLine,
    BudgetMove,
)
from moolakata.store.entities.projections import Projection

AUG, SEP, OCT = (dt.date(2026, m, 1) for m in (8, 9, 10))
TODAY = dt.date(2026, 10, 20)
T0 = dt.datetime(2026, 8, 1, tzinfo=dt.UTC)


class _World:
    """Checking and a card the budgets count; Savings and a wallet outside them."""

    def __init__(self, s, owner):
        self.s, self.owner = s, owner
        self.acct = {}
        for name, kind in (("Checking", "checking"), ("Card", "credit-card"),
                           ("Savings", "savings"), ("Wallet", "cash")):  # fmt: skip
            a = Account(id=ids.new_id("Acct"), ownerId=owner, name=name, type=kind)
            s.add(a)
            self.acct[name] = a.id
        self.cat = {}
        for name, kind in (("Groceries", "expense"), ("Dining", "expense"), ("Rent", "expense"),
                           ("Repairs", "expense"), ("Salary", "income"),
                           ("Water", "expense")):  # fmt: skip
            c = Category(createdById=SYSTEM, id=ids.new_id("Cat"), name=name, kind=kind)
            s.add(c)
            self.cat[name] = c.id
        s.flush()

    def budget(self, method="tracking"):
        b = Budget(id=ids.new_id("Bdgt"), ownerId=self.owner, name=f"B {method}", method=method,
                   startMonth=AUG)  # fmt: skip
        self.s.add(b)
        self.s.flush()
        for name in ("Checking", "Card"):
            self.s.add(BudgetAccount(budgetId=b.id, accountId=self.acct[name], fromMonth=AUG))
        return b

    def txn(self, acct, day, amount, cat=None, to=None, parts=()):
        amount = Decimal(amount)
        kind = "transfer" if to else "withdrawal" if amount < 0 else "deposit"
        t = Transaction(createdById=SYSTEM, id=ids.new_id("Txn"), accountId=self.acct[acct],
                        date=day, kind=kind, amount=amount,
                        categoryId=cat and self.cat[cat])  # fmt: skip
        self.s.add(t)
        if to:
            o = Transaction(createdById=SYSTEM, id=ids.new_id("Txn"), accountId=self.acct[to],
                            date=day, kind="transfer", amount=-amount)  # fmt: skip
            self.s.add(o)
            self.s.flush()
            t.transferId, o.transferId = o.id, t.id
        self.s.flush()
        for key, part in parts:
            self.s.add(Split(id=ids.new_id("Split"), transactionId=t.id,
                             categoryId=self.cat[key], amount=Decimal(part)))  # fmt: skip
        self.s.flush()
        return t

    def history(self, b):
        """Three months of pay, spending on both accounts, a card payment between them, money
        moved out to Savings with no category, an uncategorized charge, a split, a refund and a
        transaction the budget leaves out."""
        for m in (AUG, SEP, OCT):
            self.txn("Checking", m.replace(day=1), "5000", "Salary")
            self.txn("Checking", m.replace(day=3), "-1500", "Rent")
            self.txn("Card", m.replace(day=5), "-320.55", "Groceries")
            self.txn("Checking", m.replace(day=6), "-80", "Groceries")
            self.txn("Card", m.replace(day=4), "-45", "Dining")
            self.txn("Checking", m.replace(day=20), "300", to="Card")  # paying the card
        self.txn("Checking", dt.date(2026, 9, 9), "-200", to="Savings")  # to sort
        self.txn("Checking", dt.date(2026, 9, 12), "75", to="Savings")
        self.txn("Card", dt.date(2026, 9, 14), "-19.99")  # uncategorized
        self.txn(
            "Card", dt.date(2026, 9, 15), "-90", parts=(("Groceries", "-60"), ("Dining", "-30"))
        )
        self.txn("Card", dt.date(2026, 10, 7), "25", "Groceries")  # a refund
        self.txn("Checking", dt.date(2026, 10, 8), "-700", "Repairs")
        out = self.txn("Checking", dt.date(2026, 10, 9), "-999", "Dining")
        self.s.add(BudgetLeaveOut(budgetId=b.id, transactionId=out.id, createdAt=T0))

    def plan(self, b):
        def line(cat, amount, start=AUG, **kw):
            self.s.add(BudgetLine(id=ids.new_id("BdgLn"), budgetId=b.id, categoryId=self.cat[cat],
                                  fromMonth=start, amount=Decimal(amount), **kw))  # fmt: skip

        line("Groceries", "400", rollover=True)
        line("Groceries", "450", SEP, rollover=True)
        line("Rent", "1500")
        line("Salary", "5000")
        line("Water", "600", cadence="year")
        line("Repairs", "100", target=Decimal(600), heldInId=self.acct["Savings"])
        self.s.add(BudgetMove(id=ids.new_id("BdgMv"), budgetId=b.id, month=SEP,
                              fromCategoryId=self.cat["Rent"], toCategoryId=self.cat["Groceries"],
                              amount=Decimal(50), createdById=self.owner))  # fmt: skip
        self.s.flush()


def _crossed(
    s, b, src: bt.Source, shared: set[str], alone: bool = False, readable: frozenset = frozenset()
) -> bt.Copy:
    """The budget as a linked copy holds it for a viewer the accounts `shared` are shared with
    (`alone`: with them alone of the budget's two people), who may read the projections
    `readable`: its rows as records cross (records.py), its totals as the source works them out
    for the viewer, through JSON."""
    from moolakata.links.serve import Item

    def item(i: str, kind: str, viewers: set[str]) -> Item:
        return Item(i, kind, "", "", "", viewers)

    items = {b.id: item(b.id, "budget", {"v", "w"})}
    items |= {a: item(a, "account", {"v"} if alone else {"v", "w"}) for a in shared}
    rows: dict[str, list[dict]] = {}
    for source in records.sources({"budget"}):
        for r in records.read(s, source, [b.id], [], None, 10**15, None, items):
            rows.setdefault(r.table, []).append(exactjson.loads(exactjson.dumps(r.row)))
    months = bt.months_of(src, TODAY)
    seen = frozenset(shared)
    named = frozenset(src.built_from())
    totals = {f"month:{m.isoformat()[:7]}": bt.crossing(src.month(m), seen, named) for m in months}
    totals["plan"] = bt.plan_crossing(src, months, set(readable))
    totals = exactjson.loads(exactjson.dumps(totals))
    # The viewer's own accounts' transactions, as their copy holds them.
    wanted = bt.listed_transactions(totals)
    held = {
        t.id: {"id": t.id, "date": t.date.isoformat(), "amount": str(t.amount), "payee": t.payee}
        for t in s.scalars(select(Transaction).where(Transaction.id.in_(wanted)))
    }
    return bt.Copy.of(rows, totals, held)


def _same(a, b):
    """Two months' figures alike: what is to sort as its sums by account and way."""

    def sums(m):
        out = {}
        for x in m.moved:
            k = (x.accountId, x.amount < 0)
            out[k] = out.get(k, 0) + x.amount
        return out

    assert sums(a) == sums(b)
    # Those of an account shared with the viewer, each as at the source.
    assert [x for x in b.moved if x.transactionId] == [
        x for x in a.moved if x.accountId in {y.accountId for y in b.moved if y.transactionId}
    ]
    da, db = dict(a.__dict__), dict(b.__dict__)
    for d in (da, db):
        d.pop("moved")
        d["cards"] = [(c.accountId, c) for c in d.pop("cards")]
    for (ka, ca), (kb, cb) in zip(da["cards"], db["cards"], strict=True):
        assert ka == kb
        assert (ca.setAside, ca.owed, ca.paid) == (cb.setAside, cb.owed, cb.paid)
    da.pop("cards"), db.pop("cards")
    assert da == db


@pytest.mark.parametrize("method", ["tracking", "envelope"])
def test_the_source_and_a_linked_copy_work_out_the_same_figures(unscoped, method):
    """S7.3.10, S11.3.1.2: from the same totals, the month's lines (carried, put in, moved,
    spent, a reserve's balance, a yearly line against its year), what isn't in the plan, the
    Spent card, what is uncategorized, an envelope budget's To Budget and its cards' amounts owed
    and set aside, cash flow and trends are the same at the source and in its copy."""
    s, owner = unscoped
    w = _World(s, owner)
    b = w.budget(method)
    w.history(b)
    w.plan(b)
    src = bt.Source(s, b)
    copy = _crossed(s, b, src, set(w.acct.values()))
    for m in (AUG, SEP, OCT):
        here, there = figures(src, m, TODAY), figures(copy, m, TODAY)
        _same(here, there)
        assert cash_flow_of(src, m) == cash_flow_of(copy, m)
    assert trends_of(src, OCT, None, 12) == trends_of(copy, OCT, None, 12)
    groceries = w.cat["Groceries"]
    assert trends_of(src, OCT, groceries, 3) == trends_of(copy, OCT, groceries, 3)
    sep = figures(copy, SEP, TODAY)
    assert sep.uncategorized == 1
    assert sorted(x.amount for x in sep.moved) == [Decimal(-200), Decimal(75)]
    if method == "envelope":
        (card,) = sep.cards
        assert card.accountId == w.acct["Card"]
        assert card.owed == figures(src, SEP, TODAY).cards[0].owed > 0


def test_an_account_not_shared_is_named_by_its_id_and_name_and_the_figures_are_unchanged(
    unscoped,
):
    """S10.3.4, S11.3: an account the budget counts that isn't shared with the viewer crosses
    in the totals and the rows by its id, and in the plan by its name and kind; the figures
    worked out are the same, its card's amount owed among them, and none of its transactions
    crosses."""
    s, owner = unscoped
    w = _World(s, owner)
    b = w.budget("envelope")
    w.history(b)
    w.plan(b)
    src = bt.Source(s, b)
    shared = {w.acct["Checking"]}
    copy = _crossed(s, b, src, shared)
    card, savings = w.acct["Card"], w.acct["Savings"]
    for m in (AUG, SEP, OCT):
        assert sorted(copy.month(m).ids()) == sorted([w.acct["Checking"], card])
        _same(figures(src, m, TODAY), figures(copy, m, TODAY))
    # A reserve's account is named too, though the budget doesn't count it (S7.10).
    assert copy.accounts == {w.acct[n]: n for n in ("Checking", "Card", "Savings")}
    assert {ln.heldInId for ln in copy.lines if ln.heldInId} == {savings}
    plan = bt.plan_crossing(src, bt.months_of(src, TODAY), set())
    assert {(a["name"], a["type"]) for a in plan["accounts"]} >= {("Card", "credit-card")}
    crossed = exactjson.dumps(bt.crossing(src.month(SEP)))
    with_card = s.scalars(select(Transaction.id).where(Transaction.accountId == card)).all()
    assert with_card and not any(t in crossed for t in with_card)


def test_accounts_shared_with_the_viewer_alone_are_matched_up_by_their_ids_in_the_copy(unscoped):
    """S10.3.4, S11.3: the budget's rows name its accounts by their ids, shared with both its
    people or not, so a reserve's account and a payment to a card come out as at the source."""
    s, owner = unscoped
    w = _World(s, owner)
    b = w.budget("envelope")
    w.history(b)
    w.plan(b)
    card = w.acct["Card"]
    s.add(BudgetMove(id=ids.new_id("BdgMv"), budgetId=b.id, month=SEP, cardId=card,
                     fromCategoryId=w.cat["Groceries"], amount=Decimal(30),
                     createdById=owner))  # fmt: skip
    s.flush()
    src = bt.Source(s, b)
    copy = _crossed(s, b, src, set(w.acct.values()), alone=True)
    assert [mv.cardId for mv in copy.moves if mv.cardId] == [card]
    assert {ln.heldInId for ln in copy.lines if ln.heldInId} == {w.acct["Savings"]}
    for m in (AUG, SEP, OCT):
        _same(figures(src, m, TODAY), figures(copy, m, TODAY))


def test_a_months_figure_for_a_category_is_the_sum_over_its_accounts(unscoped):
    """S7.3.10: each account is counted with the others the budget counts that month, so the
    card payment between them counts nowhere; a category's figure is the sum over them, and
    each account keeps the first day it was counted in each category."""
    s, owner = unscoped
    w = _World(s, owner)
    b = w.budget()
    w.history(b)
    sep = bt.Source(s, b).month(SEP)
    by = {a.accountId: a for a in sep.accounts}
    chk, card = by[w.acct["Checking"]], by[w.acct["Card"]]
    assert card.card and not chk.card
    g = w.cat["Groceries"]
    assert chk.totals[g] == Decimal("-80") and card.totals[g] == Decimal("-380.55")
    assert sep.summed()[g] == Decimal("-460.55")
    assert card.first[g] == dt.date(2026, 9, 5)
    assert (chk.movedOut, chk.movedIn) == (Decimal(-200), Decimal(75))
    assert (card.uncategorized, chk.uncategorized) == (1, 0)
    # The payment between the two counts in neither, and isn't to sort.
    assert all(x.otherAccountId != w.acct["Card"] for x in sep.moved())


def test_the_totals_carry_no_plan_from_history(unscoped):
    """S7.1.5, S11.3.1.2: a plan from history is proposed at the source alone: the totals hold
    the months, the categories they name, the years' Gifts and Giving and the projections, and
    nothing proposed."""
    s, owner = unscoped
    w = _World(s, owner)
    b = w.budget()
    w.history(b)
    w.plan(b)
    src = bt.Source(s, b)
    months = bt.months_of(src, TODAY)
    assert months[0] == dt.date(2025, 11, 1) and months[-1] == OCT
    # Every month it has figures for: from the first transaction of an account it counts.
    w.txn("Card", dt.date(2023, 5, 20), "-12", "Dining")
    assert bt.months_of(bt.Source(s, b), TODAY)[0] == dt.date(2023, 5, 1)
    got = bt.plan_crossing(src, months, set())
    assert set(got) == {"accounts", "categories", "elsewhere", "projections", "users"}
    assert {c["id"] for c in got["categories"]} >= {w.cat["Groceries"], w.cat["Dining"]}
    for m in months:
        assert set(bt.crossing(src.month(m))) == {"month", "accounts", "moved"}


def test_a_copy_without_a_months_totals_counts_nothing_in_it(unscoped):
    """S11.3.1.2: a month the copy holds no totals for is one with nothing counted."""
    s, owner = unscoped
    w = _World(s, owner)
    b = w.budget()
    copy = _crossed(s, b, bt.Source(s, b), set())
    empty = copy.month(dt.date(2020, 1, 1))
    assert empty.accounts == () and empty.summed() == {} and empty.uncategorized() == 0
    assert copy.elsewhere(2020) == {} and copy.contribution("Proj_x") is None


def test_a_transfer_to_sort_the_copy_doesnt_hold_yet_isnt_listed(unscoped):
    """S11.3: a transfer of an account shared with the viewer is listed from the transaction
    their copy holds; one that hasn't arrived isn't listed, and a sum stands as it crossed. A
    budget counting no account has no first day, and crosses from a year back."""
    s, owner = unscoped
    w = _World(s, owner)
    b = w.budget()
    w.history(b)
    src = bt.Source(s, b)
    shared = frozenset({w.acct["Checking"]})
    sep = exactjson.loads(exactjson.dumps(bt.crossing(src.month(SEP), shared)))
    assert bt.listed_transactions({"month:2026-09": sep})
    got = bt.arrived(sep, {})
    assert [x.transactionId for x in got.moved()] == []
    sums = {"month": SEP.isoformat(), "accounts": [], "moved": [{"account": "a", "amount": "5"}]}
    assert [(x.accountId, x.amount) for x in bt.arrived(sums).moved()] == [("a", Decimal(5))]
    bare = Budget(id=ids.new_id("Bdgt"), ownerId=owner, name="Bare", startMonth=AUG)
    s.add(bare)
    s.flush()
    assert bt.Source(s, bare).first_day() is None
    assert bt.months_of(bt.Source(s, bare), TODAY)[0] == dt.date(2025, 11, 1)


def test_a_budget_built_from_no_account_names_none(unscoped):
    """S10.3.4: a budget names the accounts it is built from; one counting no account, with no
    reserve held anywhere and no card a move pays, names none, and a deleted account it once
    counted is named no longer."""
    s, owner = unscoped
    w = _World(s, owner)
    bare = Budget(id=ids.new_id("Bdgt"), ownerId=owner, name="Bare", startMonth=AUG)
    s.add(bare)
    s.flush()
    assert bt.Source(s, bare).built_from() == {}
    b = w.budget()
    s.flush()
    assert set(bt.Source(s, b).built_from()) == {w.acct["Checking"], w.acct["Card"]}
    s.get(Account, w.acct["Card"]).mark_deleted(owner)
    s.flush()
    assert set(bt.Source(s, b).built_from()) == {w.acct["Checking"]}


def test_a_savings_lines_projection_crosses_only_when_the_viewer_may_read_it(unscoped):
    """S7.2.1, S11.3.1.2: a savings line's projection crosses with its name and what it puts in
    a month when the viewer may read it, and the copy's line shows it as the source's does; one
    the viewer may not read, or one no longer active, crosses nothing and its line shows none."""
    s, owner = unscoped
    w = _World(s, owner)
    b = w.budget()

    def projection(name, monthly, active=True):
        base = {"baseline": "{}", "baselineAt": clock.now()} if active else {}
        p = Projection(id=ids.new_id("Prjct"), ownerId=owner, name=name, goal="savings",
                       inputs=f'{{"monthly": {monthly}}}', active=active, **base)  # fmt: skip
        s.add(p)
        s.flush()
        return p.id

    read, hidden = projection("House", 250), projection("Boat", 90)
    idle = projection("Car", 40, active=False)
    for cat, pid in (("Groceries", read), ("Dining", hidden), ("Rent", idle)):
        s.add(BudgetLine(id=ids.new_id("BdgLn"), budgetId=b.id, categoryId=w.cat[cat],
                         fromMonth=AUG, amount=Decimal(100), projectionId=pid))  # fmt: skip
    s.flush()
    src = bt.Source(s, b)
    readable = frozenset({read, idle})
    got = bt.plan_crossing(src, bt.months_of(src, TODAY), set(readable))
    assert got["projections"] == {read: ["House", "250"]}
    copy = _crossed(s, b, src, set(w.acct.values()), readable=readable)
    assert copy.contribution(read) == src.contribution(read) == ("House", Decimal(250))
    assert copy.contribution(hidden) is None and copy.contribution(idle) is None
    shown = {r.categoryId: r.projection for r in figures(copy, SEP, TODAY).rows}
    assert shown[w.cat["Groceries"]] == ("House", Decimal(250))
    assert shown[w.cat["Dining"]] is None and shown[w.cat["Rent"]] is None


@pytest.mark.parametrize("method", ["tracking", "envelope"])
def test_months_worked_out_together_are_each_as_it_is_alone(unscoped, method):
    """S7.3.10, S7.1.7: months' totals worked out together, each month's transactions split by
    the accounts the budget counts in it, are each month's worked out alone; an account the
    budget counts from a later month is counted from then, a transfer to it moving no money
    only once it is."""
    s, owner = unscoped
    w = _World(s, owner)
    b = w.budget(method)
    s.add(BudgetAccount(budgetId=b.id, accountId=w.acct["Savings"], fromMonth=OCT))
    w.history(b)
    w.txn("Checking", dt.date(2026, 10, 12), "-60", to="Savings")
    w.plan(b)
    src = bt.Source(s, b)
    envelope = method == "envelope"
    months = [AUG, SEP, OCT]
    together = bt.work_out(s, src.tree, src.mem, src.accounts, months, envelope)
    for m in months:
        assert together[m] == bt.work_out(s, src.tree, src.mem, src.accounts, [m], envelope)[m]
    assert bt.Source(s, b).span(AUG, OCT) == together
    savings = w.acct["Savings"]
    assert savings not in together[SEP].ids() and savings in together[OCT].ids()
    assert [x.amount for x in together[SEP].moved()] == [Decimal(-200), Decimal(75)]
    assert together[OCT].moved() == []
    assert [mt.uncategorized() for mt in together.values()] == [0, 1, 0]


def _months_of_history(w, first: dt.date) -> None:
    """Every month from `first` to October: pay, rent, a split charge and an uncategorized one
    on the card, a payment to it, and money moved out to the wallet with no category."""
    m = first
    while m <= OCT:
        w.txn("Checking", m.replace(day=1), "5000", "Salary")
        w.txn("Checking", m.replace(day=3), "-1500", "Rent")
        w.txn("Card", m.replace(day=5), "-90", parts=(("Groceries", "-60"), ("Dining", "-30")))
        w.txn("Card", m.replace(day=6), "-9.99")
        w.txn("Checking", m.replace(day=20), "300", to="Card")
        w.txn("Savings", m.replace(day=21), "-40", to="Wallet")
        m = add_months(m, 1)


# A cold month's queries as the Month tab reads it (its own month, the year's and those its
# rolled-over lines carry from), and a cold two years of trends: each run of months worked out
# in one pass over every account (S7.3.10); an envelope budget reads each account's ledger too.
# Measured at 20 and 31 for the month (tracking, envelope), 6 and 25 for the trends; a pass per
# month and account took 176 and 201, 174 and 195. A ceiling against that coming back.
MONTH_QUERIES = {"tracking": 30, "envelope": 40}
TRENDS_QUERIES = {"tracking": 12, "envelope": 35}


@pytest.mark.parametrize("method", ["tracking", "envelope"])
def test_a_cold_months_queries_dont_grow_with_its_months(server, method, monkeypatch):
    """S7.3.10: a month's figures and two years of trends, read cold over two years of history
    in three accounts, take a bounded few queries."""
    from sqlalchemy import event, select
    from sqlalchemy.engine import Engine

    from moolakata.budgets import cache
    from moolakata.store.entities.users import User

    monkeypatch.setattr(cache, "CHECK", False)
    first = dt.date(2024, 11, 1)
    with server.db.tx(unscoped="test") as s:
        owner = s.scalars(select(User.id).where(User.id != SYSTEM)).first()
        w = _World(s, owner)
        b = w.budget(method)
        b.startMonth = first
        s.add(BudgetAccount(budgetId=b.id, accountId=w.acct["Savings"], fromMonth=first))
        _months_of_history(w, first)
        w.plan(b)
        for ln in s.scalars(select(BudgetLine).where(BudgetLine.budgetId == b.id)):
            if ln.fromMonth == AUG:
                ln.fromMonth = first
        budget_id = b.id

    def counted(work) -> int:
        cache.clear()
        n = [0]

        def count(*_a, **_k):
            n[0] += 1

        with server.db.read(unscoped="test") as s:
            src = bt.Source(s, s.get(Budget, budget_id))
            event.listen(Engine, "before_cursor_execute", count)
            try:
                work(src)
            finally:
                event.remove(Engine, "before_cursor_execute", count)
        return n[0]

    month = counted(lambda src: figures(src, OCT, TODAY))
    trends = counted(lambda src: trends_of(src, OCT, None, 24))
    print(f"{method}: a cold month {month} queries, 24 months of trends {trends}")
    assert month <= MONTH_QUERIES[method]
    assert trends <= TRENDS_QUERIES[method]

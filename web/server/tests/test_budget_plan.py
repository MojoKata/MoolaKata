"""A budget's method, options and plan (requirements S7.1.3–S7.1.6, S7.2.1, S7.3.6)."""

import datetime as dt
import json
from collections import Counter
from decimal import Decimal

import pytest
from edits import budget_accounts, edit, giving_plan, make, new_id, plain, saved
from test_accounts import add, new_account
from test_budgets import month, plan, row, save_plan, setup_budget

from moolakata import budgets, clock, ids
from moolakata.budgets import plan as money_plan
from moolakata.ids import SYSTEM
from moolakata.store.entities.accounts import Account, Category, Split, Transaction
from moolakata.store.entities.budgets import Budget, BudgetAccount, BudgetLeaveOut
from moolakata.store.entities.projections import Projection

T0 = dt.datetime(2026, 10, 20, 15, 0, tzinfo=dt.UTC)


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


def change(c, b, **body):
    return edit(c, "Bdgt", f"/ui/api/budgets/{b['id']}", **body)


def test_a_method_and_options_chosen_when_made(server, frozen):
    c, acct, _, b = setup_budget(server)
    assert (b["method"], b["reserves"], b["moves"], b["startMonth"]) == (
        "tracking",
        False,
        False,
        "2026-10-01",
    )
    r = make(c, "Bdgt", name="Try", method="zero")
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "method"
    r = make(c, "Bdgt", name="Envelopes", method="envelope", accountIds=[acct["id"]])
    env = r.json()
    assert env["method"] == "envelope" and env["moves"]
    assert change(c, env, moves=False).status_code == 422
    assert saved(change(c, b, reserves=True))["reserves"]


def test_where_money_comes_from_is_worked_out(server, frozen):
    """A card's paying account is learned from its payments; where money for a savings
    account moves from, from its transfers in; either can be chosen (S7.1.6)."""
    c, acct, _, b = setup_budget(server)
    other = new_account(c, name="John's checking", mask="5555")
    card = new_account(c, name="Visa", type="credit-card", mask="1111")
    savings = new_account(c, name="Ally", type="savings", mask="2222")
    add(c, acct["id"], "3000.00", "2026-09-01", payee="Payroll")
    for day in ("2026-08-03", "2026-09-03"):
        add(c, other["id"], "-400.00", day, payee="Card payment")
        add(c, card["id"], "400.00", day, payee="Thank you", kind="deposit")
    add(c, acct["id"], "-250.00", "2026-09-10", payee="To Ally")
    add(c, savings["id"], "250.00", "2026-09-10", payee="From checking", kind="deposit")
    ids = [acct["id"], other["id"], card["id"], savings["id"]]
    assert budget_accounts(c, b, ids).status_code == 200

    def roles():
        got = c.get(f"/ui/api/budgets/{b['id']}").json()["roles"]
        return {x["accountId"]: x for x in got}

    assert roles()[card["id"]]["paidFromId"] == other["id"]
    assert roles()[card["id"]]["paidFromLearned"]
    assert roles()[savings["id"]]["movedFromId"] == acct["id"]
    r = budget_accounts(c, b, ids, roles={savings["id"]: {"movedFromId": other["id"]}})
    assert r.status_code == 200, r.text
    assert roles()[savings["id"]]["movedFromId"] == other["id"]
    assert not roles()[savings["id"]]["movedFromProposed"]
    bad = budget_accounts(c, b, ids, roles={savings["id"]: {"movedFromId": "Acct_nope"}})
    assert bad.status_code == 422


def test_gifts_and_giving_are_planned_by_their_plans(server, frozen):
    c, acct, cat, b = setup_budget(server)
    r = make(c, "GfPln", name="Lisa Doe", sex="female", budget="600")
    assert r.status_code == 200, r.text
    r = giving_plan(c, 2026, targetKind="amount", amount="1200")
    assert r.status_code == 200, r.text
    add(c, acct["id"], "-80.00", "2026-03-04", payee="Toy store", categoryId=cat["Gifts"])
    v = month(c, b, "2026-10")
    gifts, giving = row(v, "Gifts"), row(v, "Giving")
    assert (gifts["planned"], gifts["actual"], gifts["cadence"], gifts["fromPlan"]) == (
        "600.00",
        "80.00",
        "year",
        "gifts",
    )
    assert giving["planned"] == "1200.00" and giving["fromPlan"] == "giving"
    r = save_plan(c, b, "2026-10-01", [{"categoryId": cat["Gifts"], "amount": "50"}])
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "planned-elsewhere"


def test_the_gifts_line_is_the_years_budgets_of_every_plan_given_in(server, frozen):
    """S7.3.6, S7.7.4: the Gifts line plans the year's budgets of the plans the owner gives in,
    each held from its year until changed; a plan with none adds nothing, and a budget of
    nothing is nothing."""
    from edits import change

    c, _, _, b = setup_budget(server)
    bob = make(c, "GfPln", name="Bob Lee", sex="male", birthMonth=5, birthDay=1,
               budget="60", budgetYear=2025).json()  # fmt: skip
    make(c, "GfPln", name="Emma Lee", sex="female", occasion="holiday", holiday="christmas",
         budget="130")  # fmt: skip
    make(c, "GfPln", name="Sam Lee", sex="male")
    assert row(month(c, b, "2026-10"), "Gifts")["planned"] == "190.00"
    [old] = bob["budgets"]
    saved(change(c, "GfBdg", old, amount="0"))
    assert row(month(c, b, "2026-10"), "Gifts")["planned"] == "130.00"


def test_one_who_writes_the_budget_cant_type_what_the_owners_plans_set(server, frozen):
    """S7.3.6, S7.1.1: Gifts and Giving come from the owner's gift and giving plans, never
    typed, for one the budget is shared with at Write too, though those plans aren't shared
    with them."""
    from conftest import make_user, sign_in
    from edits import share

    c, _, cat, b = setup_budget(server)
    assert make(c, "GfPln", name="Lisa Doe", sex="female", budget="600").status_code == 200
    assert giving_plan(c, 2026, targetKind="amount", amount="1200").status_code == 200
    bob_id = make_user(server, "bob").id
    bob = sign_in(server, "bob")
    assert share(c, "budget", b["id"], users={bob_id: "write"}).status_code == 200
    for name in ("Gifts", "Giving"):
        r = save_plan(bob, b, "2026-10-01", [{"categoryId": cat[name], "amount": "50"}])
        assert r.status_code == 422, (name, r.text)
        assert r.json()["errors"][0]["code"] == "planned-elsewhere"


def test_a_category_under_giving_counts_in_the_giving_line(server, frozen):
    """S7.3.6, S7.1.2: a donation filed under Giving › Church counts against the giving plan's
    Giving line, and nowhere outside the plan."""
    c, acct, cat, b = setup_budget(server)
    assert giving_plan(c, 2026, targetKind="amount", amount="1200").status_code == 200
    church = make(c, "Cat", name="Church", kind="expense", parentId=cat["Giving"]).json()
    add(c, acct["id"], "-500.00", "2026-10-04", payee="St Mary's", categoryId=church["id"])
    v = month(c, b, "2026-10")
    assert (row(v, "Giving")["actual"], row(v, "Giving")["remaining"]) == ("500.00", "700.00")
    assert v["unplanned"] == []


def test_a_kept_month_follows_a_category_moved_to_another_parent(server, frozen, admin_client):
    """S7.3.10: a month kept once worked out is worked out again when a category it counts
    moves: Vet, under Health, leaves Health's line for outside the plan."""
    from edits import change as save_change

    c, acct, cat, b = setup_budget(server)
    plan(c, b, "2026-10-01", [{"categoryId": cat["Health"], "amount": "300.00"}])
    vet = make(c, "Cat", name="Vet", kind="expense", parentId=cat["Health"]).json()
    add(c, acct["id"], "-120.00", "2026-10-04", payee="Paws Clinic", categoryId=vet["id"])
    assert row(month(c, b, "2026-10"), "Health")["actual"] == "120.00"
    pets = make(c, "Cat", name="Pets", kind="expense").json()
    assert saved(save_change(admin_client, "Cat", vet, parentId=pets["id"]))
    v = month(c, b, "2026-10")
    assert row(v, "Health")["actual"] == "0.00"
    assert [(x["label"], x["spent"]) for x in v["unplanned"]] == [("Pets › Vet", "120.00")]


def test_a_savings_line_shows_its_projections_monthly(server, frozen):
    c, acct, cat, b = setup_budget(server)
    r = make(
        c,
        "Prjct",
        name="Nest egg",
        goal="savings",
        builtOn={"kind": "accounts", "ids": [acct["id"]]},
        inputs={"target": 150000, "date": "2030-01-01", "monthly": 650, "fees": 0.1},
    )
    pid = r.json()["id"]
    c.post(f"/ui/api/projections/{pid}/activate")
    line = {"categoryId": cat["Savings › Investing"], "amount": "500.00", "projectionId": pid}
    v = plan(c, b, "2026-10-01", [line])
    r = row(v, "Savings › Investing")
    assert (r["projectionName"], r["projectionMonthly"]) == ("Nest egg", "650.00")
    # One the budget is shared with, not the projection, sees the line's figures, not it.
    from conftest import make_user, sign_in
    from edits import share

    make_user(server, "bob")
    bob = sign_in(server, "bob")
    bob_id = bob.get("/ui/api/session").json()["user"]["id"]
    share(c, "budget", b["id"], users={bob_id: "read"})
    theirs = row(month(bob, b, "2026-10"), "Savings › Investing")
    assert (theirs["planned"], theirs["projectionName"], theirs["projectionMonthly"]) == (
        "500.00",
        None,
        None,
    )


def test_an_estimate_adds_up_what_recurs_in_a_category(server, frozen):
    """One line per category: its yearly and quarterly bills summed, plus the average of the rest
    of its spending, each bill named; a reserve toward the bills, never for income (S7.1.5,
    S7.10)."""
    c, acct, cat, b = setup_budget(server)
    home = cat["Housing › Insurance"]
    for y in (2024, 2025, 2026):
        add(c, acct["id"], "-1140.00", f"{y}-08-20", payee="Geico", categoryId=home)
        add(c, acct["id"], "-2400.00", f"{y}-01-10", payee="Allstate", categoryId=home)
        add(c, acct["id"], "5000.00", f"{y}-03-15", payee="Acme bonus",
            categoryId=cat["Income › Other income"])  # fmt: skip
    for m in range(4, 10):
        add(c, acct["id"], "-300.00", f"2026-{m:02d}-05", payee="Acme Health", categoryId=home)

    def proposed():
        r = c.get(f"/ui/api/budgets/{b['id']}/estimate", params={"months": 6})
        assert r.status_code == 200, r.text
        return {x["label"]: x for x in r.json()["items"]}

    got = proposed()["Housing › Insurance"]
    assert (got["amount"], got["cadence"], got["target"]) == ("7140.00", "year", None)
    assert plain(got["detail"]) == (
        "recurring: Allstate $2,400 a year and Geico $1,140 a year, and $300 a month besides"
    )
    change(c, b, reserves=True)
    got = proposed()
    ins, bonus = got["Housing › Insurance"], got["Income › Other income"]
    assert (ins["amount"], ins["cadence"], ins["target"]) == ("595.00", "month", "3540.00")
    assert (bonus["amount"], bonus["cadence"], bonus["target"]) == ("5000.00", "year", None)


def test_an_estimate_takes_a_split_bills_parts_out_of_each_categorys_rest(server, frozen):
    """S7.1.5: Allstate's $2,400 a quarter is Insurance's bill; June's was split $2,000
    Insurance and $400 Maintenance. Each part is taken out of its own category's rest, as a
    whole payment is, so neither counts it again: Insurance has nothing besides the bill, and
    Maintenance nothing to propose."""
    c, acct, cat, b = setup_budget(server)
    home, repairs = cat["Housing › Insurance"], cat["Housing › Maintenance"]
    for day in ("2025-09-10", "2025-12-10", "2026-03-10", "2026-09-10"):
        add(c, acct["id"], "-2400.00", day, payee="Allstate", categoryId=home)
    tid = new_id("Txn")
    fields = {"accountId": acct["id"], "date": "2026-06-10", "amount": "-2400.00",
              "payee": "Allstate"}  # fmt: skip
    ops = [{"op": "create", "entity": "Txn", "id": tid, "fields": fields}] + [
        {"op": "create", "entity": "Split", "id": new_id("Split"),
         "fields": {"transactionId": tid, "amount": amount, "categoryId": category}}
        for amount, category in (("-2000.00", home), ("-400.00", repairs))
    ]  # fmt: skip
    r = c.post("/ui/api/save", json={"ops": ops})
    assert r.status_code == 200, r.text
    r = c.get(f"/ui/api/budgets/{b['id']}/estimate", params={"months": 6})
    assert r.status_code == 200, r.text
    got = {x["label"]: x for x in r.json()["items"]}
    ins = got["Housing › Insurance"]
    assert (ins["amount"], ins["cadence"], plain(ins["detail"])) == (
        "9600.00",
        "year",
        "recurring: Allstate $2,400 a quarter",
    )
    assert "Housing › Maintenance" not in got


def test_a_plan_estimated_from_history(server, frozen):
    c, acct, cat, b = setup_budget(server)
    for m in range(4, 10):
        add(
            c,
            acct["id"],
            "-310.00",
            f"2026-{m:02d}-05",
            payee="Kroger",
            categoryId=cat["Food › Groceries"],
        )
    add(c, acct["id"], "-900.00", "2026-07-15", payee="Delta", categoryId=cat["Travel"])
    for y in (2024, 2025, 2026):
        add(
            c,
            acct["id"],
            "-1140.00",
            f"{y}-08-20",
            payee="Geico",
            categoryId=cat["Transportation › Car insurance"],
        )
    r = c.get(f"/ui/api/budgets/{b['id']}/estimate", params={"months": 6})
    assert r.status_code == 200, r.text
    got = {x["label"]: x for x in r.json()["items"]}
    food = got["Food › Groceries"]
    assert (food["amount"], food["cadence"], food["source"]) == ("310.00", "month", "history")
    assert (got["Travel"]["amount"], got["Travel"]["cadence"]) == ("1800.00", "year")
    car = got["Transportation › Car insurance"]
    assert (car["amount"], car["cadence"], car["source"]) == ("1140.00", "year", "recurring")
    # With reserves, a yearly cost is proposed as a reserve: a twelfth a month toward it.
    change(c, b, reserves=True)
    r = c.get(f"/ui/api/budgets/{b['id']}/estimate", params={"months": 6})
    car = {x["label"]: x for x in r.json()["items"]}["Transportation › Car insurance"]
    assert (car["amount"], car["cadence"], car["target"]) == ("95.00", "month", "1140.00")


# ---------- where money comes from (S7.1.6), worked out unscoped as the server reads it ----------

TODAY = dt.date(2026, 10, 20)


class _Money:
    """Accounts, categories and transactions made row by row, in an unscoped session."""

    def __init__(self, s, owner):
        self.s, self.owner = s, owner

    def account(self, name, type="checking"):
        a = Account(id=ids.new_id("Acct"), ownerId=self.owner, name=name, type=type)
        self.s.add(a)
        self.s.flush()
        return a.id

    def category(self, name, kind):
        c = Category(createdById=SYSTEM, id=ids.new_id("Cat"), name=name, kind=kind)
        self.s.add(c)
        self.s.flush()
        return c.id

    def txn(self, acct, day, amount, cat=None, frm=None, gone=False, payee=None):
        """A transaction in `acct`; `frm` makes it a matched transfer with that account."""
        amount = Decimal(amount)
        kind = "transfer" if frm else "withdrawal" if amount < 0 else "deposit"
        t = Transaction(createdById=SYSTEM,
                        id=ids.new_id("Txn"), accountId=acct, date=day, kind=kind, amount=amount,
                        categoryId=cat, payee=payee)  # fmt: skip
        self.s.add(t)
        if frm:
            o = Transaction(createdById=SYSTEM,
                            id=ids.new_id("Txn"), accountId=frm, date=day, kind="transfer",
                            amount=-amount)  # fmt: skip
            self.s.add(o)
            self.s.flush()
            t.transferId, o.transferId = o.id, t.id
            if gone:
                o.mark_deleted(SYSTEM)
        if gone:
            t.mark_deleted(SYSTEM)
        self.s.flush()
        return t


def test_where_an_accounts_money_came_from_counts_its_transfers_in_since_a_day(unscoped):
    """S7.1.6: where money moved into an account comes from is learned from its matched
    transfers in, counted by the account each came from, from the day given on; never money
    out, a transfer of nothing, a deleted one, one from before, or a deposit."""
    w = _Money(*unscoped)
    chk, sav, brk = w.account("Checking"), w.account("Savings"), w.account("Brokerage")
    since = TODAY - money_plan.YEAR
    w.txn(sav, since, "100", frm=chk)  # on the day itself
    w.txn(sav, dt.date(2026, 3, 1), "1", frm=chk)  # a dollar
    w.txn(sav, dt.date(2026, 4, 1), "0", frm=brk)
    w.txn(sav, dt.date(2026, 5, 1), "-50", frm=brk)  # money out to it
    w.txn(sav, dt.date(2026, 6, 1), "30", frm=brk, gone=True)
    w.txn(sav, since - dt.timedelta(days=1), "40", frm=brk)
    w.txn(sav, dt.date(2026, 7, 1), "20")
    assert money_plan._transfers_in(w.s, sav, since) == Counter({chk: 2})


def test_the_main_account_received_the_most_income_over_the_last_year(unscoped):
    """S7.1.6: the budget's main account, the default where money comes from, is the one of its
    accounts that received the most income over the last 12 months, this one among them, read
    from its monthly totals (S7.3.10); spending is no income, and an account that received none
    is never it."""
    w = _Money(*unscoped)
    pay, food = w.category("Paycheck", "income"), w.category("Groceries", "expense")
    spends, big, small = w.account("Spending"), w.account("Big"), w.account("Small")
    b = Budget(id=ids.new_id("Bdgt"), ownerId=w.owner, name="Home", startMonth=dt.date(2025, 1, 1))
    w.s.add(b)
    w.s.flush()
    for a in (spends, big, small):
        w.s.add(BudgetAccount(budgetId=b.id, accountId=a, fromMonth=None))
    w.txn(spends, dt.date(2026, 9, 1), "-500", food)
    w.txn(big, dt.date(2026, 9, 1), "100", pay)
    w.txn(big, dt.date(2026, 9, 2), "-30", food)
    w.txn(small, dt.date(2026, 9, 1), "60", pay)
    w.txn(small, dt.date(2025, 10, 31), "1000", pay)  # the month before the 12
    w.txn(big, dt.date(2026, 11, 1), "1000", pay)  # after today's month
    assert money_plan.main_account(w.s, b, [spends, big, small], TODAY) == big
    assert money_plan.main_account(w.s, b, [spends], TODAY) is None


def test_each_accounts_role_is_its_budgets_latest_choice_else_learned_from_its_transfers_in(
    unscoped,
):
    """S7.1.6: a card's paying account and where money moved into another account comes from
    are what the budget's latest live record of it chose, else learned: from the budget's
    account that most often transfers into it, else the main account, never the account
    itself. Another budget's choices and a deleted record count for nothing."""
    w = _Money(*unscoped)
    pay = w.category("Paycheck", "income")
    chk, sav = w.account("Checking"), w.account("Savings", "savings")
    card, brk = w.account("Visa", "credit-card"), w.account("Brokerage", "brokerage")
    ext = w.account("John's checking")  # in no budget
    w.txn(chk, dt.date(2026, 9, 1), "3000", pay)
    w.txn(sav, dt.date(2026, 6, 1), "100", frm=chk)
    for day in (dt.date(2026, 7, 1), dt.date(2026, 8, 1)):
        w.txn(sav, day, "50", frm=ext)  # most often, but from outside the budget
    w.txn(card, dt.date(2026, 9, 3), "400", frm=chk)
    month = clock.today().replace(day=1)
    b = Budget(id=ids.new_id("Bdgt"), ownerId=w.owner, name="Household", startMonth=month)
    other = Budget(id=ids.new_id("Bdgt"), ownerId=w.owner, name="Trip", startMonth=month)
    w.s.add_all([b, other])
    w.s.flush()

    def counted(budget, acct, since, gone=False, **chosen):
        r = BudgetAccount(budgetId=budget.id, accountId=acct, fromMonth=since, **chosen)
        w.s.add(r)
        w.s.flush()  # one at a time, so the rows are kept in this order
        if gone:
            r.mark_deleted(SYSTEM)
            w.s.flush()

    # Checking counted twice, its later record kept first: the later one holds its roles.
    counted(b, chk, dt.date(2026, 7, 1))
    counted(b, chk, dt.date(2026, 1, 1), movedFromId=sav, untilMonth=dt.date(2026, 3, 1))
    counted(b, sav, dt.date(2026, 1, 1))
    counted(other, sav, dt.date(2026, 6, 1), movedFromId=brk)
    counted(b, card, dt.date(2026, 1, 1), paidFromId=brk)
    counted(b, card, dt.date(2026, 8, 1), gone=True)
    accounts = [w.s.get(Account, a) for a in (chk, sav, card, brk)]
    Role = money_plan.Role
    assert money_plan.roles(w.s, b, accounts, TODAY) == [
        Role(chk, None, False, None, True),
        Role(sav, None, False, chk, True),
        Role(card, brk, False, None, False),
        Role(brk, None, False, chk, True),
    ]


def test_a_percentage_giving_plan_of_a_typed_income_plans_giving_from_that_income(server, frozen):
    """S7.3.6, S7.9.1: a giving plan's percentage of a typed gross income sets the Giving
    line at that share of it, not of the income transactions."""
    c, acct, cat, b = setup_budget(server)
    add(c, acct["id"], "3000.00", "2026-09-01", payee="Payroll", categoryId=cat["Income › Salary"])
    saved(giving_plan(c, 2026, percent="10", incomeBasis="gross", income="80000"))
    giving = row(month(c, b, "2026-10"), "Giving")
    assert (giving["planned"], giving["fromPlan"]) == ("8000.00", "giving")


def test_a_savings_lines_projection_assumes_its_monthly_contribution_in_whole_dollars(unscoped):
    """S7.2.1: an active projection shows what it assumes is put in a month, in whole dollars
    rounded half up: a retirement plan's yearly contributions, its three amounts together (a
    blank none, S6.1.2), a twelfth a month, rounded once, another goal's monthly; nothing put
    in is 0. A projection deleted, even while active, or not active shows
    none."""
    s, owner = unscoped

    def projection(goal, inputs, active=True, gone=False):
        # Active with its baseline (the table's check).
        base = {"baseline": "{}", "baselineAt": clock.now()} if active else {}
        p = Projection(id=ids.new_id("Prjct"), ownerId=owner, name=goal.title(), goal=goal,
                       inputs=json.dumps(inputs), active=active, **base)  # fmt: skip
        s.add(p)
        s.flush()
        if gone:
            p.mark_deleted(SYSTEM)
            s.flush()
        return p.id

    def assumed(pid):
        return money_plan.monthly_contribution(s, pid)

    # $6, $6 and $18 a year: each a twelfth rounded would be $1, $1 and $2; together, $2.50.
    three = {"taxable": 6, "deferred": 6, "free": 18, "growth": 0}
    retire = projection("retirement", {"contribution": three})
    assert assumed(retire) == ("Retirement", Decimal(3)), "2.50 a month, rounded half up"
    blank = projection("retirement", {"contribution": {"deferred": 30, "free": None}})
    assert assumed(blank) == ("Retirement", Decimal(3))
    assert assumed(projection("savings", {"monthly": 250})) == ("Savings", Decimal(250))
    assert assumed(projection("education", {"monthly": 0})) == ("Education", Decimal(0))
    assert assumed(projection("savings", {"monthly": 250}, gone=True)) is None
    assert assumed(projection("savings", {"monthly": 250}, active=False)) is None


# ---------- a plan from history (S7.1.5), estimated unscoped as the server works it out ----------


def _estimate(w, accounts, *, reserves=False, left_out=()):
    """`estimate` over six months to TODAY for a budget over `accounts`, leaving out the
    transactions given, each proposal as (label, amount, cadence, source, detail written out,
    target), in the order proposed."""
    b = Budget(
        id=ids.new_id("Bdgt"),
        ownerId=w.owner,
        name="Estimated",
        reserves=reserves,
        startMonth=clock.today().replace(day=1),
    )
    w.s.add(b)
    w.s.flush()
    for t in left_out:
        w.s.add(BudgetLeaveOut(budgetId=b.id, transactionId=t.id, createdAt=T0))
    w.s.flush()
    tr = budgets.tree(w.s, b)
    return [
        (tr.label(p.categoryId), p.amount, p.cadence, p.source, plain(p.detail), p.target)
        for p in money_plan.estimate(w.s, b, accounts, tr, 6, TODAY)
    ]


def test_an_estimate_looks_for_bills_three_years_back_in_the_budgets_live_transactions(unscoped):
    """S7.1.5: bills are looked for three years back and a fortnight, in the live transactions
    of the budget's own accounts: a yearly bill paid twice, its first payment on that day, is
    found (a yearly series is two, S7.5.1); one paid twice, the first a day earlier, has only
    one of them; one paid from an account outside the budget, or deleted, is none of its."""
    w = _Money(*unscoped)
    chk, ext = w.account("Checking"), w.account("John's checking")
    home, tax = w.category("Home cover", "expense"), w.category("Land tax", "expense")
    dues, fees = w.category("Club dues", "expense"), w.category("Bank fees", "expense")
    back = dt.date(2023, 10, 3)  # TODAY less 3 × 366 + 15 days
    for i in range(3):
        on = back + dt.timedelta(days=365 * i)
        if i < 2:
            w.txn(chk, on, "-2400", home, payee="Allstate")
            w.txn(chk, on - dt.timedelta(days=1), "-900", tax, payee="County")
        w.txn(ext, on + dt.timedelta(days=30), "-120", dues, payee="Golf club")
        w.txn(chk, on + dt.timedelta(days=60), "-50", fees, payee="Bank", gone=True)
    assert _estimate(w, [chk]) == [
        ("Home cover", 2400, "year", "recurring", "recurring: Allstate $2,400 a year", None)
    ]


def test_an_estimate_never_proposes_gifts_giving_or_a_transfer_category(unscoped):
    """S7.1.5, S7.3.6: Gifts and Giving are planned by their own plans, and a transfer category
    is no spending, so none is proposed, from its history or its bills; a category after one
    of them still is."""
    w = _Money(*unscoped)
    chk = w.account("Checking")
    tr = budgets.tree(w.s)
    gifts, giving = tr.key("gifts"), tr.key("giving")
    between, food = w.category("Between mine", "transfer"), w.category("Market food", "expense")
    w.txn(chk, dt.date(2026, 4, 8), "-75", gifts, payee="Toy store")  # the first month's only
    for m in range(5, 10):
        w.txn(chk, dt.date(2026, m, 5), "-310", food, payee="Kroger")
        w.txn(chk, dt.date(2026, m, 6), "-100", giving, payee="Red Cross")
        w.txn(chk, dt.date(2026, m, 7), "-50", between, payee="Shuffle")
    for y in (2024, 2025, 2026):
        w.txn(chk, dt.date(y, 1, 10), "-500", gifts, payee="Jeweler")
        w.txn(chk, dt.date(y, 2, 10), "-1000", giving, payee="UNICEF")
        w.txn(chk, dt.date(y, 3, 10), "-2000", between, payee="Brokerage top-up")
    assert _estimate(w, [chk]) == [
        ("Market food", 258, "month", "history", "spent in 5 of 6 months", None)
    ]


def test_an_estimate_from_history_is_monthly_where_spent_in_more_than_half_the_months(unscoped):
    """S7.1.5: a category's average over the months, monthly where it was spent in more than
    half of them, else yearly (three of six is yearly); savings proposed as spending is, and a
    dollar as much as more. Never a category refunded more than it spent, nor what the budget
    leaves out (S7.3.5). Income first, then by name."""
    w = _Money(*unscoped)
    chk = w.account("Checking")
    pay, put = w.category("Wages", "income"), w.category("Rainy day", "savings")
    food, trips = w.category("Market food", "expense"), w.category("Trips", "expense")
    coffee, wear = w.category("Coffee", "expense"), w.category("Clothes", "expense")
    cars = w.category("Cars", "expense")
    w.txn(chk, dt.date(2026, 4, 2), "90", wear, payee="Refund")  # the first month's only
    for m in range(5, 10):
        w.txn(chk, dt.date(2026, m, 1), "600", pay, payee="Acme")
        w.txn(chk, dt.date(2026, m, 3), "-60", put, payee="Savings club")
    for m in (5, 6, 7, 8):
        w.txn(chk, dt.date(2026, m, 5), "-100", food, payee="Kroger")
    for m in (5, 6, 7):
        w.txn(chk, dt.date(2026, m, 15), "-100", trips, payee="Delta")
    w.txn(chk, dt.date(2026, 8, 9), "-1", coffee, payee="Cafe")
    w.txn(chk, dt.date(2026, 9, 9), "-20", wear, payee="Store")
    car = w.txn(chk, dt.date(2026, 9, 12), "-9000", cars, payee="Dealer")
    assert _estimate(w, [chk], left_out=[car]) == [
        ("Wages", 500, "month", "history", "spent in 5 of 6 months", None),
        ("Coffee", 2, "year", "history", "spent in 1 of 6 months", None),
        ("Market food", 67, "month", "history", "spent in 4 of 6 months", None),
        ("Rainy day", 50, "month", "history", "spent in 5 of 6 months", None),
        ("Trips", 600, "year", "history", "spent in 3 of 6 months", None),
    ]


def test_an_estimate_with_reserves_proposes_each_bills_category_as_one_line(unscoped):
    """S7.1.5, S7.10: a category with yearly or quarterly bills is its bills summed plus the
    average of the rest of its spending, the bills named by payee, alphabetically whatever
    their case. With reserves, an expense or savings category's line is a twelfth of that a
    month toward its bills' yearly total; income's is a yearly line. A split bill's part in a
    transfer category is taken out of what it spent too, and never proposed."""
    w = _Money(*unscoped)
    chk = w.account("Checking")
    bonus, ira = w.category("Bonus pay", "income"), w.category("Retirement fund", "savings")
    cover, home = w.category("Life cover", "expense"), w.category("Home loan", "expense")
    between = w.category("Between mine", "transfer")
    for y in (2024, 2025, 2026):
        w.txn(chk, dt.date(y, 3, 15), "5000", bonus, payee="Acme bonus")
        w.txn(chk, dt.date(y, 4, 15), "-6000", ira, payee="Vanguard IRA")
        w.txn(chk, dt.date(y, 1, 20), "-600", cover, payee="Ace_Life")
        w.txn(chk, dt.date(y, 2, 20), "-1200", cover, payee="AceHome Ins")
    w.txn(chk, dt.date(2026, 6, 1), "600", bonus, payee="Referral")
    w.txn(chk, dt.date(2026, 7, 1), "-300", ira, payee="Extra")
    for day in ("2025-09-10", "2025-12-10", "2026-03-10", "2026-09-10"):
        w.txn(chk, dt.date.fromisoformat(day), "-2400", home, payee="Allstate")
    split = w.txn(chk, dt.date(2026, 6, 10), "-2400", payee="Allstate")
    for amount, cat in (("-2000", home), ("-400", between)):
        w.s.add(Split(id=ids.new_id("Split"), transactionId=split.id, amount=Decimal(amount),
                      categoryId=cat))  # fmt: skip
    w.s.flush()
    besides = "and $100 a month besides"
    assert _estimate(w, [chk], reserves=True) == [
        ("Bonus pay", 6200, "year", "recurring", f"recurring: Acme bonus $5,000 a year, {besides}",
         None),
        ("Home loan", 800, "month", "recurring", "recurring: Allstate $2,400 a quarter", 9600),
        ("Life cover", 150, "month", "recurring",
         "recurring: Ace_Life $600 a year and AceHome Ins $1,200 a year", 1800),
        ("Retirement fund", 550, "month", "recurring",
         "recurring: Vanguard IRA $6,000 a year, and $50 a month besides", 6000),
    ]  # fmt: skip


def test_an_estimate_takes_each_bill_payment_out_of_its_category_from_the_first_day_to_the_last(
    unscoped,
):
    """S7.1.5: each bill payment in the months estimated is taken out of its category's rest,
    one on the first day of the first month and one on the last day of the last as much as
    any, and two in one month both, so the category has nothing besides its bills."""
    w = _Money(*unscoped)
    chk = w.account("Checking")
    cover = w.category("Home cover", "expense")
    for y in (2024, 2025, 2026):
        w.txn(chk, dt.date(y, 4, 1), "-1200", cover, payee="Allstate")  # April 1: the first day
        w.txn(chk, dt.date(y, 4, 15), "-300", cover, payee="Chubb")  # the same month
        w.txn(chk, dt.date(y, 9, 30), "-600", cover, payee="Geico")  # September 30: the last
    assert _estimate(w, [chk]) == [
        ("Home cover", 2100, "year", "recurring",
         "recurring: Allstate $1,200 a year, Chubb $300 a year and Geico $600 a year", None),
    ]  # fmt: skip


def test_an_estimate_takes_out_only_a_bills_own_payments(unscoped):
    """S7.1.5: what is taken out of a category's rest is its bills' own payments: money out to
    the bill's payee, or money in from an income bill's however little, each live part of a
    split one in its own category. Money in from a bill's payee (a refund, even of cents), a
    transaction of nothing from it, and a split's deleted part stay in, or out of, the rest as
    the budget counted them."""
    w = _Money(*unscoped)
    chk = w.account("Checking")
    interest = w.category("Interest", "income")
    cover, repairs = w.category("Car cover", "expense"), w.category("Repairs", "expense")
    for y in (2024, 2025, 2026):
        w.txn(chk, dt.date(y, 8, 5), "0.60", interest, payee="Bank")
    for m in range(4, 10):
        w.txn(chk, dt.date(2026, m, 5), "-100", cover, payee="Acme Health")
        w.txn(chk, dt.date(2026, m, 6), "-100", repairs, payee="Handyman")
    for day in ("2025-11-20", "2026-02-20", "2026-08-20"):
        w.txn(chk, dt.date.fromisoformat(day), "-300", cover, payee="Geico")
    may = w.txn(chk, dt.date(2026, 5, 20), "-300", payee="Geico")  # split: one part was deleted
    w.txn(chk, dt.date(2026, 6, 10), "0.99", cover, payee="Geico")  # a refund
    nothing = w.txn(chk, dt.date(2026, 7, 10), "0", payee="Geico")  # $50 moved between parts
    gone = Split(id=ids.new_id("Split"), transactionId=may.id, amount=Decimal("-300"),
                 categoryId=repairs)  # fmt: skip
    w.s.add_all([
        Split(id=ids.new_id("Split"), transactionId=may.id, amount=Decimal("-300"),
              categoryId=cover),
        gone,
        Split(id=ids.new_id("Split"), transactionId=nothing.id, amount=Decimal("-50"),
              categoryId=cover),
        Split(id=ids.new_id("Split"), transactionId=nothing.id, amount=Decimal("50"),
              categoryId=repairs),
    ])  # fmt: skip
    w.s.flush()
    gone.mark_deleted(SYSTEM)
    w.s.flush()
    # Car cover's rest: $100 a month, $50 more in July, $0.99 back in June: $649.01 over six.
    assert _estimate(w, [chk]) == [
        ("Interest", 1, "year", "recurring", "recurring: Bank $1 a year", None),
        ("Car cover", 2498, "year", "recurring",
         "recurring: Geico $300 a quarter, and $108 a month besides", None),
        ("Repairs", 92, "month", "history", "spent in 6 of 6 months", None),
    ]  # fmt: skip


def test_an_estimates_amounts_and_the_bills_it_names_are_whole_dollars_rounded_half_up(unscoped):
    """S7.1.5: proposed amounts, and the bills a detail names, are whole dollars rounded half
    up: $2.50 a month is $3, a $40.50 bill $41."""
    w = _Money(*unscoped)
    chk = w.account("Checking")
    parking, dog = w.category("Parking", "expense"), w.category("Dog license", "expense")
    for m in range(4, 10):
        w.txn(chk, dt.date(2026, m, 3), "-2.50", parking, payee="Meter")
    for y in (2024, 2025, 2026):
        w.txn(chk, dt.date(y, 5, 12), "-40.50", dog, payee="Town")
    assert _estimate(w, [chk]) == [
        ("Dog license", 41, "year", "recurring", "recurring: Town $41 a year", None),
        ("Parking", 3, "month", "history", "spent in 6 of 6 months", None),
    ]


def test_a_bill_payment_left_out_of_the_budget_counts_nowhere_in_its_estimate(unscoped):
    """S7.3.5: a transaction left out of a budget counts nowhere in it, its estimate included:
    Geico's left-out payment neither makes a yearly series of the two (S7.5.1) with its other
    nor is taken out of what the category spent besides, so the category is proposed from its
    history alone; and a series made only of left-out payments is none (See GH #711)."""
    w = _Money(*unscoped)
    chk = w.account("Checking")
    cover = w.category("Car cover", "expense")
    geico = [w.txn(chk, dt.date(y, 8, 20), "-1140", cover, payee="Geico") for y in (2025, 2026)]
    for m in (4, 5, 6, 7, 9):
        w.txn(chk, dt.date(2026, m, 5), "-300", cover, payee="Acme Health")
    alone = [("Car cover", 250, "month", "history", "spent in 5 of 6 months", None)]
    assert _estimate(w, [chk], left_out=geico[-1:]) == alone
    assert _estimate(w, [chk], left_out=geico) == alone


def test_a_bill_payment_between_two_of_the_budgets_accounts_takes_nothing_out_of_a_category(
    unscoped,
):
    """S7.3.2, S7.1.5: a transfer between two of the budget's accounts moves no money, so a
    bill's payment made that way counts in no category, and its split part in another one is
    not taken out of what that category spent besides: Fees is proposed from its own $30 in
    five of the six months alone, $25 a month."""
    w = _Money(*unscoped)
    chk, sav = w.account("Checking"), w.account("Savings", "savings")
    home, fees = w.category("Home cover", "expense"), w.category("Fees", "expense")
    for day in ("2025-09-10", "2025-12-10", "2026-03-10", "2026-09-10"):
        w.txn(chk, dt.date.fromisoformat(day), "-2400", home, payee="Allstate")
    moved = w.txn(chk, dt.date(2026, 6, 10), "-2400", payee="Allstate", frm=sav)
    for amount, cat in (("-2000", home), ("-400", fees)):
        w.s.add(Split(id=ids.new_id("Split"), transactionId=moved.id, amount=Decimal(amount),
                      categoryId=cat))  # fmt: skip
    w.s.flush()
    for m in (4, 5, 7, 8, 9):
        w.txn(chk, dt.date(2026, m, 5), "-30", fees, payee="Bank")
    proposed = {p[0]: p for p in _estimate(w, [chk, sav])}
    assert proposed.get("Fees") == ("Fees", 25, "month", "history", "spent in 5 of 6 months", None)

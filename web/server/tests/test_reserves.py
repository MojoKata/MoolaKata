"""Reserves and where their money is (requirements S7.10, S1.2)."""

import datetime as dt
from decimal import Decimal
from types import SimpleNamespace

import pytest
from edits import budget_accounts, change, edit, new_id, remove, saved
from test_accounts import add, new_account
from test_budgets import _budget, _figures_world, _txn, month, row, setup_budget

from moolakata import clock, ids
from moolakata import words as msg
from moolakata.budgets import Members, Span, Tree
from moolakata.budgets.reserves import (
    Between,
    Flow,
    HeldIn,
    Landed,
    Reserve,
    _pair,
    _parts,
    classify,
    held_in,
    moves,
    net_moves,
    reserve,
)
from moolakata.budgets.totals import Source
from moolakata.ids import SYSTEM
from moolakata.store.entities.accounts import Account, Split, Transaction
from moolakata.store.entities.budgets import BudgetAccount, BudgetLeaveOut, BudgetLine, BudgetMove

T0 = dt.datetime(2026, 12, 20, 15, 0, tzinfo=dt.UTC)


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


def put_plan(c, b, month_, lines, confirm=False):
    from test_budgets import save_plan

    return save_plan(c, b, month_, lines, confirm=confirm)


def reserves_on(c, b):
    saved(edit(c, "Bdgt", f"/ui/api/budgets/{b['id']}", reserves=True))


def landed(c, b, txn, parts: dict, month_=None):
    """Landed money given as the assign dialog's draft gives it (S7.10.5): a move for each
    reserve's line, or to no category for the account's own, in the month shown (`month_`,
    else the month it landed)."""
    ops = [{"op": "create", "entity": "BdgMv", "id": new_id("BdgMv"),
            "fields": {"budgetId": b["id"], "month": month_ or txn["date"], "toCategoryId": cat,
                       "amount": amount, "transactionId": txn["id"]}}
           for cat, amount in parts.items()]  # fmt: skip
    return c.post("/ui/api/save", json={"ops": ops})


def test_a_reserve_puts_in_up_to_its_target_and_spending_takes_from_it(server, frozen):
    c, acct, cat, b = setup_budget(server)
    repair = cat["Transportation › Car maintenance"]
    reserves_on(c, b)
    line = {"categoryId": repair, "amount": "100.00", "target": "300.00"}
    assert put_plan(c, b, "2026-08-01", [line]).status_code == 200
    add(c, acct["id"], "-250.00", "2026-10-12", payee="Midas", categoryId=repair)
    r = row(month(c, b, "2026-10"), "Transportation › Car maintenance")
    assert (r["carried"], r["putIn"], r["actual"], r["balance"], r["state"]) == (
        "200.00",
        "100.00",
        "250.00",
        "50.00",
        "under",
    )
    assert r["rollover"] and r["target"] == "300.00"
    r = row(month(c, b, "2026-12"), "Transportation › Car maintenance")
    assert (r["balance"], r["state"]) == ("250.00", "under")
    # Funded: it puts in only what reaches the target, then nothing.
    add(c, acct["id"], "50.00", "2026-12-05", payee="Refund", categoryId=repair)
    r = row(month(c, b, "2027-01"), "Transportation › Car maintenance")
    assert (r["putIn"], r["balance"], r["state"]) == ("0.00", "300.00", "funded")


def test_a_reserves_balance_is_kept_until_asked(server, frozen):
    c, _, cat, b = setup_budget(server)
    repair = cat["Transportation › Car maintenance"]
    bad = put_plan(c, b, "2026-10-01", [{"categoryId": repair, "amount": "100", "target": "500"}])
    assert bad.status_code == 422 and bad.json()["errors"][0]["field"] == "target"
    reserves_on(c, b)
    savings = new_account(c, name="Ally", type="savings", mask="2222")
    bad = put_plan(
        c,
        b,
        "2026-10-01",
        [{"categoryId": repair, "amount": "100", "target": "500", "heldInId": savings["id"]}],
    )
    assert bad.status_code == 422 and bad.json()["errors"][0]["field"] == "heldInId"
    assert (
        put_plan(
            c, b, "2026-10-01", [{"categoryId": repair, "amount": "100", "target": "500"}]
        ).status_code
        == 200
    )
    r = put_plan(c, b, "2026-12-01", [{"categoryId": repair, "amount": "100"}])
    assert r.status_code == 409 and r.json()["confirm"][0]["code"] == "question.reserve-ended"
    assert r.json()["confirm"][0]["values"]["held"] == "200.00"
    r = put_plan(c, b, "2026-12-01", [{"categoryId": repair, "amount": "100"}], confirm=True)
    assert r.status_code == 200
    assert row(month(c, b, "2026-12"), "Transportation › Car maintenance")["target"] is None


def test_where_the_money_is(server, frozen):
    c, acct, cat, b = setup_budget(server)
    savings = new_account(c, name="Ally", type="savings", mask="2222")
    card = new_account(c, name="Visa", type="credit-card", mask="1111")
    saved(edit(c, "Bdgt", f"/ui/api/budgets/{b['id']}", reserves=True))
    assert budget_accounts(c, b, [acct["id"], savings["id"], card["id"]]).status_code == 200
    roof, repair = cat["Housing › Maintenance"], cat["Transportation › Car maintenance"]
    lines = [
        {"categoryId": roof, "amount": "150", "target": "5000", "heldInId": savings["id"]},
        {"categoryId": repair, "amount": "100", "target": "5000", "heldInId": savings["id"]},
    ]
    assert put_plan(c, b, "2026-11-01", lines).status_code == 200
    # November's 250 moved in; December's not yet. A repair in December paid by card.
    add(c, acct["id"], "-250.00", "2026-11-28", payee="To Ally")
    add(c, savings["id"], "250.00", "2026-11-28", payee="From checking", kind="deposit")
    add(c, card["id"], "-80.00", "2026-12-03", payee="Midas", categoryId=repair)
    for day in ("2026-11-05", "2026-12-05"):
        add(c, acct["id"], "-500.00", day, payee="Card payment")
        add(c, card["id"], "500.00", day, payee="Thank you", kind="deposit")
    interest = add(c, savings["id"], "4.20", "2026-12-01", payee="Interest", kind="interest")
    w = c.get(f"/ui/api/budgets/{b['id']}/where", params={"month": "2026-12"}).json()
    (h,) = w["heldIn"]
    assert (h["accountName"], h["total"], h["movedIn"], h["toMove"]) == (
        "Ally",
        "420.00",
        "250.00",
        "170.00",
    )
    assert h["movedFromName"] == "Checking"
    assert [(x["payee"], x["free"]) for x in h["unassigned"]] == [("Interest", "4.20")]
    (card_view,) = w["cards"]
    assert card_view["paidFromName"] == "Checking" and card_view["paid"] == "500.00"
    # The interest given to the reserves: they gain it, and nothing more is asked to move.
    # A line for each reserve held there (S7.10.5), one move each, saved together.
    parts = {x["categoryId"]: "2.10" for x in h["reserves"][:2]}
    assert len(parts) == 2, h["reserves"]
    r = landed(c, b, interest, parts)
    assert r.status_code == 200, r.text
    (h,) = c.get(f"/ui/api/budgets/{b['id']}/where", params={"month": "2026-12"}).json()["heldIn"]
    assert (h["total"], h["given"], h["toMove"], h["unassigned"]) == (
        "424.20",
        "4.20",
        "170.00",
        [],
    )
    # Savings of the account's own, moved in by transfer, kept out of the reserves' figures.
    own = add(c, acct["id"], "-500.00", "2026-12-02", payee="To Ally, our savings")
    pair = add(c, savings["id"], "500.00", "2026-12-02", payee="From checking", kind="deposit")
    assert pair["transferId"] == own["id"]
    (h,) = c.get(f"/ui/api/budgets/{b['id']}/where", params={"month": "2026-12"}).json()["heldIn"]
    assert h["toMove"] == "-330.00"
    assert [(x["amount"], x["kept"]) for x in h["transfers"]] == [("500.00", False)]
    r = landed(c, b, pair, {None: "500.00"})
    assert r.status_code == 200, r.text
    (h,) = c.get(f"/ui/api/budgets/{b['id']}/where", params={"month": "2026-12"}).json()["heldIn"]
    assert h["toMove"] == "170.00" and h["transfers"][0]["kept"]
    bad = landed(c, b, pair, {None: "1.00"})
    assert bad.status_code == 422
    # A repair paid from checking: money goes back, and with one withdrawal already this
    # month, a second would go past the account's limit of one.
    v = c.get(f"/ui/api/accounts/{savings['id']}").json()
    assert saved(change(c, "Acct", v, withdrawalsAMonth=1))["withdrawalsAMonth"] == 1
    add(c, acct["id"], "-300.00", "2026-12-12", payee="Roofer", categoryId=roof)
    (h,) = c.get(f"/ui/api/budgets/{b['id']}/where", params={"month": "2026-12"}).json()["heldIn"]
    assert h["toMove"] == "-130.00" and h["withdrawals"] == 0 and not h["overLimit"]
    add(c, savings["id"], "-20.00", "2026-12-14", payee="Wire fee", kind="fee")
    (h,) = c.get(f"/ui/api/budgets/{b['id']}/where", params={"month": "2026-12"}).json()["heldIn"]
    assert h["withdrawals"] == 1 and h["overLimit"]
    bad = edit(c, "Acct", f"/ui/api/accounts/{acct['id']}", withdrawalsAMonth=3)
    assert bad.status_code == 422


def test_landed_money_is_listed_until_given_and_given_in_the_month_shown(server, frozen):
    """Landed money is unassigned in every month until it is given; the gift is a move of the
    month it is given in, so the month it landed keeps what it showed (S7.10.5, R3.10)."""
    c, acct, cat, b = setup_budget(server)
    ally = new_account(c, name="Ally", type="savings", mask="2222")
    assert budget_accounts(c, b, [acct["id"], ally["id"]]).status_code == 200
    reserves_on(c, b)
    repair = cat["Transportation › Car maintenance"]
    line = {"categoryId": repair, "amount": "100", "target": "5000", "heldInId": ally["id"]}
    assert put_plan(c, b, "2026-11-01", [line]).status_code == 200
    interest = add(c, ally["id"], "40.00", "2026-11-03", payee="Interest", kind="interest")

    def held(m):
        (h,) = c.get(f"/ui/api/budgets/{b['id']}/where", params={"month": m}).json()["heldIn"]
        return h

    for m in ("2026-11", "2026-12"):
        assert [(x["payee"], x["free"]) for x in held(m)["unassigned"]] == [("Interest", "40.00")]
    bad = landed(c, b, interest, {repair: "40.00"}, "2026-10-01")
    assert bad.status_code == 422 and bad.json()["errors"][0]["field"] == "month"
    assert landed(c, b, interest, {repair: "40.00"}, "2026-12-01").status_code == 200
    assert held("2026-12")["unassigned"] == []
    assert [x["free"] for x in held("2026-11")["unassigned"]] == ["40.00"]
    r = row(month(c, b, "2026-12"), "Transportation › Car maintenance")
    assert (r["moved"], r["balance"]) == ("40.00", "240.00")
    r = row(month(c, b, "2026-11"), "Transportation › Car maintenance")
    assert (r["moved"], r["balance"]) == ("0.00", "100.00")


def test_turning_reserves_off_takes_every_target_off_from_this_month(server, frozen):
    """Turning reserves off asks as taking one target off does, naming each balance, then takes
    every target off from this month on; past months keep their plan, and turned on again the
    budget starts with none (S7.1.4, S7.10.3)."""
    c, _, cat, b = setup_budget(server)
    reserves_on(c, b)
    roof, repair = cat["Housing › Maintenance"], cat["Transportation › Car maintenance"]
    lines = [{"categoryId": roof, "amount": "150", "target": "5000"},
             {"categoryId": repair, "amount": "100", "target": "500"}]  # fmt: skip
    assert put_plan(c, b, "2026-10-01", lines).status_code == 200
    later = [{"categoryId": roof, "amount": "200", "target": "6000"}, lines[1]]
    assert put_plan(c, b, "2027-02-01", later).status_code == 200
    path = f"/ui/api/budgets/{b['id']}"
    r = edit(c, "Bdgt", path, reserves=False)
    assert r.status_code == 409, r.text
    values = r.json()["confirm"][0]["values"]
    assert (values["month"], values["envelope"]) == ("2026-12-01", "no")
    assert [x["values"] for x in values["balances"]] == [
        {"label": "Housing › Maintenance", "held": "300.00"},
        {"label": "Transportation › Car maintenance", "held": "200.00"},
    ]
    assert edit(c, "Bdgt", path, True, reserves=False).status_code == 200
    labels = ("Housing › Maintenance", "Transportation › Car maintenance")
    for m in ("2026-12", "2027-02"):
        v = month(c, b, m)
        assert [row(v, x)["target"] for x in labels] == [None, None]
    # A line carries only its own months, never the reserve's (S7.10.3).
    assert row(month(c, b, "2026-12"), "Housing › Maintenance")["carried"] == "0.00"
    assert row(month(c, b, "2026-11"), "Housing › Maintenance")["target"] == "5000.00"
    reserves_on(c, b)
    assert row(month(c, b, "2027-02"), "Housing › Maintenance")["target"] is None


def test_reserves_turned_off_by_a_writer_ask_in_their_figures_and_change_this_months_line(
    server, frozen
):
    """S7.1.4, S7.10.3, S7.1.1: John writes Jane's budget, which counts Bob's card, shared with
    her and not with him. Turning reserves off asks him `balance-dropped`, naming the balance
    in his own figures: Car maintenance's 200.00 put in, never the 30.00 spent on Bob's card he
    can't see. Then Car maintenance's target comes off from December in a line of its own, its
    October line kept (S7.1.2), and Roof's, which starts this month, comes off that very line,
    no second one beside it; and Activity says the plan changed, by John."""
    from conftest import make_user, sign_in
    from edits import share

    from moolakata import budgets
    from moolakata.store.entities.budgets import Budget

    c, acct, cat, b = setup_budget(server)
    jane_id = c.get("/ui/api/session").json()["user"]["id"]
    make_user(server, "bob")
    bob = sign_in(server, "bob")
    card = new_account(bob, name="Bob Visa", type="credit-card", mask="7777")
    share(bob, "account", card["id"], users={jane_id: "read"})
    assert budget_accounts(c, b, [acct["id"], card["id"]]).status_code == 200
    reserves_on(c, b)
    repair, roof = cat["Transportation › Car maintenance"], cat["Housing › Maintenance"]
    line = {"categoryId": repair, "amount": "100", "target": "500"}
    assert put_plan(c, b, "2026-10-01", [line]).status_code == 200
    now = [line, {"categoryId": roof, "amount": "150", "target": "5000"}]
    assert put_plan(c, b, "2026-12-01", now).status_code == 200
    add(bob, card["id"], "-30.00", "2026-11-10", payee="Jiffy Lube", categoryId=repair)
    make_user(server, "john")
    john = sign_in(server, "john")
    john_id = john.get("/ui/api/session").json()["user"]["id"]
    share(c, "budget", b["id"], users={john_id: "write"})
    path = f"/ui/api/budgets/{b['id']}"
    r = edit(john, "Bdgt", path, reserves=False)
    assert r.status_code == 409, r.text
    ((code, values),) = [(a["code"], a["values"]) for a in r.json()["confirm"]]
    assert code == "question.reserves-ended" and values["envelope"] == "no"
    assert [x["values"] for x in values["balances"]] == [
        {"label": "Transportation › Car maintenance", "held": "200.00"}
    ]
    assert edit(john, "Bdgt", path, True, reserves=False).status_code == 200
    with server.db.read(user=jane_id) as s:
        every = budgets.lines(s, s.get(Budget, b["id"]))
        got = sorted((ln.categoryId == roof, ln.fromMonth, ln.target) for ln in every)
    assert got == [
        (False, dt.date(2026, 10, 1), Decimal("500.00")),
        (False, dt.date(2026, 12, 1), None),
        (True, dt.date(2026, 12, 1), None),
    ]
    planned = [
        x["actorId"]
        for x in c.get("/ui/api/activity").json()["items"]
        if x["kind"] == "budget.planned" and x["subjectId"] == b["id"]
    ]
    assert planned[0] == john_id


def test_a_balance_is_never_carried_into_a_line_without_a_target(server, frozen):
    """Taking a reserve's target off asks, naming the balance that stops being kept; the line
    then carries only its own months, never the reserve's (S7.10.3)."""
    c, _, cat, b = setup_budget(server)
    reserves_on(c, b)
    repair = cat["Transportation › Car maintenance"]
    line = {"categoryId": repair, "amount": "100", "target": "1000"}
    assert put_plan(c, b, "2026-08-01", [line]).status_code == 200
    plain = {"categoryId": repair, "amount": "100", "rollover": True}
    r = put_plan(c, b, "2026-12-01", [plain])
    assert r.status_code == 409, r.text
    assert r.json()["confirm"][0]["values"] == {
        "label": "Transportation › Car maintenance",
        "held": "400.00",
        "kept": "no",
    }
    assert put_plan(c, b, "2026-12-01", [plain], confirm=True).status_code == 200
    r = row(month(c, b, "2026-12"), "Transportation › Car maintenance")
    assert (r["carried"], r["planned"], r["target"]) == ("0.00", "100.00", None)
    assert row(month(c, b, "2027-01"), "Transportation › Car maintenance")["carried"] == "100.00"


def test_a_budgets_moves_are_its_own_and_never_a_deleted_one(unscoped):
    """S7.10, R3.10: a budget reads its own moves, never another budget's of the same owner,
    and a deleted move is a correction that moves nothing."""
    s, owner = unscoped
    groceries = _figures_world(s, owner).cat["food.groceries"]
    b, other = _budget(s, owner), _budget(s, owner)

    def move(budget, gone=False):
        m = BudgetMove(createdById=SYSTEM,
                       id=ids.new_id("BdgMv"), budgetId=budget.id, month=dt.date(2026, 10, 1),
                       amount=Decimal(40), toCategoryId=groceries)  # fmt: skip
        if gone:
            m.mark_deleted(SYSTEM)
        s.add(m)
        return m

    kept = move(b)
    move(b, gone=True)
    move(other)
    s.flush()
    assert [m.id for m in moves(s, b)] == [kept.id]


def test_moves_add_up_by_month_and_category_in_less_out():
    """S7.10: what moves put into a category in a month, less what they took out of it; two moves
    in to one category in one month both count."""
    oct_, nov = dt.date(2026, 10, 1), dt.date(2026, 11, 1)

    def mv(month_, amount, to=None, from_=None):
        return SimpleNamespace(month=month_, amount=Decimal(amount), toCategoryId=to,
                               fromCategoryId=from_)  # fmt: skip

    rows = [mv(oct_, "50", to="Cat_a"), mv(oct_, "25", to="Cat_a"),
            mv(oct_, "10", to="Cat_b", from_="Cat_a"), mv(nov, "5", to="Cat_a")]  # fmt: skip
    assert net_moves(rows) == {
        (oct_, "Cat_a"): Decimal(65),
        (oct_, "Cat_b"): Decimal(10),
        (nov, "Cat_a"): Decimal(5),
    }


def test_a_reserve_starts_again_after_a_month_without_a_target(unscoped):
    """S7.10.3: a month whose line has no target sets the reserve back to nothing, and the run
    of lines with a target after it begins the month after; each month of the run puts in up to
    its target, takes its spending (never a transaction the budget leaves out, S7.3.5) and adds
    what was moved in. The month without a target is no reserve's."""
    s, owner = unscoped
    w = _figures_world(s, owner)
    b = _budget(s, owner)
    repair = w.cat["transport.maintenance"]
    aug, oct_, nov, dec = (dt.date(2026, m, 1) for m in (8, 10, 11, 12))
    s.add(BudgetAccount(budgetId=b.id, accountId=w.Checking, fromMonth=aug))

    def line(start, target):
        return BudgetLine(id=ids.new_id("BdgLn"), budgetId=b.id, categoryId=repair,
                          fromMonth=start, amount=Decimal(100), target=target,
                          heldInId=w.Savings if target else None)  # fmt: skip

    every = [line(aug, Decimal(300)), line(oct_, None), line(nov, Decimal(300))]
    _txn(s, w, "-30", dt.date(2026, 9, 10), "transport.maintenance")
    _txn(s, w, "-15", dt.date(2026, 11, 10), "transport.maintenance")
    _txn(s, w, "-25", dt.date(2026, 12, 10), "transport.maintenance")
    left_out = _txn(s, w, "-500", dt.date(2026, 12, 11), "transport.maintenance")
    s.add(BudgetLeaveOut(budgetId=b.id, transactionId=left_out.id, createdAt=T0))
    s.flush()
    moved = {(nov, repair): Decimal(40), (dec, repair): Decimal(10)}
    # November: 100 put in, 40 moved in, 15 spent: December starts with 125.
    assert reserve(Source(s, b, lines_=every), moved, repair, dec) == Reserve(
        repair, Decimal(300), w.Savings, Decimal(125), Decimal(100), Decimal(25), Decimal(10), nov
    )
    assert reserve(Source(s, b, lines_=every), moved, repair, oct_) is None


def test_a_transfer_with_one_of_the_budgets_accounts_that_month_is_moved_whole():
    """S7.10.4: a transfer with another of the budget's accounts, in a month it counts, is moved
    money, whole and naming the other end; one with an account the budget doesn't count then
    goes by its parts."""
    day = dt.date(2026, 11, 28)
    mem = Members((Span("Acct_c", dt.date(2026, 11, 1), None),))
    tr = Tree({"Cat_r": SimpleNamespace(parentId=None)})
    plan = {"Cat_r": SimpleNamespace(target=Decimal(500), cadence="month", heldInId="Acct_s")}
    t = SimpleNamespace(id="Txn_1", date=day, amount=Decimal(250), categoryId=None)
    parts = [("Cat_r", Decimal(250))]
    assert classify(t, parts, "Acct_c", "Acct_s", mem, tr, lambda m: plan) == [
        Flow("Txn_1", day, "moved", Decimal(250), otherId="Acct_c")
    ]
    early = SimpleNamespace(id="Txn_2", date=dt.date(2026, 10, 28), amount=Decimal(250),
                            categoryId=None)  # fmt: skip
    assert classify(early, [], "Acct_c", "Acct_s", mem, tr, lambda m: plan) == [
        Flow("Txn_2", early.date, "landed", Decimal(250))
    ]


def test_each_part_is_a_reserves_by_its_line_else_landed_when_money_in_else_the_accounts_own():
    """S7.10.4, S7.10.5: each part goes by its category's line that month, its own or its
    parent's: a line with a target makes it the reserve's, either sign; otherwise money in (a
    dollar is) has landed, and the rest, nothing included, is the account's own."""
    day = dt.date(2026, 12, 3)
    parents = {"Cat_r": None, "Cat_rc": "Cat_r", "Cat_p": None, "Cat_x": None}
    tr = Tree({k: SimpleNamespace(parentId=v) for k, v in parents.items()})
    plan = {"Cat_r": SimpleNamespace(target=Decimal(500), cadence="month", heldInId="Acct_s"),
            "Cat_p": SimpleNamespace(target=None, cadence="month", heldInId=None)}  # fmt: skip
    t = SimpleNamespace(id="Txn_1", date=day, amount=Decimal("-89.00"), categoryId=None)
    parts = [("Cat_r", Decimal(-80)), ("Cat_rc", Decimal(12)), ("Cat_p", Decimal(-20)),
             (None, Decimal("1.00")), ("Cat_x", Decimal("0.00")), (None, Decimal(-2))]  # fmt: skip
    assert classify(t, parts, None, "Acct_s", Members(()), tr, lambda m: plan) == [
        Flow("Txn_1", day, "reserve", Decimal(-80), reserveIn="Acct_s"),
        Flow("Txn_1", day, "reserve", Decimal(12), reserveIn="Acct_s"),
        Flow("Txn_1", day, "own", Decimal(-20)),
        Flow("Txn_1", day, "landed", Decimal("1.00")),
        Flow("Txn_1", day, "own", Decimal("0.00")),
        Flow("Txn_1", day, "own", Decimal(-2)),
    ]


def _in(s, account, amount, day, payee, kind, category=None, parts=(), gone=False):
    """A transaction in `account`, `parts` its splits (category id, amount); `gone` deletes it."""
    t = Transaction(createdById=SYSTEM,
                    id=ids.new_id("Txn"), accountId=account, date=day, kind=kind,
                    amount=Decimal(amount), payee=payee, categoryId=category)  # fmt: skip
    if gone:
        t.mark_deleted(SYSTEM)
    s.add(t)
    s.flush()  # the transaction before its parts, which name it
    for cat, part in parts:
        s.add(Split(id=ids.new_id("Split"), transactionId=t.id, categoryId=cat,
                    amount=Decimal(part)))  # fmt: skip
    s.flush()
    return t


def _moved(s, frm, to, amount, day):
    """A matched transfer of `amount` from `frm` to `to`: the half in `to`."""
    out = _in(s, frm, f"-{amount}", day, "To savings", "transfer")
    into = _in(s, to, amount, day, "From checking", "transfer")
    out.transferId, into.transferId = into.id, out.id
    s.flush()
    return into


def _given(b, month_, txn, amount, to=None):
    """Landed money given to a reserve's category (`to`), or kept as the account's own."""
    return BudgetMove(createdById=SYSTEM,
                      id=ids.new_id("BdgMv"), budgetId=b.id, month=month_, amount=Decimal(amount),
                      toCategoryId=to, transactionId=txn.id)  # fmt: skip


def _reserves_world(s, owner):
    """Checking, Savings and Ally counted by a budget from August 2026."""
    w = _figures_world(s, owner)
    ally = Account(id=ids.new_id("Acct"), ownerId=owner, name="Ally", type="savings")
    s.add(ally)
    s.flush()
    w.Ally = ally.id
    b = _budget(s, owner)
    for a in (w.Checking, w.Savings, w.Ally):
        s.add(BudgetAccount(budgetId=b.id, accountId=a, fromMonth=dt.date(2026, 8, 1)))
    s.flush()
    return w, b


def _line(b, category, amount, target=None, held=None, start=dt.date(2026, 11, 1)):
    return BudgetLine(id=ids.new_id("BdgLn"), budgetId=b.id, categoryId=category, fromMonth=start,
                      amount=Decimal(amount), target=target and Decimal(target),
                      heldInId=held)  # fmt: skip


def test_each_account_reserves_are_held_in_counts_its_transactions_to_the_months_end(unscoped):
    """S7.10.4, S7.10.5: for each account reserves are held in (never one deleted, nor a reserve
    held nowhere), its transactions to the month's last day, never a deleted one (R3.10), each
    counted once: transfers in from the budget's accounts are moved in, less what is kept as the
    account's own, however many parts it was kept in; each split part by its own category;
    landed money is listed, a dollar too, until given; a transfer of nothing is listed nowhere
    and is no withdrawal. The balance is the account's at the month's end. Every sum is a
    Decimal, none of an account without transactions included."""
    s, owner = unscoped
    w, b = _reserves_world(s, owner)
    repair, ef = w.cat["transport.maintenance"], w.cat["savings.emergency"]
    s.get(Account, w.Savings).withdrawalsAMonth = 6
    s.get(Account, w.Wallet).mark_deleted(SYSTEM)
    dec = dt.date(2026, 12, 1)
    every = [
        _line(b, w.cat["housing.rent"], 50, 1000, w.Wallet),  # held in a deleted account
        _line(b, repair, 100, 5000, w.Savings),
        _line(b, ef, 20, 1000, w.Ally),
        _line(b, w.cat["transport.parking"], 30, 300),  # held nowhere
        _line(b, w.cat["food.groceries"], 400),
    ]
    kept = _moved(s, w.Checking, w.Savings, "500.00", dt.date(2026, 12, 2))
    dollar = _moved(s, w.Checking, w.Savings, "1.00", dt.date(2026, 12, 3))
    plain = _moved(s, w.Checking, w.Savings, "250.00", dt.date(2026, 12, 4))
    _moved(s, w.Checking, w.Savings, "0.00", dt.date(2026, 12, 5))
    split = _in(s, w.Savings, "30.00", dt.date(2026, 12, 6), "Refund", "deposit",
                parts=((repair, "10.00"), (w.cat["food.groceries"], "20.00")))  # fmt: skip
    _in(s, w.Savings, "-80.00", dt.date(2026, 12, 8), "Midas", "withdrawal", repair)
    _in(s, w.Savings, "-60.00", dt.date(2026, 12, 10), "Midas", "withdrawal", repair, gone=True)
    interest = _in(s, w.Savings, "1.00", dt.date(2026, 12, 31), "Interest", "interest")
    _in(s, w.Savings, "-40.00", dt.date(2027, 1, 3), "Midas", "withdrawal", repair)
    rows = [_given(b, dec, kept, "200.00"), _given(b, dec, kept, "300.00"),
            _given(b, dec, dollar, "1.00"), _given(b, dec, split, "5.00", repair)]  # fmt: skip
    s.add_all(every + rows)
    s.flush()
    found = held_in(s, Source(s, b, lines_=every, moves=rows), dec)
    # Repair: 100 put in each of November and December, 5 given, 70 spent (80 less the 10
    # refunded): 135. The emergency fund: 20 a month, 40.
    assert found == [
        HeldIn(
            accountId=w.Savings,
            reserves=[(repair, Decimal(135))],
            total=Decimal(135),
            movedIn=Decimal(250),
            reservesFlow=Decimal(-70),
            given=Decimal(5),
            balance=Decimal(702),
            withdrawals=1,
            limit=6,
            unassigned=[
                Landed(split.id, split.date, "Refund", Decimal(20), Decimal(15)),
                Landed(interest.id, interest.date, "Interest", Decimal(1), Decimal(1)),
            ],
            transfers=[
                (Landed(kept.id, kept.date, "From checking", Decimal(500), Decimal(0)), True),
                (Landed(dollar.id, dollar.date, "From checking", Decimal(1), Decimal(0)), True),
                (Landed(plain.id, plain.date, "From checking", Decimal(250), Decimal(250)), False),
            ],
        ),
        HeldIn(
            accountId=w.Ally,
            reserves=[(ef, Decimal(40))],
            total=Decimal(40),
            movedIn=Decimal(0),
            reservesFlow=Decimal(0),
            given=Decimal(0),
            balance=Decimal(0),
            withdrawals=0,
            limit=None,
        ),
    ]
    ally = found[1]
    assert [type(x) for x in (ally.movedIn, ally.reservesFlow, ally.given)] == [Decimal] * 3


def test_a_part_kept_as_the_accounts_own_comes_off_only_money_moved_in(unscoped):
    """S7.10.4: what is kept as the account's own comes off a transfer in. A save refuses to
    change one kept to money out or nothing (S7.10.5), but an import can, matching the bank's
    row with another amount: it then counts whole, nothing kept off it. The rows are made
    directly, as the import leaves them."""
    s, owner = unscoped
    w, b = _reserves_world(s, owner)
    repair, dec = w.cat["transport.maintenance"], dt.date(2026, 12, 1)
    every = [_line(b, repair, 100, 5000, w.Savings)]
    checking = _moved(s, w.Savings, w.Checking, "100.00", dt.date(2026, 12, 9))
    back = s.get(Transaction, checking.transferId)  # the half in Savings, money out
    none = _moved(s, w.Checking, w.Savings, "0.00", dt.date(2026, 12, 5))
    rows = [_given(b, dec, back, "7.00"), _given(b, dec, none, "3.00")]
    s.add_all(every + rows)
    s.flush()
    (h,) = held_in(s, Source(s, b, lines_=every, moves=rows), dec)
    assert (h.movedIn, h.transfers) == (Decimal(-100), [])


def test_money_in_given_or_kept_stays_money_in_while_any_of_it_is(server, frozen):
    """S7.10.4, S7.10.5: while part of a transfer in is kept as the account's own, or landed
    money is given to a reserve, changing its amount to money out or to nothing is refused at
    the amount, as giving it would be; a smaller amount in is not. Once the move is deleted, or
    its budget is, the amount is free again."""
    c, acct, cat, b = setup_budget(server)
    savings = new_account(c, name="Ally", type="savings", mask="2222")
    reserves_on(c, b)
    assert budget_accounts(c, b, [acct["id"], savings["id"]]).status_code == 200
    repair = cat["Transportation › Car maintenance"]
    line = {"categoryId": repair, "amount": "100", "target": "5000", "heldInId": savings["id"]}
    assert put_plan(c, b, "2026-11-01", [line]).status_code == 200
    add(c, acct["id"], "-500.00", "2026-12-02", payee="To Ally, our savings")
    pair = add(c, savings["id"], "500.00", "2026-12-02", payee="From checking", kind="deposit")
    interest = add(c, savings["id"], "4.20", "2026-12-01", payee="Interest", kind="interest")
    r = landed(c, b, pair, {None: "200.00"})
    assert r.status_code == 200, r.text
    kept = r.json()["saved"][0]["record"]
    assert landed(c, b, interest, {repair: "4.20"}).status_code == 200
    for txn in (pair, interest):
        path = f"/ui/api/transactions/{txn['id']}"
        for amount in ("-500.00", "0.00"):
            bad = edit(c, "Txn", path, amount=amount)
            assert bad.status_code == 422, bad.text
            (err,) = bad.json()["errors"]
            assert (err["field"], err["code"], err["message"]) == (
                "amount", "amount-given-in-budget", msg.text("amount-given-in-budget")
            )  # fmt: skip
            assert c.get(path).json()["amount"] == txn["amount"]
    path = f"/ui/api/transactions/{pair['id']}"
    assert saved(edit(c, "Txn", path, amount="300.00"))["amount"] == "300.00"
    assert remove(c, "BdgMv", kept).status_code == 200
    assert saved(edit(c, "Txn", path, amount="-300.00"))["amount"] == "-300.00"
    assert remove(c, "Bdgt", c.get(f"/ui/api/budgets/{b['id']}").json()).status_code == 200
    path = f"/ui/api/transactions/{interest['id']}"
    assert saved(edit(c, "Txn", path, amount="0.00"))["amount"] == "0.00"


def test_money_given_in_a_budget_its_account_owner_cant_see_stays_money_in(server, frozen):
    """S7.10.5: interest landed in Bob's savings, shared with Jane and counted by her budget,
    given by her to a reserve held there: Bob, who doesn't see her budget, can't change it to
    money out either."""
    from conftest import make_user, sign_in
    from edits import share

    c, acct, cat, b = setup_budget(server)
    jane_id = c.get("/ui/api/session").json()["user"]["id"]
    make_user(server, "bob")
    bob = sign_in(server, "bob")
    savings = new_account(bob, name="Bob Savings", type="savings", mask="7777")
    share(bob, "account", savings["id"], users={jane_id: "read"})
    reserves_on(c, b)
    assert budget_accounts(c, b, [acct["id"], savings["id"]]).status_code == 200
    repair = cat["Transportation › Car maintenance"]
    line = {"categoryId": repair, "amount": "100", "target": "5000", "heldInId": savings["id"]}
    assert put_plan(c, b, "2026-11-01", [line]).status_code == 200
    interest = add(bob, savings["id"], "4.20", "2026-12-01", payee="Interest", kind="interest")
    assert landed(c, b, interest, {repair: "4.20"}).status_code == 200
    assert bob.get(f"/ui/api/budgets/{b['id']}").status_code == 404
    bad = edit(bob, "Txn", f"/ui/api/transactions/{interest['id']}", amount="-4.20")
    assert bad.status_code == 422, bad.text
    assert [(e["field"], e["code"]) for e in bad.json()["errors"]] == [
        ("amount", "amount-given-in-budget")
    ]


def test_each_transactions_parts_are_read_once_however_many_are_asked_never_a_deleted_one(
    unscoped,
):
    """S7.10.4, R3.10: the parts of each transaction asked about, each part once whichever chunk
    of 500 ids (one query's) holds it, the first and the 501st included; never a deleted part,
    a correction; nothing for a transaction without parts."""
    s, owner = unscoped
    w, _ = _reserves_world(s, owner)
    repair, groceries = w.cat["transport.maintenance"], w.cat["food.groceries"]
    day = dt.date(2026, 12, 6)
    first = _in(s, w.Savings, "30.00", day, "Refund", "deposit",
                parts=((repair, "10.00"), (groceries, "20.00")))  # fmt: skip
    gone = Split(id=ids.new_id("Split"), transactionId=first.id, categoryId=repair,
                 amount=Decimal(5))  # fmt: skip
    gone.mark_deleted(SYSTEM)
    s.add(gone)
    late = _in(s, w.Savings, "7.00", day, "Refund", "deposit", parts=((repair, "7.00"),))
    whole = _in(s, w.Savings, "4.00", day, "Interest", "interest")
    s.flush()
    asked = [first.id, *(f"Txn_none{i}" for i in range(499)), late.id, whole.id]
    assert asked.index(late.id) == 500
    found = _parts(s, asked)
    assert {k: sorted(v) for k, v in found.items()} == {
        first.id: sorted([(repair, Decimal(10)), (groceries, Decimal(20))]),
        late.id: [(repair, Decimal(7))],
    }


def _held(aid, short):
    """An account reserves are held in, `short` what its reserves have that it doesn't hold."""
    return HeldIn(aid, [], total=Decimal(1000), movedIn=Decimal(1000) - Decimal(short),
                  reservesFlow=Decimal(0), given=Decimal(0), balance=Decimal(0), withdrawals=0,
                  limit=None)  # fmt: skip


def test_a_cross_payment_is_given_back_net_and_never_more_than_either_account_is_out():
    """S7.10.4: one account reserves are held in paying for a reserve held in another is given
    that much straight back by the one holding it, net of what it has given since, and never
    more than the payer is short nor the holder ahead: a dollar due is given. A reserve held in
    no account listed, held in the payer itself, held nowhere, or not one's reserve at all
    (moved, landed, the account's own) is no cross payment; paid back in full, nothing is due."""
    day = dt.date(2026, 12, 8)

    def paid(reserve_in, amount=-200):
        return Flow("Txn_r", day, "reserve", Decimal(amount), reserveIn=reserve_in)

    def moved(other, amount):
        return Flow("Txn_m", day, "moved", Decimal(amount), otherId=other)

    held = [_held("Acct_p1", 500), _held("Acct_h1", -400), _held("Acct_p2", 1),
            _held("Acct_h2", -400), _held("Acct_p3", 500), _held("Acct_h3", -60),
            _held("Acct_p4", 500)]  # fmt: skip
    flows_of = {
        # A holder not listed (its account deleted) comes first: the payer's next is still paid.
        "Acct_p1": [
            paid("Acct_gone"),
            paid("Acct_h1"),
            moved("Acct_h1", 30),
            paid("Acct_p1", -50),
            paid(None, -40),
            Flow("Txn_l", day, "landed", Decimal(5)),
            Flow("Txn_o", day, "own", Decimal(-3)),
        ],
        "Acct_p2": [paid("Acct_h2")],
        "Acct_p3": [paid("Acct_h3")],
        "Acct_p4": [paid("Acct_h1", -100), moved("Acct_h1", 100)],
        "Acct_h1": [],
        "Acct_h2": [],
        "Acct_h3": [],
    }
    _pair(held, flows_of)
    # P1: 200 less 30 given back, under both. P2: short a dollar. P3: H3 only 60 ahead.
    one, two, three = (Between("Acct_h1", "Acct_p1", Decimal(170)),
                       Between("Acct_h2", "Acct_p2", Decimal(1)),
                       Between("Acct_h3", "Acct_p3", Decimal(60)))  # fmt: skip
    assert {h.accountId: h.between for h in held} == {
        "Acct_p1": [one],
        "Acct_h1": [one],
        "Acct_p2": [two],
        "Acct_h2": [two],
        "Acct_p3": [three],
        "Acct_h3": [three],
        "Acct_p4": [],
    }


def test_where_the_money_is_names_the_owners_account_reserves_are_held_in_once_taken_out(
    server, frozen
):
    """S7.10.4, S7.1.1: a budget's owner sees every account of theirs by name, an account
    reserves are held in too after it is taken out of the budget's accounts (S7.1.7): it is
    theirs, never *an account not shared* (See GH #719)."""
    c, acct, cat, b = setup_budget(server)
    ally = new_account(c, name="Ally", type="savings", mask="2222")
    assert budget_accounts(c, b, [acct["id"], ally["id"]]).status_code == 200
    reserves_on(c, b)
    repair = cat["Transportation › Car maintenance"]
    line = {"categoryId": repair, "amount": "100", "target": "5000", "heldInId": ally["id"]}
    assert put_plan(c, b, "2026-11-01", [line]).status_code == 200
    add(c, ally["id"], "4.20", "2026-12-01", payee="Interest", kind="interest")
    assert budget_accounts(c, b, [acct["id"]], month="2026-12").status_code == 200
    w = c.get(f"/ui/api/budgets/{b['id']}/where", params={"month": "2026-12"}).json()
    (h,) = w["heldIn"]
    assert (h["accountId"], h["accountName"]) == (ally["id"], "Ally")
    assert [x["transactionId"] is not None for x in h["unassigned"]] == [True]

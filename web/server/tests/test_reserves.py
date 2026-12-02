"""Reserves and where their money is (requirements S7.10, S1.2)."""

import datetime as dt
from decimal import Decimal
from types import SimpleNamespace

import pytest
from edits import budget_accounts, change, edit, new_id, saved
from test_accounts import add, new_account
from test_budgets import _budget, _figures_world, _txn, month, row, setup_budget

from moolakata import clock, ids
from moolakata.budgets import Members, Span, Tree, members, tree
from moolakata.budgets.reserves import Flow, Reserve, classify, moves, net_moves, reserve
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
    assert r.status_code == 409 and r.json()["asks"][0]["code"] == "balance-dropped"
    assert "200.00" in r.json()["asks"][0]["message"]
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
    assert r.json()["asks"][0]["message"] == (
        "Every target comes off from December 2026: Housing › Maintenance holds 300.00,"
        " Transportation › Car maintenance holds 200.00; the balances stop being kept."
    )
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
    assert r.status_code == 409 and "400.00" in r.json()["asks"][0]["message"]
    assert "stops being kept" in r.json()["asks"][0]["message"]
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
        m = BudgetMove(id=ids.new_id("BdgMv"), budgetId=budget.id, month=dt.date(2026, 10, 1),
                       amount=Decimal(40), toCategoryId=groceries)  # fmt: skip
        if gone:
            m.mark_deleted(None)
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
    mem, tr = members(s, b), tree(s, b)
    # November: 100 put in, 40 moved in, 15 spent: December starts with 125.
    assert reserve(s, tr, mem, every, moved, repair, dec) == Reserve(
        repair, Decimal(300), w.Savings, Decimal(125), Decimal(100), Decimal(25), Decimal(10), nov
    )
    assert reserve(s, tr, mem, every, moved, repair, oct_) is None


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

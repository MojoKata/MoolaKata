"""Envelope budgets (requirements S7.13): To Budget, card payment lines, owed not backed, and
what an overspent envelope does at the month's end."""

import datetime as dt
from decimal import Decimal

import pytest
from conftest import make_user, sign_in
from edits import budget_accounts, make
from sqlalchemy import select
from test_accounts import add, new_account
from test_budgets import _envelope_budget, cats, month, plan, row
from test_reserves import landed, put_plan, reserves_on

from moolakata import clock, ids
from moolakata.budgets import envelope
from moolakata.budgets.envelope import Envelope, EnvelopeMonth
from moolakata.budgets.totals import Source
from moolakata.ids import SYSTEM
from moolakata.store.entities.accounts import Account, Category, Transaction
from moolakata.store.entities.budgets import (
    Budget,
    BudgetAccount,
    BudgetLeaveOut,
    BudgetLine,
    BudgetMove,
)

T0 = dt.datetime(2026, 10, 20, 15, 0, tzinfo=dt.UTC)


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


def test_to_budget_card_lines_and_owed_not_backed(server, frozen):
    make_user(server, "jane")
    c = sign_in(server, "jane")
    chk = new_account(c)
    card = new_account(c, name="Visa", type="credit-card", mask="1111")
    cat = cats(c)
    r = make(c, "Bdgt", name="Envelopes", method="envelope", accountIds=[chk["id"], card["id"]])
    b = r.json()
    food, fun = cat["Food"], cat["Entertainment"]
    add(c, chk["id"], "3000.00", "2026-10-01", payee="Payroll", categoryId=cat["Income › Salary"])
    plan(
        c,
        b,
        "2026-10-01",
        [
            {"categoryId": food, "amount": "500.00"},
            {"categoryId": fun, "amount": "200.00", "overspend": "next"},
        ],
    )

    def view():
        return month(c, b, "2026-10")

    v = view()
    assert (v["toBudget"], v["assigned"]) == ("2300.00", "700.00")
    # Cash spent comes out of the envelope and the cash alike: To Budget doesn't move.
    add(c, chk["id"], "-100.00", "2026-10-03", payee="Kroger", categoryId=cat["Food › Groceries"])
    assert view()["toBudget"] == "2300.00"
    # A charge to the card moves the money from the envelope to the card's payment line.
    add(
        c,
        card["id"],
        "-150.00",
        "2026-10-04",
        payee="Whole Foods",
        categoryId=cat["Food › Groceries"],
    )
    v = view()
    assert v["toBudget"] == "2300.00" and row(v, "Food")["remaining"] == "250.00"
    (line,) = v["cards"]
    assert (line["setAside"], line["owed"], line["notBacked"]) == ("150.00", "150.00", "0.00")
    # Beyond what the envelope held: the envelope stops at nothing, the rest is owed, not backed.
    add(c, card["id"], "-260.00", "2026-10-05", payee="Concert", categoryId=cat["Entertainment"])
    v = view()
    assert row(v, "Entertainment")["remaining"] == "0.00" and v["toBudget"] == "2300.00"
    (line,) = v["cards"]
    assert (line["setAside"], line["owed"], line["notBacked"]) == ("350.00", "410.00", "60.00")
    # The Spent card counts it as spent and names it (S7.3.12): every dollar of the month's
    # spending, $100 + $150 + $260, against $700 available.
    assert row(v, "Entertainment")["unbacked"] == "60.00"
    assert (v["available"], v["left"], v["unbacked"]) == ("700.00", "190.00", "60.00")
    card_ = c.get("/ui/api/dashboard").json()["budget"]
    assert (card_["spent"], card_["left"], card_["unbacked"]) == ("510.00", "190.00", "60.00")
    # A payment to the card takes from its line, cash and line alike.
    add(c, chk["id"], "-300.00", "2026-10-10", payee="Visa payment")
    add(c, card["id"], "300.00", "2026-10-10", payee="Thank you", kind="deposit")
    v = view()
    (line,) = v["cards"]
    assert (v["toBudget"], line["setAside"], line["notBacked"]) == ("2300.00", "50.00", "60.00")
    # A move from To Budget covers the debt, and another adds to an envelope.
    for body in ({"cardId": card["id"]}, {"toCategoryId": food}):
        r = make(
            c, "BdgMv", **{"budgetId": b["id"], **{"month": "2026-10-01", "amount": "60.00"} | body}
        )
        assert r.status_code == 200, r.text
    v = view()
    (line,) = v["cards"]
    assert (v["toBudget"], v["assignedByMoves"], line["notBacked"]) == ("2180.00", "120.00", "0.00")
    assert row(v, "Food")["remaining"] == "310.00"
    assert {m["toLabel"] for m in v["moves"]} == {"Food", "Visa's payment"}


def test_a_moves_save_answers_it_as_its_month_lists_it_naming_the_card_to_its_maker(server, frozen):
    """S7.11, S7.13.2: a move into a card's payment line is answered by its save as the month
    lists it, the line named by the card its maker reads."""
    c, _, _, b = _envelope_budget(server)
    r = make(c, "BdgMv", budgetId=b["id"], month="2026-10-01", cardId=b["card"], amount="60.00")
    assert r.status_code == 200, r.text
    answered = r.json()
    assert answered["toLabel"] == "Visa's payment"
    assert month(c, b, "2026-10")["moves"] == [answered]


def test_an_overspent_envelope_carried_or_taken_from_next_month(server, frozen):
    make_user(server, "jane")
    c = sign_in(server, "jane")
    chk = new_account(c)
    cat = cats(c)
    b = make(c, "Bdgt", name="Envelopes", method="envelope", accountIds=[chk["id"]]).json()
    food, fun = cat["Food"], cat["Entertainment"]
    add(c, chk["id"], "2000.00", "2026-10-01", payee="Payroll", categoryId=cat["Income › Salary"])
    plan(
        c,
        b,
        "2026-10-01",
        [
            {"categoryId": food, "amount": "300.00"},
            {"categoryId": fun, "amount": "100.00", "overspend": "next"},
        ],
    )
    add(c, chk["id"], "-340.00", "2026-10-03", payee="Kroger", categoryId=cat["Food › Groceries"])
    add(c, chk["id"], "-130.00", "2026-10-04", payee="Concert", categoryId=fun)
    oct_ = month(c, b, "2026-10")
    assert (
        row(oct_, "Food")["state"] == "over" and row(oct_, "Entertainment")["remaining"] == "-30.00"
    )
    nov = month(c, b, "2026-11")
    # Carried negative: November starts 40 short. Taken from next month: it starts at nothing.
    assert row(nov, "Food")["carried"] == "-40.00"
    assert row(nov, "Entertainment")["carried"] == "0.00"
    # So November's To Budget is what is left after the shortfall: 1530 cash, less 260 and 100.
    assert nov["toBudget"] == "1170.00"
    bad = make(c, "BdgMv", budgetId=b["id"], month="2026-10-01", amount="5", cardId=chk["id"])
    assert bad.status_code == 422


def test_landed_money_given_to_a_reserve_comes_out_of_to_budget(server, frozen):
    """Money given to a reserve is a move into it (S7.10.5): its envelope gains it and To
    Budget, whose cash it already raised, loses it; what is kept as the account's own moves
    nothing (S7.13.1)."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    chk = new_account(c)
    ally = new_account(c, name="Ally", type="savings", mask="2222")
    cat = cats(c)
    b = make(c, "Bdgt", name="Envelopes", method="envelope", accountIds=[chk["id"]]).json()
    assert budget_accounts(c, b, [chk["id"], ally["id"]]).status_code == 200
    reserves_on(c, b)
    repair = cat["Transportation › Car maintenance"]
    line = {"categoryId": repair, "amount": "100", "target": "1000", "heldInId": ally["id"]}
    assert put_plan(c, b, "2026-10-01", [line]).status_code == 200
    add(c, chk["id"], "3000.00", "2026-10-01", payee="Payroll", categoryId=cat["Income › Salary"])
    interest = add(c, ally["id"], "40.00", "2026-10-03", payee="Interest", kind="interest")
    v = month(c, b, "2026-10")
    label = "Transportation › Car maintenance"
    assert (v["toBudget"], row(v, label)["balance"]) == ("2940.00", "100.00")
    assert landed(c, b, interest, {repair: "30.00", None: "10.00"}).status_code == 200
    v = month(c, b, "2026-10")
    r = row(v, label)
    assert (v["toBudget"], v["assignedByMoves"]) == ("2910.00", "30.00")
    assert (r["moved"], r["balance"]) == ("30.00", "130.00")


def test_a_reserves_envelope_keeps_its_money_when_the_target_comes_off(server, frozen):
    """In an envelope budget the balance is money set aside: taking a reserve's target off
    asks, saying the money stays in the envelope, now an ordinary line (S7.10.3, S7.13.3)."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    chk = new_account(c)
    cat = cats(c)
    b = make(c, "Bdgt", name="Envelopes", method="envelope", accountIds=[chk["id"]]).json()
    reserves_on(c, b)
    add(c, chk["id"], "3000.00", "2026-10-01", payee="Payroll", categoryId=cat["Income › Salary"])
    repair = cat["Transportation › Car maintenance"]
    line = {"categoryId": repair, "amount": "100", "target": "1000"}
    assert put_plan(c, b, "2026-10-01", [line]).status_code == 200
    plain = {"categoryId": repair, "amount": "100"}
    r = put_plan(c, b, "2026-11-01", [plain])
    assert r.status_code == 409
    (ask,) = r.json()["confirm"]
    assert (ask["code"], ask["values"]) == (
        "question.reserve-ended",
        {"label": "Transportation › Car maintenance", "held": "100.00", "kept": "yes"},
    )
    assert put_plan(c, b, "2026-11-01", [plain], confirm=True).status_code == 200
    r = row(month(c, b, "2026-11"), "Transportation › Car maintenance")
    assert (r["carried"], r["remaining"], r["target"]) == ("100.00", "200.00", None)


def test_turning_reserves_off_leaves_the_money_in_the_envelopes(server, frozen):
    """Turning reserves off takes every target off from this month; in an envelope budget the
    balances stay in the envelopes (S7.1.4, S7.10.3)."""
    from edits import edit

    make_user(server, "jane")
    c = sign_in(server, "jane")
    chk = new_account(c)
    cat = cats(c)
    b = make(c, "Bdgt", name="Envelopes", method="envelope", accountIds=[chk["id"]]).json()
    reserves_on(c, b)
    add(c, chk["id"], "3000.00", "2026-10-01", payee="Payroll", categoryId=cat["Income › Salary"])
    repair = cat["Transportation › Car maintenance"]
    line = {"categoryId": repair, "amount": "100", "target": "1000"}
    assert put_plan(c, b, "2026-10-01", [line]).status_code == 200
    clock.fix(T0 + dt.timedelta(days=12))  # November 1st
    c = sign_in(server, "jane")
    path = f"/ui/api/budgets/{b['id']}"
    r = edit(c, "Bdgt", path, reserves=False)
    assert r.status_code == 409, r.text
    (ask,) = r.json()["confirm"]
    assert ask["code"] == "question.reserves-ended"
    assert (ask["values"]["month"], ask["values"]["envelope"]) == ("2026-11-01", "yes")
    assert [x["values"] for x in ask["values"]["balances"]] == [
        {"label": "Transportation › Car maintenance", "held": "100.00"}
    ]
    assert edit(c, "Bdgt", path, True, reserves=False).status_code == 200
    r = row(month(c, b, "2026-11"), "Transportation › Car maintenance")
    assert (r["carried"], r["target"]) == ("100.00", None)


def test_gifts_and_giving_are_assigned_as_yearly_lines(server, frozen):
    """S7.3.6, S7.13.1: the gift and giving plans' yearly amounts are envelopes assigned a
    twelfth a month, so To Budget sets their money aside and their spending comes out of them."""
    from edits import giving_plan

    make_user(server, "jane")
    c = sign_in(server, "jane")
    chk = new_account(c)
    cat = cats(c)
    b = make(c, "Bdgt", name="Envelopes", method="envelope", accountIds=[chk["id"]]).json()
    assert make(c, "GfPln", name="Emma Doe", sex="female", budget="1200").status_code == 200
    assert giving_plan(c, 2026, targetKind="amount", amount="600").status_code == 200
    add(c, chk["id"], "3000.00", "2026-10-01", payee="Payroll", categoryId=cat["Income › Salary"])
    plan(c, b, "2026-10-01", [{"categoryId": cat["Food"], "amount": "500.00"}])
    v = month(c, b, "2026-10")
    gifts = row(v, "Gifts")
    assert v["toBudget"] == "2350.00"
    assert (gifts["planned"], gifts["putIn"], gifts["fromPlan"]) == ("100.00", "100.00", "gifts")
    assert row(v, "Giving")["planned"] == "50.00"
    add(c, chk["id"], "-100.00", "2026-10-05", payee="Toy store", categoryId=cat["Gifts"])
    v = month(c, b, "2026-10")
    assert (v["toBudget"], row(v, "Gifts")["remaining"]) == ("2350.00", "0.00")
    # November's twelfth comes on top of what October's envelope kept.
    assert row(month(c, b, "2026-11"), "Giving")["planned"] == "100.00"


NOT_SHARED = "an account not shared"


def _household(server):
    """Jane's envelope budget counts her Checking, her Chase Sapphire card and her Ally Savings,
    where the roof's reserve is held and $40 of interest has landed, and chooses Ally as where
    Checking's money moves from; Bob follows it at write and reads only Checking (S7.1.1)."""
    from edits import change, saved, share

    make_user(server, "jane")
    c = sign_in(server, "jane")
    chk = new_account(c)
    card = new_account(c, name="Chase Sapphire", type="credit-card", mask="1111")
    ally = new_account(c, name="Ally Savings", type="savings", mask="2222")
    cat = cats(c)
    b = make(c, "Bdgt", name="Envelopes", method="envelope", accountIds=[chk["id"]]).json()
    roles = {chk["id"]: {"movedFromId": ally["id"]}}
    assert budget_accounts(c, b, [chk["id"], card["id"], ally["id"]], roles=roles).is_success
    reserves_on(c, b)
    roof = cat["Housing › Maintenance"]
    lines = [
        {"categoryId": cat["Food"], "amount": "500.00"},
        {"categoryId": roof, "amount": "150.00", "target": "5000", "heldInId": ally["id"]},
    ]
    assert put_plan(c, b, "2026-10-01", lines).status_code == 200
    add(c, chk["id"], "3000.00", "2026-10-01", payee="Payroll", categoryId=cat["Income › Salary"])
    add(c, card["id"], "-150.00", "2026-10-04", payee="Whole Foods", categoryId=cat["Food"])
    add(c, ally["id"], "40.00", "2026-10-03", payee="Interest", kind="interest")
    make_user(server, "bob")
    bob = sign_in(server, "bob")
    bob_id = bob.get("/ui/api/session").json()["user"]["id"]
    share(c, "budget", b["id"], users={bob_id: "write"})
    share(c, "account", chk["id"], users={bob_id: "read"})
    saved(change(bob, "User", bob.get("/ui/api/profile").json(), activeBudgetId=b["id"]))
    return c, bob, b, cat, card, ally


def _no_transactions(server, text: str, *hidden: dict) -> None:
    """None of these accounts' transactions is named: no id, no payee (S7.1.1)."""
    with server.db.read(unscoped="test") as s:
        txns = s.scalars(
            select(Transaction).where(Transaction.accountId.in_([a["id"] for a in hidden]))
        ).all()
    assert txns
    for t in txns:
        assert t.id not in text and (t.payee is None or t.payee not in text)


def test_a_receiver_sees_the_owners_figures_and_the_accounts_it_counts_by_name(server, frozen):
    """S7.1.1, S10.3.4: Bob's month counts Jane's card and her Ally Savings as hers does, spent,
    To Budget and the reserve alike, and names both, with their ids, though neither is shared
    with him: as the card's payment line, in a move into it and where the reserve is held; none
    of their transactions. His change to the reserve's line keeps where it is held."""
    from edits import new_id

    c, bob, b, cat, card, ally = _household(server)
    roof = cat["Housing › Maintenance"]
    fields = {"budgetId": b["id"], "month": "2026-10-01", "cardId": card["id"], "amount": "10.00"}
    op = {"op": "create", "entity": "BdgMv", "id": new_id("BdgMv"), "fields": fields}
    r = c.post("/ui/api/save", json={"ops": [op]})
    assert r.status_code == 200, r.text
    mine, theirs = month(c, b, "2026-10"), month(bob, b, "2026-10")
    totals = ("spent", "income", "toBudget", "assigned", "assignedByMoves", "available", "left")
    assert mine["spent"] == "150.00"
    assert [theirs[k] for k in totals] == [mine[k] for k in totals]
    assert mine["rows"] == theirs["rows"]
    assert row(mine, "Housing › Maintenance")["heldInId"] == ally["id"]
    assert [(x["accountId"], x["name"]) for x in mine["cards"]] == [(card["id"], card["name"])]
    assert [(x["accountId"], x["name"]) for x in theirs["cards"]] == [(card["id"], card["name"])]
    figures = ("setAside", "owed", "paid", "notBacked")
    assert [[x[k] for k in figures] for x in theirs["cards"]] == [
        [x[k] for k in figures] for x in mine["cards"]
    ]
    assert [x["toLabel"] for x in theirs["moves"]] == ["Chase Sapphire's payment"]
    assert [x["toLabel"] for x in mine["moves"]] == ["Chase Sapphire's payment"]
    plan_path = f"/ui/api/budgets/{b['id']}/plan"
    lines = bob.get(plan_path, params={"month": "2026-10"}).json()["lines"]
    assert [x["heldInId"] for x in lines] == [None, ally["id"]]
    _no_transactions(server, str(theirs) + str(lines), card, ally)
    # Bob's draft sends only what he changed: the reserve stays held in Ally.
    (line,) = [x for x in lines if x["categoryId"] == roof]
    op = {"op": "update", "entity": "BdgLn", "id": line["id"], "version": line["version"],
          "fields": {"amount": "175.00"}}  # fmt: skip
    r = bob.post("/ui/api/save", json={"ops": [op]})
    assert r.status_code == 200, r.text
    lines = c.get(plan_path, params={"month": "2026-10"}).json()["lines"]
    assert [(x["amount"], x["heldInId"]) for x in lines if x["categoryId"] == roof] == [
        ("175.00", ally["id"])
    ]


def test_where_the_money_is_names_the_budgets_accounts_to_the_receiver(server, frozen):
    """S7.1.1, S7.10.4, S10.3.4: Bob's Where the money is holds the reserve in Ally Savings,
    with the interest landed there, and the card's payments, as Jane's does, each account the
    budget counts named with its id though not shared with him, none of their transactions."""
    c, bob, b, _, card, ally = _household(server)
    path = f"/ui/api/budgets/{b['id']}/where"
    mine = c.get(path, params={"month": "2026-10"}).json()
    theirs = bob.get(path, params={"month": "2026-10"}).json()
    assert [(h["accountId"], h["accountName"]) for h in mine["heldIn"]] == [
        (ally["id"], ally["name"])
    ]
    assert [(h["accountId"], h["accountName"]) for h in theirs["heldIn"]] == [
        (ally["id"], ally["name"])
    ]
    kept = ("reserves", "total", "movedIn", "given", "balance", "toMove")
    assert [[h[k] for k in kept] for h in theirs["heldIn"]] == [
        [h[k] for k in kept] for h in mine["heldIn"]
    ]
    assert [(x["transactionId"], x["free"]) for x in theirs["heldIn"][0]["unassigned"]] == [
        (None, "40.00")
    ]
    assert [(x["accountId"], x["accountName"]) for x in theirs["cards"]] == [
        (card["id"], card["name"])
    ]
    assert [x["owed"] for x in theirs["cards"]] == [x["owed"] for x in mine["cards"]] == ["150.00"]
    _no_transactions(server, str(theirs), card, ally)
    # The budget and its accounts name Ally as where Checking's money moves from, to him too.
    base = f"/ui/api/budgets/{b['id']}"
    mine, theirs = c.get(base).json(), bob.get(base).json()
    assert ally["id"] in [r["movedFromId"] for r in mine["roles"]]
    assert theirs["roles"] == mine["roles"]
    assert bob.get(f"{base}/accounts").json() == c.get(f"{base}/accounts").json()


def test_a_receiver_sees_the_amounts_of_an_account_not_shared_but_not_its_transactions(
    server, frozen
):
    """S7.1.1: money landed in Ally, moved in from Checking, and sent between Ally and Jane's
    brokerage with no category reaches Bob's month and Where the money is as amounts only,
    each list's rows from Ally added into one row (left and entered apart, kept and moved in
    apart) under Ally's name, with no payee, date or transaction id; his own Checking's rows
    keep theirs, the brokerage the budget doesn't count stays unnamed, and the totals are
    Jane's."""
    c, bob, b, _, card, ally = _household(server)
    chk = b["accountIds"][0]
    brokerage = new_account(c, name="Fidelity", type="brokerage", mask="3333")
    hidden = [add(c, ally["id"], "5.00", "2026-10-08", payee="Cash-back", kind="interest")]
    for day, amount in (("2026-10-02", "100.00"), ("2026-10-09", "50.00")):
        out = add(c, chk, f"-{amount}", day, payee="To Ally")
        hidden.append(add(c, ally["id"], amount, day, payee="From checking", kind="deposit"))
        assert hidden[-1]["transferId"] == out["id"]
    for day, amount, back in (
        ("2026-10-10", "-200.00", "200.00"),
        ("2026-10-12", "-100.00", "100.00"),
        ("2026-10-14", "60.00", "-60.00"),
    ):
        hidden.append(add(c, ally["id"], amount, day, payee="Fidelity sweep"))
        kind = "deposit" if back[0] != "-" else "withdrawal"
        pair = add(c, brokerage["id"], back, day, payee="Sweep", kind=kind)
        assert pair["transferId"] == hidden[-1]["id"]
    out = add(c, chk, "-25.00", "2026-10-11", payee="To Fidelity")
    add(c, brokerage["id"], "25.00", "2026-10-11", payee="From checking", kind="deposit")
    mine, theirs = month(c, b, "2026-10"), month(bob, b, "2026-10")
    assert [x["amount"] for x in mine["moved"]] == ["-200.00", "-25.00", "-100.00", "60.00"]
    # Each added row stands where its first one did.
    assert theirs["moved"] == [
        {"transactionId": None, "date": None, "accountName": "Ally Savings",
         "otherAccountName": None, "amount": "-300.00", "payee": None},
        {"transactionId": out["id"], "date": "2026-10-11", "accountName": "Checking",
         "otherAccountName": NOT_SHARED, "amount": "-25.00", "payee": "To Fidelity"},
        {"transactionId": None, "date": None, "accountName": "Ally Savings",
         "otherAccountName": None, "amount": "60.00", "payee": None},
    ]  # fmt: skip
    totals = ("spent", "income", "saved", "toBudget", "available")
    assert [theirs[k] for k in totals] == [mine[k] for k in totals]
    path = f"/ui/api/budgets/{b['id']}/where"
    (h,) = c.get(path, params={"month": "2026-10"}).json()["heldIn"]
    (theirs_h,) = bob.get(path, params={"month": "2026-10"}).json()["heldIn"]
    # What entered from the brokerage landed in Ally too.
    assert [x["free"] for x in h["unassigned"]] == ["40.00", "5.00", "60.00"]
    assert theirs_h["unassigned"] == [
        {"transactionId": None, "date": None, "payee": None, "amount": "105.00", "free": "105.00"}
    ]
    assert [x["amount"] for x in h["transfers"]] == ["100.00", "50.00"]
    assert theirs_h["transfers"] == [
        {"transactionId": None, "date": None, "payee": None, "amount": "150.00", "kept": False}
    ]
    kept = ("total", "movedIn", "given", "balance", "toMove")
    assert [theirs_h[k] for k in kept] == [h[k] for k in kept]
    text = str(theirs) + str(theirs_h)
    for t in hidden:
        assert t["id"] not in text and t["payee"] not in text
    assert "Interest" not in text and brokerage["id"] not in text
    _no_transactions(server, text, card, ally)


def test_a_receivers_other_views_count_the_owners_accounts_not_shared_with_them(server, frozen):
    """S7.1.1: Bob's review, its loose ends and what changed since Jane reviewed it, his
    dashboard's budget card, cash flow, trends, a comparison and an estimate count Jane's card
    and Ally Savings as hers do, and name them as hers do (S10.3.4)."""
    c, bob, b, cat, card, ally = _household(server)
    base = f"/ui/api/budgets/{b['id']}"
    assert c.post(f"{base}/review", json={"month": "2026-10-01"}).is_success
    add(c, card["id"], "-20.00", "2026-10-06", payee="Bistro", categoryId=cat["Food"])

    def review(who):
        return who.get(f"{base}/review", params={"month": "2026-10"}).json()

    mine, theirs = review(c), review(bob)
    assert mine["reviewed"]["changes"][0] == "Food: spent 150.00 then, 170.00 now"
    assert theirs["reviewed"]["changes"] == mine["reviewed"]["changes"]
    assert [x["over"] for x in theirs["overspent"]] == [x["over"] for x in mine["overspent"]]
    assert theirs["toBudget"] == mine["toBudget"]
    assert [x["toMove"] for x in theirs["toMove"]] == [x["toMove"] for x in mine["toMove"]]
    assert {x["accountName"] for x in mine["toMove"]} == {ally["name"]}
    assert theirs["toMove"] == mine["toMove"]
    _no_transactions(server, str(theirs), card, ally)
    card_ = c.get("/ui/api/dashboard").json()["budget"]
    assert bob.get("/ui/api/dashboard").json()["budget"] == card_
    assert card_["spent"] == "170.00"
    for path, params in (
        ("cash-flow", {"month": "2026-10"}),
        ("trends", {"month": "2026-10"}),
        ("compare", {"other": b["id"], "month": "2026-10"}),
        ("estimate", {}),
    ):
        got = [who.get(f"{base}/{path}", params=params) for who in (c, bob)]
        assert all(r.status_code == 200 for r in got), [r.text for r in got]
        assert got[1].json() == got[0].json(), path


def test_a_transfer_between_the_budgets_accounts_comes_out_of_no_envelope(server, frozen):
    """S7.3.2, S7.1.2: $80 from the Visa to Checking, both counted, moves no money in or out,
    whatever its category: no envelope spends it and the card's line sets nothing aside."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    chk = new_account(c)
    card = new_account(c, name="Visa", type="credit-card", mask="1111")
    cat = cats(c)
    b = make(c, "Bdgt", name="Envelopes", method="envelope", accountIds=[chk["id"], card["id"]])
    b = b.json()
    add(c, chk["id"], "3000.00", "2026-10-01", payee="Payroll", categoryId=cat["Income › Salary"])
    plan(c, b, "2026-10-01", [{"categoryId": cat["Food"], "amount": "500.00"}])
    out = add(c, card["id"], "-80.00", "2026-10-05", payee="Cash advance", categoryId=cat["Food"])
    back = add(c, chk["id"], "80.00", "2026-10-05", payee="From Visa", kind="deposit")
    assert back["transferId"] == out["id"]
    v = month(c, b, "2026-10")
    assert (v["spent"], row(v, "Food")["actual"]) == ("0.00", "0.00")
    assert [x["setAside"] for x in v["cards"]] == ["0.00"]


def test_to_budget_starts_from_the_cash_at_the_days_end_and_none_after(unscoped):
    """S7.13.1: the cash To Budget starts from is each account's balance as it stood at the
    month's end, money after it not there yet; with no account it is none, still money."""
    s, owner = unscoped
    chk, sav = (Account(id=ids.new_id("Acct"), ownerId=owner, name=n, type=n.lower())
                for n in ("Checking", "Savings"))  # fmt: skip
    s.add_all([chk, sav])
    s.flush()
    for a, amount, day in ((chk, "100", dt.date(2026, 9, 10)), (chk, "50", dt.date(2026, 10, 1)),
                           (sav, "30", dt.date(2026, 9, 30))):  # fmt: skip
        s.add(Transaction(createdById=SYSTEM,
                          id=ids.new_id("Txn"), accountId=a.id, date=day, kind="deposit",
                          amount=Decimal(amount)))  # fmt: skip
    b = Budget(id=ids.new_id("Bdgt"), ownerId=owner, name="Envelopes", method="envelope",
               startMonth=SEP)  # fmt: skip
    s.add(b)
    s.flush()
    for a in (chk, sav):
        s.add(BudgetAccount(budgetId=b.id, accountId=a.id, fromMonth=SEP))
    s.flush()
    # The monthly totals keep each account's balance at the month's end (S7.3.10).
    got = {a.accountId: a.balance for a in Source(s, b).month(SEP).accounts}
    assert got == {chk.id: 100, sav.id: 30}
    assert envelope.month(Source(s, b), SEP).toBudget == 130
    empty = Budget(id=ids.new_id("Bdgt"), ownerId=owner, name="Empty", method="envelope",
                   startMonth=SEP)  # fmt: skip
    s.add(empty)
    s.flush()
    none = envelope.month(Source(s, empty), SEP).toBudget
    assert none == 0 and isinstance(none, Decimal)


def test_an_envelope_with_a_line_of_its_own_is_assigned_by_it_not_by_the_gift_plans(server, frozen):
    """S7.3.6, S7.13.1: Gifts and Giving are assigned a twelfth of their plans' year, but a
    line made for one before its plan keeps assigning it, its own amount a month."""
    from edits import giving_plan, saved

    c, _, cat, b = _envelope_budget(server)
    plan(c, b, "2026-10-01", [{"categoryId": cat["Gifts"], "amount": "80.00"}])
    assert make(c, "GfPln", name="Emma Doe", sex="female", budget="1200").status_code == 200
    saved(giving_plan(c, 2026, targetKind="amount", amount="600"))
    v = month(c, b, "2026-10")
    assert [(r["label"], r["cadence"], r["putIn"]) for r in v["rows"]] == [
        ("Gifts", "month", "80.00"),
        ("Giving", "year", "50.00"),
    ]
    assert v["assigned"] == "130.00"


# ---------- an envelope month worked out directly (S7.13), unscoped as the server works ----------

AUG, SEP, OCT, NOV = (dt.date(2026, m, 1) for m in (8, 9, 10, 11))


class _Envelopes:
    """An envelope budget made row by row, starting in `start`: its accounts, categories,
    plan lines, moves and transactions, and its month as `envelope.month` works it out."""

    def __init__(self, s, owner, start):
        self.s, self.owner = s, owner
        self.b = Budget(id=ids.new_id("Bdgt"), ownerId=owner, name="Envelopes", method="envelope",
                        startMonth=start)  # fmt: skip
        s.add(self.b)
        s.flush()

    def account(self, name, kind="checking", since=AUG):
        a = Account(id=ids.new_id("Acct"), ownerId=self.owner, name=name, type=kind)
        self.s.add(a)
        self.s.flush()
        self.s.add(BudgetAccount(budgetId=self.b.id, accountId=a.id, fromMonth=since))
        return a

    def category(self, name):
        c = Category(createdById=SYSTEM, id=ids.new_id("Cat"), name=name, kind="expense")
        self.s.add(c)
        return c.id

    def line(self, cat, month, amount, **kw):
        self.s.add(BudgetLine(id=ids.new_id("BdgLn"), budgetId=self.b.id, categoryId=cat,
                              fromMonth=month, amount=Decimal(amount), **kw))  # fmt: skip

    def move(self, month, amount, **kw):
        self.s.add(BudgetMove(id=ids.new_id("BdgMv"), budgetId=self.b.id, month=month,
                              amount=Decimal(amount), **{"createdById": SYSTEM, **kw}))  # fmt: skip

    def txn(self, a, day, amount, cat=None, to=None, left_out=False):
        """A transaction in `a`; `to` makes it a matched transfer with that account."""
        amount = Decimal(amount)
        kind = "transfer" if to else "withdrawal" if amount < 0 else "deposit"
        t = Transaction(createdById=SYSTEM,
                        id=ids.new_id("Txn"), accountId=a.id, date=day, kind=kind, amount=amount,
                        categoryId=cat)  # fmt: skip
        self.s.add(t)
        if to:
            o = Transaction(createdById=SYSTEM,
                            id=ids.new_id("Txn"), accountId=to.id, date=day, kind="transfer",
                            amount=-amount)  # fmt: skip
            self.s.add(o)
            self.s.flush()
            t.transferId, o.transferId = o.id, t.id
        if left_out:
            self.s.flush()
            self.s.add(BudgetLeaveOut(budgetId=self.b.id, transactionId=t.id, createdAt=T0))
        return t

    def month(self, target):
        s, b = self.s, self.b
        s.flush()
        return envelope.month(Source(s, b), target)


def test_an_envelope_budget_counts_from_its_first_month_and_each_account_from_its_own(unscoped):
    """S7.13.1, S7.1.7: To Budget starts in the budget's first month, a line from before it
    assigning nothing earlier; each month counts the accounts the budget counted then, and
    their cash at the month's end, none after."""
    e = _Envelopes(*unscoped, start=SEP)
    chk = e.account("Checking", since=AUG)
    sav = e.account("Savings", "savings", since=OCT)
    food = e.category("Food")
    e.line(food, AUG, "100")
    e.txn(chk, AUG, "1000")
    e.txn(sav, dt.date(2026, 9, 15), "500")
    e.txn(chk, NOV, "50")
    assert e.month(SEP).toBudget == 900  # Checking's 1000 less September's 100
    assert e.month(OCT) == EnvelopeMonth(
        Decimal(1300),
        Decimal(100),
        Decimal(0),
        {food: Envelope(*map(Decimal, (100, 100, 0, 0, 0)))},
        [],
    )


def test_a_months_moves_add_up_into_a_category_out_of_another_and_into_a_cards_line(unscoped):
    """S7.11, S7.13.1, S7.13.2: each of a month's moves adds to where it goes and takes from
    where it comes from, a category, To Budget, or into a card's payment line."""
    e = _Envelopes(*unscoped, start=OCT)
    chk, visa = e.account("Checking"), e.account("Visa", "credit-card")
    e.txn(chk, OCT, "1000")
    food, fun = e.category("Food"), e.category("Fun")
    e.line(food, OCT, "100")
    e.line(fun, OCT, "100")
    for amount, where in (("10", {"toCategoryId": food}), ("20", {"toCategoryId": food}),
                          ("5", {"fromCategoryId": fun, "toCategoryId": food}),
                          ("15", {"cardId": visa.id}), ("25", {"cardId": visa.id})):  # fmt: skip
        e.move(OCT, amount, **where)
    e.move(SEP, "1", toCategoryId=food)  # another month's moves nothing in October
    got = e.month(OCT)
    assert {k: v.moved for k, v in got.envelopes.items()} == {food: 35, fun: -5}
    assert (got.movedIn, [c.setAside for c in got.cards]) == (70, [40])
    assert got.toBudget == 1000 - 200 - 70


def test_a_reserve_assigns_no_more_than_reaches_its_target(unscoped):
    """S7.10, S7.13.1: a reserve's envelope is assigned its amount each month until what it
    holds reaches the target, then only what is still short."""
    e = _Envelopes(*unscoped, start=AUG)
    e.txn(e.account("Checking"), AUG, "1000")
    rainy = e.category("Rainy day")
    e.line(rainy, AUG, "100", target=Decimal(250))
    got = e.month(OCT).envelopes[rainy]
    assert (got.start, got.assigned, got.balance) == (200, 50, 250)


def test_a_card_charge_moves_what_its_envelope_still_holds_to_the_cards_line(unscoped):
    """S7.13.2: a charge moves to the card's line what its category holds after its cash
    spending and moves, and after its charges on the budget's other cards; the rest is owed,
    not backed, the envelope stopping at nothing. A refund comes back to the category, a
    payment to the card from the budget's cash spends from no envelope whatever its category
    (S7.3.2), and nothing left out counts (S7.3.5). Each card owes its balance at the month's
    end and was paid what came in from the budget's accounts."""
    e = _Envelopes(*unscoped, start=OCT)
    chk = e.account("Checking")
    visa, amex = e.account("Visa", "credit-card"), e.account("Amex", "credit-card")
    food, fun, fees, books = (e.category(n) for n in ("Food", "Fun", "Fees", "Books"))
    for cat, amount in ((food, "100"), (fun, "100"), (fees, "0"), (books, "100")):
        e.line(cat, OCT, amount)
    e.move(OCT, "50", toCategoryId=fun)
    day = dt.date(2026, 10, 5)
    e.txn(chk, OCT, "2000")
    e.txn(chk, day, "-60", food)  # cash: Food holds 40 for its charge
    e.txn(visa, day, "-80", food)
    e.txn(visa, day, "-90", fun)  # 150 between the two cards
    e.txn(amex, day, "-70", fun)
    e.txn(visa, day, "-0.50", fees)  # under a dollar each, with nothing held
    e.txn(amex, day, "-0.25", fees)
    e.txn(amex, day, "20", books)  # a refund
    e.txn(chk, dt.date(2026, 10, 20), "-100", food, to=visa)  # the payment
    e.txn(chk, day, "-7", fun, left_out=True)
    e.txn(visa, day, "-9", food, left_out=True)
    e.txn(visa, NOV, "-40", food)
    got = e.month(OCT)
    d = Decimal
    assert got.envelopes == {
        food: Envelope(d(0), d(100), d(0), d(100), d(40)),
        fun: Envelope(d(0), d(100), d(50), d(150), d(10)),
        fees: Envelope(d(0), d(0), d(0), d(0), d("0.75")),
        books: Envelope(d(0), d(100), d(0), d(-20), d(0)),
    }
    # Fun's 150 covers Amex's 70 first, both charged the same day (by the card's name), then 80
    # of Visa's 90: Visa's line 40 + 80 less the 100 paid, Amex's 70 − 20.
    assert sorted((c.accountId, c.setAside, c.owed, c.paid) for c in got.cards) == sorted(
        [(visa.id, d(20), d("79.50"), d(100)), (amex.id, d(50), d("50.25"), d(0))]
    )
    # The cash, 2000 − 60 − 100 − 7, less Books' 120 and the lines' 70.
    assert (got.toBudget, got.assigned, got.movedIn) == (1643, 300, 50)


def test_a_categorys_money_covers_the_card_charged_first_in_the_month_first(unscoped):
    """S7.13.2: charges on two cards beyond what their category holds: the card charged first
    in the month is covered first, whatever the cards' names or the order the rows come in;
    cards charged on the same day, by name."""
    e = _Envelopes(*unscoped, start=OCT)
    chk = e.account("Checking")
    visa, amex = e.account("Visa", "credit-card"), e.account("Amex", "credit-card")
    fun = e.category("Fun")
    e.line(fun, OCT, "100")
    e.txn(chk, OCT, "1000")
    e.txn(amex, dt.date(2026, 10, 9), "-30", fun)
    e.txn(visa, dt.date(2026, 10, 3), "-80", fun)
    e.txn(amex, dt.date(2026, 10, 12), "-40", fun)
    got = e.month(OCT)
    # Visa's 80 (the 3rd) first, then 20 of Amex's 70 (its first the 9th): 50 not backed.
    assert {c.accountId: c.setAside for c in got.cards} == {visa.id: 80, amex.id: 20}
    assert got.envelopes[fun].unbacked == 50


def test_cards_first_charged_on_one_day_are_covered_by_name_whatever_they_charged_after(unscoped):
    """S7.13.2: two cards whose first charge to a line fell on the same day are covered by the
    card's name, the one charged again later in the month (to the line's child) no later
    for it."""
    e = _Envelopes(*unscoped, start=OCT)
    chk = e.account("Checking")
    visa, amex = e.account("Visa", "credit-card"), e.account("Amex", "credit-card")
    fun = e.category("Fun")
    games = Category(createdById=SYSTEM, id=ids.new_id("Cat"), name="Games", kind="expense",
                     parentId=fun)  # fmt: skip
    e.s.add(games)
    e.line(fun, OCT, "100")
    e.txn(chk, OCT, "1000")
    day = dt.date(2026, 10, 5)
    e.txn(amex, day, "-30", fun)
    e.txn(amex, dt.date(2026, 10, 9), "-40", games.id)
    e.txn(visa, day, "-80", fun)
    got = e.month(OCT)
    # Amex's 70 first (by name), then 30 of Visa's 80: 50 not backed.
    assert {c.accountId: c.setAside for c in got.cards} == {visa.id: 30, amex.id: 70}
    assert got.envelopes[fun].unbacked == 50


def test_at_a_months_end_an_envelope_keeps_cents_and_one_out_of_the_plan_holds_nothing(unscoped):
    """S7.13.3, S7.1.2: an envelope left with less than a dollar carries it, even when its
    line takes a shortfall from the next month's To Budget; a category taken out of the plan
    keeps no balance, its money back in To Budget."""
    e = _Envelopes(*unscoped, start=SEP)
    chk = e.account("Checking")
    e.txn(chk, SEP, "1000")
    food, fun = e.category("Food"), e.category("Fun")
    e.line(food, SEP, "100", overspend="next")
    e.line(fun, SEP, "100")
    e.line(fun, OCT, "0", out=True)
    e.txn(chk, dt.date(2026, 9, 5), "-99.50", food)
    got = e.month(OCT)
    assert {k: v.start for k, v in got.envelopes.items()} == {food: Decimal("0.50")}
    assert got.toBudget == Decimal("900.50") - Decimal("100.50")


def test_a_day_other_than_a_months_first_has_nothing_to_budget(unscoped):
    """A month is asked for by its first day; any other day reaches no month, so it has
    nothing assigned, moved or to budget."""
    e = _Envelopes(*unscoped, start=SEP)
    e.txn(e.account("Checking"), SEP, "1000")
    e.line(e.category("Food"), SEP, "100")
    day = dt.date(2026, 10, 15)
    assert e.month(day) == EnvelopeMonth(Decimal(0), Decimal(0), Decimal(0))


def test_a_cards_payments_are_its_transfers_in_from_the_budgets_accounts_that_month(unscoped):
    """S7.13.2, S7.3.2: what a card was paid in a month is every transfer into it from the
    budget's own accounts, from the month's first day to its last, added up; never one from
    outside the budget, a deleted one, one in another month, one of nothing, or a transfer
    between accounts that aren't cards."""
    e = _Envelopes(*unscoped, start=OCT)
    chk, sav = e.account("Checking"), e.account("Savings", "savings")
    visa, amex = e.account("Visa", "credit-card"), e.account("Amex", "credit-card")
    other = Account(id=ids.new_id("Acct"), ownerId=e.owner, name="Other bank", type="checking")
    e.s.add(other)
    e.s.flush()
    day = dt.date(2026, 10, 10)
    e.txn(visa, OCT, "100", to=chk)  # the month's first day
    e.txn(visa, dt.date(2026, 10, 31), "1", to=sav)  # its last, a dollar
    e.txn(visa, dt.date(2026, 9, 30), "50", to=chk)
    e.txn(visa, NOV, "60", to=chk)
    e.txn(visa, day, "70", to=other)  # from outside the budget
    e.txn(visa, day, "80", to=chk).mark_deleted(SYSTEM)  # deleted from the card
    e.txn(chk, day, "90", to=sav)  # into an account that isn't a card
    e.txn(amex, day, "20")  # a refund, no transfer
    e.txn(amex, day, "0", to=chk)  # a transfer of nothing counts nowhere
    e.s.flush()
    inside = {chk.id, sav.id, visa.id, amex.id}
    cards = [visa.id, amex.id]
    assert envelope._payments(e.s, cards, {OCT: inside}) == {(visa.id, OCT): 101}
    assert envelope._payments(e.s, [], {OCT: inside}) == {}
    assert envelope._payments(e.s, cards, {}) == {}
    # Months asked together, each by the accounts counted in it.
    assert envelope._payments(e.s, cards, {OCT: inside, NOV: inside}) == {
        (visa.id, OCT): 101,
        (visa.id, NOV): 60,
    }
    assert envelope._payments(e.s, cards, {OCT: inside, NOV: inside - {chk.id}}) == {
        (visa.id, OCT): 101
    }

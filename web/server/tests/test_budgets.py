"""Budgets (requirements S7.1–S7.5)."""

import datetime as dt
from decimal import Decimal
from types import SimpleNamespace

import pytest
from conftest import make_user, sign_in
from edits import (
    budget_accounts,
    change,
    drop,
    edit,
    loan_payment,
    make,
    remove,
    saved,
    share,
    terms,
)
from sqlalchemy import select
from test_accounts import add, new_account

from moolakata import clock, ids
from moolakata import words as msg
from moolakata.budgets import (
    Members,
    OtherHalf,
    Span,
    Tree,
    _actual,
    _counted,
    _counts,
    _month_view,
    _state,
    _Totals,
    account_ids,
    active_id,
    amounts,
    cash_flow,
    lines,
    members,
    other_halves,
    recurring,
    tree,
    trends,
    uncategorized,
)
from moolakata.ids import SYSTEM
from moolakata.store.entities.accounts import Account, Category, Split, Transaction
from moolakata.store.entities.budgets import Budget, BudgetAccount, BudgetLeaveOut, BudgetLine
from moolakata.ui.budgets import _card_month, _change_budget, _recurring

T0 = dt.datetime(2026, 10, 20, 15, 0, tzinfo=dt.UTC)


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


def cats(c) -> dict[str, str]:
    return {x["path"]: x["id"] for x in c.get("/ui/api/categories").json()["items"]}


def setup_budget(server):
    make_user(server, "jane")
    c = sign_in(server, "jane")
    acct = new_account(c)
    cat = cats(c)
    r = make(c, "Bdgt", name="Household", accountIds=[acct["id"]])
    assert r.status_code == 200, r.text
    return c, acct, cat, r.json()


LINE = {"cadence": "month", "rollover": False, "overspend": "carry", "projectionId": None,
        "target": None, "heldInId": None}  # fmt: skip


def save_plan(c, budget, start, lines, confirm=False):
    """The plan from a month on is what `lines` lists, saved as the plan dialog saves it
    (S13.8.11): each line in force changed or taken out from that month, each new one made.
    `confirm` answers its questions (a reserve that stops holding money) and saves again."""
    have = c.get(f"/ui/api/budgets/{budget['id']}/plan", params={"month": start[:7]}).json()
    have = {x["categoryId"]: x for x in have["lines"]}
    ops, wanted = [], set()
    for ln in lines:
        fields = {**LINE, **{k: v for k, v in ln.items() if k != "categoryId"},
                  "fromMonth": start}  # fmt: skip
        wanted.add(ln["categoryId"])
        old = have.get(ln["categoryId"])
        if old is not None:
            ops.append({"op": "update", "entity": "BdgLn", "id": old["id"],
                        "version": old["version"], "fields": fields})  # fmt: skip
        else:
            new_id = _made_now()
            fields |= {"budgetId": budget["id"], "categoryId": ln["categoryId"]}
            ops.append({"op": "create", "entity": "BdgLn", "id": new_id, "fields": fields})
    for cat, old in have.items():
        if cat not in wanted:
            fields = {"out": True, "target": None, "heldInId": None, "fromMonth": start}
            ops.append({"op": "update", "entity": "BdgLn", "id": old["id"],
                        "version": old["version"], "fields": fields})  # fmt: skip
    r = c.post("/ui/api/save", json={"ops": ops})
    if confirm and r.status_code == 409 and r.json()["code"] == "confirmation-needed":
        asks = [
            {"recordId": a["recordId"], "code": a["code"], "answer": a["answers"][0]["code"]}
            for a in r.json()["confirm"]
        ]
        r = c.post("/ui/api/save", json={"ops": ops, "confirmation": asks})
    return r


def _made_now() -> str:
    """A plan line's id as the browser makes one, from the server's clock (schema.md §2)."""
    from test_save import made_at

    from moolakata import clock

    return made_at("BdgLn", clock.now())


def plan(c, budget, start, lines):
    """The plan from `start` on, saved; the month's view as it then stands."""
    r = save_plan(c, budget, start, lines)
    assert r.status_code == 200, r.text
    return month(c, budget, start[:7])


def month(c, budget, m):
    """A month's view, every row held to one reading (S7.3.11): remaining = carried + put in +
    moved − spent, and available (`planned`) = carried + put in + moved."""
    r = c.get(f"/ui/api/budgets/{budget['id']}/month", params={"month": m})
    assert r.status_code == 200, r.text
    v = r.json()
    for x in v["rows"]:
        carried, put, moved, spent = (
            Decimal(x[k]) for k in ("carried", "putIn", "moved", "actual")
        )
        assert Decimal(x["planned"]) == carried + put + moved, x
        assert Decimal(x["remaining"]) == carried + put + moved - spent, x
    return v


def row(view, label):
    return next(r for r in view["rows"] if r["label"] == label)


def test_planned_actual_and_remaining(server, frozen):
    c, acct, cat, b = setup_budget(server)
    food, groceries = cat["Food"], cat["Food › Groceries"]
    plan(
        c,
        b,
        "2026-10-01",
        [
            {"categoryId": food, "amount": "600.00"},
            {"categoryId": cat["Income › Salary"], "amount": "5000.00"},
        ],
    )
    add(c, acct["id"], "-250.00", "2026-10-03", payee="Kroger", categoryId=groceries)
    add(
        c,
        acct["id"],
        "-300.00",
        "2026-10-10",
        payee="Chipotle",
        categoryId=cat["Food › Dining out"],
    )
    add(
        c,
        acct["id"],
        "5100.00",
        "2026-10-01",
        payee="Acme Payroll",
        categoryId=cat["Income › Salary"],
    )
    add(
        c,
        acct["id"],
        "-80.00",
        "2026-10-11",
        payee="Shell",
        categoryId=cat["Transportation › Fuel"],
    )
    add(c, acct["id"], "-12.00", "2026-10-12", payee="Mystery")
    v = month(c, b, "2026-10")
    f = row(v, "Food")
    assert (f["planned"], f["actual"], f["remaining"], f["state"]) == (
        "600.00",
        "550.00",
        "50.00",
        "near",
    )
    assert row(v, "Income › Salary")["actual"] == "5100.00"
    assert v["income"] == "5100.00" and v["spent"] == "630.00"
    assert v["available"] == "600.00" and v["expectedIncome"] == "5000.00"
    # Food's 50 left, less the fuel spent outside the plan.
    assert (v["left"], v["yearlySpent"]) == ("-30.00", "0.00")
    assert [(u["label"], u["spent"]) for u in v["unplanned"]] == [
        ("Transportation › Fuel", "80.00")
    ]
    assert v["uncategorized"] == 1 and v["daysLeft"] == 12


def test_a_plan_change_keeps_past_months(server, frozen):
    c, _, cat, b = setup_budget(server)
    food = cat["Food"]
    plan(c, b, "2026-08-01", [{"categoryId": food, "amount": "500.00"}])
    plan(c, b, "2026-10-01", [{"categoryId": food, "amount": "650.00"}])
    assert row(month(c, b, "2026-09"), "Food")["planned"] == "500.00"
    assert row(month(c, b, "2026-10"), "Food")["planned"] == "650.00"
    # Taken out of the plan from November.
    plan(c, b, "2026-11-01", [])
    assert month(c, b, "2026-11")["rows"] == []
    assert row(month(c, b, "2026-10"), "Food")["planned"] == "650.00"


def test_rollover_carries_the_remainder(server, frozen):
    c, acct, cat, b = setup_budget(server)
    food = cat["Food"]
    plan(c, b, "2026-08-01", [{"categoryId": food, "amount": "500.00", "rollover": True}])
    add(c, acct["id"], "-400.00", "2026-08-05", categoryId=food)  # 100 left
    add(c, acct["id"], "-700.00", "2026-09-05", categoryId=food)  # 600 available, 100 over
    oct_ = row(month(c, b, "2026-10"), "Food")
    assert oct_["carried"] == "-100.00" and oct_["planned"] == "400.00"


def test_a_yearly_line_compares_with_the_year_to_date(server, frozen):
    c, acct, cat, b = setup_budget(server)
    travel = cat["Travel"]
    plan(c, b, "2026-01-01", [{"categoryId": travel, "amount": "3000.00", "cadence": "year"}])
    add(c, acct["id"], "-1200.00", "2026-03-05", categoryId=travel)
    add(c, acct["id"], "-2000.00", "2026-10-05", categoryId=travel)
    t = row(month(c, b, "2026-10"), "Travel")
    assert (t["actual"], t["state"], t["cadence"]) == ("3200.00", "over", "year")


def test_matched_transfers_and_splits(server, frozen):
    c, acct, cat, b = setup_budget(server)
    plan(c, b, "2026-10-01", [{"categoryId": cat["Food"], "amount": "300.00"}])
    r = make(
        c,
        "Txn",
        accountId=acct["id"],
        date="2026-10-04",
        amount="-100.00",
        payee="Target",
        splits=[
            {"amount": "-60.00", "categoryId": cat["Food › Groceries"]},
            {"amount": "-40.00", "categoryId": cat["Personal › Clothing"]},
        ],
    )
    assert r.status_code == 200, r.text
    assert row(month(c, b, "2026-10"), "Food")["actual"] == "60.00"


def test_what_needs_a_category_is_what_the_pill_lists(server, frozen):
    """A split transaction counts through its splits, so it needs a category only where a part
    has none; a transaction left out of the budget counts nowhere in it (S7.3.1, S7.3.5). The
    month's count and the Transactions screen's *Uncategorized* list read one rule."""
    c, acct, cat, b = setup_budget(server)
    split = [
        {"amount": "-60.00", "categoryId": cat["Food › Groceries"]},
        {"amount": "-40.00", "categoryId": cat["Personal › Clothing"]},
    ]
    add(c, acct["id"], "-100.00", "2026-10-04", payee="Target", splits=split)
    loose = [{"amount": "-30.00", "categoryId": cat["Food › Groceries"]},
             {"amount": "-20.00", "categoryId": None}]  # fmt: skip
    part = add(c, acct["id"], "-50.00", "2026-10-05", payee="Costco", splits=loose)
    car = add(c, acct["id"], "-18000.00", "2026-10-02", payee="Honda")
    plain = add(c, acct["id"], "-12.00", "2026-10-06", payee="Kiosk")
    listed = {
        x["id"]
        for x in c.get("/ui/api/transactions", params={"filter": '{"category": null}'}).json()[
            "items"
        ]
    }
    assert listed == {part["id"], car["id"], plain["id"]}
    assert month(c, b, "2026-10")["uncategorized"] == 3
    txn = c.get(f"/ui/api/transactions/{car['id']}").json()
    saved(change(c, "Txn", txn, leftOutOf={"add": [b["id"]], "remove": []}))
    assert month(c, b, "2026-10")["uncategorized"] == 2


def test_plan_checks_its_lines(server, frozen):
    c, _, cat, b = setup_budget(server)
    r = save_plan(
        c,
        b,
        "2026-10-01",
        [
            {"categoryId": cat["Food"], "amount": "-5.00"},
            {"categoryId": "Cat_nope", "amount": "5.00"},
        ],
    )
    assert r.status_code == 422
    assert {e["field"] for e in r.json()["errors"]} == {"amount", "categoryId"}


def test_a_budgets_name_is_checked_made_or_changed(server, frozen):
    """A blank or overlong name is refused at its field, on a new budget and a changed one."""
    c, acct, _, b = setup_budget(server)
    for bad in (" ", "x" * 81):
        r = make(c, "Bdgt", name=bad, accountIds=[acct["id"]])
        assert r.status_code == 422 and r.json()["errors"][0]["field"] == "name", bad
        r = change(c, "Bdgt", b, name=bad)
        assert r.status_code == 422 and r.json()["errors"][0]["code"] == (
            "name-required" if bad.isspace() else "name-too-long"
        ), bad


def test_a_users_first_budget_is_the_one_they_follow_and_a_later_one_leaves_it(server, frozen):
    """S7.12.1: a user's first budget is made active; one made after it changes nothing."""
    c, acct, _, b = setup_budget(server)
    assert c.get("/ui/api/profile").json()["activeBudgetId"] == b["id"]
    later = make(c, "Bdgt", name="Holiday", accountIds=[acct["id"]])
    assert later.status_code == 200, later.text
    assert c.get("/ui/api/profile").json()["activeBudgetId"] == b["id"]


def test_a_new_budget_is_in_activity_as_made_by_its_maker(server, frozen):
    """S10.8: making a budget is an entry naming who made it and the budget it is about (its
    accounts, saved with it, are an entry of their own)."""
    c, _, _, b = setup_budget(server)
    me = c.get("/ui/api/profile").json()
    entries = c.get("/ui/api/activity").json()["items"]
    about = sorted(
        (x["kind"], x["actorId"], x["subjectKind"], x["text"])
        for x in entries
        if x["subjectId"] == b["id"]
    )
    jane = me["displayName"]
    assert about == [
        ("budget.created", me["id"], "budget", f"{jane} made the budget Household"),
        ("budget.updated", me["id"], "budget", f"{jane} changed accounts of the budget Household"),
    ]


def test_only_its_owner_deletes_a_budget_which_she_then_no_longer_follows_and_activity_says_so(
    server, frozen
):
    """S7.1.1, S7.12, S10.8: Bob writes Jane's budget, and is refused deleting it: its owner
    deletes it. Jane deletes it: she no longer follows it, while John still follows his own;
    the row says who deleted it (docs/schema.md §4), and Activity has an entry naming her and
    the budget."""
    c, _, _, b = setup_budget(server)  # Jane's first budget, the one she follows
    path = f"/ui/api/budgets/{b['id']}"
    me = c.get("/ui/api/profile").json()
    make_user(server, "bob")
    bob = sign_in(server, "bob")
    share(c, "budget", b["id"], users={bob.get("/ui/api/session").json()["user"]["id"]: "write"})
    make_user(server, "john")
    john = sign_in(server, "john")
    mine = make(john, "Bdgt", name="Mine", accountIds=[new_account(john)["id"]]).json()
    r = drop(bob, "Bdgt", path)
    assert r.status_code == 403, r.text
    e = r.json()["errors"][0]
    assert (e["code"], e["message"]) == (
        "record-owner-only",
        msg.text("record-owner-only", {"what": "budget"}),
    )
    r = drop(c, "Bdgt", path)
    assert r.status_code == 200, r.text
    following = [x.get("/ui/api/profile").json()["activeBudgetId"] for x in (c, john)]
    assert following == [None, mine["id"]]
    with server.db.read(unscoped="test") as s:
        assert s.get(Budget, b["id"]).deletedById == me["id"]
    entries = c.get("/ui/api/activity").json()["items"]
    assert [
        (x["actorId"], x["subjectKind"], x["subjectId"], x["text"])
        for x in entries
        if x["kind"] == "budget.deleted"
    ] == [(me["id"], "budget", b["id"], f"{me['displayName']} deleted the budget Household")]


def test_an_owner_deletes_a_budget_another_follows_who_then_follows_none(server, frozen):
    """S7.1.1, S7.12: Bob reads Jane's budget and follows it. Its owner deletes it all the
    same, and Bob then follows none: the delete clears his choice, which is his own record,
    whoever deletes the budget (See GH #742)."""
    c, _, _, b = setup_budget(server)
    make_user(server, "bob")
    bob = sign_in(server, "bob")
    share(c, "budget", b["id"], users={bob.get("/ui/api/session").json()["user"]["id"]: "read"})
    saved(change(bob, "User", bob.get("/ui/api/profile").json(), activeBudgetId=b["id"]))
    r = drop(c, "Bdgt", f"/ui/api/budgets/{b['id']}")
    assert r.status_code == 200, r.text
    assert bob.get("/ui/api/profile").json()["activeBudgetId"] is None


def test_a_changed_budget_is_in_activity_naming_its_fields_to_its_owner_too(server, frozen):
    """S10.8: changing a budget is an entry naming who changed it, the fields changed and the
    budget, seen by its owner when a receiver with write made it, even once the owner has
    deleted the budget. A name changed only by spaces around it is no change, and no entry."""
    c, _, _, b = setup_budget(server)
    make_user(server, "john")
    john = sign_in(server, "john")
    me = john.get("/ui/api/profile").json()
    assert share(c, "budget", b["id"], users={me["id"]: "write"}).status_code == 200
    path = f"/ui/api/budgets/{b['id']}"
    saved(change(john, "Bdgt", john.get(path).json(), name="Home", reserves=True, moves=True))
    assert saved(change(john, "Bdgt", john.get(path).json(), name=" Home "))["name"] == "Home"

    def changed(client):
        return [
            (x["actorId"], x["subjectKind"], x["text"])
            for x in client.get("/ui/api/activity").json()["items"]
            if x["kind"] == "budget.updated" and x["subjectId"] == b["id"]
            and x["actorId"] == me["id"]
        ]  # fmt: skip

    text = f"{me['displayName']} changed the name, reserves and moves of the budget Home"
    assert changed(john) == changed(c) == [(me["id"], "budget", text)]
    assert drop(c, "Bdgt", path).status_code == 200
    assert [x[0] for x in changed(c)] == [me["id"]]


def test_a_saved_plan_is_one_activity_entry_for_each_budget_seen_by_its_owner_too(server, frozen):
    """S10.8: a save of plan lines is one entry for each budget whose plan it changed, however
    many lines, naming who changed it; its owner sees one a receiver with write made, even
    once the owner has deleted the budget. A reserve's line checked last, against its own
    budget's accounts, leaves the budget saved before it as it was read: the save saves."""
    c, acct, cat, b = setup_budget(server)
    holiday = make(c, "Bdgt", name="Holiday", accountIds=[acct["id"]], reserves=True).json()
    make_user(server, "john")
    john = sign_in(server, "john")
    me = john.get("/ui/api/profile").json()
    for x in (b, holiday):
        assert share(c, "budget", x["id"], users={me["id"]: "write"}).status_code == 200

    def line(budget, category, **fields):
        return {"op": "create", "entity": "BdgLn", "id": _made_now(),
                "fields": {**LINE, "budgetId": budget["id"], "categoryId": cat[category],
                           "fromMonth": "2026-10-01", "amount": "100.00", **fields}}  # fmt: skip

    reserve = {"target": "500.00", "heldInId": acct["id"]}
    ops = [line(b, "Food"), line(b, "Entertainment"), line(holiday, "Travel", **reserve)]
    r = john.post("/ui/api/save", json={"ops": ops})
    assert r.status_code == 200, r.text

    def planned(client):
        return sorted(
            (x["actorId"], x["subjectKind"], x["subjectId"], x["text"])
            for x in client.get("/ui/api/activity").json()["items"]
            if x["kind"] == "budget.planned"
        )

    who = me["displayName"]
    assert planned(john) == planned(c) == sorted([
        (me["id"], "budget", b["id"], f"{who} changed the plan of the budget Household"),
        (me["id"], "budget", holiday["id"], f"{who} changed the plan of the budget Holiday"),
    ])  # fmt: skip
    assert drop(c, "Bdgt", f"/ui/api/budgets/{b['id']}").status_code == 200
    assert [x[2] for x in planned(c)] == sorted([b["id"], holiday["id"]])


def test_a_budget_changes_only_the_fields_sent():
    """A field not sent stays as it is though the body's value differs from the budget's."""
    b = SimpleNamespace(
        id="Bdgt-x", ownerId="User-x", name="Household", method="tracking", reserves=False,
        moves=False,
    )  # fmt: skip
    _change_budget(None, None, b, SimpleNamespace(name="Home", reserves=True, moves=True), set())
    assert (b.name, b.reserves, b.moves) == ("Household", False, False)


def test_a_household_budget_is_shared_with_a_group(server, frozen, admin_client):
    c, _, cat, b = setup_budget(server)
    make_user(server, "john")
    john = sign_in(server, "john")
    assert john.get(f"/ui/api/budgets/{b['id']}/month").status_code == 404
    groups = make(
        admin_client,
        "Group",
        name="Household",
        memberIds=[
            u["id"]
            for u in admin_client.get("/ui/api/users").json()["items"]
            if u["username"] in ("jane", "john")
        ],
    ).json()
    r = share(c, "budget", b["id"], users={}, groups={groups["id"]: "write"})
    assert r.status_code == 200, r.text
    assert [x["name"] for x in john.get("/ui/api/budgets").json()["items"]] == ["Household"]
    # Write: the plan, not the accounts or the budget itself.
    plan(john, b, "2026-10-01", [{"categoryId": cat["Food"], "amount": "400.00"}])
    (counted,) = c.get(f"/ui/api/budgets/{b['id']}/accounts").json()["items"]
    assert remove(john, "BdgAc", counted).status_code == 403
    assert drop(john, "Bdgt", f"/ui/api/budgets/{b['id']}").status_code == 403


def test_cash_flow_and_trends(server, frozen):
    c, acct, cat, b = setup_budget(server)
    plan(c, b, "2026-08-01", [{"categoryId": cat["Food"], "amount": "500.00"}])
    add(c, acct["id"], "4000.00", "2026-10-01", categoryId=cat["Income › Salary"])
    add(c, acct["id"], "-1500.00", "2026-10-02", categoryId=cat["Housing › Rent"])
    add(c, acct["id"], "-450.00", "2026-10-03", categoryId=cat["Food › Groceries"])
    f = c.get(f"/ui/api/budgets/{b['id']}/cash-flow", params={"month": "2026-10"}).json()
    assert f["sources"] == [{"name": "Salary", "amount": "4000.00"}]
    assert f["uses"] == [
        {"name": "Saved", "amount": "2050.00"},
        {"name": "Housing", "amount": "1500.00"},
        {"name": "Food", "amount": "450.00"},
    ]
    t = c.get(
        f"/ui/api/budgets/{b['id']}/trends",
        params={"month": "2026-10", "category": cat["Food"], "months": 3},
    ).json()["items"]
    assert [(p["month"], p["planned"], p["actual"]) for p in t] == [
        ("2026-08-01", "500.00", "0.00"),
        ("2026-09-01", "500.00", "0.00"),
        ("2026-10-01", "500.00", "450.00"),
    ]


def _t(day, amount, payee, account="a"):
    return SimpleNamespace(
        date=day,
        amount=Decimal(amount),
        payee=payee,
        accountId=account,
        transferId=None,
        createdAt=dt.datetime(2026, 1, 1, tzinfo=dt.UTC),
        id=f"Txn_{day}_{payee}_{account}",
    )


def test_recurring_finds_series_and_flags_missed_and_changed():
    d = dt.date
    txns = [
        *[_t(d(2026, m, 5), "-15.49", f"NETFLIX.COM {m}88") for m in range(4, 11)],
        *[_t(d(2026, m, 1), "-175.00", "City Utilities") for m in range(5, 10)],
        _t(d(2026, 10, 1), "-189.00", "City Utilities"),
        *[
            _t(d(2026, 1, 2) + dt.timedelta(days=14 * i), "4820.00", "Acme Payroll")
            for i in range(20)
        ],
        *[_t(d(2026, m, 3), "-11.99", "Spotify") for m in range(5, 9)],
        *[_t(d(2026, m, 18), f"-{90 + 17 * m}.00", "Power & Water") for m in range(3, 10)],
        *[
            _t(d(2026, m, day), "2860.00", "Bluebird Payroll")
            for m in range(4, 11)
            for day in (1, 15)
        ],
        _t(d(2026, 3, 9), "-40.00", "Hardware store"),
        _t(d(2026, 6, 20), "-12.00", "Hardware store"),
        _t(d(2026, 9, 1), "-95.00", "Hardware store"),
    ]
    found = {x.payee.split()[0]: x for x in recurring.detect(txns, d(2026, 10, 20))}
    assert set(found) == {"NETFLIX.COM", "City", "Acme", "Spotify", "Power", "Bluebird"}
    assert not found["Power"].changed, "a bill that varies is not flagged"
    assert found["Bluebird"].every == "twice a month"
    assert found["NETFLIX.COM"].every == "month" and not found["NETFLIX.COM"].missed
    # On the calendar (S7.5.1): the 1st stays the 1st, the 1st and 15th stay so.
    assert found["City"].changed and found["City"].next == d(2026, 11, 1)
    assert found["Bluebird"].next == d(2026, 11, 1)
    assert found["NETFLIX.COM"].next == d(2026, 11, 5)
    assert found["Acme"].every == "2 weeks" and found["Acme"].usual == Decimal("4820.00")
    assert found["Spotify"].missed


def test_a_shared_budget_names_the_accounts_it_counts_to_its_viewer(server, frozen):
    """S7.5.3, S10.3.4: a receiver not shared an account the budget counts sees it by its name
    and id, as an entry of what its series of money in come to a month (pay twice a month,
    1000 x 24 / 12) and one of its money out (Netflix monthly, the gym weekly, water
    quarterly: 15.49 + 10 x 52 / 12 + 60 x 4 / 12), with no payee, date or count; an account
    with series only one way has that entry alone. The entries follow the series, by the
    account's name, money in first. Shared the account too, they see its series as its owner
    does."""
    c, acct, _, b = setup_budget(server)
    for m in (7, 8, 9, 10):
        add(c, acct["id"], "-15.49", f"2026-{m:02d}-05", payee="Netflix")
    for day in ("09-22", "09-29", "10-06", "10-13"):
        add(c, acct["id"], "-10.00", f"2026-{day}", payee="Gym")
    for m in (1, 4, 7):
        add(c, acct["id"], "-60.00", f"2026-{m:02d}-10", payee="Water")
    for m in (8, 9, 10):
        for day in (1, 15):
            add(c, acct["id"], "1000.00", f"2026-{m:02d}-{day:02d}", payee="Pay")
    savings = new_account(c, name="Savings", type="savings")
    for m in (7, 8, 9, 10):
        add(c, savings["id"], "5.00", f"2026-{m:02d}-01", payee="Interest")
    assert budget_accounts(c, b, [acct["id"], savings["id"]]).status_code == 200
    make_user(server, "john")
    john = sign_in(server, "john")
    john_id = john.get("/ui/api/session").json()["user"]["id"]
    share(c, "budget", b["id"], users={john_id: "read"})
    path = f"/ui/api/budgets/{b['id']}/recurring"
    mine = {r["payee"]: r for r in c.get(path).json()["items"]}
    assert set(mine) == {"Netflix", "Gym", "Water", "Pay", "Interest"}
    assert mine["Pay"]["every"] == "twice a month"
    assert (
        mine["Netflix"]["accountId"] == acct["id"] and mine["Netflix"]["accountName"] == "Checking"
    )
    got = john.get(path)
    theirs = got.json()["items"]
    assert [(r["accountId"], r["accountName"], r["every"], r["usual"]) for r in theirs] == [
        (acct["id"], "Checking", "month", "2000.00"),
        (acct["id"], "Checking", "month", "-78.82"),
        (savings["id"], "Savings", "month", "5.00"),
    ]
    for r in theirs:
        assert (r["payee"], r["last"], r["next"], r["lastAmount"], r["count"]) == (None,) * 5
        assert not r["missed"] and not r["changed"]
    assert not any(p in got.text for p in ("Netflix", "Gym", "Water", "Pay", "Interest", "2026-"))
    share(c, "account", acct["id"], users={john_id: "read"})
    theirs = john.get(path).json()["items"]
    checking = [x for x in c.get(path).json()["items"] if x["accountId"] == acct["id"]]
    assert theirs[:4] == checking
    assert sorted(r["payee"] for r in checking) == ["Gym", "Netflix", "Pay", "Water"]
    assert [(r["payee"], r["accountName"]) for r in theirs[4:]] == [(None, "Savings")]


def test_a_receiver_never_sees_the_recurring_payments_of_an_account_others_shared(server, frozen):
    """S7.1.1, R3.4: Bob shares his card with Jane, and her budget counts it; John reads the
    budget, not the card. Jane sees the card's subscription by name; John never sees it at all,
    not even as *an account not shared*: a budget never passes on an account someone else
    shared."""
    c, acct, _, b = setup_budget(server)
    make_user(server, "bob")
    bob = sign_in(server, "bob")
    card = new_account(bob, name="Bob Visa", type="credit-card", mask="7777")
    jane_id = c.get("/ui/api/session").json()["user"]["id"]
    share(bob, "account", card["id"], users={jane_id: "read"})
    assert budget_accounts(c, b, [acct["id"], card["id"]]).status_code == 200
    for m in (7, 8, 9, 10):
        add(bob, card["id"], "-11.99", f"2026-{m:02d}-03", payee="Spotify")
    make_user(server, "john")
    john = sign_in(server, "john")
    share(c, "budget", b["id"], users={john.get("/ui/api/session").json()["user"]["id"]: "read"})
    path = f"/ui/api/budgets/{b['id']}/recurring"
    assert [
        (r["payee"], r["accountId"], r["accountName"]) for r in c.get(path).json()["items"]
    ] == [("Spotify", card["id"], "Bob Visa")]
    assert john.get(path).json()["items"] == []


def test_recurring_payments_are_found_in_the_last_15_months_live_transactions(unscoped, frozen):
    """S7.5.1: a budget's recurring payments are looked for in its accounts' transactions of
    the last 15 calendar months, their first day included, never a deleted one. Water's first
    bill is on that day and counts; Insurance's, a day older, doesn't; Gym's three payments
    are a series only with the deleted one, so it is none."""
    from moolakata.budgets import recurring

    s, owner = unscoped
    today = clock.today()
    back = (today - recurring.since(today)).days
    chk = Account(id=ids.new_id("Acct"), ownerId=owner, name="Checking", type="checking")
    s.add(chk)
    b = _budget(s, owner)
    s.add(BudgetAccount(budgetId=b.id, accountId=chk.id))

    def paid(payee, days_ago, gone=False):
        t = Transaction(createdById=SYSTEM,
                        id=ids.new_id("Txn"), accountId=chk.id, kind="withdrawal",
                        date=today - dt.timedelta(days=days_ago), amount=Decimal("-60.00"),
                        payee=payee)  # fmt: skip
        if gone:
            t.mark_deleted(SYSTEM)
        s.add(t)

    for k in range(6):  # quarterly, 91 days apart
        paid("Water", back - 91 * k)
        paid("Insurance", back + 1 - 91 * k)
    paid("Gym", 70)
    paid("Gym", 40, gone=True)
    paid("Gym", 10)
    s.flush()
    found = _recurring(s, SimpleNamespace(id=owner), b)
    assert sorted((x.payee, x.every, x.count, x.accountId, x.accountName) for x in found) == [
        ("Insurance", "quarter", 5, chk.id, "Checking"),
        ("Water", "quarter", 6, chk.id, "Checking"),
    ]


def test_a_matched_loan_payment_counts_at_the_bank_split_by_the_schedule(server, frozen):
    """A mortgage payment from a budget's checking account is a matched transfer to the loan,
    and counts by its parts: interest, escrow and the rest as spending, principal as saved
    (S1.9.7, S7.3.3)."""
    c, acct, cat, b = setup_budget(server)
    loan = new_account(c, name="Home", type="mortgage", institution="Rocket")
    saved(terms(c, loan["id"], principal="300000", startDate="2026-09-01", termMonths=360,
                rate="6", escrowTax="300", escrowInsurance="100"))  # fmt: skip
    saved(loan_payment(c, loan["id"], "2026-10-01", "2198.65", from_account=acct["id"]))
    plan(c, b, "2026-10-01", [{"categoryId": cat["Loan payments"], "amount": "2200.00"}])
    v = month(c, b, "2026-10")
    lp = row(v, "Loan payments")
    assert lp["actual"] == "2198.65"
    assert v["spent"] == "1900.00" and v["saved"] == "298.65"


def test_a_split_loan_payment_counts_each_part_in_the_category_the_loan_names(server, frozen):
    """S1.9.7.1: the loan names each part's category: here its escrow under Housing and its
    principal in a savings category of the household's, interest where it starts."""
    c, acct, cat, b = setup_budget(server)
    loan = new_account(c, name="Home", type="mortgage", institution="Rocket")
    named = {
        "escrowCategoryId": cat["Housing › Property tax"],
        "principalCategoryId": cat["Savings › Emergency fund"],
    }
    saved(terms(c, loan["id"], principal="300000", startDate="2026-09-01", termMonths=360,
                rate="6", escrowTax="300", escrowInsurance="100", **named))  # fmt: skip
    saved(loan_payment(c, loan["id"], "2026-10-01", "2198.65", from_account=acct["id"]))
    emergency = cat["Savings › Emergency fund"]
    v = plan(c, b, "2026-10-01", [{"categoryId": emergency, "amount": "300.00"}])
    assert v["spent"] == "1900.00" and v["saved"] == "298.65"
    assert row(v, "Savings › Emergency fund")["actual"] == "298.65"
    assert sorted((u["label"], u["spent"]) for u in v["unplanned"]) == [
        ("Housing › Property tax", "400.00"),
        ("Loan payments › Interest", "1500.00"),
    ]


def test_a_payment_to_a_loan_with_no_terms_counts_in_the_shipped_principal(server, frozen):
    """S1.9.7.1: a loan whose terms aren't set yet names no categories, and a payment it holds
    unsplit is all principal: each counts in the shipped *Loan payments › Principal*, as
    saved."""
    from edits import new_id

    c, acct, cat, b = setup_budget(server)
    loan = new_account(c, name="Old mortgage", type="mortgage", institution="Rocket")

    def pay(day, amount):
        mine, half = new_id("Txn"), {"date": day, "kind": "transfer"}
        ops = [{"op": "create", "entity": "Txn", "id": mine,
                "fields": {**half, "accountId": acct["id"], "amount": f"-{amount}",
                           "payee": "Rocket"}},
               {"op": "create", "entity": "Txn", "id": new_id("Txn"),
                "fields": {**half, "accountId": loan["id"], "amount": amount,
                           "payee": "Payment", "transferWithId": mine}}]  # fmt: skip
        r = c.post("/ui/api/save", json={"ops": ops})
        assert r.status_code == 200, r.text

    pay("2026-10-01", "500.00")
    pay("2026-10-15", "250.00")
    principal = cat["Loan payments › Principal"]
    v = plan(c, b, "2026-10-01", [{"categoryId": principal, "amount": "800.00"}])
    assert row(v, "Loan payments › Principal")["actual"] == "750.00"
    assert v["saved"] == "750.00" and v["spent"] == "0.00"


def test_a_payment_past_the_loans_balance_saves_only_what_was_owed(server, frozen):
    """S1.9.7: a payment larger than what the loan owes saves its balance as principal, and the
    rest counts as spent; a plan line on *Loan payments* counts it all."""
    c, acct, cat, b = setup_budget(server)
    loan = new_account(c, name="Small loan", type="personal-loan", institution="UMB")
    saved(terms(c, loan["id"], principal="1000", startDate="2026-09-01", termMonths=12,
                rate="0"))  # fmt: skip
    saved(loan_payment(c, loan["id"], "2026-10-01", "1200.00", from_account=acct["id"]))
    v = plan(c, b, "2026-10-01", [{"categoryId": cat["Loan payments"], "amount": "1200.00"}])
    assert row(v, "Loan payments")["actual"] == "1200.00"
    assert v["saved"] == "1000.00" and v["spent"] == "200.00"


def test_a_loan_counted_whole_and_the_choice_checked(server, frozen):
    c, acct, cat, b = setup_budget(server)
    loan = new_account(c, name="Car", type="auto-loan", institution="Ally")
    car = {"principal": "20000", "startDate": "2026-09-01", "termMonths": 60, "rate": "6"}
    bad = terms(c, loan["id"], **car, budgetCounting="half")
    assert bad.status_code == 422 and bad.json()["errors"][0]["field"] == "budgetCounting"
    whole = car | {"budgetCounting": "whole", "budgetCategoryId": cat["Transportation"]}
    assert saved(terms(c, loan["id"], **whole))["terms"]["budgetCounting"] == "whole"
    saved(loan_payment(c, loan["id"], "2026-10-01", "386.66", from_account=acct["id"]))
    v = month(c, b, "2026-10")
    assert v["spent"] == "386.66" and v["saved"] == "0.00"
    assert [(u["label"], u["spent"]) for u in v["unplanned"]] == [("Transportation", "386.66")]


@pytest.mark.parametrize("counting", ["split", "whole"])
def test_money_in_from_a_loan_is_money_entering_the_budget(server, frozen, counting):
    """Only money out to a loan is a payment (S7.3.3): a HELOC draw or an escrow refund into a
    budget's account enters the budget, counted by its category or listed to sort (S7.3.2)."""
    from edits import new_id

    c, acct, cat, b = setup_budget(server)
    loan = new_account(c, name="HELOC", type="heloc", institution="UMB")
    whole = {"budgetCounting": "whole", "budgetCategoryId": cat["Loan payments"]}
    saved(terms(c, loan["id"], principal="50000", startDate="2026-09-01", termMonths=120,
                rate="7", **(whole if counting == "whole" else {})))  # fmt: skip
    saved(loan_payment(c, loan["id"], "2026-10-01", "400.00", from_account=acct["id"]))

    def draw(day, amount, **bank):
        mine = new_id("Txn")
        half = {"date": day, "kind": "transfer"}
        ops = [{"op": "create", "entity": "Txn", "id": mine,
                "fields": {**half, "accountId": acct["id"], "amount": amount, "payee": "HELOC",
                           **bank}},
               {"op": "create", "entity": "Txn", "id": new_id("Txn"),
                "fields": {**half, "accountId": loan["id"], "amount": f"-{amount}",
                           "payee": "Draw", "transferWithId": mine}}]  # fmt: skip
        r = c.post("/ui/api/save", json={"ops": ops})
        assert r.status_code == 200, r.text

    before = month(c, b, "2026-10")
    draw("2026-10-05", "10000.00")
    draw("2026-10-06", "150.00", categoryId=cat["Income › Other income"])
    v = month(c, b, "2026-10")
    assert v["spent"] == before["spent"] and v["saved"] == before["saved"]
    assert [m["amount"] for m in v["moved"]] == ["10000.00"]
    assert Decimal(v["income"]) == Decimal(before["income"]) + 150


def test_money_leaving_or_entering_the_budget(server, frozen):
    """A transfer between two of the budget's accounts counts nowhere; one to an account the
    budget doesn't count counts by its category, or waits to be sorted (S7.3.2)."""
    c, acct, cat, b = setup_budget(server)
    savings = new_account(c, name="Savings", type="savings", mask="2222")
    brokerage = new_account(c, name="Brokerage", type="brokerage", mask="3333")
    assert budget_accounts(c, b, [acct["id"], savings["id"]]).status_code == 200
    # Inside the budget: nothing moved in or out.
    add(c, acct["id"], "-200.00", "2026-10-02", payee="To savings")
    add(c, savings["id"], "200.00", "2026-10-02", payee="From checking", kind="deposit")
    # Out to the brokerage: no category yet, then filed as savings.
    out = add(c, acct["id"], "-500.00", "2026-10-05", payee="To Fidelity")
    inn = add(c, brokerage["id"], "500.00", "2026-10-05", payee="From checking", kind="deposit")
    assert inn["transferId"] == out["id"]
    # In from the brokerage, filed as income.
    back = add(
        c,
        acct["id"],
        "150.00",
        "2026-10-20",
        payee="From Fidelity",
        categoryId=cat["Income › Other income"],
    )
    pair = add(c, brokerage["id"], "-150.00", "2026-10-20", payee="To checking", kind="withdrawal")
    assert pair["transferId"] == back["id"]
    v = month(c, b, "2026-10")
    assert v["spent"] == "0.00" and v["saved"] == "0.00" and v["income"] == "150.00"
    assert [(m["otherAccountName"], m["amount"]) for m in v["moved"]] == [("Brokerage", "-500.00")]
    current = c.get(f"/ui/api/transactions/{out['id']}").json()
    saved(change(c, "Txn", current, categoryId=cat["Savings › Investing"]))
    v = month(c, b, "2026-10")
    assert v["saved"] == "500.00" and v["moved"] == []
    # The accounts named when the budget is edited: two or more transfers in a year.
    add(c, acct["id"], "-75.00", "2026-10-12", payee="To Fidelity")
    add(c, brokerage["id"], "75.00", "2026-10-12", payee="From checking", kind="deposit")
    named = c.get("/ui/api/budgets/left-out", params={"accountIds": [acct["id"], savings["id"]]})
    assert named.status_code == 200, named.text
    assert [(x["name"], x["transfers"]) for x in named.json()["items"]] == [("Brokerage", 2)]


def test_a_refund_lowers_spending_in_the_month_it_lands(server, frozen):
    c, acct, cat, b = setup_budget(server)
    plan(c, b, "2026-09-01", [{"categoryId": cat["Food"], "amount": "300.00"}])
    add(c, acct["id"], "-120.00", "2026-09-28", payee="Kroger", categoryId=cat["Food › Groceries"])
    add(c, acct["id"], "-90.00", "2026-10-03", payee="Kroger", categoryId=cat["Food › Groceries"])
    add(
        c,
        acct["id"],
        "40.00",
        "2026-10-06",
        payee="Kroger refund",
        categoryId=cat["Food › Groceries"],
    )
    assert row(month(c, b, "2026-09"), "Food")["actual"] == "120.00"
    assert row(month(c, b, "2026-10"), "Food")["actual"] == "50.00"


def test_cash_and_payment_apps(server, frozen):
    """Cash on hand and payment apps are banking accounts (S1.1); cash taken out pairs with the
    cash account's deposit, and counts as Cash when that account is outside the budget
    (S7.3.2). Cash expects no statements and has no Reconcile tab (S1.11)."""
    c, acct, cat, b = setup_budget(server)
    cash = new_account(c, name="Wallet cash", type="cash", institution="", mask="")
    venmo = new_account(c, name="Venmo", type="payment-app", institution="Venmo", mask="")
    assert cash["group"] == venmo["group"] == "banking"
    assert cash["statementIntervalDefault"] == "none" and not cash["reconcilable"]
    assert venmo["reconcilable"]
    out = add(c, acct["id"], "-60.00", "2026-10-07", payee="ATM")
    dep = add(c, cash["id"], "60.00", "2026-10-07", payee="From the ATM", kind="deposit")
    assert dep["transferId"] == out["id"]
    # Money sent to the app, filed by its category on the bank's side.
    add(
        c, acct["id"], "-45.00", "2026-10-09", payee="To Venmo", categoryId=cat["Food › Dining out"]
    )
    add(c, venmo["id"], "45.00", "2026-10-09", payee="From checking", kind="deposit")
    v = month(c, b, "2026-10")
    assert [(u["label"], u["spent"]) for u in v["unplanned"]] == [
        ("Cash", "60.00"),
        ("Food › Dining out", "45.00"),
    ]
    assert v["moved"] == []


# ---------- the accounts a budget counts, month by month (S7.1.7, S7.1.1) ----------


def test_a_span_holds_its_first_and_last_month_and_counts_a_day_by_its_month():
    sep, oct_, nov = dt.date(2026, 9, 1), dt.date(2026, 10, 1), dt.date(2026, 11, 1)
    assert Span("Acct-a", oct_, oct_).holds(oct_)
    assert not Span("Acct-a", oct_, oct_).holds(sep)
    assert not Span("Acct-a", oct_, oct_).holds(nov)
    m = Members((Span("Acct-a", oct_, None), Span("Acct-b", None, sep)))
    assert m.counts("Acct-a", dt.date(2026, 10, 31))
    assert not m.counts("Acct-a", dt.date(2026, 9, 30))
    assert m.counts("Acct-b", dt.date(2026, 9, 30))
    assert not m.counts("Acct-b", dt.date(2026, 10, 1))
    assert not m.counts("Acct-c", dt.date(2026, 10, 15))


def _members_world(server, c, acct, b):
    """Jane's budget counts her checking since it began, Bob's savings (shared with her only)
    from September, and from August Bob's card (shared with her and John) and her mortgage.
    John receives the budget. Their ids, by name."""
    make_user(server, "bob")
    make_user(server, "john")
    bob = sign_in(server, "bob")
    john = sign_in(server, "john")
    jane_id, john_id = (x.get("/ui/api/session").json()["user"]["id"] for x in (c, john))
    savings = new_account(bob, name="Bob savings", type="savings", mask="7001")
    card = new_account(bob, name="Bob card", type="credit-card", mask="7002")
    share(bob, "account", savings["id"], users={jane_id: "read"})
    share(bob, "account", card["id"], users={jane_id: "read", john_id: "read"})
    share(c, "budget", b["id"], users={john_id: "read"})
    loan = new_account(c, name="Home", type="mortgage", institution="Rocket")
    ids = [acct["id"], savings["id"]]
    assert budget_accounts(c, b, ids, month="2026-09").status_code == 200
    ids += [card["id"], loan["id"]]
    assert budget_accounts(c, b, ids, month="2026-08").status_code == 200
    return SimpleNamespace(
        jane=jane_id, john=john_id, checking=acct["id"], savings=savings["id"], card=card["id"]
    )


def test_a_budget_counts_its_accounts_in_the_order_they_began_less_any_loan(server, frozen):
    """S7.1.7, S7.3.3: a loan's payments count at the bank, so the loan itself is never one of
    the budget's accounts; for its owner, viewer or not, the accounts shared with them count."""
    c, acct, _, b = setup_budget(server)
    w = _members_world(server, c, acct, b)
    with server.db.read(unscoped="test") as s:
        budget = s.get(Budget, b["id"])
        assert members(s, budget).ever() == [w.checking, w.card, w.savings]
        assert members(s, budget, w.jane).ever() == [w.checking, w.card, w.savings]


def test_a_budgets_accounts_are_listed_whole_in_the_order_they_began(server, frozen):
    """S7.1.7: the budget's accounts over months are each a record listed whole, its months and
    its roles (a card's paying account, where money for a reserve held in it moves from), in
    the order they began counting, whatever order they were added in."""
    c, acct, _, b = setup_budget(server)
    savings = new_account(c, name="Ally", type="savings", mask="2222")
    card = new_account(c, name="Visa", type="credit-card", mask="1111")
    both = [acct["id"], card["id"]]
    r = budget_accounts(c, b, both, "2026-09", {card["id"]: {"paidFromId": acct["id"]}})
    assert r.status_code == 200, r.text
    r = budget_accounts(
        c, b, [*both, savings["id"]], "2026-03", {savings["id"]: {"movedFromId": acct["id"]}}
    )
    assert r.status_code == 200, r.text
    listed = c.get(f"/ui/api/budgets/{b['id']}/accounts").json()["items"]
    keys = ("budgetId", "accountId", "fromMonth", "untilMonth", "paidFromId", "movedFromId")
    assert [{k: v for k, v in x.items() if k not in ("id", "version")} for x in listed] == [
        dict(zip(keys, row, strict=True))
        for row in (
            (b["id"], acct["id"], None, None, None, None),
            (b["id"], savings["id"], "2026-03-01", None, None, acct["id"]),
            (b["id"], card["id"], "2026-09-01", None, acct["id"], None),
        )
    ]


def test_a_budget_passes_on_only_the_accounts_shared_with_its_receiver_too(server, frozen):
    """S7.1.1: John reads Jane's own accounts and Bob's card, shared with him too, never Bob's
    savings, shared with Jane alone; in a month, only those counting then."""
    c, acct, _, b = setup_budget(server)
    w = _members_world(server, c, acct, b)
    with server.db.read(unscoped="test") as s:
        budget = s.get(Budget, b["id"])
        assert members(s, budget, w.john).ever() == [w.checking, w.card]
        assert account_ids(s, budget, w.john, dt.date(2026, 9, 15)) == [w.checking, w.card]
        assert account_ids(s, budget, None, dt.date(2026, 8, 31)) == [w.checking, w.card]
        assert account_ids(s, budget, w.jane, dt.date(2026, 9, 1)) == [
            w.checking,
            w.card,
            w.savings,
        ]


def test_a_budget_as_its_reader_sees_it_names_only_their_accounts_and_shares_to_one_who_may_share(
    server, frozen
):
    """S7.1.1, S11.3.1: a budget's record, worked out where nothing else hides an account (an
    unscoped session): John, its receiver, gets this month's accounts shared with him too,
    never Bob's savings, and a card's paying account he can't see is none; Jane, its owner,
    gets them all. How many it is shared with is told to one who may share it, its owner not
    counted; to a reader, nothing."""
    from moolakata import access
    from moolakata.ui.budgets import shape

    c, acct, _, b = setup_budget(server)
    w = _members_world(server, c, acct, b)
    paid = {w.card: {"paidFromId": w.savings}}
    assert budget_accounts(c, b, [w.checking, w.savings, w.card], roles=paid).status_code == 200
    with server.db.read(unscoped="test") as s:
        budget = s.get(Budget, b["id"])
        john = shape(s, budget, access.READ, w.john)
        jane = shape(s, budget, access.OWNER, w.jane)
    assert (john.accountIds, john.sharedWith) == ([w.checking, w.card], 0)
    assert (jane.accountIds, jane.sharedWith) == ([w.checking, w.card, w.savings], 1)
    # A role per account counted, in no order.
    assert {r.accountId: r.paidFromId for r in john.roles} == {w.checking: None, w.card: None}
    assert {r.accountId: r.paidFromId for r in jane.roles} == {
        w.checking: None,
        w.card: w.savings,
        w.savings: None,
    }


def test_a_line_taken_out_asks_about_the_balance_its_taker_sees(server, frozen):
    """S7.1.1, S7.10.3: a rollover line taken out of the plan asks first about what it holds,
    as the one taking it out has the figures: John, writing Jane's budget, never counts what
    Bob's savings, shared with Jane alone, spent; Jane does."""
    c, acct, cat, b = setup_budget(server)
    w = _members_world(server, c, acct, b)
    john = sign_in(server, "john")
    assert share(c, "budget", b["id"], users={w.john: "write"}).status_code == 200
    dining = cat["Food › Dining out"]
    plan(c, b, "2026-09-01", [{"categoryId": dining, "amount": "300.00", "rollover": True}])
    add(sign_in(server, "bob"), w.savings, "-100.00", "2026-09-10", categoryId=dining)

    def asked(client):
        (ln,) = [
            x
            for x in client.get(
                f"/ui/api/budgets/{b['id']}/plan", params={"month": "2026-10"}
            ).json()["lines"]
            if x["categoryId"] == dining
        ]
        op = {"op": "update", "entity": "BdgLn", "id": ln["id"], "version": ln["version"],
              "fields": {"out": True, "fromMonth": "2026-10-01"}}  # fmt: skip
        r = client.post("/ui/api/save", json={"ops": [op]})
        assert r.status_code == 409, r.text
        return [(a["code"], a["values"]) for a in r.json()["confirm"]]

    ended = "question.reserve-ended"
    assert asked(john) == [(ended, {"label": "Food › Dining out", "held": "300.00", "kept": "no"})]
    assert asked(c) == [(ended, {"label": "Food › Dining out", "held": "200.00", "kept": "no"})]


def test_an_account_taken_out_and_closed_later_counts_to_the_month_it_was_taken_out(server, frozen):
    """S7.1.7, R3.10: its last month is the earlier of the two, taken out or closed."""
    c, acct, _, b = setup_budget(server)
    card = new_account(c, name="Visa", type="credit-card", mask="1111")
    assert budget_accounts(c, b, [acct["id"], card["id"]]).status_code == 200
    assert budget_accounts(c, b, [acct["id"]], month="2026-09").status_code == 200
    r = edit(c, "Acct", f"/ui/api/accounts/{card['id']}", closedOn="2026-10-15")
    assert r.status_code == 200, r.text
    r = edit(c, "Acct", f"/ui/api/accounts/{acct['id']}", closedOn="2026-10-15")
    assert r.status_code == 200, r.text
    with server.db.read(unscoped="test") as s:
        spans = members(s, s.get(Budget, b["id"])).spans
    assert sorted(spans, key=lambda x: x.accountId != card["id"]) == [
        Span(card["id"], None, dt.date(2026, 8, 1)),
        Span(acct["id"], None, dt.date(2026, 10, 1)),
    ]


def test_an_unknown_user_follows_no_budget(server):
    """S7.12: a user id no one has (a session outliving its user) follows none."""
    with server.db.read(unscoped="test") as s:
        assert active_id(s, "Usr-none") is None


def test_a_category_whose_parent_is_not_in_the_tree_stands_on_its_own():
    """A category under one the tree doesn't hold (deleted) is its own top and is named alone;
    a key no category has names none."""
    child = SimpleNamespace(id="Cat-c", name="Groceries", parentId="Cat-gone", builtIn=None)
    cash = SimpleNamespace(id="Cat-cash", name="Cash", parentId=None, builtIn="cash")
    t = Tree({"Cat-c": child, "Cat-cash": cash})
    assert t.top("Cat-c") is child
    assert t.label("Cat-c") == "Groceries"
    assert t.key("cash") == "Cat-cash"
    assert t.key("loans") is None


def test_a_budgets_account_names_are_of_those_asked_for_that_the_viewer_sees(server):
    """S7.1.1, S11.3.1: a budget's view names the accounts it asks about that its viewer may
    see, and no others: none for none asked."""
    from moolakata.ui.budgets import _names

    c, acct, _, b = setup_budget(server)
    new_account(c, name="Ally", type="savings", mask="2222")
    uid = c.get("/ui/api/session").json()["user"]["id"]
    with server.db.read(user=uid) as s:
        assert _names(s, uid, [acct["id"], None], b["id"]) == {acct["id"]: acct["name"]}
        assert _names(s, uid, [None], b["id"]) == {}


def test_a_categorys_first_day_is_the_earliest_day_it_was_counted_on():
    """S7.13.2: a card's totals take the first day each category was counted on, the day of
    the transaction counted; a count before any day is set takes none, and a later day never
    moves an earlier one."""
    first: dict = {}
    t = _Totals(first)
    t["Cat-a"] += Decimal(5)
    assert first == {}
    for day, key in ((dt.date(2026, 9, 10), "Cat-a"), (dt.date(2026, 9, 3), "Cat-b"),
                     (dt.date(2026, 9, 20), "Cat-b"), (dt.date(2026, 9, 1), "Cat-a")):  # fmt: skip
        t.day = day
        t[key] += Decimal(1)
    assert first == {"Cat-a": dt.date(2026, 9, 1), "Cat-b": dt.date(2026, 9, 3)}
    assert dict(t) == {"Cat-a": Decimal(7), "Cat-b": Decimal(2)}


def test_totals_take_what_each_transaction_put_in_each_category():
    """S7.1.5: a budget's estimate takes a bill's own payments out of its category's month as
    the figures counted them, so the totals keep, when asked, what each transaction put in
    each category: a count before any transaction is set keeps none."""
    by_txn: dict = {}
    t = _Totals(None, by_txn)
    t["Cat-a"] += Decimal(5)
    assert by_txn == {}
    for txn, key, amount in (("Txn-1", "Cat-a", "-3"), ("Txn-1", "Cat-b", "-2"),
                             ("Txn-2", "Cat-a", "-4"), ("Txn-1", "Cat-a", "-1")):  # fmt: skip
        t.txn = txn
        t[key] += Decimal(amount)
    assert by_txn == {
        "Txn-1": {"Cat-a": Decimal(-4), "Cat-b": Decimal(-2)},
        "Txn-2": {"Cat-a": Decimal(-4)},
    }
    assert dict(t) == {"Cat-a": Decimal(-3), "Cat-b": Decimal(-2)}


# ---------- a budget's figures over its accounts (S7.3) ----------
# Worked out as the server reads them (unscoped), so each filter here is the only one applied.

SEP1, SEP30 = dt.date(2026, 9, 1), dt.date(2026, 9, 30)
OCT1 = dt.date(2026, 10, 1)


def _figures_world(s, owner):
    """Checking, the budget's account; outside it Savings, a mortgage (Home) and a Wallet of
    cash. Their ids by name, and the shipped categories' ids by key."""
    acct = {}
    for name, kind in (("Checking", "checking"), ("Savings", "savings"), ("Home", "mortgage"),
                       ("Wallet", "cash")):  # fmt: skip
        a = Account(id=ids.new_id("Acct"), ownerId=owner, name=name, type=kind)
        s.add(a)
        acct[name] = a.id
    s.flush()
    cat = {
        c.builtIn: c.id for c in s.scalars(select(Category).where(Category.builtIn.is_not(None)))
    }
    return SimpleNamespace(**acct, cat=cat)


def _txn(s, w, amount, day=dt.date(2026, 9, 10), category=None, to=None, parts=(), gone=False):
    """A transaction in Checking; `to` makes it a matched transfer with that account, `parts`
    its splits (category key, amount, deleted), `gone` deletes it."""
    amount = Decimal(amount)
    kind = "transfer" if to else "withdrawal" if amount <= 0 else "deposit"
    t = Transaction(createdById=SYSTEM,
                    id=ids.new_id("Txn"), accountId=w.Checking, date=day, kind=kind,
                    amount=amount, categoryId=category and w.cat[category])  # fmt: skip
    s.add(t)
    if to:
        o = Transaction(createdById=SYSTEM,
                        id=ids.new_id("Txn"), accountId=to, date=day, kind="transfer",
                        amount=-amount)  # fmt: skip
        s.add(o)
        s.flush()
        t.transferId, o.transferId = o.id, t.id
    s.flush()  # the transaction before its parts, which name it
    for key, part, deleted in parts:
        sp = Split(id=ids.new_id("Split"), transactionId=t.id, categoryId=w.cat[key],
                   amount=Decimal(part))  # fmt: skip
        if deleted:
            sp.mark_deleted(SYSTEM)
        s.add(sp)
    if gone:
        t.mark_deleted(SYSTEM)
    s.flush()
    return t


def _named(w, totals):
    """Totals by category key, for reading."""
    keys = {v: k for k, v in w.cat.items()}
    return {keys[c]: v for c, v in totals.items()}


def test_figures_count_both_end_dates_and_no_deleted_transaction_or_part(unscoped):
    """S7.3, R3.10: between two dates inclusive; a deleted transaction, or a part of a split
    since deleted, is a correction and counts nowhere."""
    s, owner = unscoped
    w = _figures_world(s, owner)
    _txn(s, w, "-10", SEP1, "food.groceries")
    _txn(s, w, "-20", SEP30, "food.groceries")
    _txn(s, w, "-40", dt.date(2026, 10, 1), "food.groceries")
    _txn(s, w, "-80", dt.date(2026, 8, 31), "food.groceries")
    _txn(s, w, "-160", category="food.groceries", gone=True)
    _txn(s, w, "-100", parts=[("food.groceries", "-100", False), ("food.groceries", "-50", True)])
    got = amounts(s, [w.Checking], SEP1, SEP30, tr=tree(s))
    assert _named(w, got) == {"food.groceries": Decimal("-130")}


def test_a_month_of_more_than_500_transactions_counts_each_ones_parts_once(unscoped):
    """S7.3: every transaction's splits are read, however many there are, each once."""
    s, owner = unscoped
    w = _figures_world(s, owner)
    for _ in range(501):
        _txn(s, w, "-1", parts=[("food.groceries", "-1", False)])
    got = amounts(s, [w.Checking], SEP1, SEP30, tr=tree(s))
    assert _named(w, got) == {"food.groceries": Decimal("-501")}


def test_a_payment_to_a_loan_the_viewer_cant_see_counts_whole_by_its_category_else_in_loans(
    unscoped,
):
    """S7.1.1, S7.3.3: a payment to a loan hidden from the viewer counts whole, never split, in
    its own category if that counts, else in Loans; each payment added to the others."""
    s, owner = unscoped
    w = _figures_world(s, owner)
    for amount, category in (("-100", "housing.mortgage"), ("-50", "housing.mortgage"),
                             ("-30", "transfer.loan"), ("-20", None)):  # fmt: skip
        _txn(s, w, amount, category=category, to=w.Home)
    moved = []
    got = amounts(s, [w.Checking], SEP1, SEP30, moved, tr=Tree(tree(s).by_id, loans=frozenset()))
    assert _named(w, got) == {"housing.mortgage": Decimal("-150"), "loans": Decimal("-50")}
    assert moved == []


def test_only_money_out_to_a_loan_is_a_payment(unscoped):
    """S7.3.2, S7.3.3: a draw from a loan however small is no payment: with no category it is
    listed to sort. A transfer of nothing counts nowhere, neither a payment nor listed."""
    s, owner = unscoped
    w = _figures_world(s, owner)
    _txn(s, w, "0", to=w.Home)
    _txn(s, w, "0", to=w.Savings)
    draw = _txn(s, w, "0.50", to=w.Home)
    moved = []
    got = amounts(s, [w.Checking], SEP1, SEP30, moved, tr=Tree(tree(s).by_id, loans=frozenset()))
    assert got == {}
    assert [(m.transactionId, m.amount) for m in moved] == [(draw.id, Decimal("0.50"))]


def test_a_split_counts_by_its_parts_and_a_transfer_category_never_counts(unscoped):
    """S7.3: a split counts through its parts, a part or transaction in a transfer category
    nowhere; a transfer out counted by any part is not listed to sort, one counted by none is."""
    s, owner = unscoped
    w = _figures_world(s, owner)
    _txn(s, w, "-50", to=w.Savings,
         parts=[("food.groceries", "-30", False), ("transfer.savings", "-20", False)])  # fmt: skip
    _txn(s, w, "-70", category="transfer.savings")
    unsorted = _txn(s, w, "-15", to=w.Savings, parts=[("transfer.savings", "-15", False)])
    moved = []
    got = amounts(s, [w.Checking], SEP1, SEP30, moved, tr=tree(s))
    assert _named(w, got) == {"food.groceries": Decimal("-30")}
    assert [(m.transactionId, m.amount) for m in moved] == [(unsorted.id, Decimal("-15"))]


def test_cash_taken_out_to_a_cash_account_outside_the_budget_adds_up_as_cash_spent(unscoped):
    """S7.3.2: each withdrawal to a cash account the budget doesn't count is spent, in Cash."""
    s, owner = unscoped
    w = _figures_world(s, owner)
    _txn(s, w, "-40", to=w.Wallet)
    _txn(s, w, "-60", to=w.Wallet)
    moved = []
    got = amounts(s, [w.Checking], SEP1, SEP30, moved, tr=tree(s))
    assert _named(w, got) == {"cash": Decimal("-100")}
    assert moved == []


def test_spending_counts_less_what_is_to_be_paid_back_and_money_in_never_does():
    """S2.9: what is to be paid back lowers spending, never below nothing; money in is never
    lowered by it."""
    assert _counted(Decimal("-10"), Decimal("4")) == Decimal("-6")
    assert _counted(Decimal("-10"), Decimal("15")) == 0
    assert _counted(Decimal("-10"), None) == Decimal("-10")
    assert _counted(Decimal("0.50"), Decimal("0.50")) == Decimal("0.50")


def test_a_category_counts_unless_it_is_a_transfer_or_not_in_the_tree():
    """S7.3: transfer categories never count, nor one the tree doesn't hold (deleted)."""

    def cat(kind):
        return SimpleNamespace(id=f"Cat-{kind}", name=kind, parentId=None, builtIn=None, kind=kind)

    t = Tree({"Cat-transfer": cat("transfer"), "Cat-expense": cat("expense")})
    assert _counts(t, "Cat-expense")
    assert not _counts(t, "Cat-transfer")
    assert not _counts(t, "Cat-gone")


def test_a_transfers_other_half_is_read_by_its_id_however_many_and_none_deleted(unscoped):
    """S7.1.1, R3.10: each id asked about gives its half's account and type, and whether that
    account was deleted since, past the first 500 ids too; a half deleted on its own is none,
    and nothing not asked about is read."""
    s, owner = unscoped
    w = _figures_world(s, owner)
    to_savings = _txn(s, w, "-10", to=w.Savings)
    to_wallet = _txn(s, w, "-20", to=w.Wallet)
    gone = _txn(s, w, "-30", to=w.Home)
    s.get(Transaction, gone.transferId).mark_deleted(SYSTEM)
    s.get(Account, w.Wallet).mark_deleted(SYSTEM)
    _txn(s, w, "-40", category="food.groceries")
    s.flush()
    asked = [f"Txn_none{i}" for i in range(1000)]
    asked[0], asked[500], asked[999] = gone.transferId, to_savings.transferId, to_wallet.transferId
    assert other_halves(s, asked) == {
        to_savings.transferId: OtherHalf(to_savings.transferId, w.Savings, "savings", False),
        to_wallet.transferId: OtherHalf(to_wallet.transferId, w.Wallet, "cash", True),
    }


def test_each_payment_to_a_loan_counted_whole_adds_to_its_category(server, frozen):
    """S1.9.7: a loan counted whole puts every payment in its category, each added to the
    others."""
    c, acct, cat, b = setup_budget(server)
    loan = new_account(c, name="Car", type="auto-loan", institution="Ally")
    whole = {"budgetCounting": "whole", "budgetCategoryId": cat["Transportation"]}
    saved(terms(c, loan["id"], principal="20000", startDate="2026-09-01", termMonths=60,
                rate="6", **whole))  # fmt: skip
    saved(loan_payment(c, loan["id"], "2026-10-01", "386.66", from_account=acct["id"]))
    saved(loan_payment(c, loan["id"], "2026-10-15", "100.00", from_account=acct["id"]))
    v = month(c, b, "2026-10")
    assert [(u["label"], u["spent"]) for u in v["unplanned"]] == [("Transportation", "486.66")]


def test_a_split_loan_payment_counts_only_the_parts_it_has(server, frozen):
    """S1.9.7.1: each part of a payment counts in the category the loan names for it; a part of
    nothing (no PMI, no fees) counts in none."""
    c, acct, cat, b = setup_budget(server)
    loan = new_account(c, name="Home", type="mortgage", institution="Rocket")
    saved(terms(c, loan["id"], principal="300000", startDate="2026-09-01", termMonths=360,
                rate="6", escrowTax="300", escrowInsurance="100"))  # fmt: skip
    saved(loan_payment(c, loan["id"], "2026-10-01", "2198.65", from_account=acct["id"]))
    with server.db.read(unscoped="test") as s:
        budget = s.get(Budget, b["id"])
        got = amounts(s, [acct["id"]], dt.date(2026, 10, 1), dt.date(2026, 10, 31),
                      tr=tree(s, budget))  # fmt: skip
    assert got == {
        cat["Loan payments › Interest"]: Decimal("-1500.00"),
        cat["Loan payments › Escrow"]: Decimal("-400.00"),
        cat["Loan payments › Principal"]: Decimal("-298.65"),
    }


def test_a_month_counts_what_still_needs_a_category_in_its_accounts_and_dates(unscoped):
    """S7.3.1, S7.4: between two dates inclusive, in the accounts asked about, by account and
    month, never a deleted transaction nor one the budget leaves out (S7.3.5); with no
    accounts, none."""
    s, owner = unscoped
    w = _figures_world(s, owner)
    _txn(s, w, "-1", SEP1)
    _txn(s, w, "-2", SEP30)
    left_out = _txn(s, w, "-3")
    _txn(s, w, "-4", dt.date(2026, 8, 31))
    _txn(s, w, "-5", dt.date(2026, 10, 1))
    _txn(s, w, "-6", gone=True)
    _txn(s, w, "-7", category="food.groceries")
    elsewhere = Transaction(createdById=SYSTEM,
                            id=ids.new_id("Txn"), accountId=w.Savings, date=SEP1,
                            kind="withdrawal", amount=Decimal("-8"))  # fmt: skip
    s.add(elsewhere)
    s.flush()
    sep = (w.Checking, SEP1)
    assert uncategorized(s, [w.Checking], SEP1, SEP30, frozenset({left_out.id})) == {sep: 2}
    assert uncategorized(s, [w.Checking], SEP1, SEP30) == {sep: 3}
    assert uncategorized(s, [], SEP1, SEP30) == {}
    aug, oct = dt.date(2026, 8, 1), dt.date(2026, 10, 1)
    assert uncategorized(s, [w.Checking, w.Savings], aug, dt.date(2026, 10, 31)) == {
        (w.Checking, aug): 1,
        sep: 3,
        (w.Checking, oct): 1,
        (w.Savings, SEP1): 1,
    }


def _budget(s, owner):
    b = Budget(
        id=ids.new_id("Bdgt"),
        ownerId=owner,
        name="Household",
        startMonth=clock.today().replace(day=1),
    )
    s.add(b)
    s.flush()
    return b


def test_a_budgets_plan_lines_are_its_own_by_month_and_never_a_deleted_one(unscoped):
    """S7.1.2, R3.10: a deleted plan line is a correction and holds in no month."""
    s, owner = unscoped
    w = _figures_world(s, owner)
    b, other = _budget(s, owner), _budget(s, owner)

    def line(budget, month, gone=False):
        ln = BudgetLine(id=ids.new_id("BdgLn"), budgetId=budget.id, fromMonth=month,
                        categoryId=w.cat["food.groceries"], amount=Decimal(100))  # fmt: skip
        if gone:
            ln.mark_deleted(SYSTEM)
        s.add(ln)
        return ln

    oct_, sep = line(b, dt.date(2026, 10, 1)), line(b, SEP1)
    line(b, dt.date(2026, 8, 1), gone=True)
    line(other, SEP1)
    s.flush()
    assert [x.id for x in lines(s, b)] == [sep.id, oct_.id]


def test_an_account_taken_out_by_a_deleted_row_counts_in_no_month(unscoped):
    """S7.1.7, R3.10: a budget's account row deleted is a correction: the account counts in no
    month. Worked out unscoped, so no access view hides the row."""
    s, owner = unscoped
    w = _figures_world(s, owner)
    b = _budget(s, owner)
    s.add(BudgetAccount(budgetId=b.id, accountId=w.Checking, fromMonth=SEP1))
    gone = BudgetAccount(budgetId=b.id, accountId=w.Savings, fromMonth=SEP1)
    gone.mark_deleted(SYSTEM)
    s.add(gone)
    s.flush()
    assert members(s, b).ever() == [w.Checking]


def test_a_line_is_compared_with_its_own_and_its_unplanned_childrens_money():
    """S7.1.2: a line counts its category's money and its children's not planned on their own,
    spending as positive, income as received; with none, a Decimal 0 like every figure."""

    def cat(cid, kind, parent=None):
        return SimpleNamespace(id=cid, name=cid, parentId=parent, builtIn=None, kind=kind)

    t = Tree({c.id: c for c in (cat("Cat-food", "expense"), cat("Cat-groc", "expense", "Cat-food"),
              cat("Cat-out", "expense", "Cat-food"), cat("Cat-pay", "income"))})  # fmt: skip
    totals = {"Cat-food": Decimal(-10), "Cat-groc": Decimal(-30), "Cat-out": Decimal(-5),
              "Cat-pay": Decimal(900)}  # fmt: skip
    assert _actual(t, totals, "Cat-food", {"Cat-food", "Cat-out", "Cat-pay"}) == Decimal(40)
    assert _actual(t, totals, "Cat-pay", {"Cat-food", "Cat-pay"}) == Decimal(900)
    nothing = _actual(t, {}, "Cat-food", {"Cat-food"})
    assert nothing == 0 and isinstance(nothing, Decimal)


def test_a_lines_state_is_under_near_from_90_percent_or_over():
    """S7.4: green under 90% of what is available, amber from 90%, red over; a line with
    nothing available is over once anything is spent against it."""
    assert _state(Decimal(0), Decimal(0)) == "under"
    assert _state(Decimal(0), Decimal("0.01")) == "over"
    assert _state(Decimal(-5), Decimal(0)) == "under"
    assert _state(Decimal("0.50"), Decimal("0.45")) == "near"
    assert _state(Decimal("0.50"), Decimal("0.44")) == "under"
    assert _state(Decimal(100), Decimal(90)) == "near"
    assert _state(Decimal(100), Decimal("89.99")) == "under"
    assert _state(Decimal(100), Decimal(100)) == "near"
    assert _state(Decimal(100), Decimal("100.01")) == "over"


# ---------- a month's view, line by line (S7.3) ----------


def test_a_yearly_line_counts_from_january_its_moves_too_and_never_what_is_left_out(server, frozen):
    """S7.1.2, S7.3.5, S7.11: a yearly line is compared with the year to date, January's
    spending and moves in it, and never a transaction the budget leaves out."""
    c, acct, cat, b = setup_budget(server)
    food, travel = cat["Food"], cat["Travel"]
    saved(save_plan(c, b, "2026-01-01", [{"categoryId": food, "amount": "500.00"},
                    {"categoryId": travel, "amount": "3000.00", "cadence": "year"}]))  # fmt: skip
    add(c, acct["id"], "-100.00", "2026-01-05", payee="Delta", categoryId=travel)
    saved(edit(c, "Bdgt", f"/ui/api/budgets/{b['id']}", moves=True))
    left_out = add(c, acct["id"], "-700.00", "2026-03-05", payee="Hilton", categoryId=travel)
    saved(change(c, "Txn", c.get(f"/ui/api/transactions/{left_out['id']}").json(),
                 leftOutOf={"add": [b["id"]], "remove": []}))  # fmt: skip
    mv = make(c, "BdgMv", budgetId=b["id"], month="2026-01-01", amount="50.00",
              fromCategoryId=food, toCategoryId=travel)  # fmt: skip
    assert mv.status_code == 200, mv.text
    t = row(month(c, b, "2026-10"), "Travel")
    assert (t["planned"], t["moved"], t["actual"], t["remaining"]) == (
        "3050.00",
        "50.00",
        "100.00",
        "2950.00",
    )


def test_a_line_that_stops_rolling_over_carries_nothing_in_and_keeps_its_overspending(
    server, frozen
):
    """S7.1.2, S7.13.2: a line rolls over only while its own plan says so; what it does when
    overspent is its own; spending outside the plan is listed down to a dollar."""
    c, acct, cat, b = setup_budget(server)
    food = cat["Food"]
    plan(c, b, "2026-08-01", [{"categoryId": food, "amount": "500.00", "rollover": True}])
    add(c, acct["id"], "-400.00", "2026-08-05", categoryId=food)  # 100 left in August
    v = plan(c, b, "2026-09-01", [{"categoryId": food, "amount": "500.00", "overspend": "next"}])
    f = row(v, "Food")
    assert (f["rollover"], f["carried"], f["planned"], f["overspend"]) == (
        False,
        "0.00",
        "500.00",
        "next",
    )
    add(
        c, acct["id"], "-1.00", "2026-09-07", payee="Shell", categoryId=cat["Transportation › Fuel"]
    )
    assert [(u["label"], u["spent"]) for u in month(c, b, "2026-09")["unplanned"]] == [
        ("Transportation › Fuel", "1.00")
    ]


def test_a_reserve_with_nothing_left_is_under_and_names_where_it_is_held(server, frozen):
    """S7.10: a reserve spent down to nothing is under, not over, until it has less than
    nothing; it names the account its money is held in."""
    c, acct, cat, b = setup_budget(server)
    ally = new_account(c, name="Ally", type="savings", mask="2222")
    assert budget_accounts(c, b, [acct["id"], ally["id"]]).status_code == 200
    saved(edit(c, "Bdgt", f"/ui/api/budgets/{b['id']}", reserves=True))
    repair = cat["Transportation › Car maintenance"]
    line = {"categoryId": repair, "amount": "100.00", "target": "300.00", "heldInId": ally["id"]}
    saved(save_plan(c, b, "2026-10-01", [line]))
    add(c, acct["id"], "-100.00", "2026-10-12", payee="Midas", categoryId=repair)
    r = row(month(c, b, "2026-10"), "Transportation › Car maintenance")
    assert (r["balance"], r["state"], r["heldInId"]) == ("0.00", "under", ally["id"])
    add(c, acct["id"], "-0.01", "2026-10-13", payee="Midas", categoryId=repair)
    r = row(month(c, b, "2026-10"), "Transportation › Car maintenance")
    assert (r["balance"], r["state"]) == ("-0.01", "over")


def test_a_category_with_a_line_of_its_own_is_planned_by_it_not_by_the_gift_plans(server, frozen):
    """S7.3.6: Gifts and Giving are planned by the owner's gift and giving plans, a year at a
    time, never rolled over; a line made for one before its plan keeps planning it."""
    from edits import giving_plan

    c, _, cat, b = setup_budget(server)
    plan(c, b, "2026-10-01", [{"categoryId": cat["Gifts"], "amount": "80.00"}])
    assert make(c, "GfPln", name="Emma Doe", sex="female", budget="1200").status_code == 200
    saved(giving_plan(c, 2026, targetKind="amount", amount="600"))
    v = month(c, b, "2026-10")
    got = [(r["label"], r["cadence"], r["rollover"], r["planned"], r["fromPlan"])
           for r in v["rows"]]  # fmt: skip
    assert got == [
        ("Gifts", "month", False, "80.00", None),
        ("Giving", "year", False, "600.00", "giving"),
    ]


def test_an_envelopes_line_keeps_its_own_overspending_projection_and_reserve_funded(server, frozen):
    """S7.13, S7.2.1, S7.10: an envelope's row keeps its line's overspending and projection; a
    reserve's envelope holding its target, exactly, is funded."""
    c, acct, cat, b = _envelope_budget(server)
    pid = make(c, "Prjct", name="Nest egg", goal="savings",
               builtOn={"kind": "accounts", "ids": [acct["id"]]},
               inputs={"target": 150000, "date": "2030-01-01", "monthly": 650,
                       "fees": 0.1}).json()["id"]  # fmt: skip
    assert c.post(f"/ui/api/projections/{pid}/activate").status_code == 200
    repair, invest = cat["Transportation › Car maintenance"], cat["Savings › Investing"]
    saved(save_plan(c, b, "2026-10-01", [
        {"categoryId": repair, "amount": "100.00", "target": "100.00"},
        {"categoryId": invest, "amount": "500.00", "overspend": "next", "projectionId": pid},
    ]))  # fmt: skip
    v = month(c, b, "2026-10")
    r = row(v, "Transportation › Car maintenance")
    assert (r["balance"], r["target"], r["state"]) == ("100.00", "100.00", "funded")
    s = row(v, "Savings › Investing")
    assert (s["overspend"], s["projectionId"], s["projectionName"], s["projectionMonthly"]) == (
        "next",
        pid,
        "Nest egg",
        "650.00",
    )


def test_a_gift_plans_envelope_is_yearly_rolls_over_and_counts_its_moves_and_card_spending(
    server, frozen
):
    """S7.3.6, S7.13.1, S7.13.2: the gift plans' envelope is a yearly line that rolls over,
    assigned a twelfth a month, with what was moved into it; spending on a card beyond what
    it held is owed, not backed."""
    c, _, cat, b = _envelope_budget(server)
    gifts = cat["Gifts"]
    assert make(c, "GfPln", name="Emma Doe", sex="female", budget="1200").status_code == 200
    mv = make(c, "BdgMv", budgetId=b["id"], month="2026-10-01", amount="30.00",
              toCategoryId=gifts)  # fmt: skip
    assert mv.status_code == 200, mv.text
    add(c, b["card"], "-150.00", "2026-10-05", payee="Toy store", categoryId=gifts)
    g = row(month(c, b, "2026-10"), "Gifts")
    got = tuple(g[k] for k in ("cadence", "rollover", "planned", "putIn", "moved", "actual",
                               "remaining", "unbacked", "fromPlan"))  # fmt: skip
    assert got == ("year", True, "130.00", "100.00", "30.00", "130.00", "0.00", "20.00", "gifts")


def _envelope_budget(server):
    """Jane's envelope budget with reserves, counting her Checking, $3000 paid in on October
    1st, and her Visa card (its id at `b["card"]`)."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    acct = new_account(c)
    card = new_account(c, name="Visa", type="credit-card", mask="1111")
    cat = cats(c)
    b = make(c, "Bdgt", name="Envelopes", method="envelope",
             accountIds=[acct["id"], card["id"]]).json()  # fmt: skip
    saved(edit(c, "Bdgt", f"/ui/api/budgets/{b['id']}", reserves=True, moves=True))
    add(c, acct["id"], "3000.00", "2026-10-01", payee="Payroll", categoryId=cat["Income › Salary"])
    return c, acct, cat, {**b, "card": card["id"]}


def _yearly_savings_world(s, owner):
    """A budget counting Checking from August, planning Rainy day, a savings category, a year at
    a time from September, and nothing else that counts: no transaction, no move."""
    w = _figures_world(s, owner)
    b = _budget(s, owner)
    rainy = Category(createdById=SYSTEM, id=ids.new_id("Cat"), name="Rainy day", kind="savings")
    s.add(rainy)
    s.add(BudgetAccount(budgetId=b.id, accountId=w.Checking, fromMonth=dt.date(2026, 8, 1)))
    s.add(BudgetLine(id=ids.new_id("BdgLn"), budgetId=b.id, categoryId=rainy.id, fromMonth=SEP1,
                     amount=Decimal(1200), cadence="year"))  # fmt: skip
    s.flush()
    return b, rainy


def test_a_months_figures_are_money_even_when_nothing_counts(unscoped):
    """S7.3: every figure of a month is an amount of money, a Decimal as `Month` and `Row`
    declare it, even when nothing adds up to it."""
    s, owner = unscoped
    b, _ = _yearly_savings_world(s, owner)
    v = _month_view(s, b, SEP1, SEP30)
    figures = ("income", "expectedIncome", "spent", "saved", "available", "left", "unbacked",
               "yearlySpent")  # fmt: skip
    assert {f: getattr(v, f) for f in figures} == dict.fromkeys(figures, 0)
    assert [f for f in figures if not isinstance(getattr(v, f), Decimal)] == []
    (r,) = v.rows
    assert r.moved == 0 and isinstance(r.moved, Decimal)


def test_a_line_whose_category_is_gone_shows_no_row_and_the_lines_after_it_still_do(unscoped):
    """S7.1.2: a line counts against a category the tree holds; one whose category was deleted
    since shows nothing, and every other line still shows."""
    s, owner = unscoped
    b, rainy = _yearly_savings_world(s, owner)
    gone = Category(createdById=SYSTEM, id=ids.new_id("Cat"), name="Old", kind="expense")
    gone.mark_deleted(SYSTEM)
    s.add(gone)
    s.add(BudgetLine(id=ids.new_id("BdgLn"), budgetId=b.id, categoryId=gone.id,
                     fromMonth=dt.date(2026, 8, 1), amount=Decimal(100)))  # fmt: skip
    s.flush()
    assert [r.categoryId for r in _month_view(s, b, SEP1, SEP30).rows] == [rainy.id]


def test_a_month_has_days_left_only_while_it_runs_its_last_day_counted(unscoped):
    """The Spent card's days left (S7.3.12): from today to the month's end, both counted, while
    the month runs; none before it starts or once it is over."""
    s, owner = unscoped
    b = _budget(s, owner)
    days = [dt.date(2026, 8, 31), SEP1, dt.date(2026, 9, 20), SEP30, dt.date(2026, 10, 1)]
    assert [_month_view(s, b, SEP1, d).daysLeft for d in days] == [0, 30, 11, 1, 0]


def test_a_line_carries_only_from_the_month_it_rolls_over_and_never_what_is_left_out(unscoped):
    """S7.3.7, S7.3.5: what a line carries in starts with the first month its plan rolls over,
    not before, and never counts a transaction the budget leaves out."""
    s, owner = unscoped
    w = _figures_world(s, owner)
    b = _budget(s, owner)
    aug = dt.date(2026, 8, 1)
    s.add(BudgetAccount(budgetId=b.id, accountId=w.Checking, fromMonth=aug))
    for start, rollover in ((aug, False), (SEP1, True)):
        s.add(BudgetLine(id=ids.new_id("BdgLn"), budgetId=b.id, categoryId=w.cat["food.groceries"],
                         fromMonth=start, amount=Decimal(100), rollover=rollover))  # fmt: skip
    _txn(s, w, "-30", dt.date(2026, 8, 10), "food.groceries")
    _txn(s, w, "-40", category="food.groceries")
    left_out = _txn(s, w, "-500", category="food.groceries")
    s.add(BudgetLeaveOut(budgetId=b.id, transactionId=left_out.id, createdAt=T0))
    s.flush()
    (r,) = _month_view(s, b, OCT1, OCT1).rows
    assert r.carried == 60  # September's 100 less its 40; August's 70 rolled nowhere


# ---------- the cash flow tab (S7.4) ----------


def test_a_months_cash_flow_runs_from_each_income_to_each_top_category_largest_first(unscoped):
    """S7.4: the Sankey's sources are the income categories, each on its own: two of one name
    are two, each named by its place in the tree; its uses the top-level categories spent or
    saved in, and what was left as Saved; each side largest first, and only what came to more
    than nothing."""
    s, owner = unscoped
    w = _figures_world(s, owner)
    b = _budget(s, owner)
    s.add(BudgetAccount(budgetId=b.id, accountId=w.Checking, fromMonth=SEP1))
    mine = Category(
        createdById=SYSTEM, id=ids.new_id("Cat"), name="Interest", kind="income"
    )  # as Income › Interest
    s.add(mine)
    s.flush()
    w.cat["mine.interest"] = mine.id
    for amount, key in (("3000", "income.salary"), ("0.50", "income.interest"),
                        ("0.25", "mine.interest"), ("20", "income.dividends"),
                        ("-20", "income.dividends"), ("-400", "food.groceries"),
                        ("-500", "savings.emergency"), ("-100", "housing.rent"),
                        ("100", "housing.rent"), ("-0.75", "transport.parking")):  # fmt: skip
        _txn(s, w, amount, category=key)
    assert cash_flow(s, b, SEP1) == {
        "sources": [
            ("Salary", Decimal(3000)),
            ("Income › Interest", Decimal("0.50")),
            ("Interest", Decimal("0.25")),
        ],
        "uses": [
            ("Saved", Decimal(2100)),
            ("Savings", Decimal(500)),
            ("Food", Decimal(400)),
            ("Transportation", Decimal("0.75")),
        ],
        "income": Decimal("3000.75"),
        "spending": Decimal("900.75"),
    }


def test_a_cash_flow_income_is_named_alone_beside_a_namesake_that_came_to_nothing(unscoped):
    """S7.4: an income category is named by its place in the tree only beside another of its
    name that brought money in; one that came to nothing in the month isn't shown, so it
    names nothing apart."""
    s, owner = unscoped
    w = _figures_world(s, owner)
    b = _budget(s, owner)
    s.add(BudgetAccount(budgetId=b.id, accountId=w.Checking, fromMonth=SEP1))
    mine = Category(createdById=SYSTEM, id=ids.new_id("Cat"), name="Interest", kind="income")
    s.add(mine)
    s.flush()
    w.cat["mine.interest"] = mine.id
    for amount, key in (("0.50", "income.interest"), ("1", "mine.interest"),
                        ("-1", "mine.interest")):  # fmt: skip
        _txn(s, w, amount, category=key)
    assert cash_flow(s, b, SEP1)["sources"] == [("Interest", Decimal("0.50"))]


def test_a_months_cash_flow_shows_nothing_saved_when_all_that_came_in_went_out(unscoped):
    """S7.4: what was left shows as Saved only when it is more than nothing."""
    s, owner = unscoped
    w = _figures_world(s, owner)
    b = _budget(s, owner)
    s.add(BudgetAccount(budgetId=b.id, accountId=w.Checking, fromMonth=SEP1))
    _txn(s, w, "400", category="income.salary")
    _txn(s, w, "-400", category="food.groceries")
    assert cash_flow(s, b, SEP1)["uses"] == [("Food", Decimal(400))]


def test_a_months_cash_flow_is_money_even_when_nothing_counts(unscoped):
    """S7.4: the month's income and spending are amounts of money, Decimals, even when no
    account counts and nothing adds up to them."""
    s, owner = unscoped
    f = cash_flow(s, _budget(s, owner), SEP1)
    assert f == {"sources": [], "uses": [], "income": 0, "spending": 0}
    assert isinstance(f["income"], Decimal) and isinstance(f["spending"], Decimal)


def _shared_household(server):
    """Jane's budget, read by John too (never signed in): her checking with October's salary,
    a payment to her car loan (hidden from John) and $700 of Travel the budget leaves out; and
    Bob's savings, shared with Jane only, with $100 of interest. The budget, the categories
    and Jane's and John's ids."""
    c, acct, cat, b = setup_budget(server)
    jane = c.get("/ui/api/session").json()["user"]["id"]
    john = make_user(server, "john").id  # reads it here, never signed in
    share(c, "budget", b["id"], users={john: "read"})
    make_user(server, "bob")
    bob = sign_in(server, "bob")
    savings = new_account(bob, name="Bob savings", type="savings", mask="7001")
    share(bob, "account", savings["id"], users={jane: "read"})
    assert budget_accounts(c, b, [acct["id"], savings["id"]]).status_code == 200
    add(bob, savings["id"], "100.00", "2026-10-05", categoryId=cat["Income › Interest"])
    add(c, acct["id"], "4000.00", "2026-10-01", categoryId=cat["Income › Salary"])
    car = new_account(c, name="Car", type="auto-loan", institution="Ally")
    saved(terms(c, car["id"], principal="20000", startDate="2026-09-01", termMonths=60, rate="6",
                principalCategoryId=cat["Savings › Emergency fund"]))  # fmt: skip
    saved(loan_payment(c, car["id"], "2026-10-01", "386.66", from_account=acct["id"]))
    left_out = add(c, acct["id"], "-700.00", "2026-10-03", payee="Dealer", categoryId=cat["Travel"])
    saved(change(c, "Txn", c.get(f"/ui/api/transactions/{left_out['id']}").json(),
                 leftOutOf={"add": [b["id"]], "remove": []}))  # fmt: skip
    return b, cat, jane, john


def test_a_receivers_cash_flow_counts_only_what_is_shared_with_them_too(server, frozen):
    """S7.1.1, S7.3.3, S7.3.5: whoever reads a budget's cash flow, it counts the accounts shared
    with them too, a payment to a loan hidden from them whole and one they can see by its
    parts, and never what the budget leaves out."""
    b, _, jane, john = _shared_household(server)
    with server.db.read(unscoped="test") as s:
        budget = s.get(Budget, b["id"])
        hers, his = (cash_flow(s, budget, OCT1, who) for who in (jane, john))
    assert (hers["sources"], hers["uses"]) == (
        [("Salary", 4000), ("Interest", 100)],
        [("Saved", Decimal("3713.34")), ("Savings", Decimal("286.66")), ("Loan payments", 100)],
    )
    assert (his["sources"], his["uses"]) == (
        [("Salary", 4000)],
        [("Saved", Decimal("3613.34")), ("Loan payments", Decimal("386.66"))],
    )


def test_a_category_gone_since_counts_in_no_figure_and_every_other_still_does(server, frozen):
    """S7.3, S7.4: money counts in a category the tree holds. A loan's whole-payment category
    can't be deleted while the loan names it (`categories.used`); deleted directly, its
    payments count nowhere, and the money around them still does."""
    c, acct, cat, b = setup_budget(server)
    car = new_account(c, name="Car", type="auto-loan", institution="Ally")
    parking = cat["Transportation › Parking"]
    saved(terms(c, car["id"], principal="20000", startDate="2026-09-01", termMonths=60, rate="6",
                budgetCounting="whole", budgetCategoryId=parking))  # fmt: skip
    add(c, acct["id"], "4000.00", "2026-10-01", categoryId=cat["Income › Salary"])
    saved(loan_payment(c, car["id"], "2026-10-02", "386.66", from_account=acct["id"]))
    add(c, acct["id"], "-50.00", "2026-10-03", categoryId=cat["Food › Groceries"])
    with server.db.tx(unscoped="test") as s:
        s.get(Category, parking).mark_deleted(SYSTEM)
    with server.db.read(unscoped="test") as s:
        budget = s.get(Budget, b["id"])
        f = cash_flow(s, budget, OCT1)
        v = _month_view(s, budget, OCT1, OCT1)
    assert (f["sources"], f["uses"]) == ([("Salary", 4000)], [("Saved", 3950), ("Food", 50)])
    assert (v.income, v.spent) == (4000, 50)


# ---------- the trends tab (S7.4) ----------


def test_a_receivers_trends_count_only_what_is_shared_with_them_too(server, frozen):
    """S7.1.1, S7.3.3, S7.3.5: whoever reads a budget's trends, they count the accounts shared
    with them too, a payment to a loan hidden from them whole and one they can see by its
    parts, and never what the budget leaves out."""
    b, cat, jane, john = _shared_household(server)
    with server.db.read(unscoped="test") as s:
        budget = s.get(Budget, b["id"])
        got = {
            who: [trends(s, budget, OCT1, c, 1, who) for c in (None, cat["Income"])]
            for who in (jane, john)
        }
    # Spending: the loan's interest by its part for Jane, the payment whole for John.
    assert got[jane] == [[(OCT1, 0, 100)], [(OCT1, 0, 4100)]]
    assert got[john] == [[(OCT1, 0, Decimal("386.66"))], [(OCT1, 0, 4000)]]


def _trends_world(s, owner):
    """A budget over Checking from August. From September: Food monthly $400, Rent yearly
    $1,200, the emergency fund monthly $200 and Salary monthly $3,000; from October Groceries
    monthly $150 too. September's and October's spending in Food, Groceries and Rent, a saving
    and a salary."""
    w = _figures_world(s, owner)
    b = _budget(s, owner)
    s.add(BudgetAccount(budgetId=b.id, accountId=w.Checking, fromMonth=dt.date(2026, 8, 1)))
    for key, amount, cadence, start in (("food", 400, "month", SEP1),
                                        ("housing.rent", 1200, "year", SEP1),
                                        ("savings.emergency", 200, "month", SEP1),
                                        ("income.salary", 3000, "month", SEP1),
                                        ("food.groceries", 150, "month", OCT1)):  # fmt: skip
        s.add(BudgetLine(id=ids.new_id("BdgLn"), budgetId=b.id, categoryId=w.cat[key],
                         fromMonth=start, amount=Decimal(amount), cadence=cadence))  # fmt: skip
    for day in (dt.date(2026, 9, 10), dt.date(2026, 10, 10)):
        for amount, key in (("-1000", "housing.rent"), ("-200", "savings.emergency"),
                            ("3000", "income.salary")):  # fmt: skip
            _txn(s, w, amount, day, key)
    for amount, day, key in (("-100", SEP30, "food.groceries"), ("-20", SEP30, "food"),
                             ("-60", OCT1, "food.groceries"), ("-30", OCT1, "food")):  # fmt: skip
        _txn(s, w, amount, day, key)
    return w, b


def test_trends_plan_every_monthly_expense_line_against_what_was_spent(unscoped):
    """S7.4, S7.1.2: with no category, each month's planned spending is its monthly expense
    lines (never a yearly line, a saving or income) and its actual what the expense categories
    spent; both money, even in a month with no plan and no spending."""
    s, owner = unscoped
    _, b = _trends_world(s, owner)
    got = trends(s, b, OCT1, None, 3)
    assert got == [(dt.date(2026, 8, 1), 0, 0), (SEP1, 400, 1120), (OCT1, 550, 1090)]
    assert all(isinstance(x, Decimal) for _, *figures in got for x in figures)


def test_a_categorys_trends_plan_its_monthly_line_against_its_own_and_its_childrens(unscoped):
    """S7.4, S7.1.2: one category's planned is its line's while monthly, nothing before it or
    for a yearly line; its actual its own money and its children's without a line that month
    (`line_of`). A category the budget's tree doesn't hold has neither."""
    s, owner = unscoped
    w, b = _trends_world(s, owner)
    aug = dt.date(2026, 8, 1)

    def of(key):
        return trends(s, b, OCT1, w.cat[key] if key else "Cat-none", 3)

    # October's Groceries has its own line, so only Food's own $30 counts against Food.
    assert of("food") == [(aug, 0, 0), (SEP1, 400, 120), (OCT1, 400, 30)]
    assert of("housing.rent") == [(aug, 0, 0), (SEP1, 0, 1000), (OCT1, 0, 1000)]
    assert of(None) == [(aug, 0, 0), (SEP1, 0, 0), (OCT1, 0, 0)]


def test_trends_run_the_months_asked_to_the_last(unscoped):
    """S7.4: trends of a category over 12 months, the last one's included."""
    s, owner = unscoped
    got = [m for m, _, _ in trends(s, _budget(s, owner), OCT1, None, 12)]
    assert got == [
        dt.date(2025, 11, 1),
        dt.date(2025, 12, 1),
        *(dt.date(2026, n, 1) for n in range(1, 11)),
    ]


def test_a_cards_month_is_what_it_owes_at_the_end_its_payments_and_its_interest_and_fees(unscoped):
    """S7.10.4, S7.1.6: Where the money is shows each card's balance owed at the month's end;
    what was paid into it that month, its payments (money in by transfer, a refund none); and
    its charges that month, interest, a fee or in *Fees and charges*, never a purchase, net of
    what of them is given back that month, below nothing when more is given back than charged.
    Only the card's own transactions from the month's first day to its last, none deleted,
    count. Worked out unscoped, as the view reads it, so no access view hides a row. Every
    figure is money, a Decimal, even when nothing counts."""
    s, owner = unscoped
    fees = s.scalars(select(Category.id).where(Category.builtIn == "fees")).one()
    dining = Category(createdById=SYSTEM, id=ids.new_id("Cat"), name="Dining", kind="expense")
    s.add(dining)
    acct = {}
    for name in ("Checking", "Visa", "Amex", "Discover"):
        kind = "checking" if name == "Checking" else "credit-card"
        acct[name] = Account(id=ids.new_id("Acct"), ownerId=owner, name=name, type=kind)
        s.add(acct[name])
    s.flush()
    visa, chk = acct["Visa"], acct["Checking"]

    def txn(a, day, amount, kind=None, category=None, paid=False, gone=False):
        """A transaction; `paid` makes it a transfer from Checking, its other half there."""
        amount = Decimal(amount)
        kind = kind or ("transfer" if paid else "withdrawal" if amount < 0 else "deposit")
        t = Transaction(createdById=SYSTEM,
                        id=ids.new_id("Txn"), accountId=a.id, date=day, kind=kind,
                        amount=amount, categoryId=category)  # fmt: skip
        s.add(t)
        if paid:
            o = Transaction(createdById=SYSTEM,
                            id=ids.new_id("Txn"), accountId=chk.id, date=day, kind="transfer",
                            amount=-amount)  # fmt: skip
            s.add(o)
            s.flush()
            t.transferId, o.transferId = o.id, t.id
        if gone:
            t.mark_deleted(SYSTEM)
        s.flush()

    oct_ = lambda d: dt.date(2026, 10, d)  # noqa: E731
    txn(visa, dt.date(2026, 9, 20), "-300.00", category=dining.id)  # owed from September
    txn(visa, oct_(1), "40.00", paid=True)  # a payment on the month's first day
    txn(visa, oct_(10), "-100.00", category=dining.id)  # a purchase: owed, never a charge
    txn(visa, oct_(12), "10.00", category=dining.id)  # a refund: owed less, never a payment
    txn(visa, oct_(15), "-25.00", kind="fee")  # a fee, in no category
    txn(visa, oct_(18), "-7.00", category=fees)  # a charge in Fees and charges
    txn(visa, oct_(19), "0.50", category=fees)  # a fee given back: owed less, charges less
    txn(visa, oct_(25), "1.00", paid=True)  # a payment of exactly a dollar
    txn(visa, oct_(26), "60.00", paid=True, gone=True)  # deleted: nothing
    txn(visa, oct_(27), "-9.00", kind="fee", gone=True)  # deleted: nothing
    txn(visa, oct_(31), "-3.10", kind="interest")  # interest on the month's last day
    txn(visa, dt.date(2026, 11, 1), "200.00", paid=True)  # November's
    txn(visa, dt.date(2026, 11, 1), "-4.00", kind="interest")  # November's
    txn(chk, oct_(5), "-5.00", kind="fee")  # Checking's own fee: not the card's

    got = _card_month(s, visa, OCT1)
    # 300 + 100 - 10 + 25 + 7 - 0.50 + 3.10 owed, less 41 paid; 25 + 7 - 0.50 + 3.10 charged.
    assert got == {"owed": Decimal("383.60"), "paid": Decimal("41.00"),
                   "charges": Decimal("34.60")}  # fmt: skip
    # A card with nothing that month: what it owed before, nothing paid, no charges.
    txn(acct["Amex"], dt.date(2026, 9, 3), "-12.00", category=dining.id)
    got = _card_month(s, acct["Amex"], OCT1)
    assert got == {"owed": 12, "paid": 0, "charges": 0}
    assert all(type(v) is Decimal for v in got.values()), got
    # September's interest given back in October: October's charges are below nothing.
    txn(acct["Discover"], dt.date(2026, 9, 30), "-2.00", kind="interest")
    txn(acct["Discover"], oct_(4), "2.00", kind="interest")
    assert _card_month(s, acct["Discover"], OCT1)["charges"] == Decimal("-2.00")

"""Moves and leave-outs (requirements S7.11, S7.3.5)."""

import datetime as dt

import pytest
from conftest import make_user, sign_in
from edits import budget_accounts, change, drop, edit, make, remove, saved, share
from test_accounts import add, new_account
from test_budgets import month, plan, row, setup_budget
from test_reserves import landed, reserves_on
from test_save import made_at

from moolakata import clock
from moolakata.store.entities.accounts import Category

T0 = dt.datetime(2026, 10, 20, 15, 0, tzinfo=dt.UTC)


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


def moves_on(c, b):
    saved(edit(c, "Bdgt", f"/ui/api/budgets/{b['id']}", moves=True))


def move(c, b, **body):
    return make(c, "BdgMv", **{"budgetId": b["id"], **body})


def test_a_move_covers_one_category_from_another_for_a_month(server, frozen):
    c, acct, cat, b = setup_budget(server)
    food, fun, kids = cat["Food"], cat["Entertainment"], cat["Childcare"]
    lines = [
        {"categoryId": food, "amount": "300.00"},
        {"categoryId": fun, "amount": "200.00"},
        {"categoryId": kids, "amount": "100.00", "rollover": True},
    ]
    plan(c, b, "2026-09-01", lines)
    add(c, acct["id"], "-340.00", "2026-10-04", payee="Kroger", categoryId=cat["Food › Groceries"])
    r = move(c, b, month="2026-10-01", fromCategoryId=fun, toCategoryId=food, amount="40.00")
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "moves-off"
    moves_on(c, b)
    r = move(
        c,
        b,
        month="2026-10-01",
        fromCategoryId=fun,
        toCategoryId=food,
        amount="40.00",
        note="Lisa's dinner",
    )
    assert r.status_code == 200, r.text
    made = r.json()
    v = month(c, b, "2026-10")
    f, e = row(v, "Food"), row(v, "Entertainment")
    assert (f["planned"], f["moved"], f["state"]) == ("340.00", "40.00", "near")
    assert (e["planned"], e["moved"]) == ("160.00", "-40.00")
    assert [(m["fromLabel"], m["toLabel"], m["note"]) for m in v["moves"]] == [
        ("Entertainment", "Food", "Lisa's dinner")
    ]
    # A move in September carries on where the line rolls over.
    assert (
        move(
            c, b, month="2026-09-01", fromCategoryId=fun, toCategoryId=kids, amount="50"
        ).status_code
        == 200
    )
    assert row(month(c, b, "2026-10"), "Childcare")["carried"] == "150.00"
    # Deleting a move undoes it.
    saved(remove(c, "BdgMv", made))
    assert row(month(c, b, "2026-10"), "Food")["planned"] == "300.00"
    # To Budget is an envelope budget's alone.
    r = move(c, b, month="2026-10-01", toCategoryId=food, amount="10")
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "move-invalid"


def test_a_move_to_or_from_a_yearly_line_counts_in_its_year(server, frozen):
    """S7.11, S7.3.11: $40 moved from Entertainment ($100 a month) to Housing › Insurance
    ($1,200 a year) in October is in both: Insurance's planned is the year's plus the year's
    moves so far, in October and the months after it that year, and not the next year."""
    c, _, cat, b = setup_budget(server)
    fun, ins = cat["Entertainment"], cat["Housing › Insurance"]
    lines = [
        {"categoryId": fun, "amount": "100.00"},
        {"categoryId": ins, "amount": "1200.00", "cadence": "year"},
    ]
    plan(c, b, "2026-01-01", lines)
    moves_on(c, b)
    r = move(c, b, month="2026-10-01", fromCategoryId=fun, toCategoryId=ins, amount="40.00")
    assert r.status_code == 200, r.text
    v = month(c, b, "2026-10")
    assert (row(v, "Entertainment")["planned"], row(v, "Entertainment")["moved"]) == (
        "60.00",
        "-40.00",
    )
    i = row(v, "Housing › Insurance")
    assert (i["planned"], i["moved"], i["remaining"]) == ("1240.00", "40.00", "1240.00")
    assert row(month(c, b, "2026-09"), "Housing › Insurance")["planned"] == "1200.00"
    assert row(month(c, b, "2026-12"), "Housing › Insurance")["planned"] == "1240.00"
    assert row(month(c, b, "2027-01"), "Housing › Insurance")["planned"] == "1200.00"
    # The other way, the yearly line gives what it moves.
    r = move(c, b, month="2026-11-01", fromCategoryId=ins, toCategoryId=fun, amount="15.00")
    assert r.status_code == 200, r.text
    assert row(month(c, b, "2026-11"), "Housing › Insurance")["planned"] == "1225.00"


def test_a_transaction_left_out_of_one_budget(server, frozen):
    c, acct, cat, b = setup_budget(server)
    car = add(
        c, acct["id"], "-18000.00", "2026-10-02", payee="Honda", categoryId=cat["Transportation"]
    )
    add(
        c,
        acct["id"],
        "-40.00",
        "2026-10-03",
        payee="Shell",
        categoryId=cat["Transportation › Fuel"],
    )
    other = make(c, "Bdgt", name="Mine", accountIds=[acct["id"]]).json()
    found = {
        x["name"]: x for x in c.get(f"/ui/api/transactions/{car['id']}/budgets").json()["items"]
    }
    mine, theirs = found["Household"], found["Mine"]
    assert (mine["name"], mine["countsAs"], mine["leftOut"]) == (
        "Household",
        "Transportation",
        False,
    )
    txn = c.get(f"/ui/api/transactions/{car['id']}").json()
    txn = saved(change(c, "Txn", txn, leftOutOf={"add": [b["id"]], "remove": []}))
    assert txn["leftOutOf"] == [b["id"]]
    assert month(c, b, "2026-10")["spent"] == "40.00"
    assert month(c, other, "2026-10")["spent"] == "18040.00"
    saved(change(c, "Txn", txn, leftOutOf={"add": [], "remove": [b["id"]]}))
    assert month(c, b, "2026-10")["spent"] == "18040.00"
    assert theirs["name"] == "Mine"


def test_a_months_moves_are_listed_whole_in_the_order_made(server, frozen):
    """S7.11, S7.10.5: a month lists its own moves, never another month's, each whole: where
    it is from and to (no category for landed money), by whom, and whether it is landed money
    given; in the order they were made, whatever a browser's clock put in their ids."""
    c, acct, cat, b = setup_budget(server)
    savings = new_account(c, name="Ally", type="savings", mask="2222")
    reserves_on(c, b)
    assert budget_accounts(c, b, [acct["id"], savings["id"]]).status_code == 200
    food, fun, roof = cat["Food"], cat["Entertainment"], cat["Housing › Maintenance"]
    plan(c, b, "2026-09-01", [
        {"categoryId": food, "amount": "300.00"},
        {"categoryId": fun, "amount": "200.00"},
        {"categoryId": roof, "amount": "100.00", "target": "900.00", "heldInId": savings["id"]},
    ])  # fmt: skip
    moves_on(c, b)
    september = move(c, b, month="2026-09-01", fromCategoryId=food, toCategoryId=fun, amount="5")
    assert september.status_code == 200, september.text
    # Made first, from a browser whose clock runs an hour ahead: its id sorts after the next.
    first = made_at("BdgMv", T0 + dt.timedelta(hours=1))
    fields = {"budgetId": b["id"], "month": "2026-10-01", "fromCategoryId": fun,
              "toCategoryId": food, "amount": "40.00", "note": "Lisa's dinner"}  # fmt: skip
    r = c.post("/ui/api/save", json={"ops": [
        {"op": "create", "entity": "BdgMv", "id": first, "fields": fields}
    ]})  # fmt: skip
    assert r.status_code == 200, r.text
    clock.fix(T0 + dt.timedelta(minutes=1))
    interest = add(c, savings["id"], "4.00", "2026-10-02", payee="Interest", kind="interest")
    r = landed(c, b, interest, {roof: "4.00"})
    assert r.status_code == 200, r.text
    given = r.json()["saved"][0]["id"]
    assert given < first
    moves = month(c, b, "2026-10")["moves"]
    assert [m["id"] for m in moves] == [first, given]
    assert [{k: v for k, v in m.items() if k != "id"} for m in moves] == [
        {
            "fromCategoryId": fun,
            "fromLabel": "Entertainment",
            "toCategoryId": food,
            "toLabel": "Food",
            "amount": "40.00",
            "note": "Lisa's dinner",
            "byName": "Jane",
            "createdAt": "2026-10-20T15:00:00Z",
            "landed": False,
            "version": 1,
        },
        {
            "fromCategoryId": None,
            "fromLabel": "money landed",
            "toCategoryId": roof,
            "toLabel": "Housing › Maintenance",
            "amount": "4.00",
            "note": None,
            "byName": "Jane",
            "createdAt": "2026-10-20T15:01:00Z",
            "landed": True,
            "version": 1,
        },
    ]
    assert [m["id"] for m in month(c, b, "2026-09")["moves"]] == [september.json()["id"]]


def test_a_move_whose_category_is_gone_still_shows_in_its_month(server, frozen):
    """A category a move names can't be deleted (a merge moves the move onto the other), so no
    live move names one gone; made so directly, the month still answers and lists the move,
    its other side named."""
    c, _, cat, b = setup_budget(server)
    food, fun = cat["Food"], cat["Entertainment"]
    plan(c, b, "2026-10-01", [{"categoryId": food, "amount": "300.00"}])
    moves_on(c, b)
    r = move(c, b, month="2026-10-01", fromCategoryId=fun, toCategoryId=food, amount="40.00")
    assert r.status_code == 200, r.text
    with server.db.tx(unscoped="test: a category gone though a move names it") as s:
        s.get(Category, fun).mark_deleted(None)
    moves = month(c, b, "2026-10")["moves"]
    assert [(m["id"], m["fromCategoryId"], m["toLabel"]) for m in moves] == [
        (r.json()["id"], fun, "Food")
    ]


def test_a_move_is_its_makers_with_no_note_unless_given_and_in_activity_to_the_owner_too(
    server, frozen
):
    """S7.11, S10.8: John, writing Jane's budget, moves money with no note: the month lists it
    as his, with none, and it is an entry naming him and the budget, seen by Jane too, even once
    she has deleted the budget."""
    c, _, cat, b = setup_budget(server)
    make_user(server, "john")
    john = sign_in(server, "john")
    me = john.get("/ui/api/profile").json()
    assert share(c, "budget", b["id"], users={me["id"]: "write"}).status_code == 200
    moves_on(c, b)
    r = move(
        john, b, month="2026-10-01", fromCategoryId=cat["Entertainment"],
        toCategoryId=cat["Food"], amount="40.00",
    )  # fmt: skip
    assert r.status_code == 200, r.text
    (listed,) = month(c, b, "2026-10")["moves"]
    assert (listed["id"], listed["byName"], listed["note"]) == (r.json()["id"], "John", None)

    def moved(client):
        return [
            (x["actorId"], x["subjectKind"], x["subjectId"], x["text"])
            for x in client.get("/ui/api/activity").json()["items"]
            if x["kind"] == "budget.moved"
        ]

    text = f"{me['displayName']} moved money between categories in the budget Household"
    assert moved(john) == moved(c) == [(me["id"], "budget", b["id"], text)]
    assert drop(c, "Bdgt", f"/ui/api/budgets/{b['id']}").status_code == 200
    assert [x[2] for x in moved(c)] == [b["id"]]


def test_a_move_undone_is_its_undoers_and_in_activity_to_the_owner_too(server, frozen):
    """S7.11, S10.8: Jane moves money and John, writing her budget, deletes the move: the month
    lists it no more, its row says he deleted it (docs/schema.md §4), and it is an entry naming
    him and the budget, seen by Jane too, even once she has deleted the budget."""
    from moolakata.store.entities.budgets import BudgetMove

    c, _, cat, b = setup_budget(server)
    make_user(server, "john")
    john = sign_in(server, "john")
    me = john.get("/ui/api/profile").json()
    assert share(c, "budget", b["id"], users={me["id"]: "write"}).status_code == 200
    moves_on(c, b)
    made = move(
        c, b, month="2026-10-01", fromCategoryId=cat["Entertainment"],
        toCategoryId=cat["Food"], amount="40.00",
    ).json()  # fmt: skip
    r = remove(john, "BdgMv", made)
    assert r.status_code == 200, r.text
    assert month(c, b, "2026-10")["moves"] == []
    with server.db.read(unscoped="test") as s:
        assert s.get(BudgetMove, made["id"]).deletedById == me["id"]

    def undone(client):
        return [
            (x["actorId"], x["subjectKind"], x["subjectId"], x["text"])
            for x in client.get("/ui/api/activity").json()["items"]
            if x["kind"] == "budget.move-deleted"
        ]

    text = f"{me['displayName']} deleted a move in the budget Household"
    assert undone(john) == undone(c) == [(me["id"], "budget", b["id"], text)]
    assert drop(c, "Bdgt", f"/ui/api/budgets/{b['id']}").status_code == 200
    assert [x[2] for x in undone(c)] == [b["id"]]


@pytest.mark.xfail(
    strict=True, reason="mutation bug: a move hides who made it once they are inactive"
)
def test_a_move_names_its_maker_once_they_are_inactive(server, frozen):
    """R3.14, S7.11: John, writing Jane's budget, moves money, then is made inactive: the month
    still lists the move as his, as a record keeps the people it refers to (See GH #741)."""
    from moolakata.store.entities.users import User

    c, _, cat, b = setup_budget(server)
    make_user(server, "john")
    john = sign_in(server, "john")
    john_id = john.get("/ui/api/session").json()["user"]["id"]
    share(c, "budget", b["id"], users={john_id: "write"})
    moves_on(c, b)
    r = move(
        john, b, month="2026-10-01", fromCategoryId=cat["Entertainment"],
        toCategoryId=cat["Food"], amount="40.00",
    )  # fmt: skip
    assert r.status_code == 200, r.text
    with server.db.tx(unscoped="test") as s:
        s.get(User, john_id).active = False
    (listed,) = month(c, b, "2026-10")["moves"]
    assert (listed["id"], listed["byName"]) == (r.json()["id"], "John")


def test_landed_money_given_is_its_givers_and_in_activity_to_the_owner_too(server, frozen):
    """S7.10.5, S10.8: John, writing Jane's budget and reading the savings its reserve is held
    in, gives what landed there: the month lists the move as his, and it is an entry naming
    him and the budget, seen by Jane too, even once she has deleted the budget."""
    c, acct, cat, b = setup_budget(server)
    savings = new_account(c, name="Ally", type="savings", mask="2222")
    reserves_on(c, b)
    assert budget_accounts(c, b, [acct["id"], savings["id"]]).status_code == 200
    roof = cat["Housing › Maintenance"]
    plan(c, b, "2026-10-01", [
        {"categoryId": roof, "amount": "100.00", "target": "900.00", "heldInId": savings["id"]},
    ])  # fmt: skip
    make_user(server, "john")
    john = sign_in(server, "john")
    me = john.get("/ui/api/profile").json()
    assert share(c, "budget", b["id"], users={me["id"]: "write"}).status_code == 200
    assert share(c, "account", savings["id"], users={me["id"]: "read"}).status_code == 200
    interest = add(c, savings["id"], "4.00", "2026-10-02", payee="Interest", kind="interest")
    r = landed(john, b, interest, {roof: "4.00"})
    assert r.status_code == 200, r.text
    (listed,) = month(c, b, "2026-10")["moves"]
    assert (listed["id"], listed["byName"], listed["landed"]) == (
        r.json()["saved"][0]["id"],
        "John",
        True,
    )

    def given(client):
        return [
            (x["actorId"], x["subjectKind"], x["subjectId"], x["text"])
            for x in client.get("/ui/api/activity").json()["items"]
            if x["kind"] == "budget.landed"
        ]

    text = f"{me['displayName']} said where money landed in the budget Household's savings goes"
    assert given(john) == given(c) == [(me["id"], "budget", b["id"], text)]
    assert drop(c, "Bdgt", f"/ui/api/budgets/{b['id']}").status_code == 200
    assert [x[2] for x in given(c)] == [b["id"]]

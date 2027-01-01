"""A budget's plan edited through a dialog's draft (requirements S7.1.2, S12.15, S13.8.11): the
lines read as stored, and saved from a month on, earlier months keeping theirs."""

import datetime as dt

import pytest
from edits import edit, make, saved
from sqlalchemy import select
from test_accounts import add
from test_budgets import month, plan, row, save_plan, setup_budget
from test_reserves import reserves_on
from test_save import made_at

from moolakata import clock
from moolakata.store.entities.budgets import BudgetLine

T0 = dt.datetime(2026, 12, 20, 15, 0, tzinfo=dt.UTC)


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


def lines(c, b, m):
    r = c.get(f"/ui/api/budgets/{b['id']}/plan", params={"month": m})
    assert r.status_code == 200, r.text
    return {x["categoryId"]: x for x in r.json()["lines"]}


def save(c, ops, confirm=()):
    return c.post("/ui/api/save", json={"ops": ops, "confirmation": list(confirm)})


def update(line, **fields):
    return {"op": "update", "entity": "BdgLn", "id": line["id"], "version": line["version"],
            "fields": fields}  # fmt: skip


def test_the_plan_is_read_as_stored_not_as_the_months_figures(server, frozen):
    """A move and a carried remainder change the month's figures, never the plan."""
    c, acct, cat, b = setup_budget(server)
    dining, fun = cat["Food › Dining out"], cat["Entertainment"]
    plan(c, b, "2026-11-01", [{"categoryId": dining, "amount": "300.00", "rollover": True},
                              {"categoryId": fun, "amount": "200.00"}])  # fmt: skip
    add(c, acct["id"], "-100.00", "2026-11-05", payee="Bistro", categoryId=dining)
    saved(edit(c, "Bdgt", f"/ui/api/budgets/{b['id']}", moves=True))
    r = make(
        c,
        "BdgMv",
        budgetId=b["id"],
        month="2026-12-01",
        fromCategoryId=fun,
        toCategoryId=dining,
        amount="40.00",
    )
    assert r.status_code == 200, r.text
    figures = row(month(c, b, "2026-12"), "Food › Dining out")
    assert figures["planned"] != "300.00", "the month's figures carry and move"
    got = lines(c, b, "2026-12")
    assert got[dining]["amount"] == "300.00" and got[dining]["fromMonth"] == "2026-11-01"
    assert got[fun]["amount"] == "200.00"


def test_a_line_changed_from_a_later_month_keeps_the_earlier_months(server, frozen):
    c, _, cat, b = setup_budget(server)
    dining = cat["Food › Dining out"]
    plan(c, b, "2026-10-01", [{"categoryId": dining, "amount": "300.00"}])
    line = lines(c, b, "2026-12")[dining]
    r = save(c, [update(line, amount="350.00", fromMonth="2026-12-01")])
    assert r.status_code == 200, r.text
    assert lines(c, b, "2026-11")[dining]["amount"] == "300.00"
    dec = lines(c, b, "2026-12")[dining]
    assert dec["amount"] == "350.00" and dec["fromMonth"] == "2026-12-01"
    # Changed again in its own month: in place.
    r = save(c, [update(dec, amount="360.00", fromMonth="2026-12-01")])
    assert r.status_code == 200, r.text
    again = lines(c, b, "2026-12")[dining]
    assert again["id"] == dec["id"] and again["amount"] == "360.00"
    # Set to nothing: in the plan still, putting nothing in (S7.1.2).
    r = save(c, [update(again, amount="0.00", fromMonth="2027-01-01")])
    assert r.status_code == 200, r.text
    assert lines(c, b, "2027-01")[dining]["amount"] == "0.00"
    # Taken out: out of the plan from then.
    zero = lines(c, b, "2027-01")[dining]
    r = save(c, [update(zero, out=True, fromMonth="2027-02-01")])
    assert r.status_code == 200, r.text
    assert dining not in lines(c, b, "2027-02") and dining in lines(c, b, "2027-01")


def test_a_line_changed_from_a_month_planned_meanwhile_is_stale(server, frozen):
    """A dialog read the line in force; another change planned the category from a later
    month since. Changing the line read from that month would overwrite it unseen: 412."""
    c, _, cat, b = setup_budget(server)
    dining = cat["Food › Dining out"]
    plan(c, b, "2026-10-01", [{"categoryId": dining, "amount": "300.00"}])
    read = lines(c, b, "2026-12")[dining]
    r = save(c, [update(read, amount="333.00", fromMonth="2026-12-01")])
    assert r.status_code == 200, r.text
    r = save(c, [update(read, amount="150.00", fromMonth="2026-12-01")])
    assert r.status_code == 412, r.text
    assert r.json()["current"][0]["current"]["amount"] == "333.00"
    assert lines(c, b, "2026-12")[dining]["amount"] == "333.00"


def test_a_yearly_line_saved_unchanged_but_its_month_stays_yearly(server, frozen):
    """In an envelope budget, a yearly line is a year's amount, not a twelfth."""
    c, acct, cat, _ = setup_budget(server)
    r = make(c, "Bdgt", name="Envelopes", method="envelope", accountIds=[acct["id"]])
    b = r.json()
    fun = cat["Entertainment"]
    plan(c, b, "2026-12-01", [{"categoryId": fun, "amount": "1200.00", "cadence": "year"}])
    line = lines(c, b, "2026-12")[fun]
    assert (line["amount"], line["cadence"]) == ("1200.00", "year")
    r = save(c, [update(line, rollover=False, fromMonth="2026-12-01")])
    assert r.status_code == 200, r.text
    assert lines(c, b, "2026-12")[fun]["amount"] == "1200.00"


def test_a_new_line_and_one_twice(server, frozen):
    c, _, cat, b = setup_budget(server)
    dining = cat["Food › Dining out"]
    new = made_at("BdgLn", clock.now())
    fields = {"budgetId": b["id"], "categoryId": dining, "fromMonth": "2026-12-01",
              "amount": "250.00"}  # fmt: skip
    r = save(c, [{"op": "create", "entity": "BdgLn", "id": new, "fields": fields}])
    assert r.status_code == 200, r.text
    assert lines(c, b, "2026-12")[dining]["id"] == new
    other = made_at("BdgLn", clock.now())
    r = save(c, [{"op": "create", "entity": "BdgLn", "id": other, "fields": fields}])
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "category-twice"
    r = save(c, [{"op": "delete", "entity": "BdgLn", "id": new, "version": 1}])
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "plan-line-delete-refused"


def test_a_reserve_that_stops_while_it_holds_money_is_asked_by_name(server, frozen):
    c, _, cat, b = setup_budget(server)
    repair = cat["Transportation › Car maintenance"]
    reserves_on(c, b)
    plan(c, b, "2026-10-01", [{"categoryId": repair, "amount": "100", "target": "500"}])
    line = lines(c, b, "2026-12")[repair]
    ops = [update(line, target=None, fromMonth="2026-12-01")]
    r = save(c, ops)
    assert r.status_code == 409 and r.json()["code"] == "confirmation-needed"
    (ask,) = r.json()["confirm"]
    assert ask["code"] == "question.reserve-ended" and ask["recordId"] == line["id"]
    assert ask["values"]["held"] == "200.00"
    answer = {"recordId": line["id"], "code": ask["code"], "answer": "answer.change-it"}
    r = save(c, ops, confirm=[answer])
    assert r.status_code == 200, r.text
    assert row(month(c, b, "2026-12"), "Transportation › Car maintenance")["target"] is None


def test_a_line_checked_as_the_plans_own_route_checks_it(server, frozen):
    c, _, cat, b = setup_budget(server)
    dining = cat["Food › Dining out"]
    plan(c, b, "2026-12-01", [{"categoryId": dining, "amount": "300.00"}])
    line = lines(c, b, "2026-12")[dining]
    r = save(c, [update(line, amount="-5.00", target="100.00", fromMonth="2026-12-01")])
    assert r.status_code == 422
    got = {(e["id"], e["field"], e["code"]) for e in r.json()["errors"]}
    assert (line["id"], "amount", "amount-negative") in got
    assert (line["id"], "target", "field-not-of-kind") in got
    r = save(c, [update(line, amount="1.00", fromMonth="2026-11-01")])
    assert r.json()["errors"][0]["code"] == "from-month-before-line"


def test_a_plan_line_is_read_with_every_field_as_stored(server, frozen):
    """S7.1.2, S12.15.1: a plan dialog's draft starts from each line as it was saved, its
    projection and the account a reserve is held in among its fields."""
    c, acct, cat, b = setup_budget(server)
    reserves_on(c, b)
    nest = make(
        c,
        "Prjct",
        name="Nest egg",
        goal="savings",
        builtOn={"kind": "accounts", "ids": [acct["id"]]},
        inputs={"target": 150000, "date": "2030-01-01", "monthly": 650, "fees": 0.1},
    ).json()["id"]
    invest, repair = cat["Savings › Investing"], cat["Transportation › Car maintenance"]
    plan(c, b, "2026-12-01", [
        {"categoryId": invest, "amount": "500.00", "rollover": True, "overspend": "next",
         "projectionId": nest},
        {"categoryId": repair, "amount": "100.00", "target": "600.00", "heldInId": acct["id"]},
    ])  # fmt: skip
    got = lines(c, b, "2026-12")
    same = {"version": 1, "budgetId": b["id"], "fromMonth": "2026-12-01", "cadence": "month",
            "rollover": True}  # fmt: skip
    assert {k: v for k, v in got[invest].items() if k != "id"} == same | {
        "categoryId": invest,
        "amount": "500.00",
        "overspend": "next",
        "projectionId": nest,
        "target": None,
        "heldInId": None,
    }
    assert {k: v for k, v in got[repair].items() if k != "id"} == same | {
        "categoryId": repair,
        "amount": "100.00",
        "overspend": "carry",
        "projectionId": None,
        "target": "600.00",
        "heldInId": acct["id"],
    }


def test_only_a_reserve_is_held_in_an_account(server, frozen):
    """S7.10.4, R3.11: a line with no target is no reserve, so an account sent with it is
    refused at it, never taken and dropped."""
    c, acct, cat, b = setup_budget(server)
    reserves_on(c, b)
    dining = cat["Food › Dining out"]
    r = save_plan(c, b, "2026-12-01", [{"categoryId": dining, "amount": "300.00",
                                        "heldInId": acct["id"]}])  # fmt: skip
    assert r.status_code == 422, r.text
    assert [e["code"] for e in r.json()["errors"]] == ["field-not-of-kind"]


def test_a_taking_out_gives_way_to_a_line_planned_from_its_month_deleted_by_its_saver(
    server, frozen
):
    """S7.1.2: a category taken out from a month and planned again from that same month: the
    new line holds then, and the taking out is deleted by the one who saved it (schema.md §4:
    who deleted a record, none only when the server did)."""
    c, _, cat, b = setup_budget(server)
    jane = c.get("/ui/api/session").json()["user"]["id"]
    dining = cat["Food › Dining out"]
    plan(c, b, "2026-10-01", [{"categoryId": dining, "amount": "300.00"}])
    r = save(c, [update(lines(c, b, "2026-12")[dining], out=True, fromMonth="2027-01-01")])
    assert r.status_code == 200, r.text
    assert dining not in lines(c, b, "2027-01")
    new = made_at("BdgLn", clock.now())
    fields = {"budgetId": b["id"], "categoryId": dining, "fromMonth": "2027-01-01",
              "amount": "250.00"}  # fmt: skip
    r = save(c, [{"op": "create", "entity": "BdgLn", "id": new, "fields": fields}])
    assert r.status_code == 200, r.text
    assert lines(c, b, "2027-01")[dining]["id"] == new
    with server.db.read(unscoped="test: the lines from a month, deleted too") as s:
        got = s.scalars(
            select(BudgetLine).where(
                BudgetLine.categoryId == dining, BudgetLine.fromMonth == dt.date(2027, 1, 1)
            )
        ).all()
        assert sorted((x.id == new, x.out, x.deleted, x.deletedById) for x in got) == [
            (False, True, True, jane),
            (True, False, False, None),
        ]


def test_a_reserves_account_is_named_in_what_a_save_answers_and_a_stale_lines_current(
    server, frozen
):
    """S7.10.4, S13.8.6: a reserve held in one of its budget's accounts names that account to
    the one saving it: in the line the save answers with, and in the line a stale change is
    shown as it now is."""
    c, acct, cat, b = setup_budget(server)
    reserves_on(c, b)
    repair = cat["Transportation › Car maintenance"]
    fields = {"budgetId": b["id"], "categoryId": repair, "fromMonth": "2026-10-01",
              "amount": "100.00", "target": "600.00", "heldInId": acct["id"]}  # fmt: skip
    r = save(c, [{"op": "create", "entity": "BdgLn", "id": made_at("BdgLn", clock.now()),
                  "fields": fields}])  # fmt: skip
    assert r.status_code == 200, r.text
    assert r.json()["saved"][0]["record"]["heldInId"] == acct["id"]
    read = lines(c, b, "2026-12")[repair]
    assert save(c, [update(read, amount="120.00", fromMonth="2026-12-01")]).status_code == 200
    r = save(c, [update(read, amount="150.00", fromMonth="2026-12-01")])
    assert r.status_code == 412, r.text
    now = r.json()["current"][0]["current"]
    assert (now["amount"], now["heldInId"]) == ("120.00", acct["id"])

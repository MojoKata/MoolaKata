"""The active budget and scenarios (requirements S7.12, S12.2.1)."""

import datetime as dt

import pytest
from conftest import make_user, sign_in
from edits import change, drop, saved
from test_accounts import add
from test_budgets import month, plan, row, setup_budget

from moolakata import clock

T0 = dt.datetime(2026, 10, 20, 15, 0, tzinfo=dt.UTC)


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


def test_one_active_budget_and_scenarios_beside_it(server, frozen):
    c, acct, cat, b = setup_budget(server)
    assert b["active"]  # a user's first budget
    food = cat["Food"]
    plan(c, b, "2026-10-01", [{"categoryId": food, "amount": "300.00"}])
    add(c, acct["id"], "-120.00", "2026-10-04", payee="Kroger", categoryId=cat["Food › Groceries"])
    r = c.post(
        f"/ui/api/budgets/{b['id']}/copy",
        json={"name": "Household, envelope", "method": "envelope"},
    )
    assert r.status_code == 201, r.text
    copy = r.json()
    assert (copy["method"], copy["moves"], copy["active"], copy["accountIds"]) == (
        "envelope",
        True,
        False,
        [acct["id"]],
    )
    assert row(month(c, copy, "2026-10"), "Food")["planned"] == "300.00"
    # Compare, side by side.
    r = c.get(
        f"/ui/api/budgets/{b['id']}/compare", params={"other": copy["id"], "month": "2026-10"}
    )
    assert r.status_code == 200, r.text
    (f,) = r.json()["items"] if "items" in r.json() else r.json()["rows"]
    assert (f["available"], f["spent"], f["otherAvailable"]) == ("300.00", "120.00", "300.00")
    # The Dashboard follows the active budget; Make active swaps them, rewriting nothing.
    assert c.get("/ui/api/dashboard").json()["budget"]["name"] == "Household"
    me = c.get("/ui/api/profile").json()
    r = change(c, "User", me, activeBudgetId=None)
    assert r.json()["errors"][0]["code"] == "budget-required"
    assert saved(change(c, "User", me, activeBudgetId=copy["id"]))["activeBudgetId"] == copy["id"]
    assert c.get("/ui/api/dashboard").json()["budget"]["name"] == "Household, envelope"
    listed = {x["name"]: x["active"] for x in c.get("/ui/api/budgets").json()["items"]}
    assert listed == {"Household": False, "Household, envelope": True}
    assert row(month(c, b, "2026-10"), "Food")["planned"] == "300.00"
    # Active is each user's own choice; deleting it leaves none active.
    saved(drop(c, "Bdgt", f"/ui/api/budgets/{copy['id']}"))
    assert c.get("/ui/api/dashboard").json()["budget"] is None
    make_user(server, "john")
    john = sign_in(server, "john")
    assert john.get("/ui/api/dashboard").json()["budget"] is None


def test_compare_gives_each_reserves_balance_at_the_ranges_end(server, frozen):
    """S7.12.3: Compare shows the reserves' balances, each budget's own, at the end of the
    month or range; a line that is no reserve has none."""
    from test_reserves import put_plan, reserves_on

    c, _, cat, b = setup_budget(server)
    reserves_on(c, b)
    roof, food = cat["Housing › Maintenance"], cat["Food"]
    lines = [
        {"categoryId": roof, "amount": "150", "target": "900", "heldInId": None},
        {"categoryId": food, "amount": "300"},
    ]
    assert put_plan(c, b, "2026-09-01", lines).status_code == 200
    r = c.post(f"/ui/api/budgets/{b['id']}/copy", json={"name": "Lean", "method": "envelope"})
    assert r.status_code == 201, r.text
    lean = r.json()
    params = {"other": lean["id"], "month": "2026-10"}
    path = f"/ui/api/budgets/{b['id']}/compare"
    got = {x["label"]: x for x in c.get(path, params=params).json()["rows"]}
    two = (got["Housing › Maintenance"]["balance"], got["Housing › Maintenance"]["otherBalance"])
    assert two == ("300.00", "150.00")  # the copy, made in October, put in once
    assert (got["Food"]["balance"], got["Food"]["otherBalance"]) == (None, None)
    year = c.get(path, params={**params, "span": "year"}).json()["rows"]
    assert {x["label"]: x["balance"] for x in year}["Housing › Maintenance"] == "300.00"
    v = c.get(path, params=params).json()
    assert v["toBudget"] is None and v["otherToBudget"] is not None

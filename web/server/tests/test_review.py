"""The month's review, the kept month figures and the cash before payday (requirements S7.14,
S7.3.10, S7.6.1)."""

import datetime as dt

import pytest
from conftest import make_user, sign_in
from edits import budget_accounts, change, make, saved, share
from kept_words import told
from test_accounts import add, new_account
from test_budgets import cats, plan, setup_budget

from moolakata import alerts, clock

T0 = dt.datetime(2026, 10, 20, 15, 0, tzinfo=dt.UTC)


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


def test_a_reviewed_month_is_flagged_when_it_changes(server, frozen):
    c, acct, cat, b = setup_budget(server)
    plan(c, b, "2026-09-01", [{"categoryId": cat["Food"], "amount": "300.00"}])
    add(c, acct["id"], "-340.00", "2026-09-10", payee="Kroger", categoryId=cat["Food › Groceries"])
    add(c, acct["id"], "-12.00", "2026-09-11", payee="Mystery")
    r = c.get(f"/ui/api/budgets/{b['id']}/review")
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["month"] == "2026-09-01" and v["reviewed"] is None
    assert [(x["label"], x["over"]) for x in v["overspent"]] == [("Food", "40.00")]
    assert v["uncategorized"] == 1
    r = c.post(f"/ui/api/budgets/{b['id']}/review", json={"month": "2026-09-01"})
    assert r.status_code == 200, r.text
    assert r.json()["reviewed"]["changes"] == []
    # A late transaction lands in September: the month is flagged, with what changed.
    add(c, acct["id"], "-20.00", "2026-09-28", payee="Kroger", categoryId=cat["Food › Groceries"])
    changed = c.get(f"/ui/api/budgets/{b['id']}/review", params={"month": "2026-09"}).json()
    assert changed["reviewed"]["changes"] == [
        "Food: spent 340.00 then, 360.00 now",
        "Spent: 340.00 then, 360.00 now",
    ]
    # October's review lists September among the months before.
    oct_ = c.get(f"/ui/api/budgets/{b['id']}/review", params={"month": "2026-10"}).json()
    assert [(h["month"], bool(h["changes"])) for h in oct_["history"]] == [("2026-09-01", True)]


def test_a_changed_review_names_every_total_that_changed(server, frozen):
    """S7.14: what changed lists each changed total, beside a changed row, not just the first."""
    c, acct, cat, b = setup_budget(server)
    plan(c, b, "2026-09-01", [{"categoryId": cat["Food"], "amount": "300.00"}])
    add(c, acct["id"], "-100.00", "2026-09-10", payee="Kroger", categoryId=cat["Food"])
    assert c.post(f"/ui/api/budgets/{b['id']}/review", json={"month": "2026-09-01"}).is_success

    def changes():
        v = c.get(f"/ui/api/budgets/{b['id']}/review", params={"month": "2026-09"}).json()
        return v["reviewed"]["changes"]

    add(c, acct["id"], "3000.00", "2026-09-28", payee="Acme Payroll", categoryId=cat["Income"])
    assert changes() == ["Income: 0.00 then, 3000.00 now"]
    add(c, acct["id"], "-20.00", "2026-09-29", payee="Kroger", categoryId=cat["Food"])
    assert changes() == [
        "Food: spent 100.00 then, 120.00 now",
        "Spent: 100.00 then, 120.00 now",
        "Income: 0.00 then, 3000.00 now",
    ]


def test_a_changed_review_names_what_was_saved_and_to_budget(server, frozen):
    """S7.14, S7.13.1: an envelope budget's review keeps what was saved and its To Budget too,
    and names each once it changes."""
    c, _ = _user(server, "jane")
    acct = new_account(c)
    cat = cats(c)
    b = make(c, "Bdgt", name="Envelopes", method="envelope", accountIds=[acct["id"]]).json()
    add(c, acct["id"], "3000.00", "2026-10-01", payee="Payroll", categoryId=cat["Income › Salary"])
    plan(c, b, "2026-10-01", [{"categoryId": cat["Food"], "amount": "500.00"}])
    assert c.post(f"/ui/api/budgets/{b['id']}/review", json={"month": "2026-10-01"}).is_success
    add(c, acct["id"], "-100.00", "2026-10-05", categoryId=cat["Savings › Emergency fund"])
    add(c, acct["id"], "200.00", "2026-10-06", payee="Bonus", categoryId=cat["Income › Salary"])
    v = c.get(f"/ui/api/budgets/{b['id']}/review", params={"month": "2026-10"}).json()
    assert v["reviewed"]["changes"] == [
        "Income: 3000.00 then, 3200.00 now",
        "Saved: 0.00 then, 100.00 now",
        "To Budget: 2500.00 then, 2600.00 now",
    ]


def test_a_changed_review_names_spending_outside_the_plan_and_money_moved(server, frozen):
    """S7.14: what changed names each category whose spending outside the plan changed, then
    and now (one planned since spent nothing outside it now), never one unchanged, and what
    left or entered the budget to sort, by count and total, then and now."""
    c, acct, cat, b = setup_budget(server)
    brokerage = new_account(c, name="Brokerage", type="brokerage", mask="3333")
    plan(c, b, "2026-09-01", [{"categoryId": cat["Food"], "amount": "300.00"}])
    add(c, acct["id"], "-50.00", "2026-09-05", payee="Cinema", categoryId=cat["Entertainment"])
    add(c, acct["id"], "-30.00", "2026-09-06", payee="Airline", categoryId=cat["Travel"])
    add(c, acct["id"], "-40.00", "2026-09-07", payee="Florist", categoryId=cat["Gifts"])
    add(c, acct["id"], "-500.00", "2026-09-08", payee="To Fidelity")
    add(c, brokerage["id"], "500.00", "2026-09-08", payee="From checking", kind="deposit")
    assert c.post(f"/ui/api/budgets/{b['id']}/review", json={"month": "2026-09-01"}).is_success
    add(c, acct["id"], "-20.00", "2026-09-15", payee="Cinema", categoryId=cat["Entertainment"])
    add(c, acct["id"], "-75.00", "2026-09-16", payee="To Fidelity")
    add(c, brokerage["id"], "75.00", "2026-09-16", payee="From checking", kind="deposit")
    plan(
        c,
        b,
        "2026-09-01",
        [
            {"categoryId": cat["Food"], "amount": "300.00"},
            {"categoryId": cat["Gifts"], "amount": "100.00"},
        ],
    )
    v = c.get(f"/ui/api/budgets/{b['id']}/review", params={"month": "2026-09"}).json()
    # Rows and categories outside the plan are listed in their ids' order, which no one sees.
    assert sorted(v["reviewed"]["changes"]) == [
        "Entertainment: spent 50.00 then, 70.00 now, outside the plan",
        "Gifts: planned since",
        "Gifts: spent 40.00 then, 0.00 now, outside the plan",
        "Left or entered the budget: 1 (-500.00) then, 2 (-575.00) now",
        "Spent: 120.00 then, 140.00 now",
    ]


def test_a_review_is_of_its_own_budget_and_month(server, frozen):
    """S7.14: each reviewed month is compared with the figures kept for it, and a month marked
    reviewed in one budget isn't in another that counts the same account."""
    c, acct, cat, b = setup_budget(server)
    other = make(c, "Bdgt", name="Holiday", accountIds=[acct["id"]]).json()
    add(c, acct["id"], "-100.00", "2026-08-10", payee="Kroger", categoryId=cat["Food"])
    add(c, acct["id"], "-40.00", "2026-09-10", payee="Kroger", categoryId=cat["Food"])
    for m in ("2026-08-01", "2026-09-01"):
        assert c.post(f"/ui/api/budgets/{b['id']}/review", json={"month": m}).is_success

    def reviewed(budget, m):
        v = c.get(f"/ui/api/budgets/{budget['id']}/review", params={"month": m}).json()
        return v["reviewed"]

    assert reviewed(b, "2026-08")["changes"] == [] and reviewed(b, "2026-09")["changes"] == []
    assert reviewed(other, "2026-09") is None


def test_a_review_names_its_reviewer_once_they_are_inactive(server, frozen):
    """R3.14, S7.14: John marks Jane's September reviewed, then is made inactive: the review
    still names him, as a record keeps the people it refers to (See GH #741)."""
    from moolakata.store.entities.users import User

    c, _, _, b = setup_budget(server)
    john, john_id = _user(server, "john")
    share(c, "budget", b["id"], users={john_id: "write"})
    assert john.post(f"/ui/api/budgets/{b['id']}/review", json={"month": "2026-09-01"}).is_success
    with server.db.tx(unscoped="test") as s:
        s.get(User, john_id).active = False
    v = c.get(f"/ui/api/budgets/{b['id']}/review", params={"month": "2026-09"}).json()
    assert v["reviewed"]["byName"] == "John"


def _user(server, name):
    make_user(server, name)
    c = sign_in(server, name)
    return c, c.get("/ui/api/session").json()["user"]["id"]


def test_a_review_compares_each_viewer_with_their_own_figures(server, frozen):
    """S7.14, S7.1.1: Carol's card is shared with Jane, not with John. Jane marks September
    reviewed: John's flag never reads the card's spending, and each one's clears on its own;
    one who reads the budget after the review sees who reviewed it, with nothing changed."""
    c, acct, cat, b = setup_budget(server)
    carol, _ = _user(server, "carol")
    jane_id = c.get("/ui/api/session").json()["user"]["id"]
    card = new_account(carol, name="Carol Visa", type="credit-card", mask="1111")
    share(carol, "account", card["id"], users={jane_id: "read"})
    assert budget_accounts(c, b, [acct["id"], card["id"]]).status_code == 200
    plan(c, b, "2026-09-01", [{"categoryId": cat["Food"], "amount": "300.00"}])
    add(c, acct["id"], "-100.00", "2026-09-10", payee="Kroger", categoryId=cat["Food"])
    add(carol, card["id"], "-457.30", "2026-09-12", payee="Bistro", categoryId=cat["Food"])
    john, john_id = _user(server, "john")
    share(c, "budget", b["id"], users={john_id: "write"})
    share(c, "account", acct["id"], users={john_id: "read"})

    def changes(who):
        v = who.get(f"/ui/api/budgets/{b['id']}/review", params={"month": "2026-09"}).json()
        return v["reviewed"]["changes"]

    assert c.post(f"/ui/api/budgets/{b['id']}/review", json={"month": "2026-09-01"}).is_success
    assert changes(c) == [] and changes(john) == []
    assert john.post(f"/ui/api/budgets/{b['id']}/review", json={"month": "2026-09-01"}).is_success
    assert changes(c) == [] and changes(john) == []
    # A late charge on the card changes Jane's September, not John's.
    add(carol, card["id"], "-20.00", "2026-09-28", payee="Bistro", categoryId=cat["Food"])
    assert changes(c)[0] == "Food: spent 557.30 then, 577.30 now"
    assert changes(john) == []

    # October's review lists September among the months before, each in its reader's own
    # figures too.
    def history(who):
        v = who.get(f"/ui/api/budgets/{b['id']}/review", params={"month": "2026-10"}).json()
        return [(h["month"], h["changes"][:1]) for h in v["history"]]

    assert history(c) == [("2026-09-01", ["Food: spent 557.30 then, 577.30 now"])]
    assert history(john) == [("2026-09-01", [])]
    # One at Checking changes both, each read in their own figures.
    add(c, acct["id"], "-5.00", "2026-09-29", payee="Kroger", categoryId=cat["Food"])
    assert changes(c)[0] == "Food: spent 557.30 then, 582.30 now"
    assert changes(john)[0] == "Food: spent 100.00 then, 105.00 now"
    # Someone the budget is shared with afterwards sees who reviewed it, and no change list.
    amy, amy_id = _user(server, "amy")
    share(c, "budget", b["id"], users={john_id: "write", amy_id: "read"})
    v = amy.get(f"/ui/api/budgets/{b['id']}/review", params={"month": "2026-09"}).json()
    assert v["reviewed"]["byName"] and v["reviewed"]["changes"] == []


# Checking's cash-short alert, by its title's code and values (S7.6.1).
CHECKING_SHORT = ("alert-cash-short-title", {"account": "Checking", "day": "25th"})


def test_cash_before_payday(server, frozen):
    c, acct, _, _ = setup_budget(server)
    for m in (7, 8, 9, 10):
        add(c, acct["id"], "2000.00", f"2026-{m:02d}-01", payee="Acme Payroll")
    for m in (7, 8, 9):
        add(c, acct["id"], "-1000.00", f"2026-{m:02d}-25", payee="Oak Street Apts")
    add(c, acct["id"], "-4900.00", "2026-10-05", payee="Car repair")
    opened = alerts.evaluate(server)
    (a,) = [x for x in opened if x.kind == "cash-short"]
    assert (told(alerts.title_of(a)), told(alerts.about_of(a))) == (
        ("alert-cash-short-title", {"account": "Checking", "day": "25th"}),
        ("alert-cash-short-about", {"paid": "yes", "horizon": "Nov 1"}),
    )


def test_cash_before_payday_expects_a_quarterly_payment_on_its_day(server, frozen):
    """S7.6.1, S7.5.1: a quarterly premium due on the 25th, before November's pay, dips the
    account though no monthly payment does."""
    c, acct, _, _ = setup_budget(server)
    for m in (7, 8, 9, 10):
        add(c, acct["id"], "2000.00", f"2026-{m:02d}-01", payee="Acme Payroll")
    for m in (1, 4, 7):
        add(c, acct["id"], "-1500.00", f"2026-{m:02d}-25", payee="State Farm")
    add(c, acct["id"], "-2500.00", "2026-10-05", payee="Car repair")
    (a,) = [x for x in alerts.evaluate(server) if x.kind == "cash-short"]
    assert (told(alerts.title_of(a)), told(alerts.about_of(a))) == (
        ("alert-cash-short-title", {"account": "Checking", "day": "25th"}),
        ("alert-cash-short-about", {"paid": "yes", "horizon": "Nov 1"}),
    )


def test_cash_before_payday_goes_to_each_who_follows_the_budget(server, frozen):
    """S7.6: a household budget active for Jane and for John raises the alert to each."""
    c, acct, _, b = setup_budget(server)
    john, john_id = _user(server, "john")
    share(c, "budget", b["id"], users={john_id: "write"})
    share(c, "account", acct["id"], users={john_id: "read"})
    assert saved(change(john, "User", john.get("/ui/api/profile").json(), activeBudgetId=b["id"]))
    for m in (7, 8, 9, 10):
        add(c, acct["id"], "2000.00", f"2026-{m:02d}-01", payee="Acme Payroll")
    for m in (7, 8, 9):
        add(c, acct["id"], "-1000.00", f"2026-{m:02d}-25", payee="Oak Street Apts")
    add(c, acct["id"], "-4900.00", "2026-10-05", payee="Car repair")
    alerts.evaluate(server)
    for who in (c, john):
        (a,) = [x for x in who.get("/ui/api/alerts").json()["open"] if x["kind"] == "cash-short"]
        assert told(a["title"]) == CHECKING_SHORT


def test_cash_before_payday_names_the_account_to_a_follower_not_shared_it(server, frozen):
    """S7.1.1, S7.6.1, S10.3.4: John follows Jane's budget but doesn't read her Checking: his
    alert names the account the budget counts, as hers does, and none of its transactions."""
    c, acct, _, b = setup_budget(server)
    john, john_id = _user(server, "john")
    share(c, "budget", b["id"], users={john_id: "write"})
    assert saved(change(john, "User", john.get("/ui/api/profile").json(), activeBudgetId=b["id"]))
    for m in (7, 8, 9, 10):
        add(c, acct["id"], "2000.00", f"2026-{m:02d}-01", payee="Acme Payroll")
    for m in (7, 8, 9):
        add(c, acct["id"], "-1000.00", f"2026-{m:02d}-25", payee="Oak Street Apts")
    add(c, acct["id"], "-4900.00", "2026-10-05", payee="Car repair")
    alerts.evaluate(server)

    def opened(who):
        return [x for x in who.get("/ui/api/alerts").json()["open"] if x["kind"] == "cash-short"]

    assert [told(a["title"]) for a in opened(c)] == [CHECKING_SHORT]
    (a,) = opened(john)
    assert told(a["title"]) == CHECKING_SHORT
    assert "Car repair" not in str(a) and "Oak Street" not in str(a)

"""Budgets (requirements S7), in headless Chromium, on a budget of the tests' own beside the
household's: the toolbar (month, budget, Refresh), New Budget with its accounts and a plan from
history, a scenario made active and copied, spending outside the plan, a transfer sorted (and
one of an account not shared with the viewer summed, its Sort shown off), a move made and
deleted, the month reviewed and changed after, what recurs, a payback paired, the budget's
accounts changed from a month, and each tab's failed state."""

import re
from decimal import Decimal

import pytest
from browser import (
    SAVED_TOAST,
    changed_cell,
    choices,
    choose,
    grid_named,
    grid_rows,
    made,
    months_back,
    pass_on,
    signed_in,
    value_of,
    wait,
)
from edits import change, make, remove, saved, share
from playwright.sync_api import expect
from test_budgets import save_plan

from moolakata import words as msg

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov-budgets")]

DIALOG = ".dialog"


def month_label(key: str) -> str:
    import datetime as dt

    return dt.date(int(key[:4]), int(key[5:7]), 1).strftime("%B %Y")


@pytest.fixture(scope="module")
def cov(household):
    """Cov checking, counted by Cov budget (tracking, with reserves and moves), planned from
    last month: groceries $50, dining $100, fun $80. Groceries were $120 last month; a gym
    takes $40 a month, $50 this one; a hotel bill's half is owed back by Pat, who paid it."""
    h = household
    c, cats = h.c, h.cats
    acct = made(make(c, "Acct", name="Cov checking", type="checking"))
    b = made(make(c, "Bdgt", name="Cov budget", accountIds=[acct["id"]]))
    from edits import edit

    made(edit(c, "Bdgt", f"/ui/api/budgets/{b['id']}", reserves=True, moves=True))
    b = c.get(f"/ui/api/budgets/{b['id']}").json()
    lines = [{"categoryId": cats["Food › Groceries"], "amount": "50.00"},
             {"categoryId": cats["Food › Dining out"], "amount": "100.00"},
             {"categoryId": cats["Entertainment"], "amount": "80.00"}]  # fmt: skip
    made(save_plan(c, b, f"{months_back(1)}-01", lines))

    def txn(day, amount, payee, cat=None, **kw):
        return made(make(c, "Txn", accountId=acct["id"], date=day, amount=amount, payee=payee,
                         categoryId=cats[cat] if cat else None, **kw))  # fmt: skip

    txn(f"{months_back(1)}-05", "-120.00", "Kroger", "Food › Groceries")
    for n in (3, 2, 1):
        txn(f"{months_back(n)}-08", "-40.00", "Iron Gym", "Entertainment")
    txn(f"{months_back(0)}-01", "-50.00", "Iron Gym", "Entertainment")
    txn(f"{months_back(0)}-01", "-30.00", "Seaside Inn", "Travel")
    bill = made(make(c, "Txn", accountId=acct["id"], date=f"{months_back(0)}-01",
                     amount="-90.00", payee="Harbor Hotel",
                     splits=[{"amount": "-40.00", "categoryId": cats["Travel"]},
                             {"amount": "-50.00", "categoryId": cats["Travel"],
                              "reimbursable": "50.00", "owedBy": "Pat"}]))  # fmt: skip
    txn(f"{months_back(0)}-01", "50.00", "Pat", kind="deposit")
    return {"budget": b, "acct": acct, "bill": bill}


def gone(h, name: str) -> None:
    """A budget of the test's own deleted: an envelope one left behind would be the first
    other budget the household's Compare shows."""
    [b] = [x for x in h.c.get("/ui/api/budgets").json()["items"] if x["name"] == name]
    made(remove(h.c, "Bdgt", h.c.get(f"/ui/api/budgets/{b['id']}").json(), confirm=True))


def mark_page(page) -> None:
    """A mark on the page's window, gone if the page is loaded again."""
    page.evaluate("() => { window.__mkStayed = true; }")


def same_page(page) -> bool:
    return page.evaluate("() => window.__mkStayed === true")


def at(h, cov, tab: str, ready: str):
    return f"/ui/budgets/{cov['budget']['id']}/{tab}", ready


def test_the_toolbar_moves_the_month_and_the_budget_and_works_it_out_again(browser, household, cov):
    h = household
    path, _ = at(h, cov, "month", "")
    page, problems = signed_in(browser, h, path, "#f-month")
    page.get_by_role("button", name="Refresh").click()
    wait(page, f'{SAVED_TOAST}:has-text("Worked out again")', problems)
    choose(page, "#f-month", months_back(1))
    wait(page, f'main .card h3:has-text("Moves in {month_label(months_back(1)).split()[0]}")',
         problems)  # fmt: skip
    choose(page, "#f-month", months_back(0))
    # Another budget chosen opens it within the app: the page isn't loaded again.
    mark_page(page)
    choose(page, "#f-budget", h.budget["id"])
    page.wait_for_url(lambda u: u.endswith(f"/ui/budgets/{h.budget['id']}/month"))
    wait(page, f'#f-budget[data-value="{h.budget["id"]}"]', problems)
    assert same_page(page)
    assert problems == []
    page.close()


def test_spending_outside_the_plan_and_a_transfer_out_are_shown_and_sorted(browser, household, cov):
    h = household
    savings = h.extra["savings"]
    made(make(h.c, "Txn", accountId=cov["acct"]["id"], date=f"{months_back(0)}-01",
              amount="-60.00", payee="To savings", kind="withdrawal"))  # fmt: skip
    made(make(h.c, "Txn", accountId=savings["id"], date=f"{months_back(0)}-01",
              amount="60.00", payee="From checking", kind="deposit"))  # fmt: skip
    path, _ = at(h, cov, "month", "")
    page, problems = signed_in(browser, h, path, 'main h4:text-is("Not in the Plan")')
    row = page.locator('main .budget-row:has-text("Travel")')
    assert "$70.00" in row.inner_text()
    moved = '.card:has(h3:text-is("Left or Entered the Budget"))'
    wait(page, moved, problems)
    name = h.c.get(f"/ui/api/accounts/{savings['id']}").json()["name"]
    assert f"Cov checking → {name}" in page.locator(moved).inner_text()
    page.locator(moved).get_by_role("button", name="Sort").click()
    wait(page, f"{DIALOG} footer button.primary", problems)
    page.click(".dialog-x")
    wait(page, DIALOG, problems, state="detached")
    assert problems == []
    page.close()


def test_a_move_is_made_and_deleted(browser, household, cov):
    h = household
    path, _ = at(h, cov, "month", "")
    moves = '.card:has(h3:has-text("Moves in"))'
    page, problems = signed_in(browser, h, path, moves)
    page.locator(moves).get_by_role("button", name="Move").click()
    wait(page, f'{DIALOG}:has-text("Move Money") #f-from', problems)
    choose(page, f"{DIALOG} #f-from", cov_cat(h, "Food › Dining out"))
    choose(page, f"{DIALOG} #f-to", cov_cat(h, "Food › Groceries"))
    page.fill(f"{DIALOG} #f-amount-to-move", "15")
    page.fill(f"{DIALOG} #f-note", "a big shop")
    page.click(f"{DIALOG} footer button.primary")
    wait(page, f'{SAVED_TOAST}:has-text("Moved")', problems)
    item = f'{moves} .list-item:has-text("a big shop")'
    wait(page, item, problems)
    assert re.sub(r"\s+", " ", page.locator(item).inner_text()).startswith(
        "$15.00 from Food › Dining out to Food › Groceries"
    )
    page.locator(item).get_by_role("button", name="Delete the move").click()
    wait(page, f'{SAVED_TOAST}:has-text("Move deleted")', problems)
    wait(page, item, problems, state="detached")
    assert problems == []
    page.close()


def cov_cat(h, path: str) -> str:
    return h.cats[path]


def test_last_month_is_reviewed_and_a_change_after_is_named(browser, household, cov):
    h = household
    path, _ = at(h, cov, "review", "")
    page, problems = signed_in(browser, h, path, "#f-month-reviewed")
    over = 'main .list-item:has-text("was $70.00 over")'
    wait(page, over, problems)
    assert "Food › Groceries" in page.locator(over).inner_text()
    page.get_by_role("button", name="Mark Reviewed").click()
    wait(page, f'{SAVED_TOAST}:has-text("{month_label(months_back(1))} marked reviewed")',
         problems)  # fmt: skip
    wait(page, 'main .pill.ok:has-text("Reviewed")', problems)
    # Changed after it was reviewed: a purchase added to it.
    made(make(h.c, "Txn", accountId=cov["acct"]["id"], date=f"{months_back(1)}-20",
              amount="-25.00", payee="Corner Store",
              categoryId=h.cats["Food › Groceries"]))  # fmt: skip
    page.reload()
    wait(page, 'main .notice:has-text("Changed since reviewed")', problems)
    page.get_by_role("button", name="Review Again").click()
    wait(page, f'{SAVED_TOAST}:has-text("marked reviewed")', problems)
    # The month before, reviewed and then changed: the months reviewed after it name it.
    choose(page, "#f-month-reviewed", months_back(2))
    wait(page, 'main button:has-text("Mark Reviewed")', problems)
    page.get_by_role("button", name="Mark Reviewed").click()
    wait(page, 'main button:has-text("Review Again")', problems)
    made(make(h.c, "Txn", accountId=cov["acct"]["id"], date=f"{months_back(2)}-20",
              amount="-15.00", payee="Corner Store",
              categoryId=h.cats["Food › Groceries"]))  # fmt: skip
    choose(page, "#f-month-reviewed", months_back(1))
    history = '.card:has(h3:text-is("Months Reviewed"))'
    wait(page, f"{history} .pill.warn:has-text('changed')", problems)
    # A month with nothing in it is nothing to do.
    choose(page, "#f-month-reviewed", months_back(6))
    wait(page, f'main .empty:has-text("Nothing left to do for {month_label(months_back(6))}")',
         problems)  # fmt: skip
    assert problems == []
    page.close()


def test_an_overspent_line_in_the_review_is_covered_in_the_month_reviewed(browser, household):
    """S7.14, S7.11.1: last month's overspent line offers Cover From…, which opens Move Money
    for that month with the line as where the money goes; saved, the move is in that month,
    not this one, and the line is gone from the review."""
    from edits import edit

    h = household
    c = h.c
    acct = made(make(c, "Acct", name="Rev checking", type="checking"))
    b = made(make(c, "Bdgt", name="Rev budget", accountIds=[acct["id"]]))
    made(edit(c, "Bdgt", f"/ui/api/budgets/{b['id']}", moves=True))
    last = months_back(1)
    lines = [{"categoryId": h.cats["Food › Groceries"], "amount": "50.00"},
             {"categoryId": h.cats["Food › Dining out"], "amount": "100.00"}]  # fmt: skip
    made(save_plan(c, b, f"{last}-01", lines))
    made(make(c, "Txn", accountId=acct["id"], date=f"{last}-05", amount="-80.00",
              payee="Kroger", categoryId=h.cats["Food › Groceries"]))  # fmt: skip
    page, problems = signed_in(browser, h, f"/ui/budgets/{b['id']}/review", "#f-month-reviewed")
    over = 'main .list-item:has-text("Food › Groceries was $30.00 over")'
    wait(page, over, problems)
    page.locator(over).get_by_role("button", name="Cover From…").click()
    dialog = f'{DIALOG}:has-text("Move Money: {month_label(last)}")'
    wait(page, f"{dialog} #f-to", problems)
    assert value_of(page, f"{dialog} #f-to") == h.cats["Food › Groceries"]
    assert page.locator(f"{dialog} #f-amount-to-move").input_value() == "30.00"
    choose(page, f"{dialog} #f-from", h.cats["Food › Dining out"])
    page.click(f"{dialog} footer button.primary")
    wait(page, f'{SAVED_TOAST}:has-text("Moved")', problems)
    wait(page, over, problems, state="detached")
    wait(page, f'main .empty:has-text("Nothing left to do for {month_label(last)}")', problems)
    month = c.get(f"/ui/api/budgets/{b['id']}/month", params={"month": last}).json()
    [mv] = month["moves"]
    assert Decimal(str(mv["amount"])) == Decimal("30")
    assert (mv["fromLabel"], mv["toLabel"]) == ("Food › Dining out", "Food › Groceries")
    now = c.get(f"/ui/api/budgets/{b['id']}/month", params={"month": months_back(0)}).json()
    assert now["moves"] == []
    gone(h, "Rev budget")
    assert problems == []
    page.close()


def test_the_review_names_what_is_to_move_between_accounts_with_no_action(browser, household):
    """S7.14, S7.10.4: the followed budget's review names each transfer to make at the bank,
    with no action: to an account behind its reserves, back from one ahead of them, and from
    the account holding a reserve to the one that paid for it."""
    from edits import edit

    h = household
    c = h.c
    last = months_back(1)
    chk = made(make(c, "Acct", name="Rev chk", type="checking"))
    ally, marcus, behind, ahead = (
        made(make(c, "Acct", name=name, type="savings"))
        for name in ("Rev Ally", "Rev Marcus", "Rev Behind", "Rev Ahead")
    )
    b = made(make(c, "Bdgt", name="Rev reserves",
                  accountIds=[x["id"] for x in (chk, ally, marcus, behind, ahead)]))  # fmt: skip
    made(edit(c, "Bdgt", f"/ui/api/budgets/{b['id']}", reserves=True))
    b = c.get(f"/ui/api/budgets/{b['id']}").json()
    repair = h.cats["Transportation › Car maintenance"]

    def reserve(category, amount, where):
        return {"categoryId": category, "amount": amount, "target": "5000.00",
                "heldInId": where["id"]}  # fmt: skip

    made(save_plan(c, b, f"{last}-01", [
        reserve(h.cats["Housing › Maintenance"], "300.00", ally),
        reserve(repair, "400.00", marcus),
        reserve(h.cats["Housing › Insurance"], "100.00", behind),
        reserve(h.cats["Travel"], "100.00", ahead),
    ]))  # fmt: skip

    def moved(to, amount):
        made(make(c, "Txn", accountId=chk["id"], date=f"{last}-01", amount=f"-{amount}",
                  payee="Transfer out", kind="withdrawal"))  # fmt: skip
        made(make(c, "Txn", accountId=to["id"], date=f"{last}-01", amount=amount,
                  payee="Transfer in", kind="deposit"))  # fmt: skip

    # Ally and Marcus are backed until Ally pays for the repair Marcus holds the reserve of;
    # Behind is given nothing for its reserve, and Ahead more than its reserve put in.
    moved(ally, "300.00")
    moved(marcus, "400.00")
    moved(ahead, "150.00")
    made(make(c, "Txn", accountId=ally["id"], date=f"{last}-05", amount="-200.00",
              payee="Midas", categoryId=repair))  # fmt: skip
    me = c.get("/ui/api/profile").json()
    was = me["activeBudgetId"]
    try:
        saved(change(c, "User", me, activeBudgetId=b["id"]))
        page, problems = signed_in(
            browser, h, f"/ui/budgets/{b['id']}/review", 'main .list-item:has-text(" to move ")'
        )
        lines = page.locator('main .list-item:has-text(" to move ")')
        said = sorted(re.sub(r"\s+", " ", x).strip() for x in lines.all_inner_texts())
        assert said == [
            "$100.00 to move to Rev Behind",
            "$200.00 to move from Rev Marcus to Rev Ally",
            "$50.00 to move back from Rev Ahead",
        ]
        assert lines.locator("button, a").count() == 0
        assert problems == []
        page.close()
    finally:
        me = c.get("/ui/api/profile").json()
        saved(change(c, "User", me, activeBudgetId=was))
        gone(h, "Rev reserves")


def test_what_recurs_is_listed_with_a_change_in_its_amount(browser, household, cov):
    h = household
    path, _ = at(h, cov, "recurring", "")
    page, problems = signed_in(browser, h, path, 'main [role=row]:has-text("Iron Gym")')
    pill = page.locator('main [role=row]:has-text("Iron Gym") .pill.warn')
    assert pill.inner_text() == "25% higher"
    assert problems == []
    page.close()


def test_a_payback_is_paired_with_what_it_pays_back(browser, household, cov):
    h = household
    path, _ = at(h, cov, "reimbursements", "")
    row = 'main [role=row]:has-text("Harbor Hotel")'
    page, problems = signed_in(browser, h, path, row)
    assert "(one part)" in page.locator(row).inner_text()
    assert "Pat" in page.locator(row).inner_text()
    page.locator(row).get_by_role("button", name="Pair Payback").click()
    wait(page, f'{DIALOG}:has-text("Pair Payback") input[type=radio]', problems)
    assert "$50.00 awaited from Pat." in page.locator(DIALOG).inner_text()
    page.locator(f"{DIALOG} input[type=radio]").first.check()
    page.click(f"{DIALOG} footer button.primary")
    wait(page, f'{SAVED_TOAST}:has-text("Paired: that much is paid back")', problems)
    wait(page, row, problems, state="detached")
    assert problems == []
    page.close()


def test_the_budgets_accounts_change_from_a_month_and_where_money_comes_from(
    browser, household, cov
):
    h = household
    card = made(make(h.c, "Acct", name="Cov card", type="credit-card"))
    path, _ = at(h, cov, "month", "")
    page, problems = signed_in(browser, h, path, "main .card h3")
    page.locator("main .card h3").get_by_role("button", name="Settings").click()
    wait(page, f'{DIALOG}:has-text("Cov budget: Settings") input[type=checkbox]', problems)
    assert "A tracking budget: it keeps its method." in page.locator(DIALOG).inner_text()
    picker = page.locator(f"{DIALOG} fieldset").first
    # The household's savings by its name now: other tests rename it.
    savings = h.c.get(f"/ui/api/accounts/{h.extra['savings']['id']}").json()["name"]
    picker.locator("label.list-item", has_text="Cov card").locator("input").check()
    picker.locator("label.list-item", has_text=re.compile(rf"^\s*{re.escape(savings)}")).locator(
        "input"
    ).check()
    counts = f"{DIALOG} #x-the-change-counts-from"
    wait(page, counts, problems)
    options = choices(page, counts)
    assert options[0].endswith("(this month)") and options[-1] == "Since the budget began"
    # Focused, it marks its own heading in the guide (S12.7.3).
    page.locator(counts).focus()
    wait(page, '.help [data-anchor="counts-from"].active', problems)
    choose(page, counts, "start")
    choose(page, f"{DIALOG} [aria-label='Cov card: paid from']", cov["acct"]["id"])
    choose(page, f"{DIALOG} [aria-label='{savings}: moved from']", cov["acct"]["id"])
    # Savings taken out again, before it was saved: it never counted.
    picker.locator("label.list-item", has_text=re.compile(rf"^\s*{re.escape(savings)}")).locator(
        "input"
    ).uncheck()
    page.click(f"{DIALOG} footer button.primary")
    wait(page, f'{SAVED_TOAST}:has-text("Saved")', problems)
    rows = h.c.get(f"/ui/api/budgets/{cov['budget']['id']}/accounts").json()["items"]
    mine = {r["accountId"]: r for r in rows if not r.get("untilMonth")}
    assert set(mine) == {cov["acct"]["id"], card["id"]}
    assert mine[card["id"]]["fromMonth"] is None
    assert mine[card["id"]]["paidFromId"] == cov["acct"]["id"]
    assert problems == []
    page.close()


def test_an_estimates_reserve_and_an_account_that_feeds_the_budget_are_said(
    browser, household, cov
):
    """S7.1.5, S7.1.1: a line the estimate plans as a reserve names the target it saves toward;
    an account left out that sends the budget's accounts transfers is named with how many this
    year, Include It beside. The answers are changed in the page."""
    h = household
    fed = {"accountId": h.checking["id"], "name": "Cov feeder", "transfers": 3}

    def estimate(route):
        got = pass_on(route)
        body = got.json()
        body["items"][0] = {**body["items"][0], "target": "600.00"}
        route.fulfill(response=got, json=body)

    def left_out(route):
        route.fulfill(json={"items": [fed], "total": 1, "offset": 0, "limit": 500})

    path, _ = at(h, cov, "month", "")
    page, problems = signed_in(browser, h, path, "main .card h3")
    page.route("**/ui/api/budgets/*/estimate**", estimate)
    page.route("**/ui/api/budgets/left-out**", left_out)
    try:
        page.locator("main .card h3").get_by_role("button", name="Estimate from History…").click()
        lines = grid_rows(grid_named(page.locator(DIALOG), "Lines from your spending"))
        toward = msg.text("label.reserve-toward", {"target": "600.00"})
        expect(lines.first).to_contain_text(toward)
        page.click(".dialog-x")
        wait(page, DIALOG, problems, state="detached")
        page.locator("main .card h3").get_by_role("button", name="Settings").click()
        said = msg.text("note.gets-transfers", {"name": "Cov feeder", "n": 3})
        expect(page.locator(f"{DIALOG} .attention", has_text=said)).to_have_count(1)
        page.click(".dialog-x")
    finally:
        page.unroute_all(behavior="ignoreErrors")
    assert problems == []
    page.close()


def test_a_new_budget_is_made_with_its_accounts_and_planned_from_history(browser, household, cov):
    h = household
    path, _ = at(h, cov, "month", "")
    page, problems = signed_in(browser, h, path, "main .toolbar")
    page.locator("main .toolbar").get_by_role("button", name="New Budget").click()
    wait(page, f'{DIALOG}:has-text("New Budget") #f-name', problems)
    page.fill(f"{DIALOG} #f-name", "Cov from history")
    picker = page.locator(f"{DIALOG} fieldset").first
    checking = h.c.get(f"/ui/api/accounts/{h.checking['id']}").json()["name"]
    picker.locator(
        "label.list-item", has_text=re.compile(rf"^\s*{re.escape(checking)}")
    ).first.locator("input").check()
    picker.locator("label.list-item", has_text="Cov checking").locator("input").check()
    picker.locator(
        "label.list-item", has_text=re.compile(rf"^\s*{re.escape(checking)}")
    ).first.locator("input").uncheck()
    choose(page, f"{DIALOG} #f-estimate-from-history", "3")
    page.locator(DIALOG).get_by_role("button", name="Save", exact=True).click()
    wait(page, f'{SAVED_TOAST}:has-text("Budget made")', problems)
    # The plan from the last three months: a line left out, one changed.
    # On the grid: a line left out is unticked; an amount is changed in its cell.
    estimate = grid_named(page.locator(DIALOG), "Lines from your spending")
    lines = grid_rows(estimate)
    expect(lines.first).to_be_visible()
    lines.filter(has_text="Entertainment").locator(".grid-tick").click()
    changed_cell(estimate, lines.filter(has_text="Food › Groceries"), "Amount", "90")
    mark_page(page)
    page.click(f"{DIALOG} footer button.primary")
    cov_id = cov["budget"]["id"]
    page.wait_for_url(lambda u: "/ui/budgets/" in u and cov_id not in u)
    wait(page, '#f-budget .pick-shown:has-text("Cov from history")', problems)
    assert same_page(page)
    made_id = page.url.split("/ui/budgets/")[1].split("/")[0]
    plan = h.c.get(f"/ui/api/budgets/{made_id}/plan", params={"month": months_back(0)}).json()
    got = {x["categoryId"]: x["amount"] for x in plan["lines"]}
    assert float(got.get(h.cats["Food › Groceries"])) == 90
    assert h.cats["Entertainment"] not in got
    assert problems == []
    page.close()


def test_a_scenario_is_made_active_and_copied(browser, household, cov):
    # Made active by one who joined: the budget the admin follows is the other tests'.
    from joined import join, signed_in_as, their_client

    h = household
    join(h, "cy", "Cy Scenario")
    cy = their_client(h, "cy")
    acct = made(make(cy, "Acct", name="Cy checking", type="checking"))
    made(make(cy, "Bdgt", name="Cy plan", accountIds=[acct["id"]]))
    other = made(make(cy, "Bdgt", name="Cy what-if", accountIds=[acct["id"]]))
    cy.close()
    page, problems = signed_in_as(
        browser, h, "cy", f"/ui/budgets/{other['id']}/month", 'main .notice:has-text("Scenario")'
    )
    page.locator("main .notice").get_by_role("button", name="Make Active").click()
    wait(page, f'{DIALOG}:has-text("Make This Budget Active?")', problems)
    assert "in place of Cy plan, which stays as a scenario" in page.locator(DIALOG).inner_text()
    page.locator(DIALOG).get_by_role("button", name="Make Active").click()
    wait(page, f'{SAVED_TOAST}:has-text("Cy what-if is the budget you follow")', problems)
    wait(page, 'main .notice:has-text("Scenario")', problems, state="detached")
    assert problems == []
    page.close()
    page, problems = signed_in(browser, h, f"/ui/budgets/{cov['budget']['id']}/list", "main")
    item = 'main .list-item:has(.row-name:text-is("Cov budget"))'
    wait(page, item, problems)
    page.locator(item).get_by_role("button", name="Copy as Scenario…").click()
    wait(page, f'{DIALOG}:has-text("Copy as Scenario")', problems)
    assert page.input_value(f"{DIALOG} #f-name") == "Cov budget, envelope"
    page.fill(f"{DIALOG} #f-name", "Cov copy")
    mark_page(page)
    page.locator(DIALOG).get_by_role("button", name="Copy").click()
    page.wait_for_url(lambda u: cov["budget"]["id"] not in u)
    assert page.url.endswith("/month")
    wait(page, '#f-budget .pick-shown:has-text("Cov copy")', problems)
    assert same_page(page)
    names = [b["name"] for b in h.c.get("/ui/api/budgets").json()["items"]]
    assert "Cov copy" in names
    gone(h, "Cov copy")
    assert problems == []
    page.close()


@pytest.mark.parametrize(
    ("tab", "path"),
    [
        ("month", "**/month?*"),
        ("cash-flow", "**/cash-flow?*"),
        ("trends", "**/trends?*"),
        ("recurring", "**/ui/api/budgets/*/recurring*"),
        ("reimbursements", "**/ui/api/budgets/*/reimbursements*"),
        ("review", "**/review?*"),
        ("compare", "**/compare?*"),
        ("where", "**/where?*"),
    ],
)
def test_each_tab_that_fails_to_load_says_so(browser, household, cov, tab, path):
    h = household
    page, problems = signed_in(browser, h, "/ui/", "main")
    page.route(path, lambda route: route.fulfill(status=500, json={}))
    page.goto(h.base + f"/ui/budgets/{cov['budget']['id']}/{tab}")
    wait(page, "main .notice.bad", problems)
    assert [p for p in problems if "500 for" not in p] == []
    page.close()


def test_budgets_that_fail_to_load_say_so(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/", "main")
    page.route("**/ui/api/budgets?*", lambda route: route.fulfill(status=500, json={}))
    page.route("**/ui/api/budgets", lambda route: route.fulfill(status=500, json={}))
    page.goto(h.base + "/ui/budgets")
    wait(page, "main .notice.bad", problems)
    assert [p for p in problems if "500 for" not in p] == []
    page.close()


def test_where_the_reserves_money_is_kept_as_the_accounts_own_and_assigned(browser, household):
    """S7.10.4, S7.10.5: in a scenario, a reserve held in savings limited to one withdrawal a
    month; money moved in kept as the account's own; interest landed there assigned."""
    h = household
    c = h.c
    chk = made(make(c, "Acct", name="Res checking", type="checking"))
    sav = made(make(c, "Acct", name="Res savings", type="savings"))
    op = {"op": "update", "entity": "Acct", "id": sav["id"], "version": sav["version"],
          "fields": {"withdrawalsAMonth": 1}}  # fmt: skip
    made(c.post("/ui/api/save", json={"ops": [op]}))
    b = made(make(c, "Bdgt", name="Res budget", accountIds=[chk["id"], sav["id"]]))
    from edits import edit

    made(edit(c, "Bdgt", f"/ui/api/budgets/{b['id']}", reserves=True))
    b = c.get(f"/ui/api/budgets/{b['id']}").json()
    line = {"categoryId": h.cats["Transportation › Car maintenance"], "amount": "100.00",
            "target": "1000.00", "heldInId": sav["id"]}  # fmt: skip
    made(save_plan(c, b, f"{months_back(0)}-01", [line]))
    day = f"{months_back(0)}-01"
    made(make(c, "Txn", accountId=chk["id"], date=day, amount="-80.00", payee="To savings",
              kind="withdrawal"))  # fmt: skip
    made(make(c, "Txn", accountId=sav["id"], date=day, amount="80.00", payee="From checking",
              kind="deposit"))  # fmt: skip
    made(make(c, "Txn", accountId=sav["id"], date=day, amount="12.00", payee="Interest",
              kind="deposit"))  # fmt: skip
    card = 'main .card:has(h3:has-text("Res savings"))'
    page, problems = signed_in(browser, h, f"/ui/budgets/{b['id']}/where", card)
    text = re.sub(r"\s+", " ", page.locator(card).inner_text())
    assert "Withdrawals this month 0 of 1 allowed" in text
    expect(page.locator(f"{card} .pill:has-text('scenario')")).to_have_count(1)
    page.locator(card).get_by_role("button", name="Keep as Account's Own").first.click()
    wait(page, f'{SAVED_TOAST}:has-text("Kept as the account\'s own")', problems)
    page.locator(card).get_by_role("button", name="Assign").first.click()
    wait(page, f'{DIALOG}:has-text("Assign Landed Money")', problems)
    assert "Interest in Res savings" in page.locator(DIALOG).inner_text()
    page.get_by_role("button", name="Spread by Balance").click()
    page.locator(f"{DIALOG} footer button.primary").click()
    wait(page, f'{SAVED_TOAST}:has-text("Assigned")', problems)
    # Followed, the budget says what to move, and that it would pass the withdrawals allowed.
    me = c.get("/ui/api/profile").json()
    was = me["activeBudgetId"]
    try:
        saved(change(c, "User", me, activeBudgetId=b["id"]))
        made(make(c, "Txn", accountId=sav["id"], date=day, amount="-5.00", payee="Fee",
                  kind="withdrawal"))  # fmt: skip
        page.reload()
        wait(page, f"{card} .notice.warn", problems)
        said = re.sub(r"\s+", " ", page.locator(f"{card} .notice.warn").last.inner_text())
        assert " to move " in said, said
        # A reserve one account paid for and another holds: the money to move between them,
        # the answer changed in the page.
        between = {"amount": "25.00", "fromName": "Res checking", "toName": "Res savings"}

        def where(route):
            got = pass_on(route)
            body = got.json()
            for x in body["heldIn"]:
                if x["accountName"] == "Res savings":
                    x["between"] = [between]
            route.fulfill(response=got, json=body)

        page.route("**/ui/api/budgets/*/where**", where)
        page.reload()
        between_words = {"amount": "25.00", "from": "Res checking", "to": "Res savings"}
        moved = msg.text("note.reserve-between", between_words)
        expect(page.locator(f"{card} .notice.warn", has_text=moved)).to_have_count(1)
        page.unroute_all(behavior="ignoreErrors")
    finally:
        me = c.get("/ui/api/profile").json()
        saved(change(c, "User", me, activeBudgetId=was))
    assert problems == []
    page.close()


def test_an_envelope_budgets_card_is_covered_from_an_envelope(browser, household):
    """S7.1.1: a card's spending in an envelope budget is set aside from its envelope; what
    is owed and not backed is covered from another."""
    h = household
    c = h.c
    chk = made(make(c, "Acct", name="Env checking", type="checking"))
    card = made(make(c, "Acct", name="Env card", type="credit-card"))
    b = made(make(c, "Bdgt", name="Env budget", method="envelope",
                  accountIds=[chk["id"], card["id"]]))  # fmt: skip
    lines = [{"categoryId": h.cats["Food › Dining out"], "amount": "40.00"},
             {"categoryId": h.cats["Entertainment"], "amount": "100.00"}]  # fmt: skip
    made(save_plan(c, b, f"{months_back(0)}-01", lines))
    made(make(c, "Txn", accountId=chk["id"], date=f"{months_back(0)}-01", amount="500.00",
              payee="Pay", kind="deposit", categoryId=h.cats["Income › Other income"]))  # fmt: skip
    made(make(c, "Txn", accountId=card["id"], date=f"{months_back(0)}-01", amount="-90.00",
              payee="Bistro", categoryId=h.cats["Food › Dining out"]))  # fmt: skip
    page, problems = signed_in(
        browser, h, f"/ui/budgets/{b['id']}/month", "main h4:text-is('Cards')"
    )
    row = page.locator("main .budget-row", has_text="Env card")
    assert "owed, not backed" in row.inner_text()
    row.get_by_role("button", name="Cover from…").click()
    wait(page, f'{DIALOG}:has-text("Move Money") #f-to', problems)
    assert value_of(page, f"{DIALOG} #f-to") == f"card:{card['id']}"
    choose(page, f"{DIALOG} #f-from", h.cats["Entertainment"])
    page.click(f"{DIALOG} footer button.primary")
    wait(page, f'{SAVED_TOAST}:has-text("Moved")', problems)
    wait(page, 'main .budget-row:has-text("Env card"):not(:has-text("not backed"))', problems)
    page.goto(h.base + f"/ui/budgets/{b['id']}/where")
    wait(page, 'main .card:has(h3:has-text("Env card"))', problems)
    assert "Owed" in page.locator('main .card:has(h3:has-text("Env card"))').inner_text()
    gone(h, "Env budget")
    assert problems == []
    page.close()


def test_one_with_a_single_budget_has_nothing_to_compare(browser, household):
    from joined import join, signed_in_as, their_client

    h = household
    join(h, "bo", "Bo Budget")
    bo = their_client(h, "bo")
    mine = made(make(bo, "Acct", name="Bo checking", type="checking"))
    b = made(make(bo, "Bdgt", name="Bo budget", accountIds=[mine["id"]]))
    bo.close()
    page, problems = signed_in_as(browser, h, "bo", f"/ui/budgets/{b['id']}/compare", "main .empty")
    assert page.locator("main .empty").inner_text() == "Only one budget so far"
    page.goto(h.base + f"/ui/budgets/{b['id']}/recurring")
    wait(page, 'main .empty:has-text("Nothing recurring found yet")', problems)
    page.goto(h.base + f"/ui/budgets/{b['id']}/list")
    wait(page, 'main .card:has(h3:text-is("Scenarios")) .empty:has-text("None yet")', problems)
    page.goto(h.base + f"/ui/budgets/{b['id']}/month")
    page.locator("main .card h3").get_by_role("button", name="Estimate from History…").click()
    wait(page, f'{DIALOG} .empty:has-text("Nothing to go by yet")', problems)
    page.click(".dialog-x")
    assert problems == []
    page.close()


def test_a_transfer_of_an_account_not_shared_is_summed_with_sort_shown_off(browser, household):
    """S7.1.1: a budget shared with someone who cannot see one of its accounts lists that
    account's transfers out as one sum, no transaction behind it, and its Sort shown off, why
    its tooltip."""
    from joined import join, signed_in_as, their_client

    h = household
    join(h, "di", "Di Owner")
    viewer = join(h, "ed", "Ed Viewer")
    di = their_client(h, "di")
    mine = made(make(di, "Acct", name="Di checking", type="checking"))
    away = made(make(di, "Acct", name="Di savings", type="savings"))
    b = made(make(di, "Bdgt", name="Di budget", accountIds=[mine["id"]]))
    made(make(di, "Txn", accountId=mine["id"], date=f"{months_back(0)}-01", amount="-25.00",
              payee="To savings", kind="withdrawal"))  # fmt: skip
    made(make(di, "Txn", accountId=away["id"], date=f"{months_back(0)}-01", amount="25.00",
              payee="From checking", kind="deposit"))  # fmt: skip
    made(share(di, "budget", b["id"], users={viewer["id"]: "read"}))
    di.close()
    moved = '.card:has(h3:text-is("Left or Entered the Budget"))'
    page, problems = signed_in_as(browser, h, "ed", f"/ui/budgets/{b['id']}/month", moved)
    row = page.locator(f"{moved} .list-item")
    expect(row).to_have_count(1)
    assert "left the budget" in row.inner_text()
    assert "$25.00" in row.inner_text()
    sort = row.get_by_role("button", name="Sort…", exact=True)
    assert sort.get_attribute("aria-disabled") == "true"
    assert sort.get_attribute("data-tip") == (
        "Only someone this account is shared with can sort its transfers"
    )
    assert problems == []
    page.close()

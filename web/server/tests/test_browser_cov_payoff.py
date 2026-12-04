"""A loan's Payoff tab driven in headless Chromium (requirements S6.10, S1.9.6, S12.19.1): a
plan saved with a lump sum missing its date is refused at that lump sum's row; one who only
reads the loan sees its saved plans with Follow and Delete off, saying why."""

import json

import pytest
from browser import made, pass_on, signed_in, wait
from edits import make
from test_browser_loans import RESULTS, SAVED, fixed, new_loan  # noqa: F401 (a fixture)

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_payoff")]

PLAN = {"monthly": "100", "monthlyFrom": None, "monthlyUntil": None, "yearly": "0",
        "yearlyMonth": 12, "lumps": [], "biweekly": False, "roundTo": "0", "recast": False,
        "recastFee": "0", "investClass": "usStocks"}  # fmt: skip


def test_a_lump_sum_saved_without_its_date_is_refused_at_its_row(browser, household, new_loan):  # noqa: F811
    h = household
    a = fixed(new_loan, "Cov payoff dateless")
    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}/payoff", f"{RESULTS} .kv")
    page.get_by_role("button", name="Add a Lump Sum").click()
    page.fill("#x-lump-amount-0", "5000")
    page.fill("#f-plan-name", "Cov half a lump")
    page.get_by_role("button", name="Save Plan").click()
    at = page.locator(".field:has(#x-lump-date-0) .err")
    wait(page, ".field:has(#x-lump-date-0) .err", problems)
    assert at.inner_text()
    assert page.locator(".field:has(#x-lump-amount-0) .err").count() == 0
    assert h.c.get(f"/ui/api/accounts/{a['id']}/loan/plans").json()["items"] == []
    assert [p for p in problems if not p.startswith("422 for")] == []
    page.close()


def test_saved_plans_read_only_have_follow_and_delete_off(browser, household, new_loan):  # noqa: F811
    h = household
    a = fixed(new_loan, "Cov payoff read")
    made(make(h.c, "Pyoff", accountId=a["id"], name="Cov a hundred more", inputs=PLAN))

    def read_only(route):
        got = pass_on(route)
        body = got.json()
        body["access"] = {**body["access"], "writable": False}
        route.fulfill(response=got, body=json.dumps(body))

    page, problems = signed_in(browser, h, "/ui/accounts", "main")
    page.route(f"**/ui/api/accounts/{a['id']}", read_only)
    page.goto(h.base + f"/ui/accounts/{a['id']}/payoff")
    item = page.locator(f"{SAVED} .list-item", has_text="Cov a hundred more")
    wait(page, f'{SAVED} .list-item:has-text("Cov a hundred more")', problems)
    for b in (
        item.get_by_role("button", name="Follow"),
        item.get_by_role("button", name="Delete Cov a hundred more"),
        page.locator(SAVED).get_by_role("button", name="Save Plan"),
    ):
        assert b.get_attribute("aria-disabled") == "true"
        assert b.get_attribute("data-tip")
    assert item.get_by_role("button", name="Show").is_enabled()
    assert problems == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()

"""Alerts (requirements S12.11), in headless Chromium: a fix made from the alert itself (Leave
Them Out, S1.9.3) resolves it and moves it to Resolved with its resolution; Dismiss hides it
for the one who dismissed it; one with no alerts sees each list's empty line, and the emails
they chose; a list that fails to load says so."""

import itertools

import pytest
from browser import months_back, signed_in, wait
from edits import change, make, remove, saved, terms
from joined import join, signed_in_as, their_client
from playwright.sync_api import expect

from moolakata.dev.waits import eventually

pytestmark = pytest.mark.browser

OPEN = '.card:has(h3:text-is("Open"))'
RESOLVED = '.card:has(h3:has-text("Resolved"))'
LOANS = itertools.count(1)


@pytest.fixture
def left_out(household):
    """A mortgage whose import left a row out, dated before the loan starts, and its alert
    open: alerts are looked at again once a task ends, here a backup."""
    from test_accounts import wait_job
    from test_loans_routes import loan_ofx

    h = household
    name = f"Alerted mortgage {next(LOANS)}"
    loan = make(h.c, "Acct", name=name, type="mortgage").json()
    saved(terms(h.c, loan["id"], principal="300000", startDate=f"{months_back(1)}-01",
                termMonths=360, rate="6"))  # fmt: skip
    first = months_back(2).replace("-", "")
    r = h.c.post(
        f"/ui/api/accounts/{loan['id']}/imports",
        files={"file": ("alerted.ofx", loan_ofx((f"{first}15", "500.00", "al1")))},
    )
    assert r.status_code == 202, r.text
    assert wait_job(h.c, r.json())["state"] == "done"
    ran = h.c.post("/ui/api/settings/backups/run")
    assert ran.status_code == 202, ran.text
    wait_job(h.c, ran.json())

    def alerted():
        return [
            x
            for x in h.c.get("/ui/api/alerts").json()["open"]
            if x["kind"] == "import-left-out" and x["title"]["text"].startswith(name + ":")
        ]

    eventually(alerted, what="the left-out alert open")
    yield alerted()[0]
    made_now = h.c.get(f"/ui/api/accounts/{loan['id']}").json()
    saved(remove(h.c, "Acct", made_now, confirm=True))


def test_leave_them_out_from_the_alert_resolves_it(browser, household, left_out):
    h = household
    row = f'{OPEN} .list-item:has-text("{left_out["title"]["text"]}")'
    page, problems = signed_in(browser, h, "/ui/alerts", row)
    assert (
        page.locator(f"{row} .row-more")
        .inner_text()
        .startswith("alerted.ofx · added 0, matched 0 · opened ")
    )
    # Its row actions (S12.20.19): the place that fixes it, named as the place, opens it.
    page.locator(row).get_by_role("button", name="Move Start").click()
    page.wait_for_url(f"**{left_out['link']}")
    page.go_back()
    wait(page, row, problems)
    page.locator(row).get_by_role("button", name="Leave Them Out").click()
    wait(page, '.toast:has-text("Done")', problems)
    done = f'{RESOLVED} .list-item:has-text("{left_out["title"]["text"]}")'
    wait(page, done, problems)
    assert page.locator(f"{done} .pill.ok").inner_text() == "resolved"
    assert ": the rows were left out" in page.locator(f"{done} .row-more").inner_text()
    expect(page.locator(done).get_by_role("button")).to_have_count(0)
    expect(page.locator(row)).to_have_count(0)
    assert problems == []
    page.close()


def test_dismiss_hides_an_alert_for_the_one_who_dismissed_it(browser, household, left_out):
    h = household
    row = f'{OPEN} .list-item:has-text("{left_out["title"]["text"]}")'
    page, problems = signed_in(browser, h, "/ui/alerts", row)
    page.locator(row).get_by_role("button", name="Dismiss").click()
    wait(page, '.toast:has-text("Dismissed for you")', problems)
    wait(page, row, problems, state="detached")
    # Left out of the list for the one who dismissed it.
    assert left_out["id"] not in [x["id"] for x in h.c.get("/ui/api/alerts").json()["open"]]
    assert problems == []
    page.close()


def test_one_with_no_alerts_sees_both_lists_empty_and_their_emails(browser, household):
    h = household
    join(h, "alma", "Alma Alerts")
    c = their_client(h, "alma")
    saved(change(c, "User", c.get("/ui/api/profile").json(), alertEmails="none"))
    c.close()
    page, problems = signed_in_as(browser, h, "alma", "/ui/alerts", f"{OPEN} .empty")
    assert page.locator(f"{OPEN} .empty").inner_text() == "Nothing needs you"
    assert page.locator(f"{RESOLVED} .empty").inner_text() == "None in the last 90 days"
    said = page.locator("main p.small.dim").inner_text()
    assert said == "Emails: none · change it in Profile."
    assert page.locator("main p.small.dim a").get_attribute("href") == "/ui/profile"
    assert problems == []
    page.close()


def test_alerts_that_fail_to_load_say_so(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/", "main")
    page.route("**/ui/api/alerts", lambda route: route.fulfill(status=500, json={}))
    page.goto(h.base + "/ui/alerts")
    wait(page, "main .notice.bad", problems)
    expect(page.locator(OPEN)).to_have_count(0)
    assert [p for p in problems if "500 for" not in p] == []
    page.close()

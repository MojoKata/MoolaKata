"""The transaction table driven in headless Chromium (requirements S12.2.3): rows selected and
unselected, categorised together into one made there with New category… or into none, the
selection cleared; a row's own New category… left, its choice as it was; a transaction gone
from the chain kept, or the refusal said."""

import json

import pytest
from browser import made, months_back, pass_on, press_in_dialog, signed_in, wait
from edits import make

from moolakata.dev.waits import until

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_txtable")]

FAILED = json.dumps(
    {"status": 500, "code": "internal", "detail": "Something broke.", "errorId": "err_t"}
)
TOP = ".dialog-layer:not([inert])"


@pytest.fixture
def table(household):
    """An account of its own with two purchases, its Transactions tab's address."""
    h = household
    a = made(make(h.c, "Acct", name="Cov txtable", type="checking"))
    for payee, amount in (("Cov baker", "-10.00"), ("Cov butcher", "-20.00")):
        made(make(h.c, "Txn", accountId=a["id"], date=f"{months_back(1)}-03", amount=amount,
                  payee=payee))  # fmt: skip
    return a, f"/ui/accounts/{a['id']}/transactions"


def rows_of(h, a) -> dict[str, dict]:
    got = h.c.get("/ui/api/transactions", params={"account": a["id"]}).json()["items"]
    return {t["payee"]: t for t in got}


def test_rows_are_categorised_together_into_a_new_category_or_none(browser, household, table):
    h = household
    a, path = table
    page, problems = signed_in(browser, h, path, 'input[aria-label="Select Cov baker"]')
    page.check('input[aria-label="Select Cov baker"]')
    page.check('input[aria-label="Select Cov butcher"]')
    page.uncheck('input[aria-label="Select Cov butcher"]')
    bar = page.get_by_role("region", name="Selected transactions")
    assert "1 selected" in bar.inner_text()
    page.check('input[aria-label="Select Cov butcher"]')
    # New category… left: the choice is as it was.
    page.select_option("#f-categorise-as", "new-category")
    wait(page, f"{TOP} #f-name", problems)
    press_in_dialog(page, "Escape")
    until(page, "document.querySelectorAll('.dialog').length === 0")
    until(page, "document.querySelector('#f-categorise-as').value === ''")
    # Made there, it is chosen, and both go into it.
    page.select_option("#f-categorise-as", "new-category")
    wait(page, f"{TOP} #f-name", problems)
    page.fill(f"{TOP} #f-name", "Cov bulk bakery")
    page.click(f"{TOP} footer button.primary")
    until(page, "document.querySelectorAll('.dialog').length === 0")
    cat = next(
        c for c in h.c.get("/ui/api/categories").json()["items"] if c["name"] == "Cov bulk bakery"
    )
    until(page, f"document.querySelector('#f-categorise-as').value === {cat['id']!r}")
    bar.get_by_role("button", name="Categorise").click()
    page.locator(".toast", has_text="2 transactions categorised").wait_for()
    assert {t["categoryId"] for t in rows_of(h, a).values()} == {cat["id"]}
    # Cleared, the selection goes; one put into none is uncategorised.
    page.check('input[aria-label="Select Cov baker"]')
    bar.get_by_role("button", name="Clear").click()
    wait(page, '[aria-label="Selected transactions"]', problems, state="detached")
    page.check('input[aria-label="Select Cov baker"]')
    page.select_option("#f-categorise-as", "")
    bar.get_by_role("button", name="Categorise").click()
    page.locator(".toast", has_text="1 transaction categorised").wait_for()
    assert rows_of(h, a)["Cov baker"]["categoryId"] is None
    assert problems == []
    page.close()


def test_a_rows_new_category_left_keeps_its_choice(browser, household, table):
    h = household
    a, path = table
    picker = 'select[aria-label="Category of Cov baker"]'
    page, problems = signed_in(browser, h, path, picker)
    page.select_option(picker, "new-category")
    wait(page, ".dialog #f-name", problems)
    press_in_dialog(page, "Escape")
    until(page, "document.querySelectorAll('.dialog').length === 0")
    until(page, f"document.querySelector({picker!r}).value === ''")
    assert rows_of(h, a)["Cov baker"]["categoryId"] is None
    # A category chosen there is the row's at once.
    business = h.cats["Business"]
    page.select_option(picker, business)
    page.locator(".toast", has_text="1 transaction categorised").wait_for()
    assert rows_of(h, a)["Cov baker"]["categoryId"] == business
    assert problems == []
    page.close()


def test_a_transaction_gone_from_the_chain_is_kept_or_the_refusal_said(browser, household, table):
    """S3.6: a transaction the explorer no longer finds is marked gone, with Keep It; kept,
    it says so; refused, it says why."""
    h = household
    _, path = table

    def gone(route):
        got = pass_on(route)
        body = got.json()
        for t in body["items"]:
            if t["payee"] == "Cov baker":
                t["offChainAt"] = "2026-11-01T00:00:00Z"
        route.fulfill(response=got, body=json.dumps(body))

    page, problems = signed_in(browser, h, "/ui/accounts", "main")
    page.route("**/ui/api/transactions?*", gone)
    answers = [(500, FAILED), (200, "{}")]
    page.route(
        "**/ui/api/transactions/*/keep",
        lambda route: route.fulfill(
            status=answers[0][0], content_type="application/json", body=answers.pop(0)[1]
        ),
    )
    page.goto(h.base + path)
    wait(page, 'tr:has-text("Cov baker") .pill:has-text("gone")', problems)
    keep = page.locator('tr:has-text("Cov baker") button', has_text="Keep It")
    keep.click()
    page.locator(".toast", has_text="Something broke.").wait_for()
    keep.click()
    page.locator(".toast", has_text="Kept").wait_for()
    assert page.locator(".dialog").count() == 0
    assert [p for p in problems if "500 for" not in p] == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()

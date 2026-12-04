"""Recording an option trade driven in headless Chromium (requirements S3.2, R3.11): Contracts
left blank is never read as none, so the trade says nothing of what it comes to, and Record
refuses it at its field; with no account that can take a trade, there is none to choose and
nothing to record."""

import json
import re

import pytest
from browser import pass_on, signed_in, wait
from playwright.sync_api import expect
from test_browser_positions import LATER, brokerage, open_rows

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_option_trade")]


def adding(page, problems) -> None:
    page.click('button:has-text("Add Trade")')
    wait(page, "#f-underlying", problems)


def test_a_blank_contracts_says_nothing_of_the_cash_and_is_refused(browser, household):
    h = household
    acct = brokerage(h, "Cov blank contracts")
    page, problems = signed_in(browser, h, "/ui/positions/open", 'button:has-text("Add Trade")')
    adding(page, problems)
    page.select_option("#f-account", label="Cov blank contracts")
    page.fill("#f-underlying", "ZBC")
    page.fill("#f-strike", "45")
    page.fill("#f-expiry", LATER)
    page.fill("#f-premium", "1.25")
    wait(page, '.dialog :text("Received: $124.35.")', problems)
    page.fill("#f-contracts", "")
    expect(page.locator(".dialog p.small.dim", has_text="Received")).to_have_count(0)
    assert "Paid:" not in page.locator(".dialog").inner_text()
    page.click(".dialog footer button.primary")
    wait(page, ".dialog .field:has(#f-contracts) .err", problems)
    assert page.locator(".dialog").count() == 1
    assert open_rows(h, acct) == []
    assert [p for p in problems if not p.startswith("422 for")] == []
    page.close()


def test_with_no_account_that_takes_a_trade_there_is_nothing_to_record(browser, household):
    """Accounts closed, read only or not investing are not offered: none left, Record is off."""
    h = household

    def none_investing(route):
        if route.request.method != "GET":
            return route.fallback()
        got = pass_on(route)
        body = got.json()
        items = [a for a in body["items"] if not a["investing"]]
        return route.fulfill(response=got, body=json.dumps({**body, "items": items}))

    page, problems = signed_in(browser, h, "/ui/positions/open", 'button:has-text("Add Trade")')
    page.route(re.compile(r"/ui/api/accounts(\?.*)?$"), none_investing)
    adding(page, problems)
    assert page.locator("#f-account option").count() == 0
    expect(page.locator(".dialog footer button.primary")).to_be_disabled()
    assert problems == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()

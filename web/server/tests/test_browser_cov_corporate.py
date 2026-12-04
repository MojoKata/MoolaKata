"""Record a Corporate Action's holding driven in headless Chromium (requirements S3.10): with
nothing held it chooses none and Record It waits; a holding of options alone, or a short one,
says so by its name. What is held is the server's answer, changed."""

import json

import pytest
from browser import pass_on, press_in_dialog, signed_in, wait
from test_browser_positions import OPENED, brokerage, trade

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_corporate")]

HELD = "**/ui/api/corporate-actions/holdings*"


def test_a_corporate_actions_holdings_none_options_alone_or_short(browser, household):
    h = household
    acct = brokerage(h, "Cov corporate")
    trade(h, acct, OPENED, "buy", "ZCA", "10", 30)
    page, problems = signed_in(
        browser, h, "/ui/positions/open", 'button:has-text("Corporate Action")'
    )
    page.route(
        HELD,
        lambda route: route.fulfill(
            status=200, content_type="application/json", body=json.dumps({"items": []})
        ),
    )
    page.click('button:has-text("Corporate Action")')
    wait(page, ".dialog footer button.primary", problems)
    assert page.locator(".dialog footer button.primary").is_disabled()
    press_in_dialog(page, "Escape")
    wait(page, ".dialog", problems, state="detached")
    page.unroute(HELD)

    def variants(route):
        got = pass_on(route)
        items = got.json()["items"]
        [zca] = [x for x in items if x["accountId"] == acct]
        opts = {**zca, "instrumentId": "Inst_covopts", "optionsOnly": True}
        short = {**zca, "instrumentId": "Inst_covshort", "optionsOnly": False, "side": "short"}
        more = [opts, short]
        route.fulfill(response=got, body=json.dumps({"items": [*items, *more]}))

    page.route(HELD, variants)
    page.click('button:has-text("Corporate Action")')
    wait(page, ".dialog footer button.primary", problems)
    labels = page.locator(".dialog select").first.locator("option").all_inner_texts()
    assert "ZCA in Cov corporate" in labels
    assert "ZCA in Cov corporate (its options)" in labels
    assert "ZCA in Cov corporate (short)" in labels
    assert problems == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()

"""An option's end recorded in headless Chromium (requirements S3.4, S3.6, R3.11): Contracts
left blank is refused at its field, in the field's own word, and nothing is sent; filled, it
is recorded."""

import pytest
from browser import signed_in, wait
from test_browser_positions import OPENED, brokerage, option, row

from moolakata import words as msg

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_settle")]


def test_a_blank_contracts_is_refused_at_its_field_and_nothing_is_sent(browser, household):
    h = household
    acct = brokerage(h, "Cov settled")
    option(h, acct, OPENED, "buy-to-open", "ZST", "call", "75", premium="2.00")
    page, problems = signed_in(browser, h, "/ui/positions/open", "text=ZST")
    row(page, "ZST").locator(".grid-toggle").click()
    page.get_by_role("button", name="Expired, Assigned or Exercised…").click()
    wait(page, ".dialog #x-settle-contracts, .dialog #f-settle-contracts", problems)
    sent = []
    page.on("request", lambda r: "/settle" in r.url and sent.append(r.url))
    page.click(".dialog footer button.primary")
    field = page.locator(".dialog .field:has(#f-settle-contracts, #x-settle-contracts)")
    wait(page, '.dialog .field:has([id$="settle-contracts"]) .err', problems)
    assert field.locator(".err").inner_text() == msg.text("draft-required")
    assert page.locator(".dialog .notice.bad").count() == 0
    assert sent == []
    page.locator('.dialog input[id$="settle-contracts"]').fill("1")
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    assert len(sent) == 1
    assert problems == []
    page.close()

"""An option's end recorded in a filed year, driven in headless Chromium (requirements S2.8.2,
S3.4): the Settle dialog's record moves the filed year's gains, so it asks *Change a Filed
Year?* first; No leaves the option open, Yes records it confirmed."""

import re

import pytest
from browser import drawn_row, made, months_back, signed_in, wait
from edits import make, option_trade, saved
from playwright.sync_api import expect

pytestmark = pytest.mark.browser

# Last year's return is filed in the shared household (browser.tax_book).
FILED = int(months_back(0)[:4]) - 1


def test_an_options_end_in_a_filed_year_asks_first_and_is_recorded_confirmed(browser, household):
    h = household
    acct = made(make(h.c, "Acct", name="Settle filed", type="brokerage"))["id"]
    saved(option_trade(h.c, acct, f"{FILED}-09-02", "sell-to-open", "ZSF", "put", "480",
                       f"{FILED}-11-20", "1", "6.40", confirm=True))  # fmt: skip

    def held() -> list[dict]:
        return [r for r in h.c.get("/ui/api/positions").json()["open"]
                if r["accountId"] == acct and r["instrumentClass"] == "option"]  # fmt: skip

    assert len(held()) == 1
    # Every account's open positions, which the household's tests add to: scrolled to its row.
    grid = '[role=grid][aria-label="Open positions"]'
    page, problems = signed_in(browser, h, "/ui/positions/open", grid)
    put = re.compile(r"ZSF \d\d [A-Z][a-z]{2} \d\d 480 P")
    drawn_row(page, grid, put).first.locator(".grid-toggle").click()
    page.get_by_role("button", name="Expired, Assigned or Exercised…").click()
    dialog = page.locator(".dialog")
    expect(dialog.get_by_role("heading")).to_contain_text("What Happened?")
    dialog.get_by_role("radio", name="Expired worthless").click()
    page.locator("#f-settle-date").fill(f"{FILED}-11-20")
    page.locator("#f-settle-contracts").fill("1")
    ask = page.locator('.dialog-ask-box.question[data-code="question.filed-gains-changed"]')

    def record() -> None:
        with page.expect_response(lambda r: "/settle" in r.url and r.status == 409):
            dialog.get_by_role("button", name="Save", exact=True).click()
        expect(ask.locator("#question-title")).to_contain_text("Change the realized gains of 2025")
        expect(ask.locator("#question-detail")).to_contain_text("amending")

    # Cancel: nothing is recorded, the dialog stays open.
    record()
    ask.get_by_role("button", name="Cancel").click()
    expect(ask).to_have_count(0)
    expect(dialog).to_be_visible()
    assert len(held()) == 1
    # Confirm: sent again answered, and the option's end is recorded.
    record()
    with page.expect_response(lambda r: "/settle" in r.url) as sent:
        ask.get_by_role("button", name="Confirm").click()
    assert sent.value.status == 201, sent.value.text()
    assert sent.value.request.headers.get("x-moolakata-confirm") == "question.filed-gains-changed"
    wait(page, ".dialog", problems, state="detached")
    wait(page, '.toast:has-text("recorded")', problems)
    assert held() == []
    problems[:] = [p for p in problems if not (p.startswith("409 for ") and "/settle" in p)]
    assert problems == []
    page.close()

"""The first screen as the browser fetches it (requirements S17.3.4), against the seeded dev
server: the Dashboard draws without the New account dialog's modules or the tour's, and each is
fetched on its first use."""

import pytest
from devapp import visit
from playwright.sync_api import expect

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("first_screen")]

LATER = ("/screens/new-account.js", "/components/tour.js", "/components/loan.js")


def test_the_dashboard_fetches_new_account_on_its_first_use(page):
    fetched: list[str] = []
    page.on("request", lambda r: fetched.append(r.url))
    visit(page, "/ui/")
    expect(page.locator("main h3", has_text="Accounts")).to_be_visible()
    assert [u for u in fetched if u.endswith(LATER)] == []
    page.locator("main").get_by_role("button", name="New Account").first.click()
    dialog = page.locator(".dialog")
    expect(dialog.locator("button.type-card").first).to_be_visible()
    assert any(u.endswith("/screens/new-account.js") for u in fetched)
    # The dialog hears keys from an effect run after it is drawn, the one that puts the focus
    # in it: a key pressed before then is nobody's. (See GH #770)
    expect(dialog.locator(":focus")).to_have_count(1)
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
    assert page.problems == []

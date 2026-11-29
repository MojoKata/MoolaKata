"""Settings › Linked Servers driven in headless Chromium against the seeded dev server
(requirements S11.1, S11.7, S11.9): doe-parents' copy reset in one step, its new words shown
at once, and the password asked for again when the server wants it."""

import json

import pytest
from devapp import visit
from playwright.sync_api import expect

# Its tests share one page and its dev server, one after another.
pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_links")]

PASSWORD = "moolakata-dev"
COPIES = '.card:has(h3:text-is("Linked Copies"))'
AGAIN = {"code": "reauth-required", "detail": "Enter your password again to do this."}


def copy_row(page):
    return page.locator(f"{COPIES} tbody tr", has_text="doe-parents")


def ask_again_once(page, what: str) -> list[str]:
    """The next `what` on a link answered 403 reauth-required, as when the password was given
    over 10 minutes ago (S13.7.2); the ones after go through."""
    sent = []

    def answer(route):
        sent.append(route.request.url)
        if len(sent) == 1:
            route.fulfill(status=403, content_type="application/problem+json",
                          body=json.dumps(AGAIN))  # fmt: skip
        else:
            route.fallback()

    page.route(f"**/ui/api/settings/links/*/{what}", answer)
    return sent


def ok_problems(page, *codes: str) -> None:
    page.problems[:] = [
        p for p in page.problems if not p.startswith(tuple(f"{c} for " for c in codes))
    ]
    assert page.problems == []


def test_reset_copy_asks_the_password_again_and_shows_the_new_words_at_once(page):
    """S11.9.8: Reset Copy, once confirmed (and the password given again), deletes the copy
    and opens the words dialog Create the Access Key uses; closed without them, the copy is
    left with no key and Create the Access Key shows."""
    visit(page, "/ui/settings/links")
    row = copy_row(page)
    expect(row.get_by_role("button", name="Reset Copy")).to_be_visible()
    sent = ask_again_once(page, "reset-copy")
    row.get_by_role("button", name="Reset Copy").click()
    ask = page.get_by_role("alertdialog")
    expect(ask.locator("#confirm-title")).to_have_text("Reset This Copy?")
    ask.get_by_role("button", name="Yes").click()
    dialog = page.locator(".dialog")
    expect(dialog.get_by_role("heading")).to_have_text("Your Password Again")
    page.fill("#f-reauth-password", PASSWORD)
    dialog.get_by_role("button", name="Go On").click()
    expect(dialog.get_by_role("heading")).to_have_text("Access Key for doe-parents")
    expect(dialog.locator(".words .word")).to_have_count(12)
    assert len(sent) == 2
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
    expect(row.locator(".pill.warn", has_text="not made")).to_be_visible()
    expect(row.get_by_role("button", name="Create the Access Key")).to_be_visible()
    page.unroute("**/ui/api/settings/links/*/reset-copy")
    ok_problems(page, "403")


def test_reset_copy_with_its_words_saved_makes_the_new_key(page):
    """S11.9.8, S11.9.2.1: the words saved, the copy has its new key, made today."""
    visit(page, "/ui/settings/links")
    row = copy_row(page)
    if row.get_by_role("button", name="Create the Access Key").count():
        row.get_by_role("button", name="Create the Access Key").click()
        dialog = page.locator(".dialog")
        expect(dialog.locator(".words .word")).to_have_count(12)
        page.check("#f-words-saved")
        dialog.get_by_role("button", name="Done, Words Saved").click()
        expect(
            page.locator('.toast:has-text("Access key made · pulling from doe-parents")')
        ).to_be_visible()
    row.get_by_role("button", name="Reset Copy").click()
    page.get_by_role("alertdialog").get_by_role("button", name="Yes").click()
    dialog = page.locator(".dialog")
    expect(dialog.locator(".words .word")).to_have_count(12)
    done = dialog.get_by_role("button", name="Done, Words Saved")
    expect(done).to_be_disabled()
    page.check("#f-words-saved")
    done.click()
    expect(dialog).to_have_count(0)
    reset = "Copy deleted; new access key made; pulling everything again from doe-parents"
    expect(page.locator(f'.toast:has-text("{reset}")')).to_be_visible()
    expect(row.locator(".pill.warn", has_text="not made")).to_have_count(0)
    expect(row.get_by_role("button", name="Reset Copy")).to_be_visible()
    ok_problems(page)

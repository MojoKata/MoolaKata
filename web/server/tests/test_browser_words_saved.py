"""Settings › Linked Servers in headless Chromium against the seeded dev server (requirements
S11.9.2.1, S11.9.8): a copy's pull of everything is asked for once its words are saved, by the
words dialog's Done, after Reset Copy as after Create Access Key; a Done the server can't
take stays open and says why."""

import json

import pytest
from browser import GRID_ROWS, press_in_dialog
from devapp import visit
from playwright.sync_api import expect

from moolakata import words as msg

# Its tests share one page and its dev server, one after another.
pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("words_saved")]

COPIES = '.card:has(h3:text-is("Linked Copies"))'
RESET = "Copy deleted; new access key made; pulling everything again from doe-parents"


def copy_row(page):
    return page.locator(f"{COPIES} {GRID_ROWS}", has_text="doe-parents")


def asked(page) -> list[str]:
    """What the page asks of the links from here on: the part of each address after the link."""
    out: list[str] = []

    def heard(r):
        rest = r.url.partition("/ui/api/settings/links/")[2]
        if r.method == "POST" and rest:
            out.append(rest.split("/", 1)[1])

    page.on("request", heard)
    return out


def test_reset_copy_pulls_everything_once_the_new_words_are_saved(page):
    visit(page, "/ui/settings/links")
    sent = asked(page)
    copy_row(page).get_by_role("button", name="Reset Copy").click()
    page.get_by_role("alertdialog").get_by_role("button", name="Yes").click()
    dialog = page.locator(".dialog")
    expect(dialog.locator(".words .word")).to_have_count(12)
    assert sent == ["reset-copy", "copy-key"]  # nothing pulled into a copy whose words wait
    page.check("#f-words-saved")
    dialog.get_by_role("button", name="Done", exact=True).click()
    expect(dialog).to_have_count(0)
    expect(page.locator(".toast", has_text=RESET)).to_be_visible()
    assert sent == ["reset-copy", "copy-key", "copy-key/saved"]
    assert page.problems == []


def test_words_closed_unsaved_ask_for_no_pull(page):
    visit(page, "/ui/settings/links")
    sent = asked(page)
    copy_row(page).get_by_role("button", name="Reset Copy").click()
    page.get_by_role("alertdialog").get_by_role("button", name="Yes").click()
    dialog = page.locator(".dialog")
    expect(dialog.locator(".words .word")).to_have_count(12)
    press_in_dialog(page, "Escape")
    expect(dialog).to_have_count(0)
    assert "copy-key/saved" not in sent
    expect(page.locator(".toast", has_text=RESET)).to_have_count(0)
    assert page.problems == []


def test_a_done_the_server_cant_take_stays_open_and_says_why(page):
    visit(page, "/ui/settings/links")
    no_key = {
        "status": 409,
        "code": "copy-access-key-unset",
        "detail": msg.text("copy-access-key-unset"),
    }
    page.route(
        "**/ui/api/settings/links/*/copy-key/saved",
        lambda route: route.fulfill(
            status=409, content_type="application/problem+json", body=json.dumps(no_key)
        ),
        times=1,
    )
    copy_row(page).get_by_role("button", name="Reset Copy").click()
    page.get_by_role("alertdialog").get_by_role("button", name="Yes").click()
    dialog = page.locator(".dialog")
    expect(dialog.locator(".words .word")).to_have_count(12)
    page.check("#f-words-saved")
    done = dialog.get_by_role("button", name="Done", exact=True)
    done.click()
    expect(dialog.locator(".notice.bad")).to_contain_text(msg.text("copy-access-key-unset"))
    expect(dialog.locator(".words .word")).to_have_count(12)  # the words stay to be saved
    done.click()  # the next one is taken
    expect(dialog).to_have_count(0)
    expect(page.locator(".toast", has_text=RESET)).to_be_visible()
    page.problems[:] = [p for p in page.problems if not p.startswith("409 for")]
    assert page.problems == []

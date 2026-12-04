"""A key pressed in a dialog as it appears (`browser.press_in_dialog`, requirements S17.5)
reaches it on a page whose timers run late, as a busy runner's do: a dialog listens for keys
from an effect Preact runs on a timer after drawing it. (See GH #770)"""

import pytest
from browser import press_in_dialog, signed_in, wait
from playwright.sync_api import expect

from moolakata.dev.waits import idle

pytestmark = pytest.mark.browser

# Each timer of the page's runs window.__mkLate ms later than asked, from when a test sets it.
LATE = """(() => {
  const later = window.setTimeout.bind(window);
  window.setTimeout = (f, ms, ...a) => later(f, (ms || 0) + (window.__mkLate || 0), ...a);
})();"""
NEW = 'main button:has-text("New Account")'


def opened_late(page):
    """The New Account dialog, drawn with the page's timers 400 ms late."""
    page.evaluate("window.__mkLate = 400")
    page.locator(NEW).first.click()
    dialog = page.locator(".dialog")
    expect(dialog.locator("button.type-card").first).to_be_visible()
    return dialog


def test_a_key_pressed_as_a_dialog_appears_waits_until_it_listens(browser, household):
    page, problems = signed_in(browser, household, "/ui/", NEW)
    page.add_init_script(LATE)
    page.reload()
    wait(page, NEW, problems)
    # Pressed at once, Escape comes before the dialog listens, and is lost.
    dialog = opened_late(page)
    page.keyboard.press("Escape")
    idle(1, why="an Escape nobody heard leaves the dialog open", page=page)
    expect(dialog).to_have_count(1)
    press_in_dialog(page, "Escape")
    expect(dialog).to_have_count(0)
    # Through the helper, it waits until the dialog listens.
    dialog = opened_late(page)
    press_in_dialog(page, "Escape")
    expect(dialog).to_have_count(0)
    page.evaluate("window.__mkLate = 0")
    assert problems == []
    page.close()

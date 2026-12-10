"""A key pressed in a dialog as it appears (`browser.press_in_dialog`, requirements S17.5)
reaches it on a page whose timers run late, as a busy runner's do: a dialog listens for keys
from an effect Preact runs on a timer after drawing it. (See GH #770)"""

import pytest
from browser import TOP_DIALOG, press_in_dialog, signed_in, wait
from playwright.sync_api import expect

pytestmark = pytest.mark.browser

# While window.__mkHold is set, the page's timers are held, not run: the dialog is drawn (Preact
# draws on a microtask) but its effect, run on a timer after the next frame, waits, so it hears
# no key until window.__mkRelease(ms) lets the held timers go that many ms later. A held timer
# cleared is dropped, and one let go is cleared by the id it was given. Held, not delayed: how
# long a slow runner takes to see the dialog drawn changes nothing. (See GH #830)
HOLD = """(() => {
  const real = window.setTimeout.bind(window), clear = window.clearTimeout.bind(window);
  const held = new Map(), gone = new Map();
  let next = -1;
  window.setTimeout = (f, ms, ...a) => {
    if (!window.__mkHold) return real(f, ms, ...a);
    held.set(next, [f, ms, a]);
    return next--;
  };
  window.clearTimeout = (id) => {
    if (!held.delete(id)) clear(gone.has(id) ? gone.get(id) : id);
  };
  window.__mkRelease = (after) => real(() => {
    window.__mkHold = false;
    for (const [id, [f, ms, a]] of held) gone.set(id, real(f, ms, ...a));
    held.clear();
  }, after);
})();"""
NEW = 'main button:has-text("New Account")'


def opened_held(page):
    """The New Account dialog, drawn with the page's timers held: it doesn't hear keys yet."""
    page.evaluate("window.__mkHold = true")
    page.locator(NEW).first.click()
    dialog = page.locator(".dialog")
    expect(dialog.locator("button.type-card").first).to_be_visible()
    expect(page.locator(f"{TOP_DIALOG}[data-ready]")).to_have_count(0)
    return dialog


def test_a_key_pressed_as_a_dialog_appears_waits_until_it_listens(browser, household):
    page, problems = signed_in(browser, household, "/ui/", NEW)
    page.add_init_script(HOLD)
    page.reload()
    wait(page, NEW, problems)
    # Pressed before the dialog listens, Escape is lost: once it listens, it is still open.
    dialog = opened_held(page)
    page.keyboard.press("Escape")
    page.evaluate("window.__mkRelease(0)")
    page.locator(f"{TOP_DIALOG}[data-ready]").wait_for(state="attached")
    expect(dialog).to_have_count(1)
    press_in_dialog(page, "Escape")
    expect(dialog).to_have_count(0)
    # Through the helper, it waits until the dialog listens, let go 400 ms on.
    dialog = opened_held(page)
    page.evaluate("window.__mkRelease(400)")
    press_in_dialog(page, "Escape")
    expect(dialog).to_have_count(0)
    assert problems == []
    page.close()

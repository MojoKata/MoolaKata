"""Profile in headless Chromium (requirements S12.2.16): what it holds, and the theme kept by each
browser alone (S12.1.1, S17.3.7): the sidebar's button sets it, the browser remembers it, and
a new browser starts from the default, whatever another chose."""

import pytest
from browser import choose, picked, signed_in, wait
from test_browser_settings_general import PNG

from moolakata import words as msg
from moolakata.dev.waits import until

pytestmark = pytest.mark.browser

THEME = "document.documentElement.dataset.theme"


def test_profile_holds_one_bitcoin_unit_and_connections_and_no_theme(browser, household):
    page, problems = signed_in(browser, household, "/ui/profile", "#f-bitcoin-unit")
    assert page.locator("#f-theme").count() == 0, "the theme is the sidebar's button alone"
    assert page.locator(".picker#f-bitcoin-unit").count() == 1
    wait(page, "#connections h3:has-text('Connections')", problems)
    assert problems == []
    page.close()


def test_the_theme_is_this_browsers_and_saves_nothing(browser, household):
    h = household
    assert "theme" not in h.c.get("/ui/api/profile").json()
    assert "theme" not in h.c.get("/ui/api/session").json()["user"]
    page, problems = signed_in(browser, h, "/ui/", ".side nav .nav-item")
    sent: list[str] = []
    page.on("request", lambda r: r.method != "GET" and sent.append(r.url))
    assert page.evaluate(THEME) == "dark", "a new browser starts dark"
    page.click('button[aria-label="Theme: dark"]')
    until(page, f"{THEME} === 'light'", what="light")
    assert page.evaluate("localStorage.getItem('mk-theme')") == '"light"'
    page.reload()
    wait(page, 'button[aria-label="Theme: light"]', problems)
    assert page.evaluate(THEME) == "light", "this browser remembers it"
    assert sent == [], "nothing is saved to the server"
    other, more = signed_in(browser, h, "/ui/", ".side nav .nav-item")
    assert other.evaluate(THEME) == "dark", "another browser keeps its own"
    assert problems == [] and more == []
    other.close()
    page.close()


def test_an_avatar_is_a_small_square_and_a_file_that_isnt_an_image_is_refused(browser, household):
    # One rule with the household's (S16.1): picked, cut to a 128-pixel WebP square.
    h = household
    was = h.c.get("/ui/api/profile").json()["avatar"]
    page, problems = signed_in(browser, h, "/ui/profile", "#f-display-name")
    bad = {"name": "a.png", "mimeType": "image/png", "buffer": b"not an image"}
    page.set_input_files("#f-avatar", files=[bad])
    wait(page, f'.err:has-text("{msg.text("avatar-not-image")}")', problems)
    page.set_input_files("#f-avatar", files=[{**bad, "buffer": PNG}])
    page.wait_for_selector('.err:has-text("Choose a PNG")', state="detached")
    page.get_by_role("button", name="Save", exact=True).first.click()
    wait(page, '.toast:has-text("Saved")', problems)
    got = h.c.get("/ui/api/profile").json()["avatar"]
    assert got.startswith("data:image/webp;base64,") and got != was
    page.get_by_role("button", name="Remove", exact=True).click()
    page.get_by_role("button", name="Save", exact=True).first.click()
    wait(page, '.toast:has-text("Saved") >> nth=-1', problems)
    until(page, lambda: h.c.get("/ui/api/profile").json()["avatar"] is None, what="removed")
    assert problems == []
    page.close()


def test_a_relationship_added_refused_at_its_field_changed_and_removed(browser, household):
    # S10.10.4: added from Profile's Relationships, its dates checked at their field; its row
    # opens it again, and Remove asks first.
    h = household
    page, problems = signed_in(browser, h, "/ui/profile", "[data-help=relationships]")
    card = page.locator("[data-help=relationships]")
    card.get_by_role("button", name="Add", exact=True).click()
    dialog = page.locator(".dialog")
    wait(page, '.dialog :text("Add Relationship")', problems)
    choose(page, "#f-relation", "colleague")
    choose(page, "#f-other-person", label="John Doe")
    page.fill("#f-from-date", "2020-01-01")
    page.fill("#f-to-date", "2019-01-01")
    dialog.get_by_role("button", name="Save", exact=True).click()
    wait(page, f'.field:has(#f-to-date) .err:has-text("{msg.text("dates-invalid")}")', problems)
    assert [x for x in problems if "422" not in x] == []
    problems.clear()  # the refusal asked for
    page.fill("#f-to-date", "")
    dialog.get_by_role("button", name="Save", exact=True).click()
    wait(page, ".dialog", problems, state="detached")
    row = card.locator(".list-item", has_text="John Doe")
    wait(page, '[data-help=relationships] .list-item:has-text("John Doe")', problems)
    row.locator('.row-tool[aria-label^="Edit "]').click()
    wait(page, '.dialog :text("A Relationship")', problems)
    assert picked(page, "#f-relation") == "colleague"
    dialog.get_by_role("button", name="Remove", exact=True).click()
    page.get_by_role("button", name="Yes", exact=True).click()
    wait(page, '.toast:has-text("Relationship removed")', problems)
    page.wait_for_selector('[data-help=relationships] .list-item:has-text("John Doe")',
                           state="detached")  # fmt: skip
    assert problems == []
    page.close()


def test_a_new_email_address_is_waiting_until_its_link_is_followed(browser, household):
    # S10.1: a change of address mails a link to the new one, and waits for it; signed in
    # just now, no password is asked again.
    h = household
    page, problems = signed_in(browser, h, "/ui/profile", "#f-new-email-address")
    page.fill("#f-new-email-address", "admin2@home.lan")
    page.get_by_role("button", name="Send Confirmation Link").click()
    wait(page, '.toast:has-text("A confirmation link went to admin2@home.lan")', problems)
    wait(page, "text=waiting for admin2@home.lan to be confirmed", problems)
    assert page.locator("#f-reauth-password").count() == 0
    assert h.c.get("/ui/api/profile").json()["email"] == "admin@home.lan", "until confirmed"
    assert problems == []
    page.close()

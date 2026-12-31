"""A screen's draft form driven in headless Chromium (requirements S12.15, S13.7.2), on the
Assumptions of a user who joined for the test: a save that needs the password again asks for
it there, refuses a wrong one and saves once it is given; one refused as stale offers Reload;
leaving with changes asks first, by a link or by Back, and a Save there that fails stays;
leaving the page with changes is held."""

import json

import pytest
from browser import wait
from edits import default_set
from joined import JOINED_PW, join, signed_in_as, their_client

from moolakata import words as msg

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_draft_form")]

FORM = "form.card:has(h3:text-is('Assumptions'))"
ASK = '.dialog:has-text("Save Your Changes?")'


def assumptions(h, username: str) -> dict:
    c = their_client(h, username)
    figures = default_set(c)["figures"]
    c.close()
    return figures


def test_a_save_that_needs_the_password_again_asks_for_it_then_saves(browser, household):
    h = household
    join(h, "fern", "Fern Again")
    page, problems = signed_in_as(browser, h, "fern", "/ui/profile", "#f-general-inflation")
    again = json.dumps({"status": 403, "code": "reauth-required",
                        "detail": msg.text("reauth-required")})  # fmt: skip
    page.route(
        "**/ui/api/save",
        lambda route: route.fulfill(
            status=403, content_type="application/problem+json", body=again
        ),
        times=1,
    )
    page.fill("#f-general-inflation", "3.1")
    page.click(f"{FORM} button.primary")
    wait(page, f"{FORM} #f-reauth-password", problems)
    go = page.locator(f"{FORM} button", has_text="Continue")
    assert go.is_disabled()
    page.fill(f"{FORM} #f-reauth-password", "not the password")
    go.click()
    wait(page, f"{FORM} .err", problems)
    page.fill(f"{FORM} #f-reauth-password", JOINED_PW)
    go.click()
    page.locator(".toast", has_text="Saved · projections recompute when opened").wait_for()
    wait(page, f"{FORM} #f-reauth-password", problems, state="detached")
    assert assumptions(h, "fern")["inflation"] == 3.1
    assert [p for p in problems if not p.startswith(("403 for", "401 for"))] == []
    page.close()


def test_a_save_refused_as_stale_offers_reload(browser, household):
    h = household
    join(h, "gil", "Gil Stale")
    page, problems = signed_in_as(browser, h, "gil", "/ui/profile", "#f-general-inflation")
    stale = json.dumps({"status": 412, "code": "stale", "detail": "Changed meanwhile."})
    page.route(
        "**/ui/api/save",
        lambda route: route.fulfill(
            status=412, content_type="application/problem+json", body=stale
        ),
        times=1,
    )
    page.fill("#f-general-inflation", "9.9")
    page.click(f"{FORM} button.primary")
    notice = f'{FORM} .info-bar:has-text("changed since you opened this")'
    wait(page, notice, problems)
    page.click(f'{FORM} button.primary:has-text("Reload")')
    wait(page, notice, problems, state="detached")
    wait(page, f'{FORM} button.primary:text-is("Save")', problems)
    assert [p for p in problems if not p.startswith("412 for")] == []
    page.close()


def test_leaving_with_changes_asks_first_and_a_failed_save_there_stays(browser, household):
    """S12.15.6: a link followed with changes asks first; Save there that can't reach the
    server stays on the form, its changes kept. Back asks too, once however often it is
    pressed; Keep Editing stays. Leaving the page is held while it holds changes."""
    h = household
    join(h, "hal", "Hal Leaves")
    page, problems = signed_in_as(browser, h, "hal", "/ui/accounts", ".side")
    # Come to Profile within the app, so Back is an address of its own (popstate).
    page.click("a.user-link")
    wait(page, "#f-general-inflation", problems)
    page.fill("#f-general-inflation", "3.3")
    page.route("**/ui/api/save", lambda route: route.abort(), times=1)
    page.locator(".side").get_by_role("link", name="Accounts").click()
    wait(page, ASK, problems)
    page.click(f"{ASK} footer button.primary")
    wait(page, ASK, problems, state="detached")
    assert page.url.endswith("/ui/profile")
    assert page.input_value("#f-general-inflation") == "3.3"
    # Back asks; Back again while it asks asks no more.
    page.go_back(wait_until="commit")
    wait(page, ASK, problems)
    page.go_back(wait_until="commit")
    assert page.locator(ASK).count() == 1
    page.click(f'{ASK} button:has-text("Keep")')
    wait(page, ASK, problems, state="detached")
    assert page.url.endswith("/ui/profile")
    held = page.evaluate(
        "() => !window.dispatchEvent(new Event('beforeunload', { cancelable: true }))"
    )
    assert held is True
    assert page.input_value("#f-general-inflation") == "3.3"
    assert assumptions(h, "hal")["inflation"] != 3.3
    page.close()


def test_refusals_at_fields_the_form_doesnt_draw_are_said_together(browser, household):
    """S12.15.4: each refusal at a field the form doesn't draw is said in the bar under its
    heading, one after another."""
    h = household
    join(h, "ivy", "Ivy Twice")
    page, problems = signed_in_as(browser, h, "ivy", "/ui/profile", "#f-general-inflation")

    def refused(route):
        rid = json.loads(route.request.post_data)["ops"][0]["id"]
        said = (("figures.one", "The first."), ("figures.two", "The second."))
        errors = [{"id": rid, "field": f, "code": "invalid", "message": m} for f, m in said]
        body = json.dumps({"status": 422, "code": "invalid", "errors": errors})
        route.fulfill(status=422, content_type="application/problem+json", body=body)

    page.route("**/ui/api/save", refused, times=1)
    page.fill("#f-general-inflation", "3.2")
    page.click(f"{FORM} button.primary")
    wait(page, f"{FORM} .info-bar", problems)
    # Words of no subject (none of the table's, here) as they are: the label is never a suffix
    # (S12.15.4).
    assert page.locator(f"{FORM} .info-bar").inner_text() == "The first. The second."
    assert [p for p in problems if not p.startswith("422 for")] == []
    page.close()

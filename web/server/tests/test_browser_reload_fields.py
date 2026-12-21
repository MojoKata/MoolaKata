"""A form reloaded after a save refused as stale (requirements S12.15.5) shows the records as
they stand in every field, and saves what is typed after it: on Profile's Assumptions, whose
inflation is the kit's typed number input, as every form's is."""

import json

import pytest
from browser import wait
from edits import default_set
from joined import join, signed_in_as, their_client

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("reload_fields")]

FORM = "form.card:has(h3:text-is('Assumptions'))"
FIELD = "#f-general-inflation"


def inflation(h, username: str):
    c = their_client(h, username)
    figures = default_set(c)["figures"]
    c.close()
    return figures["inflation"]


def test_reload_after_a_stale_save_shows_the_stored_value_and_saves_what_is_typed(
    browser, household
):
    h = household
    join(h, "ivo", "Ivo Reload")
    stored = inflation(h, "ivo")
    page, problems = signed_in_as(browser, h, "ivo", "/ui/profile", FIELD)
    shown = page.input_value(FIELD)
    stale = json.dumps({"status": 412, "code": "stale", "detail": "Changed meanwhile."})
    page.route(
        "**/ui/api/save",
        lambda route: route.fulfill(
            status=412, content_type="application/problem+json", body=stale
        ),
        times=1,
    )
    sent = []
    page.on("request", lambda r: r.url.endswith("/ui/api/save") and sent.append(r.post_data))
    page.fill(FIELD, "9.9")
    page.click(f"{FORM} button.primary")
    notice = f'{FORM} .info-bar:has-text("changed since you opened this")'
    wait(page, notice, problems)
    page.click(f'{FORM} button.primary:has-text("Reload")')
    wait(page, notice, problems, state="detached")
    wait(page, f'{FORM} button.primary:text-is("Save")', problems)
    # The changes made are dropped: the field shows what is stored, as the draft holds it.
    page.wait_for_function("([s, v]) => document.querySelector(s).value === v", arg=[FIELD, shown])
    wait(page, FIELD, problems)
    # The click on Reload sends nothing, though the button it was becomes Save under it.
    assert len(sent) == 1 and inflation(h, "ivo") == stored
    assert page.input_value(FIELD) == shown
    # The same value typed again is a change, and Save sends it.
    page.fill(FIELD, "9.9")
    page.click(f"{FORM} button.primary")
    page.locator(".toast", has_text="Saved · projections recompute when opened").wait_for()
    assert inflation(h, "ivo") == 9.9 != stored
    assert [p for p in problems if not p.startswith("412 for")] == []
    page.close()

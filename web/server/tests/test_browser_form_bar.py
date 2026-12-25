"""A screen's form says what no field of it shows in the info bar under its heading
(requirements S12.15.4, S12.15.5), as a dialog does: on Settings › Email (SMTP) and Profile, a
refusal of the whole save or the whole record, one at a field the form doesn't draw, and the
record changed meanwhile, with Reload. It stays while fields are edited, until its ✕ or the
next Save; nothing is said above the buttons. Each save is answered by a stand-in."""

import json

import pytest
from browser import signed_in, wait
from playwright.sync_api import expect

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("form_bar")]

EMAIL = "form.card:has(h3:text-is('Email (SMTP)'))"
PROFILE = "form.card:has(h3:text-is('Profile'))"


def answering(page, status: int, body_of) -> None:
    """Each save answered with `status` and the body `body_of` gives for its ops."""

    def fulfill(route):
        body = body_of(json.loads(route.request.post_data)["ops"])
        route.fulfill(status=status, content_type="application/problem+json", body=json.dumps(body))

    page.unroute_all(behavior="ignoreErrors")
    page.route("**/ui/api/save", fulfill)


def refused(
    errors,
    code: str = "save-refused",
    detail: str = "Nothing was saved: not every change is accepted.",
):
    return lambda ops: {"status": 422, "code": code, "detail": detail, "errors": errors(ops)}


STALE = lambda ops: {"status": 412, "code": "stale", "detail": "Changed meanwhile."}  # noqa: E731


def bar_under_heading(page, form: str, said: str) -> None:
    bar = page.locator(f"{form} .info-bar")
    expect(bar).to_have_text(said)
    expect(bar).to_have_attribute("role", "alert")
    head = page.locator(f"{form} h3").first.bounding_box()
    box = bar.bounding_box()
    first = page.locator(f"{form} .field").first.bounding_box()
    assert head["y"] + head["height"] <= box["y"] < first["y"], "under the heading, over the fields"
    assert page.locator(f"{form} .notice.warn, {form} .notice.bad").count() == 0, "not above Save"


def test_a_settings_save_refused_whole_is_in_the_bar_until_its_x_or_the_next_save(
    browser, household
):
    page, problems = signed_in(browser, household, "/ui/settings/email", "#f-smtp-host")
    page.fill("#f-smtp-host", "smtp.bar.lan")
    answering(page, 403, lambda ops: {"status": 403, "code": "admins-only",
                                      "detail": "Only admins change these settings."})  # fmt: skip
    page.click(f"{EMAIL} button.primary")
    wait(page, f"{EMAIL} .info-bar", problems)
    bar_under_heading(page, EMAIL, "Only admins change these settings.")
    # Editing leaves it; its ✕ closes it; the next Save says what it came to.
    page.fill("#f-smtp-host", "smtp.bar2.lan")
    expect(page.locator(f"{EMAIL} .info-bar")).to_have_count(1)
    page.click(f"{EMAIL} .info-bar button[aria-label='Close the message']")
    expect(page.locator(f"{EMAIL} .info-bar")).to_have_count(0)
    answering(page, 422, refused(lambda ops: [
        {"id": "Setng_01k8nfgq4g0000000000000000", "field": "value", "code": "invalid",
         "message": "A setting this form does not hold."}]))  # fmt: skip
    page.click(f"{EMAIL} button.primary")
    wait(page, f"{EMAIL} .info-bar", problems)
    # Away from its field, followed by the field its words do not name (S12.15.4).
    bar_under_heading(page, EMAIL, "A setting this form does not hold. [value]")
    assert [p for p in problems if not p.startswith(("403 for", "422 for"))] == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()


def test_a_settings_save_changed_meanwhile_is_in_the_bar_and_reload_clears_it(browser, household):
    page, problems = signed_in(browser, household, "/ui/settings/email", "#f-smtp-host")
    page.fill("#f-smtp-host", "smtp.stale.lan")
    answering(page, 412, STALE)
    page.click(f"{EMAIL} button.primary")
    wait(page, f"{EMAIL} .info-bar", problems)
    bar_under_heading(
        page,
        EMAIL,
        "These settings changed since you opened this, so nothing was saved. Reload shows the "
        "latest; what you changed here is lost.",
    )
    page.unroute_all(behavior="ignoreErrors")
    page.click(f'{EMAIL} button.primary:has-text("Reload")')
    expect(page.locator(f"{EMAIL} .info-bar")).to_have_count(0)
    expect(page.locator("#f-smtp-host")).not_to_have_value("smtp.stale.lan")
    assert [p for p in problems if not p.startswith("412 for")] == []
    page.close()


def test_a_profile_refused_whole_or_at_a_field_it_doesnt_draw_is_in_the_bar(browser, household):
    page, problems = signed_in(browser, household, "/ui/profile", "#f-display-name")
    name = page.input_value("#f-display-name")
    page.fill("#f-display-name", name + " B")
    answering(page, 403, lambda ops: {
        "status": 403, "code": "read-only",
        "detail": "Nothing was saved: not every change is accepted.",
        "errors": [{"id": ops[0]["id"], "field": None, "code": "read-only",
                    "message": "This profile is read only."}]})  # fmt: skip
    page.click(f"{PROFILE} button.primary")
    wait(page, f"{PROFILE} .info-bar", problems)
    bar_under_heading(page, PROFILE, "This profile is read only.")
    answering(page, 422, refused(lambda ops: [
        {"id": ops[0]["id"], "field": "username", "code": "invalid",
         "message": "Only an admin changes a username."}]))  # fmt: skip
    page.click(f"{PROFILE} button.primary")
    wait(page, f'{PROFILE} .info-bar:has-text("Only an admin")', problems)
    # A field the form does not draw, named by its words already: no label (S12.15.4).
    bar_under_heading(page, PROFILE, "Only an admin changes a username.")
    assert [p for p in problems if not p.startswith(("403 for", "422 for"))] == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()


def test_a_profile_changed_meanwhile_is_in_the_bar(browser, household):
    page, problems = signed_in(browser, household, "/ui/profile", "#f-display-name")
    name = page.input_value("#f-display-name")
    page.fill("#f-display-name", name + " C")
    answering(page, 412, STALE)
    page.click(f"{PROFILE} button.primary")
    wait(page, f"{PROFILE} .info-bar", problems)
    bar_under_heading(
        page,
        PROFILE,
        "Your profile changed since you opened this, so nothing was saved. Reload shows the "
        "latest; what you changed here is lost.",
    )
    page.unroute_all(behavior="ignoreErrors")
    page.click(f'{PROFILE} button.primary:has-text("Reload")')
    expect(page.locator(f"{PROFILE} .info-bar")).to_have_count(0)
    expect(page.locator("#f-display-name")).to_have_value(name)
    assert [p for p in problems if not p.startswith("412 for")] == []
    page.close()

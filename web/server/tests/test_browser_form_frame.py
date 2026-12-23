"""A screen's form keeps its heading, info bar and buttons in view while it scrolls (requirements
S12.15.9), at 1440x900: the heading and bar are held at the top of what scrolls, the buttons at
the bottom while the form holds changes or a refusal, or always when the row has an action
besides saving (Settings › Email's Send Test Email); a part held draws its line toward the
fields only then. Each form is made taller than the window, so it scrolls."""

import json
import re

import pytest
from browser import signed_in, wait
from playwright.sync_api import expect

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("form_frame")]

EMAIL = "form.card:has(h3:text-is('Email (SMTP)'))"
PROFILE = "form.card:has(h3:text-is('Profile'))"
STUCK = re.compile(r"\bstuck\b")
STICK = re.compile(r"\bstick\b")

# The box that scrolls the form: the page's body, or the content (S12.1.5).
SCROLLER = """(f) => {
  for (let n = f.parentElement; n; n = n.parentElement)
    if (/auto|scroll/.test(getComputedStyle(n).overflowY)) return n;
}"""


def scroll_to(page, form: str, y: int) -> int:
    """Scrolls what holds `form` to `y`; where it got to."""
    return page.locator(form).evaluate(
        f"(f) => {{ const s = ({SCROLLER})(f); s.scrollTop = {y}; return s.scrollTop; }}"
    )


def inside_scroller(page, form: str, part: str) -> bool:
    """Whether `part` of `form` is wholly within what scrolls it, as it is seen."""
    return page.locator(form).evaluate(
        f"""(f) => {{
          const s = ({SCROLLER})(f).getBoundingClientRect();
          const r = f.querySelector({json.dumps(part)}).getBoundingClientRect();
          return r.top >= s.top - 1 && r.bottom <= s.bottom + 1 && r.height > 0;
        }}"""
    )


def tall(page, form: str, px: int) -> None:
    """Makes `form` taller than the window: room under each of its rows (the page's policy
    refuses a style sheet of the test's own)."""
    page.locator(f"{form} .row").first.wait_for()
    page.locator(form).evaluate(
        f"(f) => f.querySelectorAll('.row').forEach((r) => (r.style.marginBottom = '{px}px'))"
    )


def line(page, selector: str) -> str:
    return page.locator(selector).evaluate("(e) => getComputedStyle(e).boxShadow")


def test_a_long_forms_heading_bar_and_buttons_stay_in_view_as_it_scrolls(browser, household):
    page, problems = signed_in(browser, household, "/ui/settings/email", "#f-smtp-host")
    tall(page, EMAIL, 700)
    head, foot = f"{EMAIL} > .form-head", f"{EMAIL} > .form-foot"
    # Send Test Email beside Save: the row is held at the bottom from the start, its line drawn;
    # the heading, at its place, is not held.
    expect(page.locator(foot)).to_have_class(STICK)
    expect(page.locator(foot)).to_have_class(STUCK)
    expect(page.locator(f"{foot} button.primary")).to_be_in_viewport()
    assert line(page, foot) != "none"
    expect(page.locator(head)).not_to_have_class(STUCK)
    assert line(page, head) == "none"
    # A refusal no field shows, in the bar under the heading.
    page.fill("#f-smtp-host", "smtp.held.lan")

    def refuse(route):
        route.fulfill(
            status=403,
            content_type="application/problem+json",
            body=json.dumps(
                {"status": 403, "code": "admins-only", "detail": "Only admins change these."}
            ),
        )

    page.route("**/ui/api/save", refuse)
    page.click(f"{foot} button.primary")
    wait(page, f"{EMAIL} .form-head .info-bar", problems)
    page.unroute_all(behavior="ignoreErrors")
    # Scrolled to the middle: heading, bar and buttons all still in view, each held.
    assert scroll_to(page, EMAIL, 700) == 700
    expect(page.locator(head)).to_have_class(STUCK)
    for part in ("h3", ".info-bar", ".form-foot button.primary"):
        expect(page.locator(f"{EMAIL} {part}").first).to_be_in_viewport()
        assert inside_scroller(page, EMAIL, part), part
    assert line(page, head) != "none"
    # Back at the top, the heading is at its place, its line gone.
    scroll_to(page, EMAIL, 0)
    expect(page.locator(head)).not_to_have_class(STUCK)
    assert line(page, head) == "none"
    assert [p for p in problems if not p.startswith("403 for")] == []
    page.close()


def test_a_plain_forms_buttons_are_held_only_while_it_holds_changes(browser, household):
    page, problems = signed_in(browser, household, "/ui/profile", "#f-display-name")
    tall(page, PROFILE, 1200)
    foot, save = f"{PROFILE} > .form-foot", f"{PROFILE} > .form-foot button.primary"
    # Nothing changed: Save stays at the form's end, out of view, not held, no line.
    expect(page.locator(foot)).not_to_have_class(STICK)
    assert page.locator(foot).evaluate("(e) => getComputedStyle(e).position") == "static"
    expect(page.locator(save)).not_to_be_in_viewport()
    assert line(page, foot) == "none"
    # A change holds the row at the bottom of the window, its line drawn.
    name = page.input_value("#f-display-name")
    page.fill("#f-display-name", name + " H")
    expect(page.locator(foot)).to_have_class(STICK)
    expect(page.locator(foot)).to_have_class(STUCK)
    expect(page.locator(save)).to_be_in_viewport()
    assert inside_scroller(page, PROFILE, ".form-foot button.primary")
    assert line(page, foot) != "none"
    # Put back, the change is gone, and so is the hold.
    page.fill("#f-display-name", name)
    expect(page.locator(foot)).not_to_have_class(STICK)
    expect(page.locator(save)).not_to_be_in_viewport()
    assert problems == []
    page.close()

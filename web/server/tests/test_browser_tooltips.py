"""Tooltips reach screen readers (requirements S12.1.3, S12.8), driven in headless Chromium
against the seeded dev server: an element with no text of its own is named by its tip, one with
text is described by the tooltip while it shows, the collapsed sidebar's links keep their names,
and Accounts' sharing marks say what they mark."""

import re

import pytest
from devapp import visit
from playwright.sync_api import expect

# Its tests share one page and its dev server, one after another.
pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("tooltips")]

# Each shown element with a tip, and the name it has: its aria-label, or its text as drawn.
NAMES = """() => [...document.querySelectorAll('[data-tip]')]
  .filter((el) => el.getClientRects().length)
  .map((el) => ({ tip: el.dataset.tip,
                  name: (el.getAttribute('aria-label') || el.innerText || '').trim() }))"""


def nameless(page) -> list[str]:
    return [x["tip"] for x in page.evaluate(NAMES) if not x["name"]]


def collapse(page, on: bool) -> None:
    fold = page.locator(".side .collapse-btn")
    if (fold.get_attribute("aria-expanded") == "true") == on:
        fold.click()
    expect(page.locator(".app.collapsed")).to_have_count(1 if on else 0)


def test_the_collapsed_sidebars_links_keep_their_names(page):
    visit(page, "/ui/")
    collapse(page, True)
    nav = page.get_by_role("navigation")
    for label in ("Dashboard", "Accounts", "Transactions", "Budgets", "Settings"):
        expect(nav.get_by_role("link", name=label, exact=True)).to_be_visible()
    expect(page.get_by_role("link", name="Jane Doe", exact=False).first).to_be_visible()
    assert nameless(page) == []
    collapse(page, False)
    assert page.problems == []


def test_an_element_without_text_is_named_by_its_tip_and_one_with_text_described(page):
    """S12.1.3: an element with words of its own is described by the tooltip while it shows,
    and only then; a button with none is named by its tip as it is drawn, follows it, and
    loses that name with the tip."""
    visit(page, "/ui/")
    collapse(page, True)
    profile = page.locator(".user-link")
    # The profile link's name comes from its hidden text, kept for a screen reader.
    expect(profile).to_have_accessible_name("Jane Doe jane")
    collapse(page, False)
    # A button with words of its own, focused: described by the tooltip while it shows.
    page.evaluate(
        """() => { const b = document.createElement('button'); b.id = 'worded';
                   b.textContent = 'Archive'; b.dataset.tip = 'Hides it from lists';
                   b.setAttribute('aria-describedby', 'elsewhere');
                   document.querySelector('main').append(b); }"""
    )
    worded = page.locator("#worded")
    expect(worded).to_have_accessible_name("Archive")
    worded.focus()
    expect(page.locator("#mk-tooltip[role=tooltip]")).to_have_text("Hides it from lists")
    expect(worded).to_have_attribute("aria-describedby", "elsewhere mk-tooltip")
    expect(worded).to_have_accessible_description("Hides it from lists")
    worded.blur()
    expect(page.locator("#mk-tooltip")).to_have_count(0)
    expect(worded).to_have_attribute("aria-describedby", "elsewhere")
    page.evaluate("document.getElementById('worded').removeAttribute('aria-describedby')")
    worded.focus()
    expect(worded).to_have_attribute("aria-describedby", "mk-tooltip")
    worded.blur()
    expect(worded).not_to_have_attribute("aria-describedby", re.compile("."))
    page.evaluate("document.getElementById('worded').remove()")
    # An element drawn later with a tip and no text is named as it arrives.
    page.evaluate(
        """() => { const b = document.createElement('button');
                   b.id = 'late'; b.dataset.tip = 'Drawn late'; document.body.append(b); }"""
    )
    late = page.locator("#late")
    expect(late).to_have_accessible_name("Drawn late")
    page.evaluate("document.getElementById('late').dataset.tip = 'Its tip changed'")
    expect(late).to_have_accessible_name("Its tip changed")
    # Named by its tip, or carrying its own description, or saying what its tip says: shown,
    # the tooltip describes none of them again.
    page.evaluate(
        """() => { for (const [id, text, more] of [['said', 'Archive', {'aria-description': 'x'}],
                                                    ['same', 'Same words', {}]]) {
          const b = document.createElement('button'); b.id = id; b.textContent = text;
          b.dataset.tip = id === 'same' ? 'Same words' : 'Hides it';
          for (const k in more) b.setAttribute(k, more[k]);
          document.querySelector('main').append(b); } }"""
    )
    for el in (late, page.locator("#said"), page.locator("#same")):
        el.focus()
        expect(page.locator("#mk-tooltip")).to_be_visible()
        expect(el).not_to_have_attribute("aria-describedby", re.compile("."))
        el.blur()
    page.evaluate("for (const id of ['said', 'same']) document.getElementById(id).remove()")
    page.evaluate("delete document.getElementById('late').dataset.tip")
    expect(late).to_have_accessible_name("")
    page.evaluate("document.getElementById('late').remove()")
    assert page.problems == []


def test_accounts_sharing_marks_say_what_they_mark(page):
    """S10.6: a mark is an icon and a count, or an avatar and an icon; it says whether it is
    shared by you or with you, and by whom."""
    visit(page, "/ui/accounts")
    marks = page.locator("main .mark")
    expect(marks.first).to_be_visible()
    for text in marks.all_inner_texts():
        assert text.strip().startswith(("Shared by me", "Shared with me by")), text
    assert nameless(page) == []
    assert page.problems == []

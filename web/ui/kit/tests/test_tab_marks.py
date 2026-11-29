"""A tab holding a refusal (requirements S12.15.4), on the kit's state page: a red dot after its
name, from the theme's deny token, and words for a screen reader; the others carry none."""

from conftest import open_page
from playwright.sync_api import expect


def test_a_marked_tab_has_a_red_dot_and_says_so(page, kit):
    open_page(page, kit, "state")
    tabs = page.locator("[data-demo='tabs'] .tab")
    marked = tabs.filter(has_text="Numbers")
    dot = marked.locator(".tab-mark")
    expect(dot).to_have_count(1)
    expect(dot).to_have_attribute("aria-hidden", "true")
    expect(marked).to_have_attribute("aria-description", "Something here needs correcting")
    red = dot.evaluate(
        """el => { const probe = document.createElement('i'); el.append(probe);
          probe.style.color = 'var(--deny)'; const deny = getComputedStyle(probe).color;
          probe.remove(); return getComputedStyle(el).backgroundColor === deny; }"""
    )
    assert red
    expect(page.locator("[data-demo='tabs'] .tab-mark")).to_have_count(1)
    assert tabs.filter(has_text="State").get_attribute("aria-description") is None

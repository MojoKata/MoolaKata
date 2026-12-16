"""The kit pages' ids (G3): every demo on every page carries one, of its page's letter, as
ids.js lists them; and an address naming one opens its page with the demo in view."""

from conftest import PAGES_IN_ORDER, open_page
from playwright.sync_api import expect


def test_every_demo_carries_its_listed_id(page, kit):
    open_page(page, kit, "numbers")
    ids = page.evaluate(
        "async () => { const m = await import('./ids.js'); return [m.LETTERS, m.DEMOS]; }"
    )
    letters, demos = ids
    for name in PAGES_IN_ORDER:
        open_page(page, kit, name)
        found = page.evaluate(
            "() => [...document.querySelectorAll('.kit-page [data-demo]')]"
            ".filter(e => e.matches('section.demo')).map(e => [e.dataset.demo, e.dataset.tag])"
        )
        listed = {d: f"{letters[name]}{i + 1}" for i, d in enumerate(demos[name]) if d}
        # A demo drawn without a listed id (a new one) fails here: add it at the end of its list.
        assert dict(found) == listed, name
        expect(page.locator(".kit-link.on .demo-tag")).to_have_text(letters[name])


def test_an_address_naming_a_demo_opens_its_page_with_it_in_view(page, kit):
    page.goto(f"{kit}#G5")
    page.wait_for_selector(".kit-page > h1")
    expect(page.locator(".kit-page > h1")).to_have_text("Data grid")
    demo = page.locator("[data-tag='G5']")
    expect(demo).to_contain_text("Grouped")
    expect(demo).to_be_in_viewport()
    page.evaluate("location.hash = '#N2'")
    expect(page.locator(".kit-page > h1")).to_have_text("Numbers")
    expect(page.locator("[data-tag='N2']")).to_be_in_viewport()

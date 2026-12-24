"""The colour picker button (requirements S17.3.10.9), on the kit's page: its two looks, its
menu of the palette's swatches (S12.8.1) in a column with the one held marked, set by a click or
by the arrows and Enter, left as it was by Escape, a key past the palette held as the one it
folds onto, and off. It holds and gives a key, each swatch drawn by its key."""

import re

from conftest import open_page
from playwright.sync_api import expect


def button(page, demo: str):
    return page.locator(f"[data-demo='{demo}'] button.colour-btn")


def report(page, demo: str):
    return page.locator(f"[data-report='{demo}'] code")


def test_a_click_opens_the_colours_the_held_one_marked_and_a_click_sets_one(page, kit):
    open_page(page, kit, "colour")
    b = button(page, "colour-swatch")
    expect(b).to_have_attribute("aria-label", "Colour for “work”: blue")
    expect(b.locator("i")).to_have_attribute("style", re.compile(r"background:\s*var\(--c8\)"))
    b.click()
    menu = page.get_by_role("menu", name="Colour for “work”")
    expect(menu).to_be_visible()
    swatches = menu.get_by_role("menuitemradio")
    expect(swatches).to_have_count(12)
    names = ["red", "orange", "yellow", "olive", "green", "teal"]
    names += ["cyan", "blue", "periwinkle", "violet", "purple", "magenta"]
    for i, name in enumerate(names):
        expect(swatches.nth(i)).to_have_accessible_name(name)
        expect(swatches.nth(i).locator("i")).to_have_attribute(
            "style", re.compile(rf"background:\s*var\(--c{i + 1}\)")
        )
    blue = menu.get_by_role("menuitemradio", name="blue")
    expect(blue).to_have_attribute("aria-checked", "true")
    expect(blue).to_be_focused()
    # In a column: each swatch under the one before.
    first, second = (swatches.nth(i).bounding_box() for i in range(2))
    assert second["y"] > first["y"] and second["x"] == first["x"]
    menu.get_by_role("menuitemradio", name="teal").click()
    expect(menu).to_have_count(0)
    expect(report(page, "colour-swatch")).to_have_text("c6 teal")
    expect(b).to_have_attribute("aria-label", "Colour for “work”: teal")
    expect(b).to_be_focused()


def test_the_arrows_and_enter_set_a_colour_and_escape_leaves_it(page, kit):
    open_page(page, kit, "colour")
    b = button(page, "colour-icon")
    expect(b.locator("svg")).to_have_count(1)
    b.focus()
    page.keyboard.press("Enter")
    menu = page.get_by_role("menu", name="Colour for this household")
    expect(menu.get_by_role("menuitemradio", name="teal")).to_be_focused()
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Escape")
    expect(menu).to_have_count(0)
    expect(report(page, "colour-icon")).to_have_text("c6 teal")
    b.focus()
    page.keyboard.press("Enter")
    expect(menu.get_by_role("menuitemradio", name="teal")).to_be_focused()
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    expect(menu).to_have_count(0)
    expect(report(page, "colour-icon")).to_have_text("c7 cyan")


def test_a_key_past_the_palette_is_held_as_the_one_it_folds_onto(page, kit):
    """S12.8.1.3: c14 is the palette's second colour, orange; one chosen is this palette's key."""
    open_page(page, kit, "colour")
    b = button(page, "colour-past")
    expect(b).to_have_attribute("aria-label", "Colour for “home”: orange")
    expect(b.locator("i")).to_have_attribute("style", re.compile(r"background:\s*var\(--c2\)"))
    expect(report(page, "colour-past")).to_have_text("c14 orange")
    b.click()
    menu = page.get_by_role("menu", name="Colour for “home”")
    orange = menu.get_by_role("menuitemradio", name="orange")
    expect(orange).to_have_attribute("aria-checked", "true")
    expect(orange).to_be_focused()
    menu.get_by_role("menuitemradio", name="red").click()
    expect(menu).to_have_count(0)
    expect(report(page, "colour-past")).to_have_text("c1 red")


def test_off_it_opens_nothing_and_says_why(page, kit):
    open_page(page, kit, "colour")
    b = button(page, "colour-off")
    expect(b).to_have_attribute("aria-disabled", "true")
    expect(b).to_have_attribute("data-tip", "Only John or an admin changes its colour")
    b.click(force=True)  # aria-disabled: a click is heard, and opens nothing
    expect(page.locator(".menu.colour-menu")).to_have_count(0)
    expect(report(page, "colour-off")).to_have_text("c3 yellow")

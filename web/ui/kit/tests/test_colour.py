"""The colour picker button (requirements S17.3.10.9), on the kit's page: its two looks, its
menu of swatches in a column with the one held marked, set by a click or by the arrows and
Enter, left as it was by Escape, and off."""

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
    b.click()
    menu = page.get_by_role("menu", name="Colour for “work”")
    expect(menu).to_be_visible()
    swatches = menu.get_by_role("menuitemradio")
    expect(swatches).to_have_count(8)
    blue = menu.get_by_role("menuitemradio", name="blue")
    expect(blue).to_have_attribute("aria-checked", "true")
    expect(blue).to_be_focused()
    # In a column: each swatch under the one before.
    first, second = (swatches.nth(i).bounding_box() for i in range(2))
    assert second["y"] > first["y"] and second["x"] == first["x"]
    menu.get_by_role("menuitemradio", name="teal").click()
    expect(menu).to_have_count(0)
    expect(report(page, "colour-swatch")).to_have_text("teal")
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
    expect(report(page, "colour-icon")).to_have_text("teal")
    b.focus()
    page.keyboard.press("Enter")
    expect(menu.get_by_role("menuitemradio", name="teal")).to_be_focused()
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    expect(menu).to_have_count(0)
    expect(report(page, "colour-icon")).to_have_text("pink")


def test_off_it_opens_nothing_and_says_why(page, kit):
    open_page(page, kit, "colour")
    b = button(page, "colour-off")
    expect(b).to_have_attribute("aria-disabled", "true")
    expect(b).to_have_attribute("data-tip", "Only John or an admin changes its colour")
    b.click(force=True)  # aria-disabled: a click is heard, and opens nothing
    expect(page.locator(".menu.colour-menu")).to_have_count(0)
    expect(report(page, "colour-off")).to_have_text("yellow")

"""The popup menu (requirements S12.1.3) closes on a click anywhere outside it and on Escape,
from the moment it shows: here the frame's linked-households menu over the Dashboard and its
chart. Each acts at once, as a quick hand does, before the next frame is drawn."""

import pytest
from devapp import visit
from playwright.sync_api import expect

# Its tests share one page and its dev server, one after another.
pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("menu_closes")]

CHART = ".content svg[width]"
BUTTON = "Linked households"


def dashboard(page) -> dict:
    """The Dashboard drawn, and where its first chart is."""
    visit(page, "/ui/")
    page.locator(CHART).first.wait_for()
    return page.locator(CHART).first.bounding_box()


def opened(page):
    page.get_by_role("button", name=BUTTON).click()
    menu = page.get_by_role("menu")
    expect(menu).to_have_count(1)
    return menu


def test_a_click_on_the_dashboards_chart_closes_the_menu(page):
    box = dashboard(page)
    menu = opened(page)
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    expect(menu).to_have_count(0)
    # And once it has settled, as a slower hand finds it.
    menu = opened(page)
    expect(menu.get_by_role("menuitem").first).to_be_focused()
    page.mouse.click(box["x"] + 40, box["y"] + 40)
    expect(menu).to_have_count(0)


def test_escape_closes_the_menu_and_gives_its_button_the_focus(page):
    box = dashboard(page)
    menu = opened(page)
    page.keyboard.press("Escape")
    expect(menu).to_have_count(0)
    expect(page.get_by_role("button", name=BUTTON)).to_be_focused()
    # Over the chart, the pointer on it.
    menu = opened(page)
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.keyboard.press("Escape")
    expect(menu).to_have_count(0)

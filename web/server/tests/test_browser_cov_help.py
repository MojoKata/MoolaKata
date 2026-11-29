"""The help pane's width driven in headless Chromium (requirements S12.7): dragged by its edge
or moved by the arrow keys on it, between 260 pixels and half the window; another key leaves
it as it is."""

import pytest
from browser import signed_in, wait

from moolakata.dev.waits import until

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_help")]


def width(page) -> int:
    return round(page.locator("aside.help").bounding_box()["width"])


def test_the_help_pane_is_resized_by_dragging_and_by_the_arrow_keys(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/accounts", "main")
    # Open by default; closed and shown again by its corner.
    wait(page, "aside.help", problems)
    page.get_by_role("button", name="Close help (F1)").click()
    page.get_by_role("button", name="Show help (F1)").click()
    wait(page, "aside.help", problems)
    edge = page.get_by_role("separator", name="Resize help")
    box = edge.bounding_box()
    y = box["y"] + box["height"] / 2
    page.mouse.move(box["x"] + box["width"] / 2, y)
    page.mouse.down()
    page.mouse.move(1440 - 500, y)
    until(page, lambda: width(page) == 500, what="the pane dragged to 500")
    # Past half the window it stops at half; under 260 it stops at 260.
    page.mouse.move(100, y)
    until(page, lambda: width(page) == 720, what="the pane at half the window")
    page.mouse.move(1430, y)
    until(page, lambda: width(page) == 260, what="the pane at its narrowest")
    page.mouse.up()
    # Let go, a move no longer resizes it.
    page.mouse.move(900, y)
    assert width(page) == 260
    edge.focus()
    page.keyboard.press("ArrowLeft")
    until(page, lambda: width(page) == 280, what="the pane wider by 20")
    page.keyboard.press("ArrowRight")
    page.keyboard.press("ArrowRight")
    until(page, lambda: width(page) == 260, what="the pane no narrower than 260")
    page.keyboard.press("Home")
    assert width(page) == 260
    for _ in range(30):
        page.keyboard.press("ArrowLeft")
    until(page, lambda: width(page) == 720, what="the pane no wider than half the window")
    assert problems == []
    page.close()

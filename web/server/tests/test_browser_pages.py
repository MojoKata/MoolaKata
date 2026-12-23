"""How a page scrolls (requirements S12.1.5, S12.20.16), in headless Chromium: the title and all
down to the tabs stay; a list page's grid fills the window and its page never scrolls; any other
page scrolls below its head, its grids as tall as their rows; a tall head folds while what is
below it is scrolled."""

import pytest
from browser import signed_in
from playwright.sync_api import expect

pytestmark = pytest.mark.browser


def box(page, selector: str) -> dict:
    return page.locator(selector).first.bounding_box()


def test_a_list_pages_grid_fills_the_window_and_the_page_never_scrolls(browser, household):
    page, problems = signed_in(browser, household, "/ui/transactions", "[role=grid]")
    body = page.locator("main .page-body")
    expect(body).to_have_class("page-body list")
    grid = page.get_by_role("grid", name="Transactions")
    # The grid takes the window's height left under the filters, less the room at the foot (and
    # the edit form's own, around it).
    bottom = box(page, "main .page-body .fill")
    assert 900 - 60 <= bottom["y"] + bottom["height"] <= 900 - 18, bottom
    assert grid.evaluate("(g) => g.offsetHeight") >= bottom["height"] - 2
    assert body.evaluate("(b) => b.scrollHeight <= b.clientHeight")
    tabs = box(page, "main .page-head .tabs")
    page.mouse.wheel(0, 600)
    assert box(page, "main .page-head .tabs") == tabs
    assert problems == []
    page.close()


def test_another_page_scrolls_below_its_head_its_grids_as_tall_as_their_rows(browser, household):
    h = household
    path = f"/ui/portfolios/{h.extra['portfolio']['id']}/holdings"
    page, problems = signed_in(browser, h, path, "[role=grid]")
    page.set_viewport_size({"width": 1440, "height": 420})
    grid = page.locator("main .page-body .data-grid").first
    expect(grid).to_have_class("data-grid flow read")
    body = page.locator("main .page-body")
    expect(body).to_have_class("page-body")
    head = box(page, "main .page-head .tabs")
    title = box(page, "main .topbar h1")
    body.evaluate("(b) => (b.scrollTop = b.scrollHeight)")
    assert body.evaluate("(b) => b.scrollTop") > 0
    assert box(page, "main .page-head .tabs") == head
    assert box(page, "main .topbar h1") == title
    assert problems == []
    page.close()


def test_a_tall_head_folds_while_what_is_below_it_scrolls(browser, household):
    page, problems = signed_in(browser, household, "/ui/positions/gains", "[role=grid]")
    page.set_viewport_size({"width": 1440, "height": 400})
    main, body = page.locator("main"), page.locator("main .page-body")
    figures = box(page, "main .page-head .card.kpi")
    body.evaluate("(b) => (b.scrollTop = 60)")
    expect(main).to_have_class("folded")
    assert box(page, "main .page-head .card.kpi")["height"] < figures["height"]
    expect(page.locator("main .page-head .card.kpi .delta").first).to_be_hidden()
    body.evaluate("(b) => (b.scrollTop = 0)")
    expect(main).not_to_have_class("folded")
    assert problems == []
    page.close()

"""The data grid (#680), driven on the kit's page by the keyboard and the pointer: one cell in the
tab order and the keys moving it, sorting from a header, a row opened to a body of its own
height, a list of 50,000 rows fetched as it comes into view with no more of it drawn than shows,
and a cell edited with Enter kept and Escape dropped."""

from conftest import open_page
from playwright.sync_api import expect


def grid(page, demo: str):
    return page.locator(f"[data-demo='{demo}'] .grid")


def cell(page, demo: str, row: int, col: int):
    return page.locator(f"[data-demo='{demo}'] [data-at='{row}:{col}']")


def report(page, demo: str):
    return page.locator(f"[data-report='{demo}'] code")


def focused_at(page) -> str | None:
    return page.evaluate("() => document.activeElement?.getAttribute('data-at')")


def test_one_cell_is_in_the_tab_order_and_the_arrows_move_it(page, kit):
    open_page(page, kit, "grid")
    expect(cell(page, "held", 0, 0)).to_have_attribute("tabindex", "0")
    assert grid(page, "held").locator("[tabindex='0']").count() == 1
    cell(page, "held", 0, 0).click()
    for key, where in [
        ("ArrowRight", "0:1"),
        ("ArrowDown", "1:1"),
        ("End", "1:5"),
        ("Home", "1:0"),
        ("ArrowUp", "0:0"),
        ("ArrowUp", "-1:0"),
        ("ArrowLeft", "-1:0"),
    ]:
        page.keyboard.press(key)
        expect(page.locator(f"[data-demo='held'] [data-at='{where}']")).to_be_focused()
    assert grid(page, "held").locator("[tabindex='0']").count() == 1


def test_ctrl_end_reaches_the_last_row_drawn_where_it_is(page, kit):
    open_page(page, kit, "grid")
    cell(page, "held", 0, 0).click()
    page.keyboard.press("Control+End")
    last = cell(page, "held", 1999, 5)
    expect(last).to_be_focused()
    row = last.locator("xpath=..")
    expect(row).to_have_attribute("aria-rowindex", "2001")
    page.keyboard.press("Control+Home")
    expect(cell(page, "held", 0, 0)).to_be_focused()


def test_enter_on_a_header_sorts_by_it_and_says_so(page, kit):
    open_page(page, kit, "grid")
    cell(page, "held", 0, 3).click()
    page.keyboard.press("ArrowUp")
    head = cell(page, "held", -1, 3)
    expect(head).to_be_focused()
    page.keyboard.press("Enter")
    expect(head).to_have_attribute("aria-sort", "ascending")
    expect(report(page, "held")).to_contain_text('"id":"value","desc":false')
    page.keyboard.press("Enter")
    expect(head).to_have_attribute("aria-sort", "descending")
    # A click on another header sorts by that one alone.
    cell(page, "held", -1, 5).click()
    expect(cell(page, "held", -1, 5)).to_have_attribute("aria-sort", "ascending")
    expect(head).not_to_have_attribute("aria-sort", "ascending")


def test_a_row_opens_to_its_body_and_the_rows_below_make_room(page, kit):
    open_page(page, kit, "grid")
    first = cell(page, "held", 0, 0)
    below = cell(page, "held", 1, 0)
    top_before = below.bounding_box()["y"]
    first.click()
    page.keyboard.press("Enter")
    body = page.locator("[data-demo='held'] .grid-body")
    expect(body).to_be_visible()
    expect(body.locator("[role='row']")).not_to_have_count(0)
    expect(first.locator("xpath=..")).to_have_attribute("aria-expanded", "true")
    expect(report(page, "held")).to_contain_text('"opened":["p0"]')
    grown = body.bounding_box()["height"]
    assert abs(below.bounding_box()["y"] - (top_before + grown)) <= 2
    # The row after the body is numbered after it.
    expect(below.locator("xpath=..")).to_have_attribute("aria-rowindex", "4")
    page.keyboard.press("Enter")
    expect(body).to_have_count(0)
    assert abs(below.bounding_box()["y"] - top_before) <= 2
    # The ▸ button opens it as well.
    first.locator(".grid-toggle").click()
    expect(page.locator("[data-demo='held'] .grid-body")).to_be_visible()


def test_a_long_list_is_fetched_as_it_comes_into_view_and_drawn_only_there(page, kit):
    open_page(page, kit, "grid")
    g = grid(page, "paged")
    expect(cell(page, "paged", 0, 1)).not_to_have_text("")
    expect(g).to_have_attribute("aria-rowcount", "50001")
    cell(page, "paged", 0, 1).click()
    page.keyboard.press("Control+End")
    last = cell(page, "paged", 49999, 3)
    expect(last).to_be_focused()
    expect(cell(page, "paged", 49999, 1)).not_to_have_text("")
    expect(page.locator("[data-demo='paged'] .grid-row.loading")).to_have_count(0)
    assert g.locator(".grid-item").count() < 60


def test_an_amount_is_edited_in_its_cell_enter_keeps_and_escape_drops(page, kit):
    open_page(page, kit, "grid")
    amount = cell(page, "paged", 0, 3)
    expect(amount).not_to_have_text("")
    before = amount.inner_text()
    amount.click()
    page.keyboard.press("Enter")
    box = amount.locator("input")
    expect(box).to_be_focused()
    page.keyboard.press("Control+A")
    page.keyboard.type("-12.34")
    page.keyboard.press("Enter")
    expect(amount.locator("input")).to_have_count(0)
    expect(amount).to_be_focused()
    expect(amount).to_contain_text("12.34")
    expect(report(page, "paged")).to_contain_text('"kept":"t0"')
    # The next row's: typed, then dropped.
    page.keyboard.press("ArrowDown")
    nxt = cell(page, "paged", 1, 3)
    was = nxt.inner_text()
    page.keyboard.press("F2")
    expect(nxt.locator("input")).to_be_focused()
    page.keyboard.press("Control+A")
    page.keyboard.type("5")
    page.keyboard.press("Escape")
    expect(nxt.locator("input")).to_have_count(0)
    expect(nxt).to_have_text(was)
    expect(nxt).to_be_focused()
    expect(report(page, "paged")).to_contain_text('"dropped":"t1"')
    assert before != amount.inner_text()


def test_the_grids_name_their_parts_for_screen_readers(page, kit):
    open_page(page, kit, "grid")
    g = grid(page, "held")
    expect(g).to_have_attribute("role", "grid")
    expect(g).to_have_attribute("aria-label", "Open positions")
    expect(g).to_have_attribute("aria-rowcount", "2001")
    expect(g).to_have_attribute("aria-colcount", "6")
    expect(g.locator("[role='columnheader']")).to_have_count(6)
    expect(cell(page, "held", 0, 2)).to_have_attribute("role", "gridcell")
    expect(cell(page, "held", 0, 2)).to_have_attribute("aria-colindex", "3")
    expect(cell(page, "held", 0, 0).locator("xpath=..")).to_have_attribute("aria-rowindex", "2")

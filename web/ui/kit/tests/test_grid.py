"""The data grid (#680), driven on the kit's page by the keyboard and the pointer: one cell in the
tab order and the keys moving it; sorting; a row opened to a body of its own height, with a grid
of its own the keys go into and come back out of; rows ticked, all of a list not yet fetched
included; frozen columns and a frozen total; columns resized, dragged, hidden, shown, pinned and
moved from their menu; grouped headers, merged cells and cell ranges; rows put in order by hand;
a list of 50,000 rows fetched as it comes into view with no more of it drawn than shows; a cell
edited with Enter kept and Escape dropped; and a grid empty, failed and read."""

import json
import re

import pytest
from conftest import ENGINE, VIEWPORT, keep_coverage, open_page
from playwright.sync_api import expect

from moolakata.dev.waits import eventually

# The positions grid's columns: the tick box, then Instrument, Account, Quantity, Market Value,
# Unrealized, Held. The transactions grid's: the tick box, Date, Payee, Account, Amount.
INSTRUMENT, QUANTITY, HELD = 1, 3, 6
AMOUNT = 4


def grid(page, demo: str):
    return page.locator(f"[data-demo='{demo}'] .data-grid").first


def cell(page, demo: str, row: int, col: int):
    """A cell of a demo's own grid (not one of a grid inside a row's body), by its row and column:
    each grid's cells carry its own id before their place."""
    g = grid(page, demo)
    uid = g.locator(".grid-head [data-at]").first.get_attribute("data-at").split(":")[0]
    return g.locator(f"[data-at='{uid}:{row}:{col}']")


def report(page, demo: str):
    return page.locator(f"[data-report='{demo}'] code")


def reported(page, demo: str):
    return json.loads(report(page, demo).inner_text())


def columns(page):
    """The open column menu's Columns submenu, opened by the pointer resting on its item."""
    page.get_by_role("menu").first.get_by_role("menuitem", name="Columns").hover()
    sub = page.get_by_role("menu", name="Columns")
    sub.wait_for()
    return sub


def headers(page, demo: str) -> list[str]:
    row = grid(page, demo).locator(".grid-hrow").last
    return [t.strip() for t in row.locator(".grid-hlabel").all_inner_texts()]


def test_one_cell_is_in_the_tab_order_and_the_arrows_move_it(page, kit):
    open_page(page, kit, "grid")
    expect(cell(page, "held", 0, 0)).to_have_attribute("tabindex", "0")
    assert grid(page, "held").locator("[tabindex='0']").count() == 1
    cell(page, "held", 0, INSTRUMENT).click()
    for key, where in [
        ("ArrowRight", (0, 2)),
        ("ArrowDown", (1, 2)),
        ("End", (1, HELD)),
        ("Home", (1, 0)),
        ("ArrowUp", (0, 0)),
        ("ArrowUp", (-1, 0)),
        ("ArrowLeft", (-1, 0)),
    ]:
        page.keyboard.press(key)
        expect(cell(page, "held", *where)).to_be_focused()
    assert grid(page, "held").locator("[tabindex='0']").count() == 1


def test_ctrl_end_reaches_the_last_row_drawn_where_it_is(page, kit):
    open_page(page, kit, "grid")
    cell(page, "held", 0, INSTRUMENT).click()
    page.keyboard.press("Control+End")
    last = cell(page, "held", 1999, HELD)
    expect(last).to_be_focused()
    expect(last.locator("xpath=..")).to_have_attribute("aria-rowindex", "2001")
    page.keyboard.press("Control+Home")
    expect(cell(page, "held", 0, 0)).to_be_focused()


def test_enter_on_a_header_sorts_by_it_and_says_so(page, kit):
    open_page(page, kit, "grid")
    cell(page, "held", 0, 4).click()
    page.keyboard.press("ArrowUp")
    head = cell(page, "held", -1, 4)
    expect(head).to_be_focused()
    page.keyboard.press("Enter")
    expect(head).to_have_attribute("aria-sort", "ascending")
    expect(report(page, "held")).to_contain_text('"id":"value","desc":false')
    page.keyboard.press("Enter")
    expect(head).to_have_attribute("aria-sort", "descending")
    # A click on another header sorts by that one alone.
    cell(page, "held", -1, HELD).locator(".grid-hlabel").click()
    expect(cell(page, "held", -1, HELD)).to_have_attribute("aria-sort", "ascending")
    expect(head).not_to_have_attribute("aria-sort", "ascending")


def test_a_row_opens_to_a_grid_of_its_own_and_the_rows_below_make_room(page, kit):
    open_page(page, kit, "grid")
    first = cell(page, "held", 0, INSTRUMENT)
    below = cell(page, "held", 1, INSTRUMENT)
    top_before = below.bounding_box()["y"]
    first.click()
    page.keyboard.press("Enter")
    body = grid(page, "held").locator(".grid-body").first
    expect(body).to_be_visible()
    inner = body.locator(".data-grid")
    expect(inner).to_have_attribute("aria-readonly", "true")
    expect(inner.locator("[role='columnheader']")).to_have_count(4)
    expect(first.locator("xpath=..")).to_have_attribute("aria-expanded", "true")
    expect(report(page, "held")).to_contain_text('"opened":["p0"]')
    # The next row starts where the body ends, once both are laid out.
    eventually(
        lambda: (
            abs(
                below.bounding_box()["y"]
                - (body.bounding_box()["y"] + body.bounding_box()["height"])
            )
            <= 3
        )
    )
    assert below.bounding_box()["y"] - top_before > 60
    # The row after the body is numbered after it.
    expect(below.locator("xpath=..")).to_have_attribute("aria-rowindex", "4")
    page.keyboard.press("Enter")
    expect(grid(page, "held").locator(".grid-body")).to_have_count(0)
    eventually(lambda: abs(below.bounding_box()["y"] - top_before) <= 2)
    # The toggle is the pointer's way to Enter: the keyboard stays in its cell.
    below.click()
    first.locator(".grid-toggle").click()
    expect(grid(page, "held").locator(".grid-body")).to_have_count(1)
    expect(first).to_be_focused()


def test_the_keys_go_into_a_rows_grid_and_back_out(page, kit):
    open_page(page, kit, "grid")
    cell(page, "held", 0, INSTRUMENT).click()
    page.keyboard.press("Enter")
    page.keyboard.press("ArrowDown")
    body = grid(page, "held").locator(".grid-bodycell").first
    expect(body).to_be_focused()
    page.keyboard.press("Enter")
    inner = body.locator(".data-grid")
    expect(inner.locator("[data-at$=':0:0']")).to_be_focused()
    # The arrows are the inner grid's while the focus is in it.
    page.keyboard.press("ArrowRight")
    expect(inner.locator("[data-at$=':0:1']")).to_be_focused()
    page.keyboard.press("Escape")
    expect(body).to_be_focused()
    page.keyboard.press("ArrowDown")
    expect(cell(page, "held", 1, 0)).to_be_focused()
    page.keyboard.press("ArrowUp")
    expect(body).to_be_focused()
    page.keyboard.press("ArrowUp")
    expect(cell(page, "held", 0, 0)).to_be_focused()


def test_rows_are_ticked_by_space_shift_and_the_header(page, kit):
    open_page(page, kit, "grid")
    cell(page, "held", 0, INSTRUMENT).click()
    page.keyboard.press("Space")
    expect(report(page, "held")).to_have_text('{"ticked":1}')
    expect(cell(page, "held", 0, INSTRUMENT).locator("xpath=..")).to_have_class("grid-row ticked")
    # The second row can't be ticked (canTick): its box is off, Space passes it over, and a
    # range ticked across it leaves it out.
    second = cell(page, "held", 1, INSTRUMENT).locator("xpath=..")
    expect(second.locator(".grid-tick")).to_be_disabled()
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Space")
    expect(report(page, "held")).to_have_text('{"ticked":1}')
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Shift+Space")
    expect(report(page, "held")).to_have_text('{"ticked":2}')
    expect(second).not_to_have_class("grid-row ticked")
    head = grid(page, "held").locator(".grid-head .grid-tick")
    assert head.evaluate("e => e.indeterminate")
    head.click()
    expect(report(page, "held")).to_have_text('{"ticked":2000}')
    expect(head).to_be_checked()
    head.click()
    expect(report(page, "held")).to_have_text('{"ticked":0}')


def test_all_of_a_list_not_yet_fetched_is_ticked_and_one_unticked(page, kit):
    open_page(page, kit, "grid")
    expect(cell(page, "paged", 0, 1)).not_to_have_text("")
    grid(page, "paged").locator(".grid-head .grid-tick").click()
    expect(report(page, "paged")).to_have_text('{"ticked":50000,"all":true}')
    cell(page, "paged", 0, 1).click()
    page.keyboard.press("Control+End")
    expect(cell(page, "paged", 49999, AMOUNT)).to_be_focused()
    # A row fetched only now is ticked, being one of all.
    expect(cell(page, "paged", 49999, 0).locator("input")).to_be_checked()
    page.keyboard.press("Space")
    expect(report(page, "paged")).to_have_text('{"ticked":49999,"all":true}')


def test_the_frozen_column_and_total_stay_as_the_rest_scrolls(page, kit):
    page.set_viewport_size({"width": 1000, "height": 900})
    open_page(page, kit, "grid")
    g = grid(page, "held")
    name = cell(page, "held", 0, INSTRUMENT)
    qty = cell(page, "held", 0, QUANTITY)
    x_name, x_qty = name.bounding_box()["x"], qty.bounding_box()["x"]
    g.locator(".grid-scroll").evaluate("s => s.scrollLeft = 200")
    eventually(lambda: qty.bounding_box()["x"] < x_qty - 150)
    assert abs(name.bounding_box()["x"] - x_name) <= 1
    total = g.locator(".grid-foot")
    bottom = g.bounding_box()["y"] + g.bounding_box()["height"]
    assert abs(total.bounding_box()["y"] + total.bounding_box()["height"] - bottom) <= 2
    g.locator(".grid-scroll").evaluate("s => s.scrollTop = 5000")
    assert abs(total.bounding_box()["y"] + total.bounding_box()["height"] - bottom) <= 2
    expect(total).to_contain_text("2000 positions")


def test_a_row_carries_its_records_id_and_a_total_or_a_groups_header_none(page, kit):
    """S17.3.10.6: each row's key is drawn as its `data-id` (the row's own id where the grid is
    given no key), so a test finds a row by its record's id; a frozen total and a group's header
    carry none."""
    open_page(page, kit, "grid")
    rows = grid(page, "held").locator(".grid-item > .grid-row")
    expect(rows.first).to_have_attribute("data-id", re.compile(r"^p\d+$"))
    ids = rows.evaluate_all("rs => rs.map((r) => r.dataset.id)")
    assert len(set(ids)) == len(ids) > 1
    # The row of the second position, the one its tick box is off for (canTick, by its id).
    expect(grid(page, "held").locator("[data-id='p1'] .grid-tick")).to_be_disabled()
    expect(grid(page, "held").locator("[data-id='p0'] .grid-tick")).to_be_enabled()
    total = grid(page, "held").locator(".grid-foot .grid-row")
    expect(total).to_contain_text("2000 positions")
    assert total.get_attribute("data-id") is None
    g = grid(page, "grouped")
    g.scroll_into_view_if_needed()
    head = g.locator(".grid-grouprow").first
    expect(head).to_contain_text("Dec 1, 2026")
    assert head.get_attribute("data-id") is None
    # The day's rows under it: the transactions 0, 3, 6 and on, by their ids.
    day = g.locator(".grid-item:not(.grid-groupitem) > .grid-row")
    expect(day.first).to_have_attribute("data-id", "t0")
    expect(day.nth(1)).to_have_attribute("data-id", "t3")


def test_a_column_is_resized_by_its_edge(page, kit):
    open_page(page, kit, "grid")
    head = cell(page, "held", -1, QUANTITY)
    before = head.bounding_box()["width"]
    edge = head.locator(".grid-resize").bounding_box()
    page.mouse.move(edge["x"] + 3, edge["y"] + 10)
    page.mouse.down()
    page.mouse.move(edge["x"] + 63, edge["y"] + 10, steps=6)
    page.mouse.up()
    eventually(lambda: abs(head.bounding_box()["width"] - (before + 60)) <= 3)
    assert abs(cell(page, "held", 0, QUANTITY).bounding_box()["width"] - (before + 60)) <= 3
    assert reported(page, "held")["layout"]["sizes"]["quantity"] >= before + 57


def test_a_column_is_dragged_to_a_new_place(page, kit):
    open_page(page, kit, "grid")
    held = cell(page, "held", -1, HELD).locator(".grid-hlabel").bounding_box()
    qty = cell(page, "held", -1, QUANTITY).bounding_box()
    page.mouse.move(held["x"] + 5, held["y"] + 5)
    page.mouse.down()
    page.mouse.move(qty["x"] + 10, qty["y"] + 5, steps=8)
    page.mouse.up()
    assert headers(page, "held")[:4] == ["Instrument", "Account", "Held", "Quantity"]
    # The click that ends a drag doesn't sort.
    expect(grid(page, "held").locator("[aria-sort]")).to_have_count(0)
    assert "days" in reported(page, "held")["layout"]["order"]


def test_the_column_menu_hides_shows_pins_and_moves(page, kit):
    open_page(page, kit, "grid")
    cell(page, "held", 0, HELD).click()
    page.keyboard.press("ArrowUp")
    page.keyboard.press("Alt+ArrowDown")
    # The menu opens under the column's header, its first item focused.
    menu = page.get_by_role("menu")
    head_box = cell(page, "held", -1, HELD).bounding_box()
    assert abs(menu.bounding_box()["y"] - (head_box["y"] + head_box["height"] + 4)) <= 2
    expect(menu.get_by_role("menuitem").first).to_be_focused()
    page.keyboard.press("Escape")
    expect(cell(page, "held", -1, HELD)).to_be_focused()
    page.keyboard.press("Alt+ArrowDown")
    columns(page).get_by_role("menuitemcheckbox", name="Held").click()
    expect(grid(page, "held")).to_have_attribute("aria-colcount", "6")
    assert "Held" not in headers(page, "held")
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    cell(page, "held", -1, QUANTITY).locator(".grid-hmenu").click()
    columns(page).get_by_role("menuitemcheckbox", name="Held").click()
    expect(grid(page, "held")).to_have_attribute("aria-colcount", "7")
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    cell(page, "held", -1, QUANTITY).locator(".grid-hmenu").click()
    page.get_by_role("menu").first.get_by_role("menuitem", name="Move").hover()
    page.get_by_role("menu", name="Move").get_by_role("menuitem", name="Pin right").click()
    assert headers(page, "held")[-1] == "Quantity"
    expect(grid(page, "held").locator(".grid-hcell.pin-end")).to_have_text("Quantity⋮")
    # Ctrl+Shift+arrows move a column among its siblings, from its header.
    cell(page, "held", -1, 2).click()
    page.keyboard.press("Control+Shift+ArrowRight")
    assert headers(page, "held")[:3] == ["Instrument", "Market Value", "Account"]


def test_grouped_headers_and_merged_cells_name_their_spans(page, kit):
    open_page(page, kit, "grid")
    g = grid(page, "report")
    expect(g.locator(".grid-hrow")).to_have_count(2)
    q1 = g.locator(".grid-group", has_text="Q1")
    expect(q1).to_have_attribute("aria-colspan", "4")
    expect(cell(page, "report", 0, 0).locator("xpath=..")).to_have_attribute("aria-rowindex", "3")
    account = cell(page, "report", 0, 0)
    expect(account).to_have_attribute("aria-rowspan", "25")
    expect(account).to_contain_text("Global Checking")
    # A subtotal's label runs across Account and Category.
    g.locator(".grid-scroll").evaluate("s => s.scrollTop = 37 * 20")
    sub = cell(page, "report", 25, 0)
    expect(sub).to_have_attribute("aria-colspan", "2")
    expect(sub).to_contain_text("subtotal")
    # The merged cell is as tall as the rows it spans.
    g.locator(".grid-scroll").evaluate("s => s.scrollTop = 0")
    row_h = cell(page, "report", 1, 1).bounding_box()["height"]
    assert account.bounding_box()["height"] > 20 * row_h


def test_a_merged_cell_whose_first_row_scrolled_away_is_drawn_clipped(page, kit):
    open_page(page, kit, "grid")
    g = grid(page, "report")
    g.locator(".grid-scroll").evaluate("s => s.scrollTop = 37 * 17")
    eventually(lambda: g.locator("[data-index='0']").count() == 0)
    first = int(g.locator(".grid-item").first.get_attribute("data-index"))
    clipped = cell(page, "report", first, 0)
    expect(clipped).to_contain_text("Global Checking")
    expect(clipped).to_have_attribute("aria-rowspan", str(25 - first))


def test_frozen_columns_hold_both_edges_of_a_wide_grid(page, kit):
    open_page(page, kit, "grid")
    g = grid(page, "report")
    category = cell(page, "report", 0, 1)
    year = g.locator(".grid-hcell.pin-end")
    x_cat, x_year = category.bounding_box()["x"], year.bounding_box()["x"]
    g.locator(".grid-scroll").evaluate("s => s.scrollLeft = s.scrollWidth")
    eventually(lambda: g.locator(".grid-scroll").evaluate("s => s.scrollLeft") > 200)
    assert abs(category.bounding_box()["x"] - x_cat) <= 1
    assert abs(year.bounding_box()["x"] - x_year) <= 1


def test_cells_are_selected_in_ranges_by_drag_and_shift(page, kit):
    open_page(page, kit, "grid")
    g = grid(page, "report")
    g.scroll_into_view_if_needed()
    start = cell(page, "report", 0, 2).bounding_box()
    end = cell(page, "report", 2, 4).bounding_box()
    page.mouse.move(start["x"] + 10, start["y"] + 10)
    page.mouse.down()
    page.mouse.move(end["x"] + 10, end["y"] + 10, steps=6)
    page.mouse.up()
    expect(g.locator(".grid-cell.sel")).to_have_count(9)
    assert reported(page, "report") == {"from": ["0:Groceries", "jan"], "to": ["0:Fuel", "mar"]}
    cell(page, "report", 0, 2).focus()
    page.keyboard.press("Shift+ArrowDown")
    expect(g.locator(".grid-cell.sel")).to_have_count(12)
    page.keyboard.press("ArrowRight")
    expect(g.locator(".grid-cell.sel")).to_have_count(0)


def test_rows_are_put_in_order_by_alt_arrows_and_by_drag(page, kit):
    open_page(page, kit, "grid")
    cell(page, "order", 0, 1).click()
    page.keyboard.press("Alt+ArrowDown")
    assert reported(page, "order")[:3] == ["Groceries", "Housing", "Utilities"]
    expect(cell(page, "order", 1, 1)).to_be_focused()
    grid(page, "order").scroll_into_view_if_needed()
    handle = cell(page, "order", 0, 0).locator(".grid-handle").bounding_box()
    target = cell(page, "order", 3, 1).bounding_box()
    page.mouse.move(handle["x"] + 4, handle["y"] + 4)
    page.mouse.down()
    page.mouse.move(target["x"] + 10, target["y"] + target["height"] - 4, steps=8)
    page.mouse.up()
    assert reported(page, "order")[:4] == ["Housing", "Utilities", "Transport", "Groceries"]


def test_a_long_list_is_fetched_as_it_comes_into_view_and_drawn_only_there(page, kit):
    open_page(page, kit, "grid")
    g = grid(page, "paged")
    expect(cell(page, "paged", 0, 2)).not_to_have_text("")
    expect(g).to_have_attribute("aria-rowcount", "50001")
    cell(page, "paged", 0, 2).click()
    page.keyboard.press("Control+End")
    expect(cell(page, "paged", 49999, AMOUNT)).to_be_focused()
    expect(cell(page, "paged", 49999, 2)).not_to_have_text("")
    expect(g.locator(".grid-row.loading")).to_have_count(0)
    assert g.locator(".grid-item").count() < 60


def test_the_server_sorts_a_list_fetched_as_it_comes_into_view(page, kit):
    open_page(page, kit, "grid")
    expect(cell(page, "paged", 0, 1)).to_have_text("Dec 1, 2026")
    cell(page, "paged", -1, 1).locator(".grid-hlabel").click()
    expect(report(page, "paged")).to_contain_text('"id":"date","desc":false')
    expect(cell(page, "paged", 0, 1)).not_to_have_text("Dec 1, 2026")
    expect(cell(page, "paged", 0, 1)).to_contain_text("2020")


def test_an_amount_is_edited_in_its_cell_enter_keeps_and_escape_drops(page, kit):
    open_page(page, kit, "grid")
    amount = cell(page, "paged", 0, AMOUNT)
    expect(amount).not_to_have_text("")
    before = amount.inner_text()
    amount.click()
    page.keyboard.press("Enter")
    expect(amount.locator("input")).to_be_focused()
    page.keyboard.press("Control+A")
    page.keyboard.type("-12.34")
    page.keyboard.press("Enter")
    expect(amount.locator("input")).to_have_count(0)
    expect(amount).to_be_focused()
    expect(amount).to_contain_text("12.34")
    expect(report(page, "paged")).to_contain_text('"kept":"t0"')
    page.keyboard.press("ArrowDown")
    nxt = cell(page, "paged", 1, AMOUNT)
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


def test_an_empty_grid_says_so_and_keeps_the_keyboard_on_its_header(page, kit):
    open_page(page, kit, "grid")
    g = grid(page, "empty")
    expect(g).to_contain_text("No instruments on the watchlist yet.")
    expect(g).to_have_attribute("aria-rowcount", "1")
    head = cell(page, "empty", -1, 0)
    head.click()
    page.keyboard.press("ArrowDown")
    expect(head).to_be_focused()


def test_rows_that_didnt_load_say_why_and_load_on_try_again(page, kit):
    open_page(page, kit, "grid")
    g = grid(page, "failed")
    expect(g).to_contain_text("These rows did not load: the server is not answering.")
    g.get_by_role("button", name="Try Again").click()
    expect(g).to_have_attribute("aria-rowcount", "41")
    expect(cell(page, "failed", 0, 1)).to_contain_text("Global Market")
    expect(g.get_by_role("button", name="Try Again")).to_have_count(0)


def test_a_read_grid_edits_nothing_and_marks_a_refused_value(page, kit):
    open_page(page, kit, "grid")
    g = grid(page, "read")
    expect(g).to_have_attribute("aria-readonly", "true")
    amount = cell(page, "read", 0, 3)
    amount.click()
    page.keyboard.press("Enter")
    page.keyboard.press("F2")
    amount.dblclick()
    expect(g.locator("input")).to_have_count(0)
    bad = cell(page, "read", 2, 3)
    expect(bad).to_have_attribute("aria-invalid", "true")
    expect(bad).to_have_attribute(
        "data-tip", "An amount of a transfer must be negative: refused at Save."
    )
    expect(g.locator(".grid-resize")).to_have_count(0)


def test_a_gallery_card_still_coming_is_a_placeholder_with_no_id(page, kit):
    """A gallery's card carries its record's id as data-id (S17.3.10.6), row.id where no rowKey
    is given; one whose block hasn't come is the placeholder, and carries none."""
    open_page(page, kit, "grid")
    demo = page.locator("[data-demo='gallery']")
    demo.scroll_into_view_if_needed()
    cards = demo.locator(".gallery [role='listitem']")
    expect(cards).to_have_count(12)
    expect(demo.locator(".gallery [role='listitem'][data-id]")).to_have_count(4)
    expect(cards.nth(0)).to_have_attribute("data-id", "c0")
    waiting = demo.locator(".gallery [role='listitem']:not([data-id])")
    expect(waiting).to_have_count(8)
    expect(waiting.first).to_have_text("Loading…")
    demo.get_by_role("button", name="Load the Rest").click()
    expect(waiting).to_have_count(0)
    expect(cards.nth(11)).to_have_attribute("data-id", "c11")
    expect(cards.nth(11)).to_have_text("Receipt 12")


def test_the_grids_name_their_parts_for_screen_readers(page, kit):
    open_page(page, kit, "grid")
    g = grid(page, "held")
    expect(g).to_have_attribute("role", "grid")
    expect(g).to_have_attribute("aria-label", "Open positions")
    expect(g).to_have_attribute("aria-rowcount", "2002")
    expect(g).to_have_attribute("aria-colcount", "7")
    expect(g).to_have_attribute("aria-multiselectable", "true")
    expect(g.locator(".grid-hrow [role='columnheader']")).to_have_count(7)
    expect(cell(page, "held", 0, 3)).to_have_attribute("role", "gridcell")
    expect(cell(page, "held", 0, 3)).to_have_attribute("aria-colindex", "4")
    expect(cell(page, "held", 0, 3)).to_have_attribute("aria-selected", "false")
    expect(cell(page, "held", 0, 0).locator("xpath=..")).to_have_attribute("aria-rowindex", "2")
    expect(g.locator(".grid-foot [role='row']")).to_have_attribute("aria-rowindex", "2002")


def test_a_screen_reader_hears_each_part_by_its_role_name_and_state(page, kit):
    """What a screen reader is given, in each engine (S12.20.14): the header's names are its
    words alone, a ticked row's cells say so, an opened row says it is open."""
    open_page(page, kit, "grid")
    cell(page, "held", 0, INSTRUMENT).click()
    page.keyboard.press("Space")
    page.keyboard.press("Enter")
    expect(grid(page, "held")).to_match_aria_snapshot("""
        - grid "Open positions":
          - rowgroup:
            - row:
              - columnheader "Select all rows":
                - checkbox "Select all rows" [checked=mixed]
              - columnheader "Instrument":
                - button "Menu of Instrument"
              - columnheader "Account"
              - columnheader "Held"
          - row [expanded]:
            - gridcell "Select row" [selected]:
              - checkbox "Select row" [checked]
            - gridcell "AAA0 Global Global Index Fund" [selected]
            - gridcell "297" [selected]
          - row "Lots of AAA0":
            - gridcell "Lots of AAA0":
              - grid "Lots of AAA0":
                - rowgroup:
                  - row:
                    - columnheader "Acquired"
                - row:
                  - gridcell "May 20, 2020"
          - row [expanded=false]:
            - gridcell "Select row" [selected=false]:
              - checkbox "Select row" [checked=false]
        """)


@pytest.mark.skipif(
    ENGINE != "chromium", reason="the accessibility tree is read by Chromium's own protocol"
)
def test_chromiums_own_accessibility_tree_has_the_grids_roles_names_and_states(page, kit):
    """The tree Chrome and Edge hand a screen reader, not Playwright's reading of the page."""
    open_page(page, kit, "grid")
    cell(page, "held", 0, INSTRUMENT).click()
    page.keyboard.press("Space")
    page.keyboard.press("Enter")
    expect(grid(page, "held").locator(".grid-body")).to_have_count(1)
    nodes = page.context.new_cdp_session(page).send("Accessibility.getFullAXTree")["nodes"]

    def said(n):
        props = {p["name"]: p["value"].get("value") for p in n.get("properties", [])}
        return n["role"]["value"], n.get("name", {}).get("value", ""), props

    seen = [said(n) for n in nodes if not n.get("ignored")]
    grid_ = next(s for s in seen if s[:2] == ("grid", "Open positions"))
    assert grid_[2]["multiselectable"] is True
    heads = [name for role, name, _ in seen if role == "columnheader"]
    for words in ["Instrument", "Account", "Quantity", "Market Value", "Unrealized", "Held"]:
        assert words in heads
    assert not [h for h in heads if "Menu of" in h]
    assert ("checkbox", "Select all rows") in [
        s[:2] for s in seen if s[2].get("checked") == "mixed"
    ]
    opened = [s for s in seen if s[0] == "row" and s[2].get("expanded") is True]
    assert len(opened) == 1 and "AAA0" in opened[0][1]
    # The row says it is open; its cell is read by its words, no toggle's name before them.
    assert ("gridcell", "AAA0 Global Global Index Fund") in [s[:2] for s in seen]
    assert not [s for s in seen if s[0] == "button" and s[1] in ("Open", "Close")]
    ticked = [s for s in seen if s[0] == "gridcell" and s[2].get("selected") is True]
    assert len(ticked) == 7  # the ticked row's cells, its tick box's among them
    lots = next(s for s in seen if s[:2] == ("grid", "Lots of AAA0"))
    assert lots[2]["readonly"] is True


def test_page_up_and_down_go_a_screenful_and_tab_leaves_the_grid(page, kit):
    open_page(page, kit, "grid")
    g = grid(page, "held")
    cell(page, "held", 0, INSTRUMENT).click()
    # A screenful: the rows the grid's window holds, less one kept in sight.
    shown = g.locator(".grid-scroll").evaluate(
        "(s) => Math.floor(s.clientHeight / parseFloat("
        "getComputedStyle(s.closest('.data-grid')).getPropertyValue('--grid-row-h'))) - 1"
    )
    assert shown > 3
    page.keyboard.press("PageDown")
    expect(cell(page, "held", shown, INSTRUMENT)).to_be_focused()
    page.keyboard.press("PageDown")
    expect(cell(page, "held", 2 * shown, INSTRUMENT)).to_be_focused()
    page.keyboard.press("PageUp")
    expect(cell(page, "held", shown, INSTRUMENT)).to_be_focused()
    page.keyboard.press("PageUp")
    page.keyboard.press("PageUp")
    # Page Up stops at the first row, short of the header.
    expect(cell(page, "held", 0, INSTRUMENT)).to_be_focused()
    # Page Down stops at the last row, short of the total at the foot.
    page.keyboard.press("Control+End")
    page.keyboard.press("PageDown")
    expect(cell(page, "held", 1999, HELD)).to_be_focused()
    # Not changing a cell, Tab leaves the grid; Shift+Tab comes back to the cell it left.
    page.keyboard.press("Tab")
    eventually(lambda: not g.evaluate("(g) => g.contains(document.activeElement)"))
    page.keyboard.press("Shift+Tab")
    expect(cell(page, "held", 1999, HELD)).to_be_focused()


def test_the_header_stays_above_a_merged_cell_scrolled_under_it(page, kit):
    open_page(page, kit, "grid")
    g = grid(page, "report")
    g.scroll_into_view_if_needed()
    g.locator(".grid-scroll").evaluate("s => s.scrollTop = 300")
    head = cell(page, "report", -1, 0)
    eventually(lambda: g.locator("[data-index='0']").count() > 0)
    box = head.bounding_box()
    on_top = page.evaluate(
        "([x, y]) => document.elementFromPoint(x, y)?.closest('.grid-head') !== null",
        [box["x"] + box["width"] / 2, box["y"] + box["height"] / 2],
    )
    assert on_top


def top(loc) -> float:
    """An element's top, or NaN while it isn't drawn (a wait reads it again)."""
    box = loc.bounding_box() if loc.count() == 1 else None
    return box["y"] if box else float("nan")


def bottom(loc) -> float:
    box = loc.bounding_box() if loc.count() == 1 else None
    return box["y"] + box["height"] if box else float("nan")


def stuck(page):
    return grid(page, "grouped").locator(".grid-stuck .grid-row")


def test_a_groups_header_leads_its_rows_and_stays_at_the_top_until_its_last_row(page, kit):
    open_page(page, kit, "grid")
    g = grid(page, "grouped")
    g.scroll_into_view_if_needed()
    first = cell(page, "grouped", 0, 0)
    expect(first).to_have_attribute("aria-colspan", "3")
    expect(first).to_contain_text("Dec 1, 2026")
    expect(first).to_contain_text("7 transactions")
    expect(stuck(page)).to_have_count(0)
    scroll = g.locator(".grid-scroll")

    def head_bottom():
        box = g.locator(".grid-head").bounding_box()
        return box["y"] + box["height"]

    # Its first rows scrolled away: the day's header stays under the grid's.
    scroll.evaluate("s => s.scrollTop = 120")
    expect(stuck(page)).to_contain_text("Dec 1, 2026")
    eventually(lambda: abs(top(stuck(page)) - head_bottom()) <= 2)
    # Its last row (the 8th, after the header) pushes it up: the header's foot goes no lower
    # than that row's foot, and the two go off together.
    scroll.evaluate("s => s.scrollTop = 262")
    last = cell(page, "grouped", 7, 0)
    eventually(lambda: abs(bottom(stuck(page)) - bottom(last)) <= 2)
    assert top(stuck(page)) < head_bottom()
    # Past it, the next day's header is the one kept at the top.
    scroll.evaluate("s => s.scrollTop = 400")
    expect(stuck(page)).to_contain_text("Nov 30, 2026")


def test_the_keys_cross_a_groups_header_keeping_their_column(page, kit):
    open_page(page, kit, "grid")
    cell(page, "grouped", 1, 2).click()
    page.keyboard.press("ArrowUp")
    head = cell(page, "grouped", 0, 2)
    expect(head).to_be_focused()
    expect(head).to_have_class("grid-groupcell")
    page.keyboard.press("ArrowDown")
    expect(cell(page, "grouped", 1, 2)).to_be_focused()
    # The last row: its place counts every day's header row before it.
    rows = int(grid(page, "grouped").get_attribute("aria-rowcount")) - 1
    assert rows == 600 + 90
    page.keyboard.press("Control+End")
    expect(cell(page, "grouped", rows - 1, 2)).to_be_focused()


def test_a_growing_column_resized_takes_the_width_given_narrower_or_wider(page, kit):
    open_page(page, kit, "grid")
    grid(page, "paged").scroll_into_view_if_needed()
    payee = cell(page, "paged", -1, 2)
    for by in (-60, 40):
        before = payee.bounding_box()["width"]
        edge = payee.locator(".grid-resize").bounding_box()
        page.mouse.move(edge["x"] + 3, edge["y"] + 10)
        page.mouse.down()
        page.mouse.move(edge["x"] + 3 + by, edge["y"] + 10, steps=6)
        page.mouse.up()
        eventually(lambda b=before, d=by: abs(payee.bounding_box()["width"] - (b + d)) <= 3)


def settled_y(loc):
    """Where an element is once the grid has done drawing after a scroll: drawn once, and at
    the same place on two reads (the rows drawn may still change, and the cell with them)."""
    seen = []

    def still():
        box = loc.bounding_box() if loc.count() == 1 else None
        seen.append(box and box["y"])
        return len(seen) > 1 and seen[-1] is not None and seen[-1] == seen[-2]

    eventually(still)
    return seen[-1]


def test_a_merged_cell_drawn_by_a_later_row_stays_where_it_is_and_once(page, kit):
    open_page(page, kit, "grid")
    g = grid(page, "report")
    g.scroll_into_view_if_needed()
    scroll = g.locator(".grid-scroll")
    label = g.locator(".grid-cell.spans", has_text="Global Checking ••1000")
    tops = []
    for px in (37 * 17, 37 * 20):
        scroll.evaluate(f"s => s.scrollTop = {px}")
        eventually(lambda: g.locator("[data-index='0']").count() == 0)
        tops.append(settled_y(label))
    # It moves with the rows, as one cell would: three rows up for three rows scrolled.
    assert abs((tops[0] - tops[1]) - 37 * 3) <= 2
    # Its label stays under the grid's header while the cell shows, and goes off with its end.
    words = label.locator(".grid-spanlabel")
    head = g.locator(".grid-head")
    under = head.bounding_box()["y"] + head.bounding_box()["height"]
    assert under <= settled_y(words) <= under + 20
    scroll.evaluate("s => s.scrollTop = 37 * 24 + 30")
    assert settled_y(words) < under
    box = label.bounding_box()
    assert (
        words.bounding_box()["y"] + words.bounding_box()["height"] <= box["y"] + box["height"] + 1
    )


def test_a_dragged_row_and_a_dragged_column_follow_the_pointer_leaving_the_line_in_sight(page, kit):
    open_page(page, kit, "grid")
    accent = page.evaluate(
        "() => { const e = document.createElement('i'); e.style.color = 'var(--accent)';"
        " document.body.append(e); const c = getComputedStyle(e).color; e.remove(); return c; }"
    )
    grid(page, "order").scroll_into_view_if_needed()
    handle = cell(page, "order", 0, 0).locator(".grid-handle").bounding_box()
    page.mouse.move(handle["x"] + 4, handle["y"] + 4)
    page.mouse.down()
    page.mouse.move(handle["x"] + 4, handle["y"] + 84, steps=6)
    ghost = page.locator(".grid-ghost")
    expect(ghost).to_have_count(1)
    expect(ghost).to_contain_text("Housing")
    # Below the pointer, 20px right of where the row is; bordered unlike the drop line.
    box = ghost.bounding_box()
    assert abs(box["y"] - (handle["y"] + 84 + 12)) <= 3
    assert abs(box["x"] - (cell(page, "order", 0, 0).bounding_box()["x"] + 20)) <= 3
    assert ghost.evaluate("e => getComputedStyle(e).borderTopColor") != accent
    page.mouse.up()
    expect(ghost).to_have_count(0)
    grid(page, "held").scroll_into_view_if_needed()
    head = cell(page, "held", -1, HELD)
    label = head.locator(".grid-hlabel").bounding_box()
    hbox = head.bounding_box()
    page.mouse.move(label["x"] + 5, label["y"] + 5)
    page.mouse.down()
    page.mouse.move(label["x"] - 95, label["y"] + 5, steps=6)
    expect(ghost).to_contain_text("Held")
    # Below the headers (its top at 90% of the header's height), the column faded meanwhile.
    assert abs(ghost.bounding_box()["y"] - (hbox["y"] + hbox["height"] * 0.9)) <= 2
    expect(head).to_have_class(re.compile(r"\bdragging\b"))
    expect(cell(page, "held", 0, HELD)).to_have_class(re.compile(r"\bdragging\b"))
    page.mouse.up()
    expect(ghost).to_have_count(0)


def test_a_headers_menu_button_is_after_its_words_in_every_column(page, kit):
    open_page(page, kit, "grid")
    for col in (INSTRUMENT, QUANTITY):
        head = cell(page, "held", -1, col)
        words = head.locator(".grid-hlabel").bounding_box()
        menu = head.locator(".grid-hmenu").bounding_box()
        assert menu["x"] >= words["x"] + words["width"]


def test_a_groups_kept_header_is_flush_under_the_grids_from_the_first_pixel(page, kit):
    open_page(page, kit, "grid")
    g = grid(page, "grouped")
    g.scroll_into_view_if_needed()
    scroll = g.locator(".grid-scroll")
    head = g.locator(".grid-head .grid-hrow").last
    for px in (1, 4, 12, 30):
        scroll.evaluate(f"s => s.scrollTop = {px}")
        eventually(lambda: stuck(page).count() == 1 and abs(top(stuck(page)) - bottom(head)) <= 1.5)


def test_a_headers_edges_menu_and_words_sit_where_they_line_up(page, kit):
    open_page(page, kit, "grid")
    head = cell(page, "held", -1, QUANTITY)
    hbox = head.bounding_box()
    # The resize edge: over the line between this column and the next, 2px into this one.
    grip = head.locator(".grid-resize").bounding_box()
    assert abs(grip["x"] - (hbox["x"] + hbox["width"] - 2)) <= 1
    # The ⋮: 3px from the header's end.
    menu = head.locator(".grid-hmenu").bounding_box()
    assert abs((hbox["x"] + hbox["width"]) - (menu["x"] + menu["width"]) - 3) <= 1
    # A number's header words end where the figures under them end.
    words = head.locator(".grid-hlabel").bounding_box()
    figures = cell(page, "held", 0, QUANTITY).evaluate(
        "c => { const r = document.createRange(); r.selectNodeContents(c);"
        " return r.getBoundingClientRect().right; }"
    )
    assert abs((words["x"] + words["width"]) - figures) <= 1
    # The last column's edge stays inside it.
    last = cell(page, "held", -1, HELD)
    lbox = last.bounding_box()
    lgrip = last.locator(".grid-resize").bounding_box()
    assert lgrip["x"] + lgrip["width"] <= lbox["x"] + lbox["width"] + 0.5


def test_a_resize_let_go_over_the_header_doesnt_sort(page, kit):
    open_page(page, kit, "grid")
    head = cell(page, "held", -1, QUANTITY)
    edge = head.locator(".grid-resize").bounding_box()
    for by in (-40, 30):
        page.mouse.move(edge["x"] + 3, edge["y"] + 10)
        page.mouse.down()
        page.mouse.move(edge["x"] + 3 + by, edge["y"] + 10, steps=5)
        page.mouse.up()
    expect(grid(page, "held").locator("[aria-sort]")).to_have_count(0)
    # A click on the header afterwards still sorts.
    head.locator(".grid-hlabel").click()
    expect(head).to_have_attribute("aria-sort", "ascending")


def test_tab_while_editing_keeps_and_edits_the_next_cell_with_each_kits_field(page, kit):
    open_page(page, kit, "grid")
    first = cell(page, "edit", 0, 0)
    first.dblclick()
    payee = "Global Market"
    for name in ["Date", "Payee", "Category", "Tags", "Amount", "Shares", "Rate", "Reviewed"]:
        expect(page.get_by_label(f"{name} of {payee}")).to_be_focused()
        if name == "Payee":
            page.keyboard.press("Control+A")
            page.keyboard.type("Corner Shop")
        if name == "Tags":
            # Enter in the tag box adds the tag and doesn't end the edit.
            page.keyboard.type("coffee")
            page.keyboard.press("Enter")
            expect(page.get_by_label(f"Tags of {payee}")).to_be_focused()
        page.keyboard.press("Tab")
        if name == "Payee":
            # Kept as Tab moves on: the row's words follow it.
            expect(report(page, "edit")).to_contain_text('"value":"Corner Shop"')
            payee = "Corner Shop"
    # Past the row's last field, the next row's first.
    expect(page.get_by_label("Date of Pacific Hardware")).to_be_focused()
    page.keyboard.press("Shift+Tab")
    expect(page.get_by_label("Reviewed of Corner Shop")).to_be_focused()
    page.keyboard.press("Escape")
    reviewed = cell(page, "edit", 0, 7)
    expect(reviewed).to_be_focused()
    expect(cell(page, "edit", 0, 3)).to_have_text("coffee")
    # Not editing, Tab leaves the grid.
    page.keyboard.press("Tab")
    expect(grid(page, "edit").locator(":focus")).to_have_count(0)


def test_tab_past_the_last_editable_cell_ends_the_edit(page, kit):
    open_page(page, kit, "grid")
    last = cell(page, "edit", 11, 7)
    last.scroll_into_view_if_needed()
    last.click()
    page.keyboard.press("F2")
    expect(last.locator("button")).to_be_focused()
    page.keyboard.press("Tab")
    expect(last.locator("button")).to_have_count(0)
    expect(last).to_be_focused()


IN_SIGHT = """(el) => {
  const r = el.getBoundingClientRect();
  const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  return !!top && el.contains(top);
}"""


def test_keys_go_along_the_row_across_pinned_columns_and_scroll_each_cell_into_sight(page, kit):
    # Narrow enough that the middle columns scroll under Date (pinned to the start) and
    # Reviewed (pinned to the end).
    page.set_viewport_size({"width": 900, "height": 900})
    open_page(page, kit, "grid")
    first = cell(page, "edit", 0, 0)
    first.scroll_into_view_if_needed()
    first.click()
    steps = [
        *(("ArrowRight", c) for c in range(1, 8)),
        *(("ArrowLeft", c) for c in range(6, -1, -1)),
    ]
    for key, col in steps:
        page.keyboard.press(key)
        at = cell(page, "edit", 0, col)
        expect(at).to_be_focused()
        eventually(lambda at=at: at.evaluate(IN_SIGHT))
    page.keyboard.press("F2")
    for row, col, key in [
        *((0, c, "Tab") for c in range(1, 8)),
        (1, 0, "Tab"),
        (0, 7, "Shift+Tab"),
        *((0, c, "Shift+Tab") for c in range(6, -1, -1)),
    ]:
        page.keyboard.press(key)
        at = cell(page, "edit", row, col)
        expect(at.locator("input, select, button").first).to_be_focused()
        eventually(lambda at=at: at.evaluate(IN_SIGHT))


def _unclipped(pop):
    """The popup is drawn whole: near each corner, past its rounding, is the popup's own."""
    return pop.evaluate("""(el) => {
      const r = el.getBoundingClientRect(), n = 14;
      return [[r.left + n, r.top + n], [r.right - n, r.top + n], [r.left + n, r.bottom - n],
        [r.right - n, r.bottom - n]]
        .every(([x, y]) => el.contains(document.elementFromPoint(x, y)));
    }""")


def test_a_cells_calendar_and_tag_list_are_drawn_whole_over_the_grid(page, kit):
    open_page(page, kit, "grid")
    g = grid(page, "edit")
    g.scroll_into_view_if_needed()
    date_cell = cell(page, "edit", 0, 0)
    date_cell.dblclick()
    page.keyboard.press("ArrowDown")
    cal = date_cell.locator(".cal-pop")
    expect(cal).to_be_visible()
    # Far taller than the row it hangs from, and whole.
    assert cal.bounding_box()["height"] > 3 * date_cell.bounding_box()["height"]
    eventually(lambda: _unclipped(cal))
    # Picking a day still belongs to the cell: the edit goes on, with the day picked.
    cal.locator("[data-day]").first.click()
    expect(cal).to_have_count(0)
    expect(date_cell.locator("input")).to_be_focused()
    for name in ["Payee", "Category", "Tags"]:
        page.keyboard.press("Tab")
        expect(page.get_by_label(f"{name} of Global Market")).to_be_focused()
    tags = cell(page, "edit", 0, 3)
    expect(tags.locator("input")).to_be_focused()
    page.keyboard.type("w")
    listed = tags.locator(".tag-list")
    expect(listed).to_be_visible()
    eventually(lambda: _unclipped(listed))
    box, field = listed.bounding_box(), tags.locator(".tag-wrap").bounding_box()
    assert abs(box["width"] - field["width"]) <= 1 and abs(box["x"] - field["x"]) <= 1


def test_a_cells_calendar_goes_above_it_with_no_room_below_and_follows_a_scroll(page, kit):
    page.set_viewport_size({"width": 1440, "height": 700})
    open_page(page, kit, "grid")
    date_cell = cell(page, "edit", 0, 0)
    date_cell.scroll_into_view_if_needed()
    # The cell at the window's foot: the calendar opens above it.
    page.evaluate("(y) => window.scrollBy(0, y)", date_cell.bounding_box()["y"] - 640)
    date_cell.dblclick()
    page.keyboard.press("ArrowDown")
    cal = date_cell.locator(".cal-pop")
    expect(cal).to_be_visible()
    eventually(
        lambda: (
            cal.bounding_box()["y"] + cal.bounding_box()["height"] <= date_cell.bounding_box()["y"]
        )
    )
    eventually(lambda: _unclipped(cal))
    # The page scrolled, it keeps to its field: above it, or under it once there is room.
    field = date_cell.locator(".date-in")
    page.evaluate("() => window.scrollBy(0, -300)")

    def against_field():
        c, f = cal.bounding_box(), field.bounding_box()
        return (
            abs(c["y"] + c["height"] + 4 - f["y"]) <= 1
            or abs(c["y"] - 4 - (f["y"] + f["height"])) <= 1
        )

    eventually(against_field)
    page.evaluate("() => window.scrollBy(0, 400)")
    eventually(against_field)
    eventually(lambda: _unclipped(cal))


# G10's rows: Card ••9087's header (0), its rows Summit Pharmacy (1, reconciled), Cedar Market
# (2), Global Fuel (3, a favorite), Harbor Hardware (4, over $200); Checking's header (5) …;
# 17 rows in all, the Planned row frozen above (-2) and the Total at the foot (17). Its columns:
# Payee, Amount, Actions.
PAYEE, AMT, ACTIONS = 0, 1, 2


def _x(loc):
    box = loc.bounding_box()
    return box["x"], box["x"] + box["width"]


def test_tools_sit_at_a_places_start_its_end_and_beside_its_content(page, kit):
    open_page(page, kit, "grid")
    grid(page, "tools").scroll_into_view_if_needed()
    payee_head = cell(page, "tools", -1, PAYEE)
    label = payee_head.locator(".grid-hlabel")
    # A passive tool at the header's start; the caller's Copy before the ⋮, and Favorites first
    # (ordered after it) last.
    assert _x(payee_head.get_by_role("img", name="Who was paid"))[1] <= _x(label)[0]
    ends = [
        _x(payee_head.get_by_role("button", name=n))[0]
        for n in ["Copy the payees", "Menu of Payee", "Favorites first"]
    ]
    assert ends == sorted(ends) and ends[0] > _x(label)[1]
    # Beside a column of figures' content, before them; the header's words end where they do.
    amount_head = cell(page, "tools", -1, AMT)
    assert (
        _x(amount_head.get_by_role("img", name="In US dollars"))[1]
        <= _x(amount_head.locator(".grid-hlabel"))[0]
    )
    over = cell(page, "tools", 4, AMT)
    figures = over.locator(".grid-text")
    assert _x(over.get_by_role("img", name="Over $200"))[1] <= _x(figures)[0]
    # A row without a tool there keeps its figures where the others end.
    plain = cell(page, "tools", 2, AMT).evaluate(
        "(c) => { const r = document.createRange(); r.selectNodeContents(c);"
        " return r.getBoundingClientRect().right; }"
    )
    assert abs(_x(figures)[1] - plain) <= 1
    # After the words, in a column of words.
    payee = cell(page, "tools", 1, PAYEE)
    assert (
        _x(payee.get_by_role("button", name="Open Summit Pharmacy"))[0]
        >= _x(payee.locator(".grid-text"))[1]
    )
    # A favorite's passive star at its start; the row's actions, Remind me at the start.
    fav = cell(page, "tools", 3, PAYEE)
    assert _x(fav.get_by_role("img", name="A favorite"))[1] <= _x(fav.locator(".grid-text"))[0]
    acts = cell(page, "tools", 2, ACTIONS)
    xs = [
        _x(acts.get_by_role("button", name=n))[0] for n in ["Remind me", "Edit", "Copy", "Delete"]
    ]
    assert xs == sorted(xs)
    # A group's header and the frozen rows have theirs.
    group = cell(page, "tools", 0, 0)
    expect(group.get_by_role("img", name="An account")).to_be_visible()
    expect(group.get_by_role("button", name="Add to Card ••9087")).to_be_visible()
    total = cell(page, "tools", 17, AMT)
    assert (
        _x(total.get_by_role("button", name="Count again"))[1]
        <= _x(total.get_by_role("img", name="The sum of the rows"))[0]
    )
    expect(cell(page, "tools", -2, AMT).get_by_role("button", name="Count again")).to_be_visible()


def test_a_tool_shown_on_hover_waits_for_its_row_and_one_off_says_why(page, kit):
    open_page(page, kit, "grid")
    grid(page, "tools").scroll_into_view_if_needed()
    copy = cell(page, "tools", 2, ACTIONS).get_by_role("button", name="Copy")
    expect(copy).to_have_css("opacity", "0")
    cell(page, "tools", 2, PAYEE).hover()
    expect(copy).to_have_css("opacity", "1")
    # The group's Sync, and the ⋮, the same.
    sync = cell(page, "tools", 0, 0).get_by_role("button", name="Sync")
    expect(sync).to_have_css("opacity", "0")
    cell(page, "tools", 0, 0).hover()
    expect(sync).to_have_css("opacity", "1")
    # Off on a reconciled row: its tooltip says why, and pressing it does nothing.
    off = cell(page, "tools", 1, ACTIONS).get_by_role("button", name="Delete")
    expect(off).to_have_attribute("aria-disabled", "true")
    expect(off).to_have_attribute("data-tip", "Reconciled: it stays")
    off.click(force=True)
    expect(off).to_be_focused()
    expect(report(page, "tools")).to_have_text("nothing yet")
    # A passive tool is never a button, nor focusable.
    expect(cell(page, "tools", 3, PAYEE).locator(".grid-tool.passive")).to_have_attribute(
        "role", "img"
    )
    assert cell(page, "tools", 3, PAYEE).locator(".grid-tool.passive[tabindex]").count() == 0


def test_left_and_right_go_through_a_rows_tools_and_enter_or_space_presses_one(page, kit):
    open_page(page, kit, "grid")
    grid(page, "tools").scroll_into_view_if_needed()
    cell(page, "tools", 2, PAYEE).click()

    def at(loc):
        expect(loc).to_be_focused()
        assert grid(page, "tools").locator("[tabindex='0']").count() == 1

    payee, amount, acts = (cell(page, "tools", 2, c) for c in (PAYEE, AMT, ACTIONS))
    for key, where in [
        ("ArrowRight", payee.get_by_role("button", name="Open Cedar Market")),
        ("ArrowRight", amount),
        ("ArrowRight", acts.get_by_role("button", name="Remind me")),
        ("ArrowRight", acts),
        ("ArrowRight", acts.get_by_role("button", name="Edit")),
        ("ArrowRight", acts.get_by_role("button", name="Copy")),
        ("ArrowRight", acts.get_by_role("button", name="Delete")),
        ("ArrowRight", acts.get_by_role("button", name="Delete")),
        ("ArrowLeft", acts.get_by_role("button", name="Copy")),
    ]:
        page.keyboard.press(key)
        at(where)
    # Shown while it has the keyboard, though the row isn't pointed at.
    page.mouse.move(0, 0)
    expect(acts.get_by_role("button", name="Copy")).to_have_css("opacity", "1")
    page.keyboard.press(" ")
    expect(report(page, "tools")).to_contain_text('"tool":"copy","of":"k5"')
    page.keyboard.press("ArrowLeft")
    page.keyboard.press("Enter")
    expect(report(page, "tools")).to_contain_text('"tool":"edit","of":"k5"')
    # Up and down go cell to cell, from a tool too.
    page.keyboard.press("ArrowDown")
    at(cell(page, "tools", 3, ACTIONS))
    # A passive tool is no stop: left from a favorite's words stays there.
    cell(page, "tools", 3, PAYEE).click()
    page.keyboard.press("ArrowLeft")
    at(cell(page, "tools", 3, PAYEE))


def test_a_columns_header_names_its_guides_section_only_when_it_has_one(page, kit):
    open_page(page, kit, "grid")
    assert cell(page, "tools", -1, AMT).get_attribute("data-help") == "amount"
    assert cell(page, "tools", -1, PAYEE).get_attribute("data-help") is None


def test_a_header_a_groups_header_and_the_frozen_rows_tools_are_reached_too(page, kit):
    open_page(page, kit, "grid")
    grid(page, "tools").scroll_into_view_if_needed()
    cell(page, "tools", 1, PAYEE).click()
    # Up from the first row: the group's header, the row frozen above, the header.
    for row in (0, -2, -1):
        page.keyboard.press("ArrowUp")
        expect(cell(page, "tools", row, PAYEE)).to_be_focused()
    head = cell(page, "tools", -1, PAYEE)
    for name in ["Copy the payees", "Menu of Payee", "Favorites first"]:
        page.keyboard.press("ArrowRight")
        expect(head.get_by_role("button", name=name)).to_be_focused()
    page.keyboard.press("ArrowRight")
    expect(cell(page, "tools", -1, AMT)).to_be_focused()
    page.keyboard.press("ArrowLeft")
    page.keyboard.press("ArrowLeft")
    page.keyboard.press("Enter")
    expect(page.get_by_role("menuitem", name="Move")).to_be_visible()
    page.keyboard.press("Escape")
    expect(head.get_by_role("button", name="Menu of Payee")).to_be_focused()
    # A group's header: its one cell's tools, left and right going no further.
    cell(page, "tools", 0, 0).click()
    group = cell(page, "tools", 0, 0)
    for name in ["Add to Card ••9087", "Sync", "Sync"]:
        page.keyboard.press("ArrowRight")
        expect(group.get_by_role("button", name=name)).to_be_focused()
    page.keyboard.press("Enter")
    expect(report(page, "tools")).to_contain_text('"tool":"sync","of":"Card ••9087"')
    # The foot: below the last row, its tools along it.
    page.keyboard.press("Control+End")
    page.keyboard.press("ArrowDown")
    total = cell(page, "tools", 17, ACTIONS)
    expect(total).to_be_focused()
    page.keyboard.press("ArrowLeft")
    expect(cell(page, "tools", 17, AMT)).to_be_focused()
    page.keyboard.press("ArrowLeft")
    expect(cell(page, "tools", 17, AMT).get_by_role("button", name="Count again")).to_be_focused()
    page.keyboard.press("Enter")
    expect(report(page, "tools")).to_contain_text('"tool":"count","of":"total"')


def test_a_tools_click_is_its_own_and_takes_the_keyboard_to_it(page, kit):
    open_page(page, kit, "grid")
    grid(page, "tools").scroll_into_view_if_needed()
    head = cell(page, "tools", -1, PAYEE)
    head.get_by_role("button", name="Favorites first").click()
    expect(report(page, "tools")).to_contain_text('"tool":"star","of":"payees"')
    expect(head).not_to_have_attribute("aria-sort", re.compile("."))
    tool = cell(page, "tools", 4, ACTIONS).get_by_role("button", name="Edit")
    tool.click()
    expect(report(page, "tools")).to_contain_text('"tool":"edit","of":"k11"')
    expect(tool).to_have_attribute("tabindex", "0")
    assert grid(page, "tools").locator("[tabindex='0']").count() == 1
    page.keyboard.press("ArrowRight")
    expect(cell(page, "tools", 4, ACTIONS).get_by_role("button", name="Copy")).to_be_focused()


def test_a_tools_tooltip_hangs_under_it_near_the_windows_edge_too(page, kit):
    open_page(page, kit, "grid")
    grid(page, "tools").scroll_into_view_if_needed()
    tip = page.locator("#mk-tooltip")
    for name in ["Remind me", "Edit", "Copy", "Delete"]:
        tool = cell(page, "tools", 2, ACTIONS).get_by_role("button", name=name)
        tool.hover()
        expect(tip).to_have_text(name)
        box, at = tip.bounding_box(), tool.bounding_box()
        assert abs(box["x"] - at["x"]) <= 1
        assert abs(box["y"] - (at["y"] + at["height"] + 6)) <= 1
    # In a narrow window, the grid scrolled to its end: under its tool still, moved in by its
    # own width only where it would pass the window's edge (never by a guess at its width).
    page.set_viewport_size({"width": 700, "height": 900})
    page.mouse.move(0, 0)
    tool = cell(page, "tools", 2, ACTIONS).get_by_role("button", name="Delete")
    grid(page, "tools").locator(".grid-scroll").evaluate("(s) => (s.scrollLeft = s.scrollWidth)")
    tool.hover()
    expect(tip).to_have_text("Delete")
    box, at = tip.bounding_box(), tool.bounding_box()
    width = page.evaluate("() => window.innerWidth")
    assert abs(box["x"] - min(at["x"], width - box["width"])) <= 1


def test_space_on_any_header_ticks_every_row_and_again_none(page, kit):
    open_page(page, kit, "grid")
    cell(page, "held", 0, QUANTITY).click()
    page.keyboard.press("ArrowUp")
    expect(cell(page, "held", -1, QUANTITY)).to_be_focused()
    page.keyboard.press("Space")
    expect(report(page, "held")).to_have_text('{"ticked":2000}')
    page.keyboard.press("Space")
    expect(report(page, "held")).to_have_text('{"ticked":0}')


def test_a_key_with_nothing_to_do_where_it_lands_changes_nothing(page, kit):
    open_page(page, kit, "grid")
    g = grid(page, "held")
    # The total at the foot: Space ticks nothing, Enter opens nothing.
    cell(page, "held", 0, INSTRUMENT).click()
    page.keyboard.press("Control+End")
    page.keyboard.press("ArrowDown")
    foot = cell(page, "held", 2000, HELD)
    expect(foot).to_be_focused()
    for key in ["Space", "Enter", "F2"]:
        page.keyboard.press(key)
    expect(foot).to_be_focused()
    expect(g.locator(".grid-body")).to_have_count(0)
    expect(report(page, "held")).to_have_text("nothing yet")
    # The tick box's header sorts by nothing; F2 on a header sorts nothing either.
    page.keyboard.press("Control+Home")
    page.keyboard.press("ArrowUp")
    expect(cell(page, "held", -1, 0)).to_be_focused()
    page.keyboard.press("Enter")
    page.keyboard.press("ArrowRight")
    page.keyboard.press("F2")
    expect(cell(page, "held", -1, INSTRUMENT)).to_be_focused()
    expect(g.locator("[aria-sort]")).to_have_count(0)
    # Rows not put in order by hand don't move by Alt and an arrow.
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Alt+ArrowDown")
    expect(cell(page, "held", 0, INSTRUMENT)).to_be_focused()
    expect(cell(page, "held", 0, INSTRUMENT)).to_contain_text("AAA0")
    expect(report(page, "held")).to_have_text("nothing yet")


def test_a_row_put_in_order_stays_at_the_lists_ends_and_a_drag_past_the_last_ends_it(page, kit):
    # A window tall enough that "below the list" is in it: a pointer let go past the window's
    # edge is held at the edge by WebKit, inside the last row. (See GH #923)
    page.set_viewport_size({"width": 1440, "height": 1400})
    open_page(page, kit, "grid")
    grid(page, "order").scroll_into_view_if_needed()
    cell(page, "order", 0, 1).click()
    # At the list's ends the row stays, and the key is the grid's still: the browser would take
    # Alt+↑ and Alt+↓ for a page up or down, and the page scroll away from the list.
    page.evaluate("addEventListener('keydown', (e) => (window.lastKey = e), true)")
    page.keyboard.press("Alt+ArrowUp")
    assert page.evaluate("lastKey.defaultPrevented")
    page.keyboard.press("Control+End")
    last = cell(page, "order", 11, 2)
    expect(last).to_be_focused()
    page.keyboard.press("Alt+ArrowDown")
    assert page.evaluate("lastKey.defaultPrevented")
    expect(last).to_be_focused()
    expect(report(page, "order")).to_have_text("nothing yet")
    # The list scrolled to its foot, a row let go below the last one goes last.
    # Hovered first: Playwright waits for the handle to stop moving as the list scrolls.
    # The grid at the window's top, so the point below it is inside the window too: the page
    # given room below it first, or a page ending soon after the grid can't scroll that far.
    page.evaluate("document.body.style.paddingBottom = '1400px'")
    handle = cell(page, "order", 9, 0).locator(".grid-handle")
    handle.hover()
    # The grid put at the window's top after the hover, which may itself scroll the page to
    # bring the handle in (Firefox, to the window's foot), and measured once it is there.
    grid(page, "order").evaluate("g => g.scrollIntoView({ block: 'start' })")
    eventually(
        lambda: abs(grid(page, "order").bounding_box()["y"]) < 1,
        what="the grid at the window's top",
    )
    handle = handle.bounding_box()
    below = grid(page, "order").bounding_box()
    drop = below["y"] + below["height"] + 40
    assert drop < page.viewport_size["height"], (drop, below)
    page.mouse.move(handle["x"] + 4, handle["y"] + 4)
    page.mouse.down()
    page.mouse.move(handle["x"] + 4, drop, steps=8)
    page.mouse.up()
    eventually(lambda: report(page, "order").inner_text() != "nothing yet")
    assert reported(page, "order")[-3:] == ["Education", "Savings", "Travel"]


def test_a_read_grids_columns_are_not_moved_by_the_keys(page, kit):
    open_page(page, kit, "grid")
    before = headers(page, "read")
    cell(page, "read", 0, 1).click()
    page.keyboard.press("ArrowUp")
    expect(cell(page, "read", -1, 1)).to_be_focused()
    page.keyboard.press("Control+Shift+ArrowRight")
    expect(cell(page, "read", -1, 1)).to_be_focused()
    assert headers(page, "read") == before


def test_shift_arrows_start_a_range_at_the_cell_and_stop_short_of_the_header(page, kit):
    open_page(page, kit, "grid")
    g = grid(page, "report")
    g.scroll_into_view_if_needed()
    cell(page, "report", 0, 2).click()
    page.keyboard.press("Shift+ArrowRight")
    expect(g.locator(".grid-cell.sel")).to_have_count(2)
    page.keyboard.press("Shift+ArrowDown")
    expect(g.locator(".grid-cell.sel")).to_have_count(4)
    # Up from the first row would reach the header: the range stays as it is.
    page.keyboard.press("Shift+ArrowUp")
    page.keyboard.press("Shift+ArrowUp")
    expect(g.locator(".grid-cell.sel")).to_have_count(2)
    expect(cell(page, "report", 0, 2)).to_be_focused()
    page.keyboard.press("Control+A")
    eventually(lambda: g.locator(".grid-cell.sel").count() > 20)


def test_a_tool_held_down_by_its_key_is_pressed_once(page, kit):
    open_page(page, kit, "grid")
    grid(page, "tools").scroll_into_view_if_needed()
    cell(page, "tools", 2, PAYEE).click()
    for _ in range(5):
        page.keyboard.press("ArrowRight")
    edit = cell(page, "tools", 2, ACTIONS).get_by_role("button", name="Edit")
    expect(edit).to_be_focused()
    # A second keydown before the keyup is the key repeating.
    page.keyboard.down("Enter")
    page.keyboard.down("Enter")
    page.keyboard.down("Enter")
    page.keyboard.up("Enter")
    expect(report(page, "tools")).to_contain_text('"tool":"edit","of":"k5","presses":1')


def test_a_header_pressed_and_barely_moved_is_a_click_that_sorts(page, kit):
    open_page(page, kit, "grid")
    before = headers(page, "held")
    label = cell(page, "held", -1, QUANTITY).locator(".grid-hlabel").bounding_box()
    page.mouse.move(label["x"] + 5, label["y"] + 5)
    page.mouse.down()
    page.mouse.move(label["x"] + 8, label["y"] + 6, steps=3)
    page.mouse.up()
    expect(cell(page, "held", -1, QUANTITY)).to_have_attribute("aria-sort", "ascending")
    assert headers(page, "held") == before


def test_a_change_is_kept_when_the_focus_leaves_the_grid(page, kit):
    open_page(page, kit, "grid")
    amount = cell(page, "paged", 0, AMOUNT)
    expect(amount).not_to_have_text("")
    amount.click()
    page.keyboard.press("Enter")
    expect(amount.locator("input")).to_be_focused()
    page.keyboard.press("Control+A")
    page.keyboard.type("-7.25")
    # A click on the page's words, which take no focus: the edit ends, kept.
    page.locator(".kit-page > h1").click()
    expect(amount.locator("input")).to_have_count(0)
    expect(amount).to_contain_text("7.25")
    expect(report(page, "paged")).to_contain_text('"kept":"t0"')
    # And to a field outside the grid.
    nxt = cell(page, "paged", 1, AMOUNT)
    nxt.click()
    page.keyboard.press("Enter")
    page.keyboard.press("Control+A")
    page.keyboard.type("-3.50")
    cell(page, "held", 0, INSTRUMENT).click()
    expect(nxt.locator("input")).to_have_count(0)
    expect(nxt).to_contain_text("3.50")
    expect(report(page, "paged")).to_contain_text('"kept":"t1"')


@pytest.mark.skipif(ENGINE != "chromium", reason="touches are sent by Chromium's own protocol")
def test_a_column_is_resized_by_a_touch_on_its_edge(chromium, kit):
    # A page that has touch from the start: only then does the edge hear touchstart.
    pg = chromium.new_page(viewport=VIEWPORT, has_touch=True)
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    try:
        open_page(pg, kit, "grid")
        head = cell(pg, "held", -1, QUANTITY)
        before = head.bounding_box()["width"]
        edge = head.locator(".grid-resize").bounding_box()
        x, y = edge["x"] + edge["width"] / 2, edge["y"] + 10
        cdp = pg.context.new_cdp_session(pg)

        def touch(kind, points):
            cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": points})

        touch("touchStart", [{"x": x, "y": y}])
        for dx in (15, 30, 45, 60):
            touch("touchMove", [{"x": x + dx, "y": y}])
        touch("touchEnd", [])
        eventually(lambda: abs(head.bounding_box()["width"] - (before + 60)) <= 3)
        # The touch let go on the header sorts nothing.
        expect(grid(pg, "held").locator("[aria-sort]")).to_have_count(0)
    finally:
        pg.close()
    assert errors == []


def test_a_column_moved_by_the_keys_clears_a_range_and_stops_at_the_last_place(page, kit):
    open_page(page, kit, "grid")
    g = grid(page, "report")
    g.scroll_into_view_if_needed()
    cell(page, "report", 0, 2).click()
    page.keyboard.press("Shift+ArrowRight")
    expect(g.locator(".grid-cell.sel")).to_have_count(2)
    # A plain arrow ends the range too.
    page.keyboard.press("ArrowDown")
    expect(g.locator(".grid-cell.sel")).to_have_count(0)
    page.keyboard.press("Shift+ArrowRight")
    expect(g.locator(".grid-cell.sel")).to_have_count(2)
    first = headers(page, "report")
    page.keyboard.press("ArrowUp")
    page.keyboard.press("ArrowUp")
    page.keyboard.press("Control+Shift+ArrowRight")
    eventually(lambda: headers(page, "report") != first)
    expect(g.locator(".grid-cell.sel")).to_have_count(0)
    # The keyboard went with Jan: the next presses move it on, to its group's last place,
    # where it stays.
    expect(cell(page, "report", -1, 3)).to_be_focused()
    for _ in range(3):
        page.keyboard.press("Control+Shift+ArrowRight")
    eventually(lambda: headers(page, "report")[2:6] == ["Feb", "Mar", "Total", "Jan"])
    expect(cell(page, "report", -1, 5)).to_be_focused()
    # And back by Ctrl+Shift+←, from the layout it has now.
    page.keyboard.press("Control+Shift+ArrowLeft")
    eventually(lambda: headers(page, "report")[2:6] == ["Feb", "Mar", "Jan", "Total"])
    expect(cell(page, "report", -1, 4)).to_be_focused()


def test_a_row_that_arrives_shows_the_reload_tool_and_the_rows_in_view_stay(page, kit):
    """S12.20.1.1: rows that arrive while the result is read leave it as it is; the reload tool,
    in the warning tone, says it is out of date and reads it afresh."""
    open_page(page, kit, "grid")
    demo = page.locator("[data-demo='paged']")
    reload = demo.locator(".grid-reload")
    first = cell(page, "paged", 0, 2)
    expect(first).not_to_have_text("")
    before = first.inner_text()
    expect(reload).to_have_count(0)
    demo.get_by_role("button", name="A Transaction Arrives").click()
    expect(reload).to_have_attribute("data-tip", "Your search result is out of date")
    expect(reload).to_have_accessible_name("Your search result is out of date: reload it")
    orange = page.evaluate(
        "() => getComputedStyle(document.documentElement).getPropertyValue('--update')"
    )
    assert reload.evaluate("(b) => getComputedStyle(b).color") == page.evaluate(
        "(c) => { const s = document.createElement('span'); s.style.color = c;"
        " document.body.append(s); const v = getComputedStyle(s).color; s.remove(); return v; }",
        orange.strip(),
    )
    expect(first).to_have_text(before)
    expect(grid(page, "paged")).to_have_attribute("aria-rowcount", "50001")
    reload.click()
    expect(reload).to_have_count(0)
    expect(cell(page, "paged", 0, 2)).to_contain_text("Arrived 1")
    expect(grid(page, "paged")).to_have_attribute("aria-rowcount", "50002")


def test_a_row_deleted_shows_the_reload_tool_once_a_block_read_after_it_is_shifted(page, kit):
    open_page(page, kit, "grid")
    demo = page.locator("[data-demo='paged']")
    reload = demo.locator(".grid-reload")
    expect(cell(page, "paged", 0, 2)).not_to_have_text("")
    demo.get_by_role("button", name="One Is Deleted").click()
    expect(reload).to_have_count(0)
    # Down to the next block, not read yet: it starts a row later than the one held ends.
    grid(page, "paged").locator(".grid-scroll").evaluate(
        "(s) => s.scrollTop = 96 * parseFloat("
        "getComputedStyle(s.closest('.data-grid')).getPropertyValue('--grid-row-h'))"
    )
    eventually(lambda: reload.count() == 1)
    expect(reload).to_be_visible()


def test_a_cell_its_row_may_not_change_never_opens_and_tab_passes_it(page, kit):
    """S12.20.13: G9's fifth row is reconciled: its Amount stays as it is, said to a screen
    reader, and Tab from the cell before goes on to the next that can change."""
    open_page(page, kit, "grid")
    grid(page, "edit").scroll_into_view_if_needed()
    amount = cell(page, "edit", 4, 4)
    expect(amount).to_have_attribute("aria-readonly", "true")
    # The page marks it, drawn dim (its rowClass); the rows around it aren't.
    expect(amount.locator("xpath=..")).to_have_class("grid-row dim")
    expect(cell(page, "edit", 3, 4).locator("xpath=..")).to_have_class("grid-row")
    expect(cell(page, "edit", 3, 4)).not_to_have_attribute("aria-readonly", "true")
    amount.dblclick()
    amount.click()
    page.keyboard.press("Enter")
    page.keyboard.press("F2")
    expect(grid(page, "edit").locator("input")).to_have_count(0)
    expect(amount).to_be_focused()
    # Tags, the cell before it, opened; Tab keeps it and goes past Amount to Shares.
    cell(page, "edit", 4, 3).dblclick()
    page.keyboard.press("Tab")
    expect(page.get_by_label(f"Shares of {cell(page, 'edit', 4, 1).inner_text()}")).to_be_focused()


def test_a_columns_menu_reads_in_sentence_case_its_grids_items_last(page, kit):
    """S12.20.4: the column's own items, then after a divider the grid's Reset and Columns,
    each a submenu."""
    open_page(page, kit, "grid")
    cell(page, "held", -1, QUANTITY).locator(".grid-hmenu").click()
    menu = page.get_by_role("menu").first
    # The menus load at their first use (S17.3.4): read it once it is drawn.
    expect(menu).to_be_visible()
    items = [t.strip().rstrip("›").strip() for t in menu.locator(":scope > *").all_inner_texts()]
    assert items == ["Sort ascending", "Sort descending", "Move", "", "Filter", "Filters", "",
                     "Reset", "Columns"]  # fmt: skip
    expect(menu.get_by_role("separator")).to_have_count(2)
    # Each item's icon in the slot Filter's box takes, so the words line up.
    for name in ("Sort ascending", "Sort descending", "Move", "Filters", "Reset", "Columns"):
        expect(menu.get_by_role("menuitem", name=name).locator(".menu-icon")).to_have_count(1)
    expect(menu.get_by_role("menuitemcheckbox", name="Filter").locator(".menu-box")).to_have_count(
        1
    )
    # Move: moving and pinning, each shown off with why where it can't be done.
    menu.get_by_role("menuitem", name="Move").hover()
    move = page.get_by_role("menu", name="Move")
    names = [t.strip() for t in move.locator(":scope > *").all_inner_texts()]
    assert names == ["Move left", "Move right", "", "Pin left", "Pin right", "Unpin"], names
    expect(move.get_by_role("menuitem", name="Unpin")).to_have_attribute("aria-disabled", "true")
    expect(move.get_by_role("menuitem", name="Unpin")).to_have_attribute("data-tip", "Not pinned")
    expect(move.locator(".menu-icon")).to_have_count(5)
    expect(menu.get_by_role("menuitem", name="Move")).to_have_attribute("aria-haspopup", "menu")
    for name in ("Reset", "Columns"):
        item = menu.get_by_role("menuitem", name=name)
        expect(item).to_have_attribute("aria-haspopup", "menu")
        expect(item).to_have_attribute("aria-expanded", "false")


def test_the_columns_submenu_lists_them_in_order_and_a_check_stays_open(page, kit):
    """S12.20.4: every column a person may hide, in the order drawn, the shown ones checked; a
    check hides or shows its column and the menu stays; one the screen always shows is shown
    off, as is the last shown."""
    open_page(page, kit, "grid")
    cell(page, "held", -1, QUANTITY).locator(".grid-hmenu").click()
    sub = columns(page)
    checks = sub.get_by_role("menuitemcheckbox")
    assert checks.all_inner_texts() == ["Instrument", "Account", "Quantity", "Market Value",
                                        "Unrealized", "Held"]  # fmt: skip
    for c in checks.all():
        expect(c).to_have_attribute("aria-checked", "true")
    always = sub.get_by_role("menuitemcheckbox", name="Instrument")
    expect(always).to_have_attribute("aria-disabled", "true")
    expect(always).to_have_attribute("data-tip", "Always shown")
    always.click(force=True)
    assert "Instrument" in headers(page, "held")
    sub.get_by_role("menuitemcheckbox", name="Account").click()
    expect(sub.get_by_role("menuitemcheckbox", name="Account")).to_have_attribute(
        "aria-checked", "false"
    )
    expect(page.get_by_role("menu", name="Columns")).to_be_visible()
    assert "Account" not in headers(page, "held")
    sub.get_by_role("menuitemcheckbox", name="Account").click()
    assert "Account" in headers(page, "held")
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    # The last column shown can't be hidden.
    cell(page, "read", -1, 1).locator(".grid-hmenu").click()
    sub = columns(page)
    names = sub.get_by_role("menuitemcheckbox").all_inner_texts()
    for name in names[1:]:
        sub.get_by_role("menuitemcheckbox", name=name).click()
    last = sub.get_by_role("menuitemcheckbox", name=names[0])
    expect(last).to_have_attribute("aria-disabled", "true")
    expect(last).to_have_attribute("data-tip", "A grid shows at least one column")
    last.click(force=True)
    assert headers(page, "read") == [names[0]]


def test_the_keys_open_a_submenu_go_through_it_and_close_it_back(page, kit):
    """S12.1.3: ↓ and ↑ go through a menu, → opens a submenu at its first item, Space checks
    and stays, ← and Escape close it back to its item, Escape again closes the menu."""
    open_page(page, kit, "grid")
    cell(page, "held", 0, HELD).click()
    page.keyboard.press("ArrowUp")
    page.keyboard.press("Alt+ArrowDown")
    menu = page.get_by_role("menu").first
    expect(menu.get_by_role("menuitem").first).to_be_focused()
    page.keyboard.press("ArrowDown")
    expect(menu.get_by_role("menuitem").nth(1)).to_be_focused()
    page.keyboard.press("Home")
    expect(menu.get_by_role("menuitem").first).to_be_focused()
    page.keyboard.press("ArrowUp")
    expect(menu.get_by_role("menuitem", name="Columns")).to_be_focused()
    page.keyboard.press("ArrowRight")
    sub = page.get_by_role("menu", name="Columns")
    expect(sub.get_by_role("menuitemcheckbox", name="Instrument")).to_be_focused()
    page.keyboard.press("End")
    expect(sub.get_by_role("menuitemcheckbox", name="Held")).to_be_focused()
    page.keyboard.press("Space")
    expect(sub.get_by_role("menuitemcheckbox", name="Held")).to_have_attribute(
        "aria-checked", "false"
    )
    expect(sub.get_by_role("menuitemcheckbox", name="Held")).to_be_focused()
    assert "Held" not in headers(page, "held")
    page.keyboard.press("ArrowLeft")
    expect(sub).to_have_count(0)
    expect(menu.get_by_role("menuitem", name="Columns")).to_be_focused()
    page.keyboard.press("ArrowUp")
    expect(menu.get_by_role("menuitem", name="Reset")).to_be_focused()
    page.keyboard.press("Enter")
    reset = page.get_by_role("menu", name="Reset")
    expect(reset.get_by_role("menuitem", name="Columns")).to_be_focused()
    page.keyboard.press("Escape")
    expect(reset).to_have_count(0)
    expect(menu.get_by_role("menuitem", name="Reset")).to_be_focused()
    page.keyboard.press("Escape")
    expect(menu).to_have_count(0)


def test_a_named_grid_keeps_its_sort_and_columns_until_reset(page, kit):
    """S12.20.4: a grid with a name keeps its sort and its columns in the browser, so a reload
    opens it as it was left; Reset puts each part back as the screen sets it, shown off where it
    is so already, and the browser then keeps nothing for it."""
    open_page(page, kit, "grid")
    cell(page, "held", -1, QUANTITY).locator(".grid-hmenu").click()
    page.get_by_role("menu").first.get_by_role("menuitem", name="Reset").hover()
    reset = page.get_by_role("menu", name="Reset")
    for name in ("Columns", "Sorting", "All of these"):
        expect(reset.get_by_role("menuitem", name=name)).to_have_attribute("aria-disabled", "true")
    # Pressed, one shown off does nothing: the menu stays.
    reset.get_by_role("menuitem", name="Sorting").click(force=True)
    expect(reset).to_be_visible()
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    cell(page, "held", -1, QUANTITY).click()
    expect(cell(page, "held", -1, QUANTITY)).to_have_attribute("aria-sort", "ascending")
    cell(page, "held", -1, QUANTITY).locator(".grid-hmenu").click()
    # A sorted column's menu has no way to clear its sort but Reset › Sorting.
    expect(page.get_by_role("menuitem", name="Clear sort")).to_have_count(0)
    columns(page).get_by_role("menuitemcheckbox", name="Account").click()
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    kept = page.evaluate("JSON.parse(localStorage.getItem('mk-grid-kit-held'))")
    assert kept["sort"] == [{"id": "quantity", "desc": False}], kept
    assert kept["layout"]["hidden"] == {"account": True}, kept
    keep_coverage(page)
    page.reload()
    grid(page, "held").wait_for()
    assert "Account" not in headers(page, "held")
    expect(grid(page, "held").locator("[aria-sort=ascending]")).to_have_text("Quantity▲⋮")
    # Back as the screen sets it: the columns, then the sort, then nothing kept.
    header = grid(page, "held").get_by_role("columnheader", name="Quantity")
    header.locator(".grid-hmenu").click()
    page.get_by_role("menu").first.get_by_role("menuitem", name="Reset").hover()
    page.get_by_role("menu", name="Reset").get_by_role("menuitem", name="Columns").click()
    assert "Account" in headers(page, "held")
    expect(grid(page, "held").locator("[aria-sort=ascending]")).to_have_count(1)
    header.locator(".grid-hmenu").click()
    page.get_by_role("menu").first.get_by_role("menuitem", name="Reset").hover()
    reset = page.get_by_role("menu", name="Reset")
    expect(reset.get_by_role("menuitem", name="Columns")).to_have_attribute("aria-disabled", "true")
    reset.get_by_role("menuitem", name="All of these").click()
    expect(grid(page, "held").locator("[aria-sort]")).to_have_count(0)
    assert page.evaluate("localStorage.getItem('mk-grid-kit-held')") is None


def test_a_flowing_grid_draws_rows_in_view_holds_its_edges_and_scrolls_sideways(page, kit):
    """S12.20.16.2: a grid as tall as its rows in a page that scrolls: the page scrolls, not
    the grid; only the rows in view are drawn; its header stays at the page's top and its total
    at its bottom while its rows pass; and its own box still scrolls sideways."""
    open_page(page, kit, "grid")
    box = page.locator("[data-demo='flow'] .flow-page")
    box.scroll_into_view_if_needed()
    g = grid(page, "flow")
    expect(g).to_have_class(re.compile(r"\bflow\b"))
    assert page.evaluate("(g) => g.offsetHeight > 2000 * 40", g.element_handle())
    assert g.locator(".grid-item").count() < 100
    head, foot = g.locator(".grid-head"), g.locator(".grid-foot")
    view = box.bounding_box()
    # At rest the total is held at the page's bottom, the header where it lies.
    eventually(lambda: abs(foot.bounding_box()["y"] + foot.bounding_box()["height"]
                           - (view["y"] + view["height"])) <= 2)  # fmt: skip
    box.evaluate("(b) => (b.scrollTop = 30000)")
    eventually(lambda: abs(head.bounding_box()["y"] - view["y"]) <= 2)
    drawn = g.locator(".grid-item > .grid-row:not(.loading)").first
    expect(drawn).not_to_contain_text("AAA0 ")
    assert g.locator(".grid-item").count() < 100
    # Past its end the header goes with it, no lower than its last rows.
    box.evaluate("(b) => (b.scrollTop = b.scrollHeight)")
    eventually(lambda: head.bounding_box()["y"] + head.bounding_box()["height"]
               <= foot.bounding_box()["y"])  # fmt: skip
    scroller = g.locator(".grid-scroll")
    assert scroller.evaluate("(s) => s.scrollWidth > s.clientWidth")
    scroller.evaluate("(s) => (s.scrollLeft = 200)")
    assert scroller.evaluate("(s) => s.scrollLeft") > 0

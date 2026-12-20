"""A grid's own filters (S12.20.17) on the kit's grid page: each kind's Filter submenu, in force
only once complete, its box turning it off and on, the funnel on its header, the saved ones, a
list the server holds told its filters, and the keys through a submenu's form."""

import json

from conftest import keep_coverage, open_page
from playwright.sync_api import expect
from test_grid import INSTRUMENT, QUANTITY, cell, grid, headers, report

ACCOUNT, VALUE, GAIN = 2, 4, 5
ROWS = ".grid-item > .grid-row:not(.loading):not(.grid-body)"


def count(page, demo: str) -> int:
    """The rows the grid holds now, from its own count (header and foot rows aside)."""
    return int(grid(page, demo).get_attribute("aria-rowcount"))


def filter_menu(page, demo: str, col: int):
    """A column's Filter submenu, opened by the pointer resting on Filter."""
    cell(page, demo, -1, col).locator(".grid-hmenu").click()
    page.get_by_role("menu").first.get_by_role("menuitemcheckbox", name="Filter").hover()
    sub = page.get_by_role("menu", name="Filter")
    sub.wait_for()
    return sub


def filter_item(page):
    return page.get_by_role("menu").first.get_by_role("menuitemcheckbox", name="Filter")


def column_texts(page, demo: str, col: int, n: int = 8) -> list[str]:
    """The first rows' cells in a column, by their places."""
    return [cell(page, demo, i, col).inner_text() for i in range(n)]


def test_text_filters_in_force_with_its_funnel_and_its_box_turns_it_off_and_on(page, kit):
    open_page(page, kit, "grid")
    whole = count(page, "held")
    sub = filter_menu(page, "held", INSTRUMENT)
    expect(sub.get_by_role("menuitemradio", name="Contains")).to_have_attribute(
        "aria-checked", "true"
    )
    sub.get_by_role("textbox").fill("aa")
    page.keyboard.press("Enter")
    expect(filter_item(page)).to_have_attribute("aria-checked", "true")
    fewer = count(page, "held")
    assert fewer < whole
    # The header and the foot are counted with the rows.
    shown = column_texts(page, "held", INSTRUMENT, min(3, fewer - 2))
    assert shown and all("AA" in t for t in shown), shown
    funnel = cell(page, "held", -1, INSTRUMENT).locator(".grid-funnel")
    expect(funnel).to_have_attribute("data-tip", "Instrument: contains aa")
    # The box turns it off, keeping what it holds, and on again.
    filter_item(page).locator(".menu-box").click()
    expect(filter_item(page)).to_have_attribute("aria-checked", "false")
    assert count(page, "held") == whole
    expect(funnel).to_have_count(0)
    filter_item(page).locator(".menu-box").click()
    assert count(page, "held") == fewer
    # Exact case: letters as written, so "aa" finds none of the symbols; "AA" those it did.
    exact = sub.get_by_role("menuitemcheckbox", name="Exact case")
    expect(exact).to_have_attribute("aria-checked", "false")
    exact.click()
    assert count(page, "held") == 2  # the header and the foot
    expect(funnel).to_have_attribute("data-tip", "Instrument: contains aa, exact case")
    sub.get_by_role("textbox").fill("AA")
    page.keyboard.press("Enter")
    assert count(page, "held") == fewer
    exact.click()
    # Starts with, and Negate.
    sub.get_by_role("menuitemradio", name="Starts with").click()
    starts = count(page, "held")
    sub.get_by_role("menuitemcheckbox", name="Negate").click()
    # The rest: the whole less those starting with it, the header and foot counted in each.
    assert count(page, "held") == whole - starts + 2


def test_a_filter_being_filled_in_keeps_every_row_until_it_is_complete(page, kit):
    """S12.20.17.1: a radio chosen with its field empty, or Between with one end, leaves the
    rows as they were and Filter unchecked; both ends put it in force."""
    open_page(page, kit, "grid")
    whole = count(page, "held")
    sub = filter_menu(page, "held", QUANTITY)
    sub.get_by_role("menuitemradio", name="Between").click()
    assert count(page, "held") == whole
    expect(filter_item(page)).to_have_attribute("aria-checked", "false")
    fields = sub.get_by_role("textbox")
    fields.nth(0).fill("100")
    page.keyboard.press("Enter")
    assert count(page, "held") == whole
    expect(filter_item(page)).to_have_attribute("aria-checked", "false")
    fields.nth(1).fill("200")
    page.keyboard.press("Enter")
    expect(filter_item(page)).to_have_attribute("aria-checked", "true")
    assert count(page, "held") < whole
    for t in column_texts(page, "held", QUANTITY, 5):
        assert 100 <= float(t.replace(",", "")) <= 200, t
    # Nothing given at all: the box alone puts in force the rows with no value (none here).
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    filter_menu(page, "held", VALUE)
    filter_item(page).locator(".menu-box").click()
    expect(filter_item(page)).to_have_attribute("aria-checked", "true")
    expect(grid(page, "held").locator(ROWS)).to_have_count(0)  # every row has a value


def test_an_amount_takes_a_sign_and_either_sign_compares_size(page, kit):
    open_page(page, kit, "grid")
    sub = filter_menu(page, "held", GAIN)
    sub.get_by_role("menuitemradio", name="At most").click()
    sub.get_by_role("textbox").fill("-1000")
    page.keyboard.press("Enter")
    losses = count(page, "held")
    for t in column_texts(page, "held", GAIN, 4):
        assert t.startswith("-") or t.startswith("−"), t
    sub.get_by_role("menuitemcheckbox", name="Either sign").click()
    # By size, at most 1000 either way: a different set.
    assert count(page, "held") != losses
    funnel = cell(page, "held", -1, GAIN).locator(".grid-funnel")
    expect(funnel).to_have_attribute("data-tip", "Unrealized: at most -1000.00, either sign")


def test_choices_are_checked_a_group_checks_its_own_and_negate_keeps_the_rest(page, kit):
    """S12.20.17.5: a check a value; a group (as a category is) has its own in a submenu of its
    own, and checking it checks them all."""
    open_page(page, kit, "grid")
    sub = filter_menu(page, "held", ACCOUNT)
    checks = sub.get_by_role("menuitemcheckbox")
    assert checks.all_inner_texts()[-1] == "Negate"
    joint = next(n for n in checks.all_inner_texts() if n.startswith("Joint"))
    sub.get_by_role("menuitemcheckbox", name=joint).click()
    expect(sub).to_be_visible()
    assert set(column_texts(page, "held", ACCOUNT, 6)) == {joint}
    sub.get_by_role("menuitemcheckbox", name="Negate").click()
    assert joint not in set(column_texts(page, "held", ACCOUNT, 6))
    sub.get_by_role("menuitemcheckbox", name="Negate").click()
    sub.get_by_role("menuitemcheckbox", name=joint).click()
    # Schwab: its box checks it and both its accounts, shown in its own submenu.
    schwab = sub.get_by_role("menuitemcheckbox", name="Schwab")
    expect(schwab).to_have_attribute("aria-haspopup", "menu")
    schwab.locator(".menu-box").click()
    schwab.hover()
    inner = page.get_by_role("menu", name="Schwab")
    for c in inner.get_by_role("menuitemcheckbox").all():
        expect(c).to_have_attribute("aria-checked", "true")
    assert all(t.startswith("Schwab") for t in column_texts(page, "held", ACCOUNT, 6))
    # One of its accounts unchecked in its submenu: that one goes.
    first = inner.get_by_role("menuitemcheckbox").first
    gone = first.inner_text()
    first.click()
    expect(first).to_have_attribute("aria-checked", "false")
    assert gone not in set(column_texts(page, "held", ACCOUNT, 6))


def test_a_date_filters_by_a_period_and_between_asks_a_second_day(page, kit):
    """S12.20.17.4, in a grid in a row's body: a period needs no day; Between adds a second."""
    open_page(page, kit, "grid")
    cell(page, "held", 0, INSTRUMENT).locator(".grid-toggle").click()
    lots = grid(page, "held").get_by_role("grid", name="Lots of AAA0")
    lots.wait_for()
    head = lots.get_by_role("columnheader", name="Acquired")
    head.locator(".grid-hmenu").click()
    page.get_by_role("menu").first.get_by_role("menuitemcheckbox", name="Filter").hover()
    sub = page.get_by_role("menu", name="Filter")
    sub.get_by_role("menuitemradio", name="Between").click()
    expect(sub.get_by_label("Acquired, and")).to_have_count(1)
    sub.get_by_role("menuitemradio", name="Last year").click()
    expect(sub.get_by_role("menuitemradio", name="Last year")).to_have_attribute(
        "aria-checked", "true"
    )
    expect(filter_item(page)).to_have_attribute("aria-checked", "true")
    expect(head.locator(".grid-funnel")).to_have_attribute("data-tip", "Acquired: last year")
    # A period chosen again goes, leaving nothing complete: the rows as they were.
    sub.get_by_role("menuitemradio", name="Last year").click()
    expect(filter_item(page)).to_have_attribute("aria-checked", "false")


def test_a_long_list_of_choices_is_typed_down_ten_rows_tall(page, kit):
    """S12.20.17.5, S12.1.3: a long list of choices is as tall as ten items and scrolls; type
    down moves the focus to the first from it down starting with what is typed, marked; a
    character that matches none clears the mark; an arrow starts afresh."""
    open_page(page, kit, "grid")
    grid(page, "report").scroll_into_view_if_needed()
    head = grid(page, "report").get_by_role("columnheader", name="Account")
    head.locator(".grid-hmenu").click()
    menu = page.get_by_role("menu").first
    # Opened by a click on its words, not the pointer resting on it.
    menu.get_by_role("menuitemcheckbox", name="Filter").click()
    sub = page.get_by_role("menu", name="Filter")
    listed = sub.get_by_role("menuitemcheckbox")
    names = [t.strip() for t in listed.all_inner_texts()][:-1]  # Negate last
    assert len(names) > 10
    assert sub.get_by_role("textbox").count() == 0, "no search: typed down"
    box = sub.bounding_box()
    assert box["height"] <= 10 * 34 + 12 + 1
    listed.first.focus()
    target = names[6]
    prefix = target[:4]
    want = next(n for n in names if n.lower().startswith(prefix.lower()))
    page.keyboard.type(prefix.lower())
    focused = page.locator(":focus")
    expect(focused).to_have_text(want)
    expect(focused.locator("mark.typed")).to_have_text(want[:4])
    page.keyboard.type("~~")
    expect(page.locator(":focus")).to_have_text(want)
    expect(page.locator(":focus mark.typed")).to_have_count(0)
    page.keyboard.press("ArrowDown")
    expect(page.locator(":focus mark.typed")).to_have_count(0)


def test_type_down_goes_into_a_submenu_opening_it(page, kit):
    """S12.1.3: an item inside a submenu is found too, its submenu opened, the focus on it."""
    open_page(page, kit, "grid")
    cell(page, "held", -1, QUANTITY).locator(".grid-hmenu").click()
    page.get_by_role("menu").first.get_by_role("menuitem").first.focus()
    page.keyboard.type("pin r")
    move = page.get_by_role("menu", name="Move")
    expect(move).to_be_visible()
    expect(page.locator(":focus")).to_have_text("Pin right")
    page.keyboard.press("Enter")
    assert headers(page, "held")[-1] == "Quantity"


def test_filters_are_saved_by_name_put_back_removed_and_kept(page, kit):
    open_page(page, kit, "grid")
    sub = filter_menu(page, "held", INSTRUMENT)
    sub.get_by_role("textbox").fill("aa")
    page.keyboard.press("Enter")
    fewer = count(page, "held")
    menu = page.get_by_role("menu").first
    menu.get_by_role("menuitem", name="Filters").hover()
    saved = page.get_by_role("menu", name="Filters")
    saved.get_by_role("menuitem", name="Save…").click()
    page.get_by_role("dialog").get_by_label("Name").fill("AA ones")
    page.get_by_role("dialog").get_by_role("button", name="Save").click()
    expect(page.get_by_role("dialog")).to_have_count(0)
    kept = page.evaluate("JSON.parse(localStorage.getItem('mk-grid-kit-held'))")
    assert kept["saved"][0]["name"] == "AA ones", kept
    # Reset › Filters clears what's in force; the saved one stays and puts it back.
    cell(page, "held", -1, INSTRUMENT).locator(".grid-hmenu").click()
    page.get_by_role("menu").first.get_by_role("menuitem", name="Reset").hover()
    page.get_by_role("menu", name="Reset").get_by_role("menuitem", name="Filters").click()
    whole = count(page, "held")
    assert whole > fewer
    cell(page, "held", -1, INSTRUMENT).locator(".grid-hmenu").click()
    page.get_by_role("menu").first.get_by_role("menuitem", name="Filters").hover()
    saved = page.get_by_role("menu", name="Filters")
    ab = saved.get_by_role("menuitemcheckbox", name="AA ones")
    expect(ab).to_have_attribute("aria-checked", "false")
    ab.click()
    assert count(page, "held") == fewer
    expect(ab).to_have_attribute("aria-checked", "true")
    expect(saved.get_by_role("menuitem", name="Save…")).to_have_attribute("aria-disabled", "true")
    # Its check turns it off, every filter off and kept; and on again.
    ab.click()
    expect(ab).to_have_attribute("aria-checked", "false")
    assert count(page, "held") == whole
    ab.click()
    assert count(page, "held") == fewer
    # Saved again under its name, after a change: asked first, then replaced.
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    sub = filter_menu(page, "held", INSTRUMENT)
    sub.get_by_role("menuitemradio", name="Starts with").click()
    page.keyboard.press("Escape")
    page.get_by_role("menu").first.get_by_role("menuitem", name="Filters").hover()
    page.get_by_role("menu", name="Filters").get_by_role("menuitem", name="Save…").click()
    page.get_by_role("dialog").get_by_label("Name").fill("AA ones")
    page.get_by_role("dialog").get_by_role("button", name="Save").click()
    ask = page.get_by_role("alertdialog")
    expect(ask).to_contain_text("Replace the Saved Filter “AA ones”?")
    ask.get_by_role("button", name="Yes", exact=True).click()
    expect(page.get_by_role("dialog")).to_have_count(0)
    kept = page.evaluate("JSON.parse(localStorage.getItem('mk-grid-kit-held'))")
    assert [s["name"] for s in kept["saved"]] == ["AA ones"], kept
    assert kept["saved"][0]["filters"]["symbol"]["match"] == "startsWith", kept
    # Kept across a reload, in force and saved.
    keep_coverage(page)
    page.reload()
    grid(page, "held").wait_for()
    assert count(page, "held") == fewer
    cell(page, "held", -1, INSTRUMENT).locator(".grid-hmenu").click()
    page.get_by_role("menu").first.get_by_role("menuitem", name="Filters").hover()
    saved = page.get_by_role("menu", name="Filters")
    # Removed by Delete on it, as by its ×.
    saved.get_by_role("menuitemcheckbox", name="AA ones").focus()
    page.keyboard.press("Delete")
    expect(saved.get_by_role("menuitemcheckbox")).to_have_count(0)


def test_a_list_the_server_holds_is_told_its_filters(page, kit):
    """S12.20.17.8: one read a block at a time sends its column filters (S13.8.5.3)."""
    open_page(page, kit, "grid")
    payee = 2  # the tick box, Date, then Payee
    sub = filter_menu(page, "paged", payee)
    sub.get_by_role("textbox").fill("mark")
    page.keyboard.press("Enter")
    expect(report(page, "paged")).to_contain_text("filter")
    told = lambda: json.loads(report(page, "paged").inner_text())["filter"]  # noqa: E731
    assert told() == {"payee": {"$contains": "mark"}}
    # Exact case and Negate, as the query says them.
    sub.get_by_role("menuitemcheckbox", name="Exact case").click()
    expect(report(page, "paged")).to_contain_text("$exactCase")
    sub.get_by_role("menuitemcheckbox", name="Negate").click()
    expect(report(page, "paged")).to_contain_text("$not")
    assert told() == {"payee": {"$not": {"$contains": "mark", "$exactCase": True}}}


def test_the_keys_go_through_a_filters_form(page, kit):
    """S12.1.3: ↑ and ↓ go through a submenu's field and items; the field keeps its other keys."""
    open_page(page, kit, "grid")
    cell(page, "held", 0, INSTRUMENT).click()
    page.keyboard.press("ArrowUp")
    page.keyboard.press("Alt+ArrowDown")
    menu = page.get_by_role("menu").first
    filter_item(page).focus()
    page.keyboard.press("ArrowRight")
    sub = page.get_by_role("menu", name="Filter")
    field = sub.get_by_role("textbox")
    expect(field).to_be_focused()
    page.keyboard.type("aa")
    page.keyboard.press("Home")
    expect(field).to_be_focused()
    page.keyboard.press("ArrowDown")
    expect(sub.get_by_role("menuitemradio", name="Contains")).to_be_focused()
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Space")
    expect(sub.get_by_role("menuitemradio", name="Equals")).to_have_attribute(
        "aria-checked", "true"
    )
    page.keyboard.press("ArrowLeft")
    expect(filter_item(page)).to_be_focused()
    # Space on Filter turns it off and on; it is on, the text typed being complete.
    expect(filter_item(page)).to_have_attribute("aria-checked", "true")
    page.keyboard.press("Space")
    expect(filter_item(page)).to_have_attribute("aria-checked", "false")
    expect(menu).to_be_visible()

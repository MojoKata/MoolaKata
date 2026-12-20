"""The picker (requirements S12.18.16): a combobox that keeps the focus, its options a list
without a header (S12.20.18) as tall as ten rows and scrolling, only those in view drawn; type
down (S12.1.3); groups opened with → and closed with ←; Escape and Tab leave it as it was."""

from conftest import open_page
from playwright.sync_api import expect


def report(page, demo: str):
    return page.locator(f"[data-report='{demo}'] code")


def picker(page, demo: str):
    return page.locator(f"[data-demo='{demo}'] .picker")


def listbox(page):
    return page.get_by_role("listbox")


def active(page, field):
    """The highlighted option's words (a group's twisty left out)."""
    return page.locator(f"#{field.get_attribute('aria-activedescendant')} .pick-words")


def test_a_click_opens_it_and_another_chooses_the_focus_staying_in_the_field(page, kit):
    open_page(page, kit, "fields")
    field = picker(page, "select")
    expect(field).to_have_attribute("role", "combobox")
    expect(field).to_have_attribute("aria-expanded", "false")
    field.click()
    expect(field).to_have_attribute("aria-expanded", "true")
    expect(field).to_be_focused()
    options = listbox(page).get_by_role("option")
    expect(options).to_have_count(5)
    # The highlighted option is the field's active descendant; the chosen one is selected.
    active = field.get_attribute("aria-activedescendant")
    expect(page.locator(f"#{active}")).to_have_attribute("aria-selected", "true")
    listbox(page).get_by_role("option", name="Brokerage").click()
    expect(field).to_have_attribute("aria-expanded", "false")
    expect(field).to_have_text("Brokerage")
    expect(report(page, "select")).to_have_text('"brokerage"')
    expect(field).to_be_focused()


def test_the_keys_move_choose_and_leave_it_as_it_was(page, kit):
    open_page(page, kit, "fields")
    field = picker(page, "select")
    field.focus()
    page.keyboard.press("ArrowDown")
    expect(field).to_have_attribute("aria-expanded", "true")
    page.keyboard.press("End")
    expect(active(page, field)).to_have_text("Roth IRA")
    page.keyboard.press("Home")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Escape")
    expect(field).to_have_attribute("aria-expanded", "false")
    expect(report(page, "select")).to_have_text("nothing yet")
    page.keyboard.press("Enter")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Tab")
    expect(report(page, "select")).to_have_text("nothing yet")
    field.focus()
    page.keyboard.press(" ")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowUp")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    expect(report(page, "select")).to_have_text('"checking"')
    # A press elsewhere closes it, as it was.
    field.click()
    page.mouse.click(5, 5)
    expect(field).to_have_attribute("aria-expanded", "false")


def test_a_long_list_shows_ten_rows_draws_only_those_and_types_down(page, kit):
    open_page(page, kit, "fields")
    field = picker(page, "select-long")
    field.scroll_into_view_if_needed()
    field.click()
    rows = listbox(page).get_by_role("option")
    expect(rows.first).to_be_visible()
    # Ten in view, a few more drawn either side, never all 51.
    assert 10 <= rows.count() < 30
    box = listbox(page).bounding_box()
    assert box["height"] <= 10 * 34 + 1
    expect(rows.first).to_have_attribute("aria-setsize", "51")
    # Type down: the highlight moves down to the first starting with what is typed, marked.
    page.keyboard.type("new")
    expect(active(page, field)).to_have_text("New Hampshire")
    expect(active(page, field).locator("mark.typed")).to_have_text("New")
    page.keyboard.type(" y")
    expect(active(page, field)).to_have_text("New York")
    expect(active(page, field).locator("mark.typed")).to_have_text("New Y")
    # A character that matches none clears the mark; the highlight stays.
    page.keyboard.type("q")
    expect(active(page, field)).to_have_text("New York")
    expect(active(page, field).locator("mark.typed")).to_have_count(0)
    # An arrow starts the prefix afresh.
    page.keyboard.press("ArrowDown")
    page.keyboard.type("o")
    expect(active(page, field)).to_have_text("Ohio")
    page.keyboard.press("PageUp")
    page.keyboard.press("PageDown")
    page.keyboard.press("Enter")
    expect(report(page, "select-long")).to_have_text('"ohio"')


def test_groups_open_with_right_close_with_left_and_type_down_opens_them(page, kit):
    open_page(page, kit, "fields")
    field = picker(page, "select-groups")
    field.scroll_into_view_if_needed()
    field.focus()
    page.keyboard.press("ArrowDown")
    options = listbox(page).get_by_role("option")
    # Every group opens with the list.
    expect(options).to_have_count(8)
    page.keyboard.press("ArrowDown")
    expect(active(page, field)).to_have_text("Food")
    page.keyboard.press("ArrowLeft")
    expect(options).to_have_count(6)
    page.keyboard.press("ArrowRight")
    expect(options).to_have_count(8)
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowLeft")
    expect(active(page, field)).to_have_text("Food")
    page.keyboard.press("ArrowLeft")
    page.keyboard.press("ArrowDown")
    expect(active(page, field)).to_have_text("Home")
    page.keyboard.press("ArrowLeft")
    expect(options).to_have_count(4)
    page.keyboard.press("ArrowUp")
    # Type down through a closed group: Home's own open to show Utilities.
    page.keyboard.type("ut")
    expect(active(page, field)).to_have_text("Utilities")
    page.keyboard.press("Enter")
    expect(report(page, "select-groups")).to_have_text('"utilities"')
    # Opened again, the chosen one is highlighted, every group open.
    page.keyboard.press("ArrowDown")
    expect(active(page, field)).to_have_text("Utilities")
    page.keyboard.press("Escape")


def test_a_list_read_shows_its_words_and_no_picker(page, kit):
    open_page(page, kit, "fields")
    expect(page.locator("[data-demo='select-read'] .picker")).to_have_count(0)
    expect(page.locator("[data-demo='select-read'] .in.read")).to_have_text("Roth IRA")


def test_a_list_the_server_holds_is_read_in_blocks_and_typed_down_past_them(page, kit):
    """S12.18.16.5, S13.8.5.4: its own options first, then the server's, read a block at a time;
    type down scans what is held and asks the server past it, landing on that row."""
    open_page(page, kit, "fields")
    field = picker(page, "select-server")
    field.scroll_into_view_if_needed()
    field.click()
    options = listbox(page).get_by_role("option")
    expect(options.first.locator(".pick-words")).to_have_text("Not matched yet")
    expect(options.nth(1)).to_have_attribute("aria-setsize", "2001")
    assert options.count() < 40, "only the rows in view drawn"
    # Among the rows held: found at once.
    page.keyboard.type("city")
    expect(active(page, field)).to_have_text("City Power 2")
    page.keyboard.press("ArrowDown")
    # Past them: the server finds it, its block read, the row highlighted and marked.
    page.keyboard.type("zep")
    expect(active(page, field)).to_have_text("Zephyr Insurance")
    expect(active(page, field).locator("mark.typed")).to_have_text("Zep")
    page.keyboard.press("Enter")
    expect(report(page, "select-server")).to_have_text('"p1500"')
    expect(field).to_have_text("Zephyr Insurance")


def test_a_long_menu_draws_only_the_items_in_view_and_the_keys_reach_every_one(page, kit):
    """S12.1.3: a menu past forty items is ten tall and draws only those in its view; ↓, End,
    Home and type down reach an item not drawn yet, scrolling to it."""
    open_page(page, kit, "overlays")
    page.locator("[data-demo='menu-long'] button").click()
    menu = page.get_by_role("menu")
    items = menu.get_by_role("menuitem")
    expect(items.first).to_be_focused()
    assert items.count() < 40, "only those in view drawn"
    assert menu.bounding_box()["height"] <= 10 * 34 + 12 + 1
    page.keyboard.press("End")
    expect(page.locator(":focus")).to_have_text("Fir 119")
    page.keyboard.press("ArrowDown")
    expect(page.locator(":focus")).to_have_text("Alder 000")
    page.keyboard.type("elm 0")
    expect(page.locator(":focus")).to_have_text("Elm 004")
    page.keyboard.press("Home")
    page.keyboard.type("dogwood 09")
    expect(page.locator(":focus")).to_have_text("Dogwood 093")
    expect(page.locator(":focus mark.typed")).to_have_text("Dogwood 09")
    page.keyboard.press("Enter")
    expect(page.locator("[data-report='menu-long'] code")).to_have_text('"Dogwood 093"')


def test_groups_arriving_after_the_list_opened_are_open(page, kit):
    """S12.18.16.2: every group is open but one closed with ←, a group whose options arrive after
    the list opened (a dialog's, read from the server) too."""
    open_page(page, kit, "fields")
    field = picker(page, "select-arriving")
    field.scroll_into_view_if_needed()
    field.focus()
    page.keyboard.press("ArrowDown")
    options = listbox(page).get_by_role("option")
    expect(options).to_have_count(1)
    expect(options).to_have_count(8)
    page.keyboard.press("Escape")

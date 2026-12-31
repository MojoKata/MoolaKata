"""Several of a list (requirements S12.18.12), driven through the keyboard and the pointer on the
kit's page: matches listed as typed, the arrows and Enter, a comma, Backspace, Escape, new names
where the list may grow and refused where it can't, the focus after a chip goes, and many chips
in rows or on one line behind a count."""

from conftest import open_page
from playwright.sync_api import expect

from moolakata import words as msg


def box(page, demo: str):
    return page.locator(f"[data-demo='{demo}'] .tag-box input")


def chips(page, demo: str) -> list[str]:
    return page.locator(f"[data-demo='{demo}'] .tag .tag-name").all_inner_texts()


def report(page, demo: str):
    return page.locator(f"[data-report='{demo}'] code")


def options(page, demo: str) -> list[str]:
    found = page.locator(f"[data-demo='{demo}'] [role='option']").all_inner_texts()
    return [t.split("\n")[0] for t in found]


def test_typing_lists_the_matches_best_first_and_enter_adds_the_one_reached(page, kit):
    open_page(page, kit, "tags")
    b = box(page, "tags")
    b.click()
    page.keyboard.type("wo")
    expect(b).to_have_attribute("aria-expanded", "true")
    # The start of the name first, in the order given; then a new one may be made.
    assert options(page, "tags") == ["work", "work trips", "woodworking", "Make the tag “wo”"]
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowDown")
    active = b.get_attribute("aria-activedescendant")
    assert active and page.locator(f"#{active}").inner_text().startswith("work trips")
    page.keyboard.press("Enter")
    assert chips(page, "tags") == ["work trips"]
    expect(report(page, "tags")).to_have_text('["work trips"]')
    expect(b).to_be_focused()
    expect(b).to_have_value("")


def test_nothing_typed_lists_the_most_used_first(page, kit):
    open_page(page, kit, "tags")
    box(page, "tags").click()
    page.keyboard.press("ArrowDown")
    assert options(page, "tags")[:3] == ["work", "coffee", "2026"]


def test_a_comma_adds_what_is_typed_and_a_new_name_is_made(page, kit):
    open_page(page, kit, "tags")
    b = box(page, "tags")
    b.click()
    page.keyboard.type("Coffee,")
    page.keyboard.type("road trip")
    page.keyboard.press("Enter")
    # Case aside, an item there is the item; a name that matches none is made.
    assert chips(page, "tags") == ["coffee", "road trip"]
    expect(report(page, "tags")).to_have_text('["coffee","road trip"]')
    # Typed again, it isn't added twice.
    page.keyboard.type("COFFEE,")
    assert chips(page, "tags") == ["coffee", "road trip"]


def test_a_paste_of_names_adds_each(page, kit):
    open_page(page, kit, "tags")
    b = box(page, "tags")
    b.click()
    page.keyboard.insert_text("medical, gifts, 2026")
    assert chips(page, "tags") == ["medical", "gifts"]
    expect(b).to_have_value("2026")


def test_backspace_in_the_empty_box_takes_off_the_last_chip(page, kit):
    open_page(page, kit, "tags")
    b = box(page, "tags-filled")
    b.click()
    page.keyboard.press("Backspace")
    assert chips(page, "tags-filled") == ["work"]
    expect(report(page, "tags-filled")).to_have_text('["work"]')


def test_escape_closes_the_list_and_goes_no_further(page, kit):
    open_page(page, kit, "tags")
    b = box(page, "tags")
    b.click()
    page.keyboard.type("w")
    expect(b).to_have_attribute("aria-expanded", "true")
    page.keyboard.press("Escape")
    expect(b).to_have_attribute("aria-expanded", "false")
    expect(b).to_have_value("w")


def test_a_chip_removed_leaves_the_focus_in_the_box(page, kit):
    open_page(page, kit, "tags")
    page.click("[data-demo='tags-filled'] button[aria-label='Remove work']")
    assert chips(page, "tags-filled") == ["coffee"]
    expect(box(page, "tags-filled")).to_be_focused()
    expect(page.locator("[data-demo='tags-filled'] [role='status']")).to_have_text("Removed work")


def test_people_are_picked_only_and_a_name_matching_none_is_refused(page, kit):
    open_page(page, kit, "tags")
    b = box(page, "people")
    b.click()
    page.keyboard.type("zz")
    expect(page.locator("[data-demo='people'] .tag-list .none")).to_have_text("No match")
    page.keyboard.press("Enter")
    expect(b).to_have_attribute("aria-invalid", "true")
    expect(b).to_have_attribute("data-tip", msg.text("tag-no-match"))
    assert chips(page, "people") == ["Lisa Doe"]
    b.fill("")
    page.keyboard.type("noah")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    assert chips(page, "people") == ["Lisa Doe", "Noah Doe"]


def test_many_chips_grow_to_three_rows_and_then_scroll(page, kit):
    open_page(page, kit, "tags")
    tags = page.locator("[data-demo='many'] .tag-box")
    h = tags.evaluate("e => [e.clientHeight, e.scrollHeight]")
    assert h[0] < h[1], "past three rows it scrolls"
    rows = tags.evaluate(
        "e => new Set([...e.querySelectorAll('.tag')].filter((t) => t.offsetTop < e.clientHeight)"
        ".map((t) => t.offsetTop)).size"
    )
    assert rows == 3


def test_one_line_counts_the_chips_out_of_sight_and_goes_back_to_the_first(page, kit):
    open_page(page, kit, "tags")
    before = page.locator("[data-demo='one-line'] .before")
    # At rest the line shows its end, the box to type in, and counts what is out of sight.
    expect(before).to_be_visible()
    n = int(before.inner_text().strip())
    assert n > 0
    assert before.get_attribute("aria-label") == f"{n} tags before"
    before.click()
    expect(before).to_have_count(0)
    expect(page.locator("[data-demo='one-line'] .tag").first).to_be_focused()


def test_a_chip_takes_the_focus_and_the_arrows_move_along_the_chips(page, kit):
    open_page(page, kit, "tags")
    d = "[data-demo='tags-filled']"
    b = box(page, "tags-filled")
    b.click()
    page.keyboard.type("x")
    page.keyboard.press("Escape")
    page.keyboard.press("Home")
    # ← at the start of the box goes on to the last chip; what was typed stays typed.
    page.keyboard.press("ArrowLeft")
    expect(page.locator(f"{d} .tag").nth(1)).to_be_focused()
    expect(b).to_have_value("x")
    page.keyboard.press("ArrowLeft")
    expect(page.locator(f"{d} .tag").nth(0)).to_be_focused()
    page.keyboard.press("ArrowRight")
    page.keyboard.press("ArrowRight")
    expect(b).to_be_focused()
    # A click on a chip focuses it; Backspace takes it off, the focus to the one before.
    page.locator(f"{d} .tag-name", has_text="coffee").click()
    expect(page.locator(f"{d} .tag").nth(1)).to_be_focused()
    page.keyboard.press("Backspace")
    assert chips(page, "tags-filled") == ["work"]
    expect(page.locator(f"{d} .tag").nth(0)).to_be_focused()
    # Delete takes off the last, and the box has the focus.
    page.keyboard.press("Delete")
    assert chips(page, "tags-filled") == []
    expect(b).to_be_focused()
    expect(b).to_have_value("x")


def test_the_list_stays_open_for_the_next_pick(page, kit):
    open_page(page, kit, "tags")
    b = box(page, "tags")
    b.click()
    page.keyboard.press("ArrowDown")
    page.click("[data-demo='tags'] [role='option']:has-text('work')")
    expect(b).to_have_attribute("aria-expanded", "true")
    page.click("[data-demo='tags'] [role='option']:has-text('coffee')")
    assert chips(page, "tags") == ["work", "coffee"]
    expect(b).to_be_focused()


def test_off_and_read(page, kit):
    open_page(page, kit, "tags")
    expect(box(page, "tags-off")).to_be_disabled()
    expect(page.locator("[data-demo='tags-read'] .in.read")).to_have_text("work, medical")


def test_a_click_picks_from_the_list_and_on_the_box_takes_the_focus(page, kit):
    open_page(page, kit, "tags")
    b = box(page, "tags")
    page.locator("[data-demo='tags'] .tag-box").click(position={"x": 4, "y": 4})
    expect(b).to_be_focused()
    page.keyboard.type("me")
    page.click("[data-demo='tags'] [role='option']:has-text('medical')")
    assert chips(page, "tags") == ["medical"]
    page.keyboard.type("hobby")
    page.click("[data-demo='tags'] [role='option'].new")
    assert chips(page, "tags") == ["medical", "hobby"]
    expect(report(page, "tags")).to_have_text('["medical","hobby"]')


def test_an_open_list_keeps_home_and_end_and_a_closed_one_gives_them_to_the_caret(page, kit):
    open_page(page, kit, "tags")
    d = "[data-demo='tags']"
    b = box(page, "tags")
    b.click()
    page.keyboard.type("o")
    options = page.locator(f"{d} [role='option']")
    expect(options.first).to_be_visible()
    page.keyboard.press("End")
    expect(options.last).to_have_attribute("aria-selected", "true")
    assert b.evaluate("e => e.selectionStart") == 1, "the caret stays"
    page.keyboard.press("Home")
    expect(options.first).to_have_attribute("aria-selected", "true")
    page.keyboard.press("Escape")
    page.keyboard.press("Home")
    assert b.evaluate("e => e.selectionStart") == 0


# ---- Confirmed-add (S17.3.10.8) ----


def test_confirmed_add_takes_only_an_exact_name_and_leaves_part_of_one_in_the_box(page, kit):
    """Typed in part, the name is never taken for the first it matches: it stays in the box,
    heard by the caller, and none is highlighted until the arrows reach one."""
    open_page(page, kit, "tags")
    d = "[data-demo='confirmed']"
    b = box(page, "confirmed")
    b.click()
    page.keyboard.type("wo")
    expect(page.locator(f"{d} [role='option']").first).to_be_visible()
    assert b.get_attribute("aria-activedescendant") is None
    page.keyboard.press("Enter")
    assert chips(page, "confirmed") == ["work"]
    expect(b).to_have_value("wo")
    expect(report(page, "confirmed")).to_have_text('["work"]; typed "wo"')
    page.keyboard.press("Tab")
    expect(b).to_have_value("wo")
    assert chips(page, "confirmed") == ["work"], "left, the field keeps it in the box"
    b.fill("")
    b.click()
    page.keyboard.type("Dining,")
    assert chips(page, "confirmed") == ["work", "dining"]
    expect(b).to_have_value("")


def test_confirmed_add_draws_the_callers_slot_while_the_text_is_no_items_name(page, kit):
    """The slot is the caller's (here Private and New Tag): it makes the item, and the chip
    takes its look, a padlock while private."""
    open_page(page, kit, "tags")
    d = "[data-demo='confirmed']"
    b = box(page, "confirmed")
    b.click()
    page.keyboard.type("wood")
    slot = page.locator(f"{d} .tag-slot")
    expect(slot).to_be_visible()
    page.keyboard.type("working")
    expect(slot).to_have_count(0)
    page.keyboard.press("Backspace")
    expect(slot).to_be_visible()
    expect(page.locator(f"{d} .tag-list .none")).to_have_count(0)
    # Into the slot by the pointer: its switch, then its button; the list stays for them.
    slot.get_by_role("switch", name="Private").click()
    expect(slot.get_by_role("switch", name="Private")).to_have_attribute("aria-checked", "false")
    slot.get_by_role("button", name="New Tag").click()
    assert chips(page, "confirmed") == ["work", "woodworkin"]
    expect(b).to_have_value("")
    expect(b).to_be_focused()
    expect(page.locator(f"{d} .tag").nth(1).locator(".tag-lock")).to_have_count(0)
    page.keyboard.type("old")
    slot.get_by_role("button", name="New Tag").click()
    expect(page.locator(f"{d} .tag").nth(2).locator(".tag-lock")).to_have_attribute(
        "aria-label", "Private"
    )


def test_confirmed_add_keeps_the_list_while_the_keys_go_through_its_slot(page, kit):
    """S12.18.12.1: Tab from the box goes into the slot, its switch and then its button, the
    list staying for them; out of the slot and the field both, the list closes, the name
    typed left in the box."""
    open_page(page, kit, "tags")
    d = "[data-demo='confirmed']"
    b = box(page, "confirmed")
    b.click()
    page.keyboard.type("wood")
    slot = page.locator(f"{d} .tag-slot")
    expect(slot).to_be_visible()
    page.keyboard.press("Tab")
    expect(slot.get_by_role("switch", name="Private")).to_be_focused()
    expect(b).to_have_attribute("aria-expanded", "true")
    page.keyboard.press("Tab")
    expect(slot.get_by_role("button", name="New Tag")).to_be_focused()
    expect(slot).to_be_visible()
    page.keyboard.press("Tab")
    expect(slot).to_have_count(0)
    expect(b).to_have_attribute("aria-expanded", "false")
    expect(b).to_have_value("wood")
    assert chips(page, "confirmed") == ["work"]


def test_confirmed_add_a_paste_of_new_names_is_each_made_by_the_slot_in_the_order_typed(page, kit):
    """S12.18.12.1: a paste leaves the names that are none in the box; the slot makes each, a
    blank left out and a name that is an item's that item, the chips in the order typed."""
    open_page(page, kit, "tags")
    d = "[data-demo='confirmed']"
    b = box(page, "confirmed")
    b.click()
    b.fill("ash, , elm, dining")
    expect(b).to_have_value("ash, elm, dining")
    page.locator(f"{d} .tag-slot").get_by_role("button", name="New Tag").click()
    assert chips(page, "confirmed") == ["work", "ash", "elm", "dining"]
    expect(b).to_have_value("")
    expect(page.locator(f"{d} [role='status']")).to_have_text("Added ash, elm, dining")


def test_an_items_look_is_its_chips_and_its_options(page, kit):
    """S2.6.1.5: each chip and each option in its item's color, a padlock on a private one,
    its name always shown."""
    open_page(page, kit, "tags")
    d = "[data-demo='confirmed']"
    work = page.locator(f"{d} .tag").first
    expect(work).to_have_attribute("data-hue", "")
    assert "var(--c1)" in (work.get_attribute("style") or "")
    expect(work.locator(".tag-lock")).to_have_count(0)
    box(page, "confirmed").click()
    page.keyboard.type("din")
    option = page.locator(f"{d} [role='option']").first
    expect(option.locator(".pill.chip .tag-lock")).to_have_attribute("data-tip", "Private")
    expect(option).to_contain_text("dining")

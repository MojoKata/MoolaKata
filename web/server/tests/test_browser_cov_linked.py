"""A linked household's window driven in headless Chromium against the seeded dev server
(requirements S12.10): its copy refused with words that aren't its key, then opened; the
colour chosen for it, a record of the chooser's; its sidebar folded; its positions and a
shared budget's tabs and months; and its Lock Now."""

import re

import pytest
from browser import choose, months_back
from devapp import api_items, visit
from playwright.sync_api import expect

from moolakata.dev.seed_links import words

# Its tests share one page and its dev server, one after another.
pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_linked")]


@pytest.fixture(scope="module")
def link(page) -> str:
    [home] = api_items(page, "/ui/api/linked")
    return home["linkId"]


def opened(page, link: str) -> None:
    visit(page, f"/ui/linked/{link}/")
    locked = page.locator(".locked-card")
    locked.or_(page.locator(".peer-strip")).first.wait_for()
    if locked.count():
        page.fill("#f-access-key", words())
        page.get_by_role("button", name="Open").click()
    page.wait_for_selector(".peer-strip")


def test_a_locked_copy_refuses_words_that_arent_its_key_then_opens(page, link):
    visit(page, f"/ui/linked/{link}/")
    page.wait_for_selector(".locked-card")
    open_ = page.get_by_role("button", name="Open")
    expect(open_).to_be_disabled()  # nothing typed yet
    page.fill("#f-access-key", "these are not the words of its key at all")
    open_.click()
    page.wait_for_selector("#f-access-key-err")
    assert page.inner_text("#f-access-key-err")
    page.fill("#f-access-key", words())
    open_.click()
    page.wait_for_selector(".peer-strip")
    page.problems[:] = [p for p in page.problems if "/unlock" not in p]
    assert page.problems == []


# Two of the palette's colours, by name and key (S12.8.1).
HUE = {"teal": "c6", "violet": "c10"}


def tinted(key: str):
    """The window's style, tinted by the key's colour."""
    return re.compile(rf"--peer:\s*var\(--{key}\)")


def test_the_colour_chosen_for_the_window_is_kept(page, link):
    """S12.10.3.2, S17.3.10.9, S12.8.1: the palette button's menu holds the palette's twelve
    colours, the household's marked; a swatch chosen is saved as its key, the chooser's own
    record, and the window reads its state again and takes it. The window's colour is what it
    reads, so each step waits for it there, never for the menu alone."""
    opened(page, link)
    tile = page.locator(".user-tile").get_by_role("button", name="Colour for Jeremy & Candace")
    window = page.locator(".app.peer")
    menu = page.get_by_role("menu", name="Colour for Jeremy & Candace")

    def chosen(colour: str) -> None:
        tile.click()
        expect(menu).to_be_visible()
        with page.expect_response(
            lambda r: r.url.endswith("/ui/api/save") and r.request.method == "POST"
        ) as saved:
            menu.get_by_role("menuitemradio", name=colour, exact=True).click()
        assert saved.value.ok, saved.value.text()
        expect(menu).to_have_count(0)
        expect(window).to_have_attribute("style", tinted(HUE[colour]))

    # A colour the same as the window's saves nothing: the test starts from another.
    if tinted(HUE["violet"]).search(window.get_attribute("style") or ""):
        chosen("teal")
    chosen("violet")
    expect(tile).to_have_attribute("aria-label", "Colour for Jeremy & Candace: violet")
    tile.click()
    expect(menu.get_by_role("menuitemradio")).to_have_count(12)
    on = menu.get_by_role("menuitemradio", name="violet", exact=True)
    expect(on).to_have_attribute("aria-checked", "true")
    expect(on).to_be_focused()
    # Escape leaves it as it was, the focus back on the button.
    page.keyboard.press("Escape")
    expect(menu).to_have_count(0)
    expect(tile).to_be_focused()
    expect(window).to_have_attribute("style", tinted(HUE["violet"]))
    chosen("teal")
    assert page.problems == []


def test_the_sidebar_folds_and_the_amounts_hide(page, link):
    opened(page, link)
    fold = page.locator(".side .collapse-btn")
    fold.click()
    page.get_by_role("button", name="Open the sidebar").click()
    page.get_by_role("button", name="Collapse the sidebar").wait_for()
    eye = page.get_by_role("button", name="Hide amounts (privacy mode)")
    eye.click()
    page.get_by_role("button", name="Show amounts").click()
    page.get_by_role("button", name="Hide amounts (privacy mode)").wait_for()
    assert page.problems == []


def test_its_positions_and_a_budgets_tabs_show(page, link):
    """S12.10.3: Positions holds each shared investing account's holdings, under its name;
    a shared budget's month, trends, cash flow and recurring, each as its copy has it."""
    opened(page, link)
    items = api_items(page, f"/ui/api/linked/{link}/items")
    budget = next(i["id"] for i in items if i["kind"] == "budget")
    visit(page, f"/ui/linked/{link}/positions")
    page.wait_for_selector(".peer-strip")
    page.wait_for_selector('main .content h3:has-text("Mom\'s Retirement")')
    expect(page.locator("main .content h3", has_text="Joint checking")).to_have_count(0)
    page.wait_for_selector("main .content [role=grid] .grid-item > .grid-row")
    for tab in ("month", "trends", "cash-flow", "recurring"):
        visit(page, f"/ui/linked/{link}/budget/{budget}/{tab}")
        page.wait_for_selector(
            '[role=tablist] a[aria-current="page"], [role=tab][aria-selected=true]'
        )
        if tab == "month":
            # What entered from an account not shared with Jane, one sum under its name, and
            # the month's move, by who made it (S11.3, S7.1.1).
            moved = page.locator(".card", has=page.locator("h3", has_text="Left or Entered"))
            expect(moved.locator(".grid-row", has_text="Candace's savings")).to_contain_text(
                "entered the budget"
            )
            moves = page.locator(".card", has=page.locator("h3", has_text="Moves"))
            expect(moves.locator(".grid-row", has_text="Groceries")).to_contain_text("Candace Doe")
    page.get_by_role("button", name="Lock Now").click()
    page.wait_for_selector(".locked-card")
    # A tab the copy holds no answer for says it couldn't be loaded.
    page.problems[:] = [p for p in page.problems if not p.startswith("404 for ")]
    assert page.problems == []


def test_a_linked_budget_opens_a_month_18_months_back_as_at_its_source(page, link):
    """S11.3, S12.2.6: a linked budget's screens have the month list a reader at its source
    has: an address asking for a month 18 months back opens it, the list holding it, with the
    figures the copy holds for it; the list moves it back to this month, and the other tabs
    keep the month chosen."""
    opened(page, link)
    items = api_items(page, f"/ui/api/linked/{link}/items")
    budget = next(i["id"] for i in items if i["kind"] == "budget")
    back, now = months_back(18), months_back(0)
    visit(page, f"/ui/linked/{link}/budget/{budget}/month?month={back}")
    month = page.locator("#f-month")
    expect(month).to_have_attribute("data-value", back)
    grid = page.get_by_role("grid", name="This month", exact=True)
    groceries = grid.locator(".grid-row", has_text="Groceries")
    expect(groceries).to_contain_text("321.45")
    choose(page, "#f-month", now)
    expect(month).to_have_attribute("data-value", now)
    expect(groceries).to_contain_text("412.80")
    page.locator(".tabs a", has_text="Trends").click()
    page.wait_for_url(re.compile(r"/trends$"))
    expect(month).to_have_attribute("data-value", now)
    assert page.problems == []


def test_a_shared_accounts_transactions_are_its_whole_history_on_the_grid(page, link):
    """#932: a linked account's transactions are the grid's, read whole as the copy holds
    them, sorted, and filtered by their columns in the browser."""
    opened(page, link)
    items = api_items(page, f"/ui/api/linked/{link}/items")
    aid = next(i["id"] for i in items if i["kind"] == "account")
    visit(page, f"/ui/linked/{link}/account/{aid}/transactions")
    grid = page.get_by_role("grid", name="Transactions")
    grid.wait_for()
    rows = grid.locator(".grid-item > .grid-row:not(.loading)")
    expect(rows.first).to_be_visible()
    whole = rows.count()
    payee = rows.first.locator("[role=gridcell]").nth(1).inner_text().split("\n")[0]
    grid.locator(".grid-hcell", has_text="Payee").locator(".grid-hmenu").click()
    page.get_by_role("menu").first.get_by_role("menuitemcheckbox", name="Filter").hover()
    sub = page.get_by_role("menu", name="Filter")
    sub.get_by_role("menuitemradio", name="Equals").click()
    sub.get_by_role("textbox").fill(payee)
    page.keyboard.press("Enter")
    expect(grid.locator(".grid-funnel")).to_have_count(1)
    assert all(payee in t for t in rows.all_inner_texts())
    assert rows.count() <= whole
    assert page.problems == []


def test_what_left_or_entered_a_linked_budget_is_filtered_by_its_transfer(page, link):
    """S7.3.2, #932: the month's Left or Entered the Budget filters by its Transfer column's
    words in the browser: an account's name keeps its row, another's leaves none."""
    opened(page, link)
    items = api_items(page, f"/ui/api/linked/{link}/items")
    budget = next(i["id"] for i in items if i["kind"] == "budget")
    visit(page, f"/ui/linked/{link}/budget/{budget}/month")
    grid = page.get_by_role("grid", name="Left or entered the budget", exact=True)
    rows = grid.locator(".grid-item > .grid-row")
    expect(rows).to_have_count(1)

    def filtered(words: str) -> None:
        grid.locator(".grid-hcell", has_text="Transfer").locator(".grid-hmenu").click()
        page.get_by_role("menu").first.get_by_role("menuitemcheckbox", name="Filter").hover()
        sub = page.get_by_role("menu", name="Filter")
        sub.get_by_role("menuitemradio", name="Contains").click()
        sub.get_by_role("textbox").fill(words)
        page.keyboard.press("Enter")

    filtered("savings")
    expect(grid.locator(".grid-funnel")).to_have_count(1)
    expect(rows).to_have_count(1)
    expect(rows.first).to_contain_text("Candace's savings")
    filtered("Fidelity")
    expect(rows).to_have_count(0)
    assert page.problems == []


# The account Candace's portfolio is built from that isn't shared with Jane (the seed's).
NOT_SHARED_401K = "Acct_01m4parents401k0000000f"


def test_an_account_not_shared_is_named_in_a_portfolios_returns_and_a_budgets_recurring(page, link):
    """S5.1.1, S7.5.3, S10.3.4: in the window, the account a portfolio is built from that isn't
    shared with Jane is a row of its Returns by Period by its name, marked not shared, its
    periods dashes that say why, between the accounts shared with her and the portfolio's own
    row; and what recurs in such an account of a budget is a row of its money in and one of its
    money out, by its name alone."""
    opened(page, link)
    items = api_items(page, f"/ui/api/linked/{link}/items")
    pf = next(i["id"] for i in items if i["kind"] == "portfolio")
    budget = next(i["id"] for i in items if i["kind"] == "budget")
    visit(page, f"/ui/linked/{link}/portfolio/{pf}")
    returns = page.get_by_role("grid", name="Returns", exact=True)
    rows = returns.locator(".grid-item > .grid-row")
    expect(rows).to_have_count(3)
    ira = next(i["id"] for i in items if i["name"] == "Mom's Retirement")
    assert [rows.nth(n).get_attribute("data-id") for n in range(3)] == [ira, NOT_SHARED_401K, pf]
    unshared = returns.locator(f'.grid-row[data-id="{NOT_SHARED_401K}"]')
    expect(unshared).to_contain_text("Candace's 401(k)")
    expect(unshared).to_contain_text("not shared")
    dashes = unshared.locator('span[title="Not shared with you: left out of the figures"]')
    expect(dashes).to_have_count(5)
    expect(dashes.first).to_have_text("—")
    expect(returns.locator(f'.grid-row[data-id="{ira}"]')).to_contain_text("11.4%")
    visit(page, f"/ui/linked/{link}/budget/{budget}/recurring")
    recurring = page.get_by_role("grid", name="Recurring", exact=True)
    water = recurring.locator(".grid-row", has_text="City Water")
    expect(water).to_contain_text("Joint checking")
    # Its money in and its money out, an entry each, in that order.
    savings = recurring.locator(".grid-row", has_text="Candace's savings")
    expect(savings).to_have_count(2)
    for n, amount in enumerate(("12.40", "150.00")):
        expect(savings.nth(n)).to_contain_text("not shared")
        expect(savings.nth(n)).to_contain_text(amount)
        expect(savings.nth(n)).not_to_contain_text("City Water")
    assert page.problems == []

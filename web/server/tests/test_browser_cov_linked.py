"""A linked household's window driven in headless Chromium against the seeded dev server
(requirements S12.10): its copy refused with words that aren't its key, then opened; the
colour chosen for it, a record of the chooser's; its sidebar folded; its positions and a
shared budget's tabs; and its Lock Now."""

import pytest
from devapp import api_items, visit

from moolakata.dev.seed_links import words

# Its tests share one page and its dev server, one after another.
pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_linked")]


@pytest.fixture(scope="module")
def link(page) -> str:
    [home] = api_items(page, "/ui/api/linked")
    return home["linkId"]


def opened(page, link: str) -> None:
    visit(page, f"/ui/linked/{link}/")
    if page.locator(".locked-card").count():
        page.fill("#f-access-key", words())
        page.get_by_role("button", name="Open").click()
    page.wait_for_selector(".peer-strip")


def test_a_locked_copy_refuses_words_that_arent_its_key_then_opens(page, link):
    visit(page, f"/ui/linked/{link}/")
    page.wait_for_selector(".locked-card")
    open_ = page.get_by_role("button", name="Open")
    assert open_.is_disabled(), "nothing typed yet"
    page.fill("#f-access-key", "these are not the words of its key at all")
    open_.click()
    page.wait_for_selector("#f-access-key-err")
    assert page.inner_text("#f-access-key-err")
    page.fill("#f-access-key", words())
    open_.click()
    page.wait_for_selector(".peer-strip")
    page.problems[:] = [p for p in page.problems if "/unlock" not in p]
    assert page.problems == []


def test_the_colour_chosen_for_the_window_is_kept(page, link):
    """S12.10.3.2: a swatch chosen is the chooser's own record; the window takes it."""
    opened(page, link)
    tile = page.locator(".user-tile").get_by_role("button", name="Colour for Jeremy & Candace")
    tile.click()
    page.wait_for_selector(".dialog .swatches")
    was = page.locator(".dialog .swatch.on").get_attribute("aria-label")
    choice = next(
        k for k in page.locator(".dialog .swatch").evaluate_all(
            "(bs) => bs.map((b) => b.getAttribute('aria-label'))") if k != was
    )  # fmt: skip
    page.locator(f".dialog .swatch[aria-label={choice}]").click()
    page.wait_for_selector(".dialog", state="detached")
    tile.click()
    page.wait_for_selector(f".dialog .swatch.on[aria-label={choice}]")
    if was:
        page.locator(f".dialog .swatch[aria-label={was}]").click()
    else:
        page.locator(".dialog").get_by_role("button", name="Close").click()
    page.wait_for_selector(".dialog", state="detached")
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
    assert page.locator("main .content h3", has_text="Joint checking").count() == 0
    page.wait_for_selector("main .content table.t tbody tr")
    for tab in ("month", "trends", "cash-flow", "recurring"):
        visit(page, f"/ui/linked/{link}/budget/{budget}/{tab}")
        page.wait_for_selector(
            '[role=tablist] a[aria-current="page"], [role=tab][aria-selected=true]'
        )
    page.get_by_role("button", name="Lock Now").click()
    page.wait_for_selector(".locked-card")
    # A tab the copy holds no answer for says it couldn't be loaded.
    page.problems[:] = [p for p in page.problems if not p.startswith("404 for ")]
    assert page.problems == []

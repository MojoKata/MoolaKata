"""Transactions filtered by its grid's columns, driven in headless Chromium (requirements
S12.2.3, S12.20.17): a column's filter sent to the server as a query (S13.8.5.3), its box
turning it off, tags checked, the filters kept across a reload and reset; a link to the
transactions needing a category opening the list with its Category column so filtered."""

import json
from urllib.parse import parse_qs, urlparse

import pytest
from browser import made, months_back, row_by_id, signed_in, wait
from edits import create, make, saved, tag

pytestmark = pytest.mark.browser

ROWS = ".grid-item > .grid-row:not(.loading)"
TXNS = '[role=grid][aria-label="Transactions"]'


def _sent(response) -> dict | None:
    """The query a list's request sent, if any."""
    got = parse_qs(urlparse(response.url).query).get("filter")
    return json.loads(got[0]) if got else None


def _filter_menu(page, header: str):
    """A column's Filter submenu, opened from its header's menu."""
    page.locator(".grid-hcell", has_text=header).locator(".grid-hmenu").click()
    page.get_by_role("menu").first.get_by_role("menuitemcheckbox", name="Filter").hover()
    return page.get_by_role("menu", name="Filter")


def test_columns_filter_the_list_by_the_servers_query(browser, household):
    h = household
    acct = made(make(h.c, "Acct", name="Filtered", type="checking"))
    day = f"{months_back(1)}-03"
    filt = tag(h.c, "filt-tag")
    for amount, payee, tags in (("-3.00", "Filt A", []), ("-7.00", "Filt B", [filt])):
        saved(create(h.c, "Txn", accountId=acct["id"], date=day, amount=amount, payee=payee,
                     tagIds=tags))  # fmt: skip
    saved(create(h.c, "Txn", accountId=acct["id"], date=day, amount="50.00", payee="Filt C",
                 kind="deposit"))  # fmt: skip
    page, problems = signed_in(browser, h, "/ui/transactions", "#f-search")
    page.fill("#f-search", "Filt ")
    wait(page, f'{ROWS}:has-text("Filt C")', problems)
    whole = page.locator(f'{ROWS}:has-text("Filt ")').count()
    assert whole == 3
    # The Amount column: at most -5, sent as the server's query.
    sub = _filter_menu(page, "Amount")
    sub.get_by_role("menuitemradio", name="At most").click()
    with page.expect_response(lambda r: "/transactions?" in r.url and "filter=" in r.url) as got:
        sub.get_by_role("textbox").fill("-5")
        page.keyboard.press("Enter")
    assert _sent(got.value) == {"amount": {"$lte": -5}}
    wait(page, f'{ROWS}:has-text("Filt A") >> nth=0', problems, state="detached")
    assert page.locator(f'{ROWS}:has-text("Filt ")').count() == 1
    funnel = page.locator(".grid-hcell", has_text="Amount").locator(".grid-funnel")
    assert funnel.get_attribute("data-tip") == "Amount: at most -5"
    # Its box turns it off, and the whole list is back.
    page.get_by_role("menuitemcheckbox", name="Filter").locator(".menu-box").click()
    wait(page, f'{ROWS}:has-text("Filt C")', problems)
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    # The Tags column: a tag checked keeps the rows carrying it.
    sub = _filter_menu(page, "Tags")
    with page.expect_response(lambda r: "/transactions?" in r.url and "filter=" in r.url) as got:
        sub.get_by_role("menuitemcheckbox", name="filt-tag").click()
    assert _sent(got.value) == {"tags": {"$in": [filt]}}
    wait(page, f'{ROWS}:has-text("Filt C")', problems, state="detached")
    assert page.locator(f'{ROWS}:has-text("Filt ")').count() == 1
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    # Kept across a reload: the first read is already filtered.
    with page.expect_response(lambda r: "/transactions?" in r.url) as got:
        page.reload()
    assert _sent(got.value) == {"tags": {"$in": [filt]}}
    # Reset › Filters: every filter gone.
    page.fill("#f-search", "Filt ")
    wait(page, f'{ROWS}:has-text("Filt B")', problems)
    page.locator(".grid-hcell", has_text="Payee").locator(".grid-hmenu").click()
    page.get_by_role("menu").first.get_by_role("menuitem", name="Reset").hover()
    page.get_by_role("menu", name="Reset").get_by_role("menuitem", name="Filters").click()
    wait(page, f'{ROWS}:has-text("Filt C")', problems)
    assert problems == []
    page.close()


def test_a_link_to_those_needing_a_category_filters_its_column(browser, household):
    """S12.2.3: ?category=none opens the list with its Category column filtered to no value,
    the transactions still needing one, the address as the link had it."""
    h = household
    acct = made(make(h.c, "Acct", name="Needing", type="checking"))
    needing = saved(create(h.c, "Txn", accountId=acct["id"], date=f"{months_back(1)}-04",
                           amount="-9.00", payee="Filt Needing"))  # fmt: skip
    page, problems = signed_in(browser, h, "/ui/transactions?category=none", ".grid-hcell")
    # Every account's uncategorised transactions, which the household's tests add to.
    row_by_id(page, TXNS, needing["id"])
    assert urlparse(page.url).query == "category=none"
    funnel = page.locator(".grid-hcell", has_text="Category").locator(".grid-funnel")
    assert funnel.get_attribute("data-tip") == "Category: no value"
    wait(page, ".pill.warn:has-text('uncategorized')", problems)
    for row in page.locator(f"{ROWS} >> nth=0").all():
        assert "Uncategorized" in row.inner_text()
    assert problems == []
    page.close()

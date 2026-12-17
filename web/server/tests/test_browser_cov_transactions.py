"""The Transactions screen driven in headless Chromium (requirements S12.2.3): the tag filter,
and the list read afresh once Import or Add closes, a transaction added showing at once."""

import pytest
from browser import made, press_in_dialog, signed_in, wait
from edits import make

from moolakata.dev.waits import idle

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_transactions")]


def test_the_tag_filter_takes_a_tag_as_typed_in_lower_case(browser, household):
    h = household
    page, problems = signed_in(
        browser, h, "/ui/transactions", ":is(table tbody tr, .grid-item > .grid-row:not(.loading))"
    )
    page.get_by_text("More filters").click()
    page.locator("#f-tag").fill("  NO-SUCH-TAG ")
    wait(page, "text=No transactions match", problems)
    assert page.locator("#f-tag").input_value() == "no-such-tag"
    page.get_by_role("button", name="Clear the Filters").click()
    wait(page, ":is(table tbody tr, .grid-item > .grid-row:not(.loading))", problems)
    assert page.locator("#f-tag").input_value() == ""
    assert problems == []
    page.close()


def test_import_and_add_read_the_list_afresh_once_closed(browser, household):
    """S12.1.3: what Import or Add made shows once its dialog closes; closing Add without
    saving reads nothing again."""
    h = household
    acct = made(make(h.c, "Acct", name="Cov list", type="checking"))
    page, problems = signed_in(
        browser, h, "/ui/transactions", ":is(table tbody tr, .grid-item > .grid-row:not(.loading))"
    )
    page.get_by_role("button", name="Import", exact=True).click()
    wait(page, ".dialog input[type=file]", problems)
    press_in_dialog(page, "Escape")
    wait(page, ".dialog", problems, state="detached")

    page.get_by_role("button", name="Add", exact=True).click()
    wait(page, ".dialog #f-amount", problems)
    press_in_dialog(page, "Escape")
    wait(page, ".dialog", problems, state="detached")

    page.get_by_role("button", name="Add", exact=True).click()
    dialog = page.locator(".dialog")
    wait(page, ".dialog #f-amount", problems)
    dialog.locator("#f-account").select_option(acct["id"])
    dialog.locator("#f-amount").fill("-12.34")
    dialog.locator("#f-payee").fill("Cov corner shop")
    dialog.locator("footer button.primary").click()
    wait(page, ".dialog", problems, state="detached")
    wait(
        page,
        ':is(table tbody tr, .grid-item > .grid-row:not(.loading)):has-text("Cov corner shop")',
        problems,
    )
    assert problems == []
    page.close()


def test_a_transaction_made_meanwhile_shows_the_reload_tool_which_brings_it_in(browser, household):
    """S12.20.1.1: a transaction saved elsewhere while the list is read leaves the rows in view
    as they are; filtered to rows it isn't one of, no reload tool shows; the reload tool reads
    the result afresh."""
    h = household
    acct = made(make(h.c, "Acct", name="Cov arrivals", type="checking"))
    page, problems = signed_in(
        browser, h, "/ui/transactions", ":is(table tbody tr, .grid-item > .grid-row:not(.loading))"
    )
    reload = page.locator(".toolbar .grid-reload")
    page.locator("#f-search").fill("cov elsewhere")
    wait(page, "text=No transactions match", problems)
    made(make(h.c, "Txn", accountId=acct["id"], date="2026-12-01", amount="-4.00", payee="Shop"))
    idle(1, page=page, why="no reload tool: the check, asked on the save's event, finds nothing")
    assert reload.count() == 0
    # The filter cleared is a new result, read afresh: Shop in it.
    page.locator("#f-search").fill("")
    wait(
        page, ':is(table tbody tr, .grid-item > .grid-row:not(.loading)):has-text("Shop")', problems
    )
    first = page.locator(
        ":is(table tbody tr, .grid-item > .grid-row:not(.loading))"
    ).first.inner_text()
    made(make(h.c, "Txn", accountId=acct["id"], date="2026-12-01", amount="-5.00",
              payee="Cov elsewhere"))  # fmt: skip
    wait(page, ".toolbar .grid-reload", problems)
    assert (
        page.locator(":is(table tbody tr, .grid-item > .grid-row:not(.loading))").first.inner_text()
        == first
    )
    reload.click()
    wait(
        page,
        ':is(table tbody tr, .grid-item > .grid-row:not(.loading)):has-text("Cov elsewhere")',
        problems,
    )
    assert reload.count() == 0
    assert problems == []
    page.close()

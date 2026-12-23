"""The Transactions screen driven in headless Chromium (requirements S12.2.3): the list read
afresh once Import or Add closes, a transaction added showing at once."""

import pytest
from browser import choose, drawn_row, made, press_in_dialog, row_by_id, signed_in, wait
from edits import make

from moolakata.dev.waits import idle

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_transactions")]
# Every account's transactions, which the household's tests add to: a row is scrolled to.
TXNS = '[role=grid][aria-label="Transactions"]'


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
    choose(dialog.locator("#f-account"), None, acct["id"])
    dialog.locator("#f-amount").fill("-12.34")
    dialog.locator("#f-payee").fill("Cov corner shop")
    dialog.locator("footer button.primary").click()
    wait(page, ".dialog", problems, state="detached")
    drawn_row(page, TXNS, "Cov corner shop")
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
    shop = made(
        make(h.c, "Txn", accountId=acct["id"], date="2026-12-01", amount="-4.00", payee="Shop")
    )
    idle(1, page=page, why="no reload tool: the check, asked on the save's event, finds nothing")
    assert reload.count() == 0
    # The filter cleared is a new result, read afresh: Shop in it.
    page.locator("#f-search").fill("")
    row_by_id(page, TXNS, shop["id"])
    first = page.locator(
        ":is(table tbody tr, .grid-item > .grid-row:not(.loading))"
    ).first.inner_text()
    elsewhere = made(make(h.c, "Txn", accountId=acct["id"], date="2026-12-01", amount="-5.00",
                          payee="Cov elsewhere"))  # fmt: skip
    wait(page, ".toolbar .grid-reload", problems)
    assert (
        page.locator(":is(table tbody tr, .grid-item > .grid-row:not(.loading))").first.inner_text()
        == first
    )
    reload.click()
    row_by_id(page, TXNS, elsewhere["id"])
    assert reload.count() == 0
    assert problems == []
    page.close()

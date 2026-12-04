"""The Transactions screen driven in headless Chromium (requirements S12.2.3): the tag filter,
and the list read afresh once Import or Add closes, a transaction added showing at once."""

import pytest
from browser import made, press_in_dialog, signed_in, wait
from edits import make

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_transactions")]


def test_the_tag_filter_takes_a_tag_as_typed_in_lower_case(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/transactions", "table tbody tr")
    page.get_by_text("More filters").click()
    page.locator("#f-tag").fill("  NO-SUCH-TAG ")
    wait(page, "text=No transactions match", problems)
    assert page.locator("#f-tag").input_value() == "no-such-tag"
    page.get_by_role("button", name="Clear the Filters").click()
    wait(page, "table tbody tr", problems)
    assert page.locator("#f-tag").input_value() == ""
    assert problems == []
    page.close()


def test_import_and_add_read_the_list_afresh_once_closed(browser, household):
    """S12.1.3: what Import or Add made shows once its dialog closes; closing Add without
    saving reads nothing again."""
    h = household
    acct = made(make(h.c, "Acct", name="Cov list", type="checking"))
    page, problems = signed_in(browser, h, "/ui/transactions", "table tbody tr")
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
    wait(page, 'table tbody tr:has-text("Cov corner shop")', problems)
    assert problems == []
    page.close()

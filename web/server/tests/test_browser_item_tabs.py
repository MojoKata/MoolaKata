"""The item dialog's tabs and its refusals, driven in headless Chromium (requirements S1.10.1,
S1.10.6): notes past 20,000 characters are refused at the Notes tab, brought forward."""

import pytest
from browser import made, signed_in, wait
from edits import make
from playwright.sync_api import expect
from test_browser_cov_items import opened, tab

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("item_tabs")]

TOO_LONG = "Notes are up to 20,000 characters."


def item_dialog(browser, h, account: str, name: str):
    coll = made(make(h.c, "Acct", name=account, type="collectables"))
    it = made(make(h.c, "Item", accountId=coll["id"], name=name, acquiredOn="2020-01-01",
                   costBasis="100"))  # fmt: skip
    path = f"/ui/accounts/{coll['id']}/items"
    page, problems = signed_in(browser, h, path, f'tr:has-text("{name}") .row-tool')
    opened(page, problems, name)
    return page, problems, it


def shown(page) -> str:
    return page.locator(".dialog [role=tab][aria-selected=true]").inner_text().strip()


def save(page) -> None:
    page.click(".dialog footer button.primary")


def test_notes_past_20000_characters_are_refused_at_the_notes_tab(browser, household):
    page, problems, it = item_dialog(browser, household, "Tabs coins", "Morgan dollar")
    tab(page, problems, "Notes")
    page.fill("#f-notes", "n" * 20001)
    tab(page, problems, "General")
    save(page)
    wait(page, ".dialog .field:has(#f-notes) .err", problems)
    assert shown(page) == "Notes"
    expect(page.locator(".dialog .field:has(#f-notes) .err")).to_have_text(TOO_LONG)
    assert household.c.get(f"/ui/api/items/{it['id']}").json()["notes"] is None
    assert [p for p in problems if not p.startswith("422 for")] == []
    page.close()

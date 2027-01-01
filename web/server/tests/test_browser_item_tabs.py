"""The item dialog's tabs and its refusals, driven in headless Chromium (requirements S1.10.1,
S1.10.6, S12.15.4): notes past 20,000 characters are refused at the Notes tab, brought forward;
a refused save brings the tab of the first refused field forward once, after which the person
moves between tabs freely; each tab holding a refusal is marked until it is put right; Save
again brings the first refused tab forward again."""

import pytest
from browser import made, signed_in, wait
from edits import make
from playwright.sync_api import expect
from test_browser_cov_items import opened, tab

from moolakata import words as msg

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("item_tabs")]

TOO_LONG = msg.text("notes-too-long")
NAME = msg.text("name-required")  # the name cleared: missing, one problem (S12.15.4)


def item_dialog(browser, h, account: str, name: str):
    coll = made(make(h.c, "Acct", name=account, type="collectibles"))
    it = made(make(h.c, "Item", accountId=coll["id"], name=name, acquiredOn="2020-01-01",
                   costBasis="100"))  # fmt: skip
    path = f"/ui/accounts/{coll['id']}/items"
    page, problems = signed_in(
        browser, h, path, f':is(tr, [role=row]):has-text("{name}") .row-tool'
    )
    opened(page, problems, name)
    return page, problems, it


def shown(page) -> str:
    return page.locator(".dialog [role=tab][aria-selected=true]").inner_text().strip()


def marked(page) -> list[str]:
    tabs = page.locator(".dialog [role=tab]:has(.tab-mark)")
    return [t.strip() for t in tabs.all_inner_texts()]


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


def test_a_refused_save_brings_its_first_tab_forward_once_and_marks_each(browser, household):
    page, problems, it = item_dialog(browser, household, "Tabs stamps", "Blue Mauritius")
    page.fill("#f-name", "")
    tab(page, problems, "Notes")
    page.fill("#f-notes", "n" * 20001)
    tab(page, problems, "Valuation")
    save(page)
    wait(page, ".dialog .field:has(#f-name) .err", problems)
    # The first tab holding a refusal comes forward; each tab holding one is marked.
    assert shown(page) == "General"
    expect(page.locator(".dialog .field:has(#f-name) .err")).to_have_text(NAME)
    assert marked(page) == ["General", "Notes"]
    # Then the person goes where they like, a tab with no refusal too.
    tab(page, problems, "Valuation")
    assert shown(page) == "Valuation"
    tab(page, problems, "Notes")
    expect(page.locator(".dialog .field:has(#f-notes) .err")).to_have_text(TOO_LONG)
    # Put right, its tab's mark goes; the others' stay.
    page.fill("#f-notes", "Bought at auction.")
    expect(page.locator(".dialog [role=tab]:has-text('Notes') .tab-mark")).to_have_count(0)
    assert marked(page) == ["General"]
    assert shown(page) == "Notes"
    # Save again: the first refused tab comes forward again.
    save(page)
    wait(page, ".dialog [role=tab][aria-selected=true]:has-text('General')", problems)
    expect(page.locator(".dialog .field:has(#f-name) .err")).to_have_text(NAME)
    page.fill("#f-name", "Blue Mauritius 1840")
    assert marked(page) == []
    save(page)
    wait(page, ".dialog", problems, state="detached")
    got = household.c.get(f"/ui/api/items/{it['id']}").json()
    assert (got["name"], got["notes"]) == ("Blue Mauritius 1840", "Bought at auction.")
    assert [p for p in problems if not p.startswith("422 for")] == []
    page.close()

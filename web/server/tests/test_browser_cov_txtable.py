"""The transactions' grid driven in headless Chromium (requirements S12.2.3, S12.20): rows ticked
and unticked, every row of the list too, categorized together into one made there with New
category… or into none; a row's category changed in its cell, kept by Save or put back by
Discard, a New category… left keeping its choice; a document attached from its row; a
transaction gone from the chain kept, or the refusal said."""

import json

import pytest
from browser import (
    GRID_ROWS,
    choose,
    made,
    months_back,
    pass_on,
    pick_documents,
    press_in_dialog,
    signed_in,
    wait,
)
from edits import make
from playwright.sync_api import expect
from test_documents import png

from moolakata.dev.waits import until

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_txtable")]

FAILED = json.dumps(
    {"status": 500, "code": "internal", "detail": "Something broke.", "errorId": "err_t"}
)
TOP = ".dialog-layer:not([inert])"


@pytest.fixture
def table(household):
    """An account of its own with two purchases, its Transactions tab's address."""
    h = household
    a = made(make(h.c, "Acct", name="Cov txtable", type="checking"))
    for payee, amount in (("Cov baker", "-10.00"), ("Cov butcher", "-20.00")):
        made(make(h.c, "Txn", accountId=a["id"], date=f"{months_back(1)}-03", amount=amount,
                  payee=payee))  # fmt: skip
    return a, f"/ui/accounts/{a['id']}/transactions"


def rows_of(h, a) -> dict[str, dict]:
    got = h.c.get("/ui/api/transactions", params={"account": a["id"]}).json()["items"]
    return {t["payee"]: t for t in got}


ROW = '[role="grid"] [role="row"]:has-text("{}")'


def tick(page, payee: str) -> None:
    page.locator(ROW.format(payee)).locator(".grid-tick").click()


def test_rows_ticked_are_categorized_together_into_a_new_category_or_none(
    browser, household, table
):
    h = household
    a, path = table
    page, problems = signed_in(browser, h, path, ROW.format("Cov baker"))
    categorize = page.get_by_role("button", name="Categorize…")
    expect_off = "Tick the transactions to categorize first"
    assert categorize.get_attribute("aria-disabled") == "true"
    assert categorize.get_attribute("data-tip") == expect_off
    tick(page, "Cov baker")
    tick(page, "Cov butcher")
    tick(page, "Cov butcher")
    wait(page, '[role="status"]:has-text("1 ticked")', problems)
    tick(page, "Cov butcher")
    wait(page, '[role="status"]:has-text("2 ticked")', problems)
    categorize.click()
    wait(page, f"{TOP} #f-category", problems)
    # New category… left: the choice is as it was.
    choose(page, f"{TOP} #f-category", "new-category")
    wait(page, f"{TOP} #d1-f-name", problems)  # over a dialog: its ids carry the layer's
    press_in_dialog(page, "Escape")
    until(page, "document.querySelectorAll('.dialog').length === 1")
    until(page, "document.querySelector('#f-category')?.dataset.value === ''")
    # Made there, it is chosen, and both go into it.
    choose(page, f"{TOP} #f-category", "new-category")
    wait(page, f"{TOP} #d1-f-name", problems)
    page.fill(f"{TOP} #d1-f-name", "Cov bulk bakery")
    page.click(f"{TOP} footer button.primary")
    until(page, "document.querySelectorAll('.dialog').length === 1")
    cat = next(
        c for c in h.c.get("/ui/api/categories").json()["items"] if c["name"] == "Cov bulk bakery"
    )
    until(page, f"document.querySelector('#f-category')?.dataset.value === {cat['id']!r}")
    page.get_by_role("button", name="Categorize", exact=True).click()
    page.locator(".toast", has_text="2 transactions categorized").wait_for()
    assert {t["categoryId"] for t in rows_of(h, a).values()} == {cat["id"]}
    # Every row of the list, the header's box, all but one unticked: into none.
    wait(page, ROW.format("Cov baker"), problems)
    page.locator('[role="grid"] .grid-head .grid-tick').click()
    wait(page, '[role="status"]:has-text("2 ticked")', problems)
    tick(page, "Cov butcher")
    wait(page, '[role="status"]:has-text("1 ticked")', problems)
    categorize.click()
    wait(page, f"{TOP} #f-category", problems)
    choose(page, f"{TOP} #f-category", "")
    page.get_by_role("button", name="Categorize", exact=True).click()
    page.locator(".toast", has_text="1 transaction categorized").wait_for()
    got = rows_of(h, a)
    assert got["Cov baker"]["categoryId"] is None and got["Cov butcher"]["categoryId"] == cat["id"]
    assert problems == []
    page.close()


def test_a_rows_category_changes_in_its_cell_and_save_keeps_it(browser, household, table):
    """S12.20.13: at rest a pill; Enter, F2 or a double click opens the list of categories in
    the cell; what was chosen is the grid's draft until Save, and Discard puts it back."""
    h = household
    a, path = table
    page, problems = signed_in(browser, h, path, ROW.format("Cov baker"))
    row = page.locator(ROW.format("Cov baker"))
    assert row.locator(".picker").count() == 0  # no field until the cell is changed
    category = row.locator('[role="gridcell"]', has_text="Uncategorized")
    category.dblclick()
    picker = page.get_by_label("Category of Cov baker")
    picker.wait_for()
    # New category… left: the cell is as it was.
    choose(picker, None, "new-category")
    wait(page, ".dialog #f-name", problems)
    press_in_dialog(page, "Escape")
    until(page, "document.querySelectorAll('.dialog').length === 0")
    wait(page, f'{ROW.format("Cov baker")} .pill:has-text("Uncategorized")', problems)
    business = h.cats["Business"]
    category.dblclick()
    choose(picker, None, business)
    page.keyboard.press("Enter")
    wait(page, f'{ROW.format("Cov baker")} .pill:has-text("Business")', problems)
    assert rows_of(h, a)["Cov baker"]["categoryId"] is None  # the draft's until Save
    page.get_by_role("button", name="Discard").click()
    wait(page, f'{ROW.format("Cov baker")} .pill:has-text("Uncategorized")', problems)
    category.click()
    page.keyboard.press("F2")
    choose(page.get_by_label("Category of Cov baker"), None, business)
    page.keyboard.press("Enter")
    page.get_by_role("button", name="Save", exact=True).click()
    page.locator(".toast", has_text="Saved").wait_for()
    assert rows_of(h, a)["Cov baker"]["categoryId"] == business
    assert problems == []
    page.close()


def uploaded(h, name: str, color) -> dict:
    """A document uploaded on Documents, into the inbox: Transactions never upload one (S9.3)."""
    return made(h.c.post("/ui/api/documents", files={"file": (name, png(color), "image/png")}))


def test_a_document_is_attached_from_its_row(browser, household, table):
    """S12.2.3: a row's dim clip opens the document picker, which uploads nothing: closed, nothing
    changes; a save refused says why; a document from the inbox, picked, is attached, and the
    row then shows its clip, the count its tooltip."""
    h = household
    a, path = table
    uploaded(h, "cov-butcher.png", (4, 5, 6))
    page, problems = signed_in(browser, h, path, ROW.format("Cov butcher"))
    clip = page.get_by_role("button", name="Attach a document to Cov butcher")
    clip.click()
    picker = page.get_by_role("dialog", name="Attach Document", exact=True)
    expect(picker.get_by_text("To this transaction.")).to_be_visible()
    assert picker.locator("input[type=file]").count() == 0, "nothing uploaded here"
    attach = picker.get_by_role("button", name="Attach", exact=True)
    assert attach.get_attribute("data-tip") == "Tick the documents to attach first"
    picker.get_by_role("button", name="Cancel", exact=True).click()
    picker.wait_for(state="detached")
    # The save refused by a fault: said, nothing attached.
    page.route(
        "**/ui/api/save",
        lambda route: route.fulfill(status=500, content_type="application/json", body=FAILED),
        times=1,
    )
    clip.click()
    pick_documents(page, ["cov-butcher.png"])
    page.locator(".toast", has_text="Something broke.").wait_for()  # the refusal's own words
    assert rows_of(h, a)["Cov butcher"]["documents"] == 0
    clip.click()
    pick_documents(page, ["cov-butcher.png"])
    wait(page, f'{ROW.format("Cov butcher")} [role="img"][aria-label="1 document"]', problems)
    assert rows_of(h, a)["Cov butcher"]["documents"] == 1
    assert [p for p in problems if "500 for" not in p] == []  # but the fault this test made
    page.close()


def test_documents_are_attached_to_every_row_ticked(browser, household, table):
    """S12.2.3: Attach Document… is off until a row is ticked. With every row ticked (the
    header's box), its picker attaches the documents ticked to each, and says how many; the
    picker searches, and its own header's box ticks every document it lists."""
    h = household
    a, path = table
    uploaded(h, "cov-invoice-a.png", (7, 8, 9))
    uploaded(h, "cov-invoice-b.png", (9, 8, 7))
    page, problems = signed_in(browser, h, path, ROW.format("Cov baker"))
    attach = page.get_by_role("button", name="Attach Document…")
    assert attach.get_attribute("aria-disabled") == "true"
    assert attach.get_attribute("data-tip") == "Tick the transactions to attach it to first"
    page.locator('main [role="grid"] .grid-head .grid-tick').click()
    wait(page, '[role="status"]:has-text("2 ticked")', problems)
    # Closed without a choice: nothing happens.
    attach.click()
    picker = page.get_by_role("dialog", name="Attach Document", exact=True)
    expect(picker.get_by_text("To the 2 transactions ticked.")).to_be_visible()
    picker.get_by_role("button", name="Cancel", exact=True).click()
    picker.wait_for(state="detached")
    attach.click()
    search = picker.get_by_label("Search documents")
    search.fill("cov-no-such-document")
    expect(picker.get_by_text("No document matches")).to_be_visible()
    search.fill("cov-invoice")
    expect(picker.locator(GRID_ROWS)).to_have_count(2)
    picker.locator(".grid-head .grid-tick").click()
    wait(page, '.dialog [role="status"]:has-text("2 ticked")', problems)
    picker.get_by_role("button", name="Attach", exact=True).click()
    page.locator(".toast", has_text="2 documents attached to 2 transactions").wait_for()
    got = rows_of(h, a)
    assert got["Cov baker"]["documents"] == 2 and got["Cov butcher"]["documents"] == 2
    assert problems == []
    page.close()


def test_the_document_pickers_empty_lists_say_where_documents_are_uploaded(
    browser, household, table
):
    """S12.2.3: with the inbox empty the picker says so, of the kind it filters by, and links to
    Documents; All with none says none are uploaded yet."""
    h = household
    _, path = table
    page, problems = signed_in(browser, h, path, ROW.format("Cov baker"))
    none = json.dumps({"items": [], "total": 0, "offset": 0, "limit": 500})
    page.route(
        "**/ui/api/documents?*",
        lambda route: route.fulfill(status=200, content_type="application/json", body=none),
    )
    page.get_by_role("button", name="Attach a document to Cov baker").click()
    picker = page.get_by_role("dialog", name="Attach Document", exact=True)
    expect(picker.get_by_text("Nothing of kind Receipt in the inbox.", exact=False)).to_be_visible()
    choose(picker.locator("#f-picker-kind"), label="Any kind")
    expect(picker.get_by_text("Nothing in the inbox.", exact=False)).to_be_visible()
    picker.get_by_role("radio", name="All", exact=True).click()
    expect(picker.get_by_text("No documents yet.", exact=False)).to_be_visible()
    picker.get_by_role("link", name="Documents").click()
    picker.wait_for(state="detached")
    page.wait_for_url("**/ui/documents")
    assert problems == []
    page.close()


def test_a_transaction_gone_from_the_chain_is_kept_or_the_refusal_said(browser, household, table):
    """S3.6: a transaction the explorer no longer finds is marked gone, with Keep It; kept,
    it says so; refused, it says why."""
    h = household
    acct, path = table

    def gone(route):
        got = pass_on(route)
        body = got.json()
        for t in body["items"]:
            if t["payee"] == "Cov baker":
                t["offChainAt"] = "2026-11-01T00:00:00Z"
        route.fulfill(response=got, body=json.dumps(body))

    def a_wallet(route):
        # Keep It's place is kept where a wallet's transactions may be listed (S12.20.19).
        got = pass_on(route)
        body = got.json()
        items = body["items"] if isinstance(body, dict) else body
        other = next(a for a in items if a["id"] != acct["id"])
        other["type"] = "crypto-wallet"
        route.fulfill(response=got, body=json.dumps(body))

    page, problems = signed_in(browser, h, "/ui/accounts", "main")
    page.route("**/ui/api/transactions?*", gone)
    page.route("**/ui/api/accounts", a_wallet)
    page.route("**/ui/api/accounts?*", a_wallet)
    answers = [(500, FAILED), (200, "{}")]
    page.route(
        "**/ui/api/transactions/*/keep",
        lambda route: route.fulfill(
            status=answers[0][0], content_type="application/json", body=answers.pop(0)[1]
        ),
    )
    page.goto(h.base + path)
    wait(page, f'{ROW.format("Cov baker")} .pill:has-text("gone")', problems)
    keep = page.get_by_role("button", name="Keep Cov baker")
    keep.click()
    page.locator(".toast", has_text="Something broke.").wait_for()
    keep.click()
    page.locator(".toast", has_text="Kept").wait_for()
    assert page.locator(".dialog").count() == 0
    assert [p for p in problems if "500 for" not in p] == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()


def test_the_order_chosen_is_kept_and_the_first_fetch_after_a_reload_asks_for_it(
    browser, household, table
):
    """S12.20.4: the sort is kept in the browser by the grid's name; after a reload the list's
    first block is already fetched in it, and Reset › Sorting puts it back to newest first."""
    _, tab = table
    page, problems = signed_in(browser, household, tab, ROW.format("Cov baker"))
    amount = page.get_by_role("columnheader", name="Amount")
    with page.expect_request(lambda r: "/ui/api/transactions" in r.url and "sort=amount" in r.url):
        amount.click()
    wait(page, ROW.format("Cov butcher"), problems)
    kept = page.evaluate("JSON.parse(localStorage.getItem('mk-grid-account-transactions'))")
    assert kept["sort"] == [{"id": "amount", "desc": False}], kept
    asked = []
    page.on("request", lambda r: "/ui/api/transactions?" in r.url and asked.append(r.url))
    page.reload()
    wait(page, ROW.format("Cov baker"), problems)
    assert asked and "sort=amount" in asked[0], asked
    expect(amount).to_have_attribute("aria-sort", "ascending")
    amount.locator(".grid-hmenu").click()
    page.get_by_role("menu").first.get_by_role("menuitem", name="Reset").hover()
    page.get_by_role("menu", name="Reset").get_by_role("menuitem", name="Sorting").click()
    expect(page.get_by_role("columnheader", name="Date")).to_have_attribute(
        "aria-sort", "descending"
    )
    assert page.evaluate("localStorage.getItem('mk-grid-account-transactions')") is None
    assert problems == []
    page.close()

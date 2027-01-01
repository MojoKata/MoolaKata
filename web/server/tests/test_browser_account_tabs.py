"""An account page's Positions and Documents tabs in headless Chromium (requirements S12.2.2):
Positions, for an investing account other than a 529 or a DAF, holds the Positions screen's
tables for that account alone; Documents, on every account, lists the documents kept with the
account (its statements) or its transactions, and uploads more. A tab other than Overview
loads on its first use, its skeleton in its place until its module is here (S17.3.4). Each test
makes its own accounts in the shared household."""

import io

import pytest
from browser import Household, made, months_back, press_in_dialog, signed_in, upload_asked, wait
from edits import attach, edit, make
from test_browser_positions import brokerage, trade

from moolakata.dev.waits import until

pytestmark = pytest.mark.browser

BOUGHT, SOLD = f"{months_back(2)}-03", f"{months_back(1)}-03"


# A data grid's rows (S12.20), not the bodies they open to; its words when it has none.
ROWS = ".grid-item > .grid-row:not(.loading):not(.grid-body)"
EMPTY = "main .grid-bodycell.dim"


def tabs(page) -> list[str]:
    return page.locator(".tabs [role=tab]").all_inner_texts()


def png(rgb: tuple[int, int, int]) -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (40, 30), rgb).save(out, "PNG")
    return out.getvalue()


def document(h: Household, name: str, rgb) -> dict:
    return made(h.c.post("/ui/api/documents", files={"file": (name, png(rgb), "image/png")}))


def test_which_accounts_have_positions_and_documents(browser, household):
    h = household
    acct = {
        t: made(make(h.c, "Acct", name=f"Tabs {t}", type=t))["id"]
        for t in ("brokerage", "checking", "529", "daf")
    }
    page, problems = signed_in(browser, h, f"/ui/accounts/{acct['brokerage']}", ".tabs")
    got = tabs(page)
    assert got[got.index("Holdings") + 1] == "Positions", "after Holdings"
    assert got[got.index("Reconcile") + 1] == "Documents", "after Reconcile"
    for t, positions in (("checking", False), ("529", False), ("daf", False)):
        page.goto(f"{h.base}/ui/accounts/{acct[t]}")
        wait(page, ".tabs", problems)
        assert ("Positions" in tabs(page)) is positions, t
        assert "Documents" in tabs(page), t
    assert problems == []
    page.close()


def test_positions_shows_the_accounts_own_open_and_closed(browser, household):
    h = household
    mine, other = brokerage(h, "Tabs Mine"), brokerage(h, "Tabs Other")
    trade(h, mine, BOUGHT, "buy", "ZTAB", 10, 50)
    trade(h, mine, BOUGHT, "buy", "ZTAC", 4, 20)
    trade(h, mine, SOLD, "sell", "ZTAC", 4, 25)
    trade(h, other, BOUGHT, "buy", "ZTAD", 3, 10)
    page, problems = signed_in(browser, h, f"/ui/accounts/{mine}/positions", ROWS)
    table = page.get_by_role("grid", name="Open positions")
    assert table.get_by_role("columnheader", name="Account").count() == 0, "one account: no column"
    assert table.locator(ROWS).all_inner_texts()[0].lstrip("▸ \n").startswith("ZTAB")
    assert table.locator(ROWS).count() == 1, "ZTAC is closed, ZTAD another account's"
    assert table.locator(".grid-tick").count() == 0, "legs are grouped on the Positions screen"
    table.locator(ROWS).first.locator(".grid-toggle").click()
    page.get_by_role("grid", name="Lots of ZTAB").wait_for()
    page.get_by_role("button", name="Closed", exact=True).click()
    closing = page.get_by_role("grid", name="Closing trades")
    closing.wait_for()
    rows = closing.locator(ROWS).all_inner_texts()
    assert len(rows) == 1 and rows[0].startswith("ZTAC")
    page.goto(f"{h.base}/ui/accounts/{other}/positions")
    wait(page, f"main {ROWS}", problems)
    assert page.locator(f"main {ROWS}").all_inner_texts()[0].lstrip("▸ \n").startswith("ZTAD")
    assert problems == []
    page.close()


def test_positions_with_nothing_held_says_so(browser, household):
    h = household
    empty = brokerage(h, "Tabs Empty")
    page, problems = signed_in(browser, h, f"/ui/accounts/{empty}/positions", EMPTY)
    assert page.locator(EMPTY).inner_text() == "Nothing open"
    page.get_by_role("button", name="Closed", exact=True).click()
    wait(page, f"{EMPTY}:has-text('Nothing closed yet')", problems)
    assert problems == []
    page.close()


def test_documents_lists_those_kept_with_the_account_or_its_transactions(browser, household):
    h = household
    acct = made(make(h.c, "Acct", name="Tabs Documents", type="checking"))["id"]
    elsewhere = made(make(h.c, "Acct", name="Tabs Elsewhere", type="checking"))["id"]
    txn = made(make(h.c, "Txn", accountId=acct, date=SOLD, amount="-9.00", payee="Tabs"))
    away = made(make(h.c, "Txn", accountId=elsewhere, date=SOLD, amount="-8.00", payee="Away"))
    on_txn = document(h, "tabs-txn.png", (200, 10, 10))
    statement = document(h, "tabs-statement.png", (10, 200, 10))
    other = document(h, "tabs-other.png", (10, 10, 200))
    made(attach(h.c, on_txn["id"], txn["id"]))
    made(attach(h.c, statement["id"], acct, kind="account"))
    made(attach(h.c, other["id"], away["id"]))
    page, problems = signed_in(browser, h, f"/ui/accounts/{acct}/documents", ".gallery")
    cards = page.locator(".gallery .document").all_inner_texts()
    assert len(cards) == 2
    assert any("tabs-txn" in c for c in cards) and any("tabs-statement" in c for c in cards)
    page.locator(".gallery .document", has_text="tabs-statement").click()
    wait(page, ".dialog", problems)
    press_in_dialog(page, "Escape")
    wait(page, ".dialog", problems, state="detached")
    page.goto(f"{h.base}/ui/accounts/{made(make(h.c, 'Acct', name='Tabs None', type='cash'))['id']}"
              "/documents")  # fmt: skip
    wait(page, ".empty:has-text('No documents yet')", problems)
    assert problems == []
    page.close()


def upload_on_tab(browser, h: Household, acct: str, name: str, data: bytes):
    """The account's Documents tab with the file uploaded on it, its dialog open."""
    page, problems = signed_in(browser, h, f"/ui/accounts/{acct}/documents", ".drop")
    page.set_input_files(
        "#f-document-files", files=[{"name": name, "mimeType": "image/png", "buffer": data}]
    )
    upload_asked(page)
    wait(page, '.toast:has-text("Uploaded 1 document")', problems)
    wait(page, ".dialog", problems)
    return page, problems


def links(h: Household, name: str) -> list[dict]:
    r = next(x for x in h.c.get("/ui/api/documents").json()["items"] if x["fileName"] == name)
    return [{"kind": x["kind"], "itemId": x["itemId"]} for x in r["links"]]


def test_a_document_uploaded_on_the_tab_is_attached_to_the_account_in_one_click(browser, household):
    h = household
    acct = made(make(h.c, "Acct", name="Tabs Upload", type="checking"))["id"]
    page, problems = upload_on_tab(browser, h, acct, "tabs-up.png", png((90, 90, 9)))
    wait(page, '.dialog .list-item:has-text("Tabs Upload"):has-text("attached when you save")',
         problems)  # fmt: skip
    page.locator(".dialog footer").get_by_role("button", name="Save", exact=True).click()
    wait(page, ".dialog", problems, state="detached")
    assert links(h, "tabs-up.png") == [{"kind": "account", "itemId": acct}]
    wait(page, '.gallery .document:has-text("tabs-up")', problems)
    assert problems == []
    page.close()


def test_a_document_uploaded_on_the_tab_goes_to_a_transaction_instead(browser, household):
    h = household
    acct = made(make(h.c, "Acct", name="Tabs Instead", type="checking"))["id"]
    txn = made(make(h.c, "Txn", accountId=acct, date=SOLD, amount="-17.30", payee="Tabs Deli"))
    data = png((30, 140, 70))
    # Uploaded before with its date and amount, so the same file again offers the transaction.
    r = made(h.c.post("/ui/api/documents", files={"file": ("tabs-deli.png", data, "image/png")}))
    made(edit(h.c, "Docmt", f"/ui/api/documents/{r['id']}", date=SOLD, amount="17.30"))
    page, problems = upload_on_tab(browser, h, acct, "tabs-deli.png", data)
    notice = page.locator(".dialog .notice", has_text="Attach to")
    wait(page, '.dialog .notice:has-text("Tabs Deli")', problems)
    notice.get_by_role("button", name="Attach", exact=True).click()
    wait(page, '.dialog .list-item:has-text("Tabs Deli")', problems)
    chosen = page.locator(".dialog .list-item", has_text="attached when you save")
    assert chosen.all_inner_texts() == [chosen.first.inner_text()], "one: the account's gone"
    assert "Tabs Deli" in chosen.first.inner_text()
    page.locator(".dialog footer").get_by_role("button", name="Save", exact=True).click()
    wait(page, ".dialog", problems, state="detached")
    assert links(h, "tabs-deli.png") == [{"kind": "transaction", "itemId": txn["id"]}]
    assert problems == []
    page.close()


def test_a_document_uploaded_on_the_tab_and_closed_stays_in_the_inbox(browser, household):
    h = household
    acct = made(make(h.c, "Acct", name="Tabs Closed", type="checking"))["id"]
    page, problems = upload_on_tab(browser, h, acct, "tabs-closed.png", png((140, 30, 140)))
    press_in_dialog(page, "Escape")
    wait(page, ".dialog", problems, state="detached")
    assert page.locator(".dialog-ask").count() == 0, "nothing changed: nothing asked"
    assert links(h, "tabs-closed.png") == []
    inbox = h.c.get("/ui/api/documents", params={"show": "inbox"}).json()["items"]
    assert "tabs-closed.png" in [x["fileName"] for x in inbox]
    wait(page, ".empty:has-text('No documents yet')", problems)
    assert problems == []
    page.close()


def test_a_tab_loaded_on_first_use_draws_its_skeleton_until_its_module_is_here(browser, household):
    """S17.3.4: the Transactions tab's module, held on its way, leaves a grid's skeleton in the
    tab's place, busy, so the page does not settle; once the module arrives the tab draws, and
    the skeleton is gone."""
    h = household
    acct = made(make(h.c, "Acct", name="Tabs Later", type="checking"))["id"]
    page, problems = signed_in(browser, h, "/ui/accounts", ".tabs, main")
    module = "**/screens/account-transactions.js"
    held = []
    page.route(module, lambda route: route.continue_() if held else held.append(route))
    page.goto(f"{h.base}/ui/accounts/{acct}/transactions")
    page.locator("main .skeleton-part[aria-busy=true] .skeleton-bars.grid").wait_for()
    until(page, lambda: held, what="the Transactions tab's module held")
    assert page.get_by_role("grid", name="Transactions of Tabs Later").count() == 0
    held[0].continue_()
    page.unroute(module)
    wait(page, EMPTY, problems)
    assert page.get_by_role("grid", name="Transactions of Tabs Later").count() == 1
    assert page.locator("main .skeleton-part").count() == 0
    assert problems == []
    page.close()

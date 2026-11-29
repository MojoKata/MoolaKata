"""An account page's Positions and Receipts tabs in headless Chromium (requirements S12.2.2):
Positions, for an investing account other than a 529 or a DAF, holds the Positions screen's
tables for that account alone; Receipts, on every account, lists the receipts kept with the
account (its statements) or its transactions, and uploads more. Each test makes its own
accounts in the shared household."""

import io

import pytest
from browser import Household, made, months_back, signed_in, wait
from edits import attach, make
from test_browser_positions import brokerage, trade

pytestmark = pytest.mark.browser

BOUGHT, SOLD = f"{months_back(2)}-03", f"{months_back(1)}-03"


def tabs(page) -> list[str]:
    return page.locator(".tabs [role=tab]").all_inner_texts()


def png(rgb: tuple[int, int, int]) -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (40, 30), rgb).save(out, "PNG")
    return out.getvalue()


def receipt(h: Household, name: str, rgb) -> dict:
    return made(h.c.post("/ui/api/receipts", files={"file": (name, png(rgb), "image/png")}))


def test_which_accounts_have_positions_and_receipts(browser, household):
    h = household
    acct = {
        t: made(make(h.c, "Acct", name=f"Tabs {t}", type=t))["id"]
        for t in ("brokerage", "checking", "529", "daf")
    }
    page, problems = signed_in(browser, h, f"/ui/accounts/{acct['brokerage']}", ".tabs")
    got = tabs(page)
    assert got[got.index("Holdings") + 1] == "Positions", "after Holdings"
    assert got[got.index("Reconcile") + 1] == "Receipts", "after Reconcile"
    for t, positions in (("checking", False), ("529", False), ("daf", False)):
        page.goto(f"{h.base}/ui/accounts/{acct[t]}")
        wait(page, ".tabs", problems)
        assert ("Positions" in tabs(page)) is positions, t
        assert "Receipts" in tabs(page), t
    assert problems == []
    page.close()


def test_positions_shows_the_accounts_own_open_and_closed(browser, household):
    h = household
    mine, other = brokerage(h, "Tabs Mine"), brokerage(h, "Tabs Other")
    trade(h, mine, BOUGHT, "buy", "ZTAB", 10, 50)
    trade(h, mine, BOUGHT, "buy", "ZTAC", 4, 20)
    trade(h, mine, SOLD, "sell", "ZTAC", 4, 25)
    trade(h, other, BOUGHT, "buy", "ZTAD", 3, 10)
    page, problems = signed_in(browser, h, f"/ui/accounts/{mine}/positions", "table.t")
    table = page.locator("table.t")
    assert table.locator("th", has_text="Account").count() == 0, "one account: no column"
    assert table.locator("tbody tr").all_inner_texts()[0].startswith("ZTAB")
    assert table.locator("tbody tr").count() == 1, "ZTAC is closed, ZTAD another account's"
    table.get_by_role("button", name="ZTAB").click()
    wait(page, 'table.t td[colspan="7"]:has-text("10 bought")', problems)
    page.get_by_role("button", name="Closed", exact=True).click()
    wait(page, "table.t caption:has-text('Closing trades')", problems)
    rows = page.locator("table.t tbody tr").all_inner_texts()
    assert len(rows) == 1 and rows[0].startswith("ZTAC")
    page.goto(f"{h.base}/ui/accounts/{other}/positions")
    wait(page, "table.t tbody tr", problems)
    assert page.locator("table.t tbody tr").all_inner_texts()[0].startswith("ZTAD")
    assert problems == []
    page.close()


def test_positions_with_nothing_held_says_so(browser, household):
    h = household
    empty = brokerage(h, "Tabs Empty")
    page, problems = signed_in(browser, h, f"/ui/accounts/{empty}/positions", ".empty")
    assert page.locator(".empty").inner_text() == "Nothing open"
    page.get_by_role("button", name="Closed", exact=True).click()
    wait(page, ".empty:has-text('Nothing closed yet')", problems)
    assert problems == []
    page.close()


def test_receipts_lists_those_kept_with_the_account_or_its_transactions(browser, household):
    h = household
    acct = made(make(h.c, "Acct", name="Tabs Receipts", type="checking"))["id"]
    elsewhere = made(make(h.c, "Acct", name="Tabs Elsewhere", type="checking"))["id"]
    txn = made(make(h.c, "Txn", accountId=acct, date=SOLD, amount="-9.00", payee="Tabs"))
    away = made(make(h.c, "Txn", accountId=elsewhere, date=SOLD, amount="-8.00", payee="Away"))
    on_txn = receipt(h, "tabs-txn.png", (200, 10, 10))
    statement = receipt(h, "tabs-statement.png", (10, 200, 10))
    other = receipt(h, "tabs-other.png", (10, 10, 200))
    made(attach(h.c, on_txn["id"], txn["id"]))
    made(attach(h.c, statement["id"], acct, kind="account"))
    made(attach(h.c, other["id"], away["id"]))
    page, problems = signed_in(browser, h, f"/ui/accounts/{acct}/receipts", ".receipts")
    cards = page.locator(".receipts .receipt").all_inner_texts()
    assert len(cards) == 2
    assert any("tabs-txn" in c for c in cards) and any("tabs-statement" in c for c in cards)
    page.locator(".receipts .receipt", has_text="tabs-statement").click()
    wait(page, ".dialog", problems)
    page.keyboard.press("Escape")
    wait(page, ".dialog", problems, state="detached")
    page.goto(f"{h.base}/ui/accounts/{made(make(h.c, 'Acct', name='Tabs None', type='cash'))['id']}"
              "/receipts")  # fmt: skip
    wait(page, ".empty:has-text('No receipts yet')", problems)
    assert problems == []
    page.close()


def test_a_receipt_uploaded_on_the_tab_opens_to_be_attached(browser, household):
    h = household
    acct = made(make(h.c, "Acct", name="Tabs Upload", type="checking"))["id"]
    page, problems = signed_in(browser, h, f"/ui/accounts/{acct}/receipts", ".drop")
    page.set_input_files(
        "#f-receipt-files",
        files=[{"name": "tabs-up.png", "mimeType": "image/png", "buffer": png((90, 90, 9))}],
    )
    wait(page, '.toast:has-text("Uploaded 1 receipt")', problems)
    wait(page, ".dialog", problems)
    assert problems == []
    page.close()

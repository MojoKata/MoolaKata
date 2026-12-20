"""The transaction dialog driven in headless Chromium (requirements S2): Reimbursable offers the
money out as the amount to be paid back; a transaction's receipts show as links, and a file
attached already is not attached again; shares moved in take lots added and removed. Each test
uses an account of its own, taken away after it with what it holds."""

import pytest
from browser import choose, made, signed_in, wait
from edits import attach, detach, drop, make
from playwright.sync_api import expect
from test_receipts import png

from moolakata.dev.waits import eventually, until

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_transaction_dialog")]


def escaped(page, dialog) -> None:
    """Escape closes `dialog`, through Discard when it asks first (S12.15.6): whichever comes
    is waited for, never read at once."""
    page.keyboard.press("Escape")
    discard = page.get_by_role("button", name="Discard")
    until(page, lambda: discard.is_visible() or dialog.count() == 0, what="closed or asked")
    if discard.is_visible():
        discard.click()
    expect(dialog).to_have_count(0)


def account(h, name: str, type_: str = "checking") -> dict:
    return made(make(h.c, "Acct", name=name, type=type_))


def opened(browser, h, acct: dict, payee: str):
    page, problems = signed_in(browser, h, f"/ui/accounts/{acct['id']}/transactions",
                               f':is(tr, [role=row]):has-text("{payee}") .row-tool')  # fmt: skip
    page.locator(f':is(tr, [role=row]):has-text("{payee}") .row-tool').click()
    wait(page, ".dialog #f-amount", problems)
    return page, problems


def test_reimbursable_offers_the_money_out_as_what_is_paid_back(browser, household):
    """S2.9: switched on, the amount to be paid back is the money out; off, none is."""
    h = household
    acct = account(h, "Cov reimbursed")
    made(make(h.c, "Txn", accountId=acct["id"], date="2026-09-10", amount="-84.20",
              payee="Cov conference lunch"))  # fmt: skip
    page, problems = opened(browser, h, acct, "Cov conference lunch")
    dialog = page.locator(".dialog")
    dialog.get_by_role("switch", name="Reimbursable").click()
    wait(page, ".dialog #f-reimbursable-amount", problems)
    assert dialog.locator("#f-reimbursable-amount").input_value() == "84.20"
    dialog.locator("#f-owed-by").fill("Acme")
    dialog.get_by_role("switch", name="Reimbursable").click()
    dialog.locator("#f-reimbursable-amount").wait_for(state="detached")
    dialog.get_by_role("switch", name="Reimbursable").click()
    dialog.locator("#f-reimbursable-amount").wait_for()
    dialog.locator("footer button.primary").click()
    wait(page, ".dialog", problems, state="detached")
    [txn] = h.c.get("/ui/api/transactions", params={"account": [acct["id"]]}).json()["items"]
    assert str(txn["reimbursable"]) in ("84.20", "84.2")
    assert problems == []
    page.close()


def test_a_transactions_receipts_show_and_one_attached_already_is_not_again(browser, household):
    """S9.3: the receipts attached show as links to their files; a file uploaded again is the
    receipt already kept, attached once."""
    h = household
    acct = account(h, "Cov with receipt")
    txn = made(make(h.c, "Txn", accountId=acct["id"], date="2026-09-11", amount="-9.99",
                    payee="Cov stationer"))  # fmt: skip
    data = png((90, 10, 140))
    receipt = made(h.c.post("/ui/api/receipts", files={"file": ("pens.png", data, "image/png")}))
    made(attach(h.c, receipt["id"], txn["id"]))
    page, problems = opened(browser, h, acct, "Cov stationer")
    dialog = page.locator(".dialog")
    pill = dialog.locator("#x-receipts a.pill")
    pill.first.wait_for()
    assert pill.count() == 1
    assert pill.first.get_attribute("href") == f"/ui/api/receipts/{receipt['id']}/file"
    dialog.locator("#f-add-receipt").set_input_files(
        files=[{"name": "pens.png", "mimeType": "image/png", "buffer": data}]
    )
    page.locator(".toast", has_text="Uploaded 1 receipt").wait_for()
    assert dialog.locator("#x-receipts .pill.info").count() == 0, "not attached twice"
    page.keyboard.press("Escape")
    wait(page, ".dialog", problems, state="detached")
    assert problems == []
    page.close()
    path = f"/ui/api/receipts/{receipt['id']}"
    eventually(lambda: h.c.get(path).json()["readStatus"] not in ("waiting", "reading"),
               timeout=60, what="the receipt read")  # fmt: skip
    made(detach(h.c, receipt["id"], txn["id"]))
    r = drop(h.c, "Rcpt", path, confirm=True)
    assert r.status_code == 200, r.text


def test_shares_moved_in_take_lots_added_and_removed(browser, household):
    """S2.2: lots are added one by one, each with its day, quantity and basis, and removed."""
    h = household
    brk = account(h, "Cov moved in", "brokerage")
    made(make(h.c, "Txn", accountId=brk["id"], date="2026-09-12", kind="transfer-in",
              symbol="VXUS", quantity="10", amount="0", payee="Cov moved VXUS"))  # fmt: skip
    page, problems = opened(browser, h, brk, "Cov moved VXUS")
    lots = page.locator(".dialog #f-transfer-lots")
    lots.wait_for()
    add = lots.get_by_role("button", name="Add a Lot")
    add.click()
    add.click()
    expect(lots.get_by_label("Lot 2: quantity")).to_have_count(1)
    lots.get_by_label("Lot 1: quantity").fill("6")
    lots.get_by_label("Lot 1: cost basis").fill("300")
    lots.get_by_label("Lot 2: quantity").fill("4")
    lots.get_by_role("button", name="Remove").last.click()
    expect(lots.get_by_label("Lot 2: quantity")).to_have_count(0)
    lots.get_by_role("button", name="Remove").click()
    expect(lots.get_by_label("Lot 1: quantity")).to_have_count(0)
    escaped(page, page.locator(".dialog"))
    assert problems == []
    page.close()


def test_a_trade_made_cash_drops_its_shares_price_and_fees(browser, household):
    """S2.2, R3.11: a kind switched leaves behind none of what the new kind doesn't have: a
    buy made cash in loses its shares, price and fees, so the save refuses none and keeps
    none."""
    h = household
    brk = account(h, "Cov kind switched", "brokerage")
    made(make(h.c, "Txn", accountId=brk["id"], date="2026-09-14", kind="buy", symbol="VTI",
              quantity="2", price="10", fees="0", amount="-20.00",
              payee="Cov switched VTI"))  # fmt: skip
    page, problems = opened(browser, h, brk, "Cov switched VTI")
    dialog = page.locator(".dialog")
    expect(dialog.locator("#f-quantity")).to_have_count(1)
    choose(dialog.locator("#f-kind"), None, "deposit")
    expect(dialog.locator("#f-quantity")).to_have_count(0)
    expect(dialog.locator("#f-fees")).to_have_count(0)
    dialog.locator("footer button.primary").click()
    wait(page, ".dialog", problems, state="detached")
    [txn] = h.c.get("/ui/api/transactions", params={"account": [brk["id"]]}).json()["items"]
    assert (txn["kind"], txn["quantity"], txn["price"], txn["fees"]) == (
        "deposit",
        None,
        None,
        None,
    )
    assert problems == []
    page.close()

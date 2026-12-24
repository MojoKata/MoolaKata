"""The navigation's count badges driven in headless Chromium (requirements S12.1.1.1, S12.6): a
transaction to categorise and a receipt in the inbox, written by another client, reach the
open page's badges through the live stream without a reload, and go again when taken away;
the Dashboard's inbox line opens Receipts on its Inbox. What a test makes it takes away, so
the shared household's counts are as they were."""

import pytest
from browser import made, signed_in
from edits import drop, make
from playwright.sync_api import expect
from test_receipts import png

from moolakata.dev.waits import eventually

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("badges")]


def _badge(page, label: str):
    return page.locator(".side a.nav-item", has_text=label).locator(".nav-badge")


def _shows(page, label: str, n: int) -> None:
    if n:
        expect(_badge(page, label)).to_have_text(str(n))
    else:
        expect(_badge(page, label)).to_have_count(0)


def _counts(h) -> dict:
    r = h.c.get("/ui/api/badges")
    assert r.status_code == 200, r.text
    return r.json()


def test_a_transaction_to_categorise_reaches_the_badge_and_leaves_it(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/", ".side .nav-item")
    was = _counts(h).get("transactions", 0)
    _shows(page, "Transactions", was)
    t = made(make(h.c, "Txn", accountId=h.checking["id"], date="2026-01-06",
                  amount="-9.99", payee="Badge kiosk", kind="withdrawal"))  # fmt: skip
    try:
        _shows(page, "Transactions", was + 1)
    finally:
        assert drop(h.c, "Txn", f"/ui/api/transactions/{t['id']}", confirm=True).status_code == 200
    _shows(page, "Transactions", was)
    assert problems == []
    page.close()


def test_a_receipt_uploaded_counts_in_the_inbox_and_its_line_opens_the_inbox(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/", ".side .nav-item")
    was = _counts(h).get("receipts", 0)
    _shows(page, "Receipts", was)
    r = h.c.post(
        "/ui/api/receipts",
        files={"file": ("badge.png", png((90, 30, 160)), "application/octet-stream")},
    )
    assert r.status_code in (200, 201), r.text
    path = f"/ui/api/receipts/{r.json()['id']}"
    try:
        _shows(page, "Receipts", was + 1)
        page.reload()
        card = page.locator('[data-help="needs-attention"]')
        line = card.locator(".list-item", has_text="in the inbox")
        expect(line).to_contain_text(f"{was + 1} receipt")
        line.get_by_role("link", name="See").click()
        expect(page).to_have_url(f"{h.base}/ui/receipts?show=inbox")
        expect(
            page.get_by_role("group", name="Show").get_by_role("button", name="Inbox")
        ).to_have_attribute("aria-pressed", "true")
    finally:
        # Off the receipts page before the delete: its inbox would load the deleted receipt's
        # thumbnail (a 404) as the live stream redraws it.
        page.goto(h.base + "/ui/")
        page.locator(".side .nav-item").first.wait_for()
        eventually(
            lambda: h.c.get(path).json()["readStatus"] not in ("waiting", "reading"),
            timeout=60,
            what="the uploaded receipt read",
        )
        assert drop(h.c, "Rcpt", path, confirm=True).status_code == 200
    _shows(page, "Receipts", was)
    assert problems == []
    page.close()

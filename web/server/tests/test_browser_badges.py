"""The navigation's count badges driven in headless Chromium (requirements S12.1.1.1, S12.6): a
transaction to categorize and a document in the inbox, written by another client, reach the
open page's badges through the live stream without a reload, and go again when taken away;
the Dashboard's inbox line opens Documents on its Inbox. What a test makes it takes away, so
the shared household's counts are as they were."""

import pytest
from browser import made, signed_in
from edits import drop, make
from playwright.sync_api import expect
from test_documents import png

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


def test_a_transaction_to_categorize_reaches_the_badge_and_leaves_it(browser, household):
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


def test_a_document_uploaded_counts_in_the_inbox_and_its_line_opens_the_inbox(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/", ".side .nav-item")
    was = _counts(h).get("documents", 0)
    _shows(page, "Documents", was)
    r = h.c.post(
        "/ui/api/documents",
        files={"file": ("badge.png", png((90, 30, 160)), "application/octet-stream")},
    )
    assert r.status_code in (200, 201), r.text
    path = f"/ui/api/documents/{r.json()['id']}"
    try:
        _shows(page, "Documents", was + 1)
        page.reload()
        card = page.locator('[data-help="needs-attention"]')
        line = card.locator(".list-item", has_text="in the inbox")
        expect(line).to_contain_text(f"{was + 1} document")
        line.get_by_role("link", name="See").click()
        expect(page).to_have_url(f"{h.base}/ui/documents?show=inbox")
        expect(
            page.get_by_role("group", name="Show").get_by_role("button", name="Inbox")
        ).to_have_attribute("aria-pressed", "true")
    finally:
        eventually(
            lambda: h.c.get(path).json()["readStatus"] not in ("waiting", "reading"),
            timeout=60,
            what="the uploaded document read",
        )
        # Off the inbox before it goes: its read gives it a thumbnail, which the inbox's line
        # would fetch after the delete, and be answered 404.
        page.goto(f"{h.base}/ui/")
        page.wait_for_selector(".side .nav-item")
        assert drop(h.c, "Docmt", path, confirm=True).status_code == 200
    _shows(page, "Documents", was)
    assert problems == []
    page.close()

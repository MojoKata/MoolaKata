"""Documents as a gallery or as rows, driven in headless Chromium (requirements S12.2.11, #932):
the gallery draws only the rows of cards in view of a long list read a block at a time; the
switch keeps the view in the browser; filters set in the rows go to the server and hold in the
gallery, which says how many and clears them. The list is answered here, 300 documents long."""

import json
from urllib.parse import parse_qs, urlparse

import pytest
from browser import signed_in, wait
from playwright.sync_api import expect

pytestmark = pytest.mark.browser

TOTAL = 300


def _document(i: int) -> dict:
    return {
        "id": f"Docmt_{i:026d}",
        "fileName": f"fake-{i}.png",
        "mediaType": "image/png",
        "size": 1000,
        "uploadedAt": "2026-10-01T12:00:00Z",
        "ownerId": "Usr_0",
        "ownerName": "Admin",
        "access": {"mine": True, "writable": True},
        "date": "2026-10-01",
        "amount": 10 + i,
        "payee": f"Fake {i}",
        "notes": None,
        "tags": [],
        "tagIds": [],
        "links": [],
        "alsoKeptWith": 0,
        "hasThumbnail": False,
        "readStatus": "done",
        "readError": None,
        "filled": [],
        "keep": False,
        "filePrunedAt": None,
        "version": 1,
    }


def _answer(asked: list):
    def fulfill(route):
        q = parse_qs(urlparse(route.request.url).query)
        asked.append(q)
        offset, limit = int(q.get("offset", ["0"])[0]), int(q.get("limit", ["100"])[0])
        items = [_document(i) for i in range(offset, min(TOTAL, offset + limit))]
        body = {"items": items, "total": TOTAL, "offset": offset, "limit": limit,
                "cursorToken": "c1." + _document(TOTAL - 1)["id"]}  # fmt: skip
        route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

    return fulfill


def test_the_gallery_draws_the_rows_in_view_and_the_rows_filter_for_both(browser, household):
    h = household
    asked: list = []
    page, problems = signed_in(browser, h, "/ui/accounts", ".side")
    page.route("**/ui/api/documents?*", _answer(asked))
    page.evaluate("localStorage.removeItem('mk-grid-documents')")
    page.goto(h.base + "/ui/documents")
    wait(page, ".gallery .document", problems)
    cards = page.locator(".gallery .document:not(.loading)")
    # A long list: only the rows of cards in view (and a few either side) are drawn.
    assert 0 < cards.count() < 100
    assert page.get_by_role("list", name="Documents").get_attribute("style").startswith("height")
    # Its end, read when it comes into view: the scrollbar covers every card.
    page.locator(".gallery").evaluate("e => e.closest('main, .content')?.scrollTo(0, 1e7)")
    page.get_by_role("button", name=f"Document Fake {TOTAL - 1}").wait_for()
    assert any(int(q.get("offset", ["0"])[0]) > 0 for q in asked)
    # Rows: the same result, filtered by its columns on the server.
    page.get_by_role("radio", name="Rows").click()
    grid = page.get_by_role("grid", name="Documents")
    grid.wait_for()
    grid.locator(".grid-hcell", has_text="Payee").locator(".grid-hmenu").click()
    page.get_by_role("menu").first.get_by_role("menuitemcheckbox", name="Filter").hover()
    sub = page.get_by_role("menu", name="Filter")
    with page.expect_request(lambda r: "/ui/api/documents?" in r.url and "filter=" in r.url) as got:
        sub.get_by_role("textbox").fill("Fake 12")
        page.keyboard.press("Enter")
    sent = json.loads(parse_qs(urlparse(got.value.url).query)["filter"][0])
    assert sent == {"payee": {"$contains": "Fake 12"}}
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    # The gallery again: the filter holds there, said beside the switch, and clears there.
    page.get_by_role("radio", name="Cards").click()
    clear = page.get_by_role("button", name="1 Filter ×")
    expect(clear).to_be_visible()
    with page.expect_request(lambda r: "/ui/api/documents?" in r.url and "filter=" not in r.url):
        clear.click()
    expect(clear).to_have_count(0)
    # The view is kept in this browser.
    page.get_by_role("radio", name="Rows").click()
    page.reload()
    page.get_by_role("grid", name="Documents").wait_for()
    page.evaluate("localStorage.removeItem('mk-grid-documents')")
    assert problems == []
    page.close()

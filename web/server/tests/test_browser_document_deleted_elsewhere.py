"""A document deleted in another session while the documents' inbox shows it (requirements S12.6,
S12.2.11): the live stream names it, and the open gallery drops its card at once, in either
view, never asking for its picture once it is gone."""

import pytest
from browser import signed_in
from edits import drop
from playwright.sync_api import expect
from test_documents import png

from moolakata.dev.waits import eventually

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("document_deleted_elsewhere")]


@pytest.mark.parametrize("view", ["Cards", "Rows"])
def test_a_document_deleted_elsewhere_leaves_the_open_inbox_with_no_404(browser, household, view):
    h = household
    r = h.c.post(
        "/ui/api/documents",
        files={"file": ("elsewhere.png", png((200, 120, 40)), "application/octet-stream")},
    )
    assert r.status_code in (200, 201), r.text
    rid = r.json()["id"]
    path = f"/ui/api/documents/{rid}"
    try:
        # Read and drawn first, so the open page's card shows its picture.
        eventually(
            lambda: h.c.get(path).json()["readStatus"] not in ("waiting", "reading"),
            timeout=60,
            what="the uploaded document read",
        )
        page, problems = signed_in(browser, h, "/ui/documents?show=inbox", "text=Inbox")
        page.get_by_role("radiogroup", name="View").get_by_role("radio", name=view).click()
        item = page.locator(f'[data-id="{rid}"]')
        expect(item).to_have_count(1)
        if view == "Cards":
            expect(item.locator("img")).to_have_count(1)
        # Its picture asked for while it still stood (a row draws its own a moment after the
        # view changes): settled first, so only an ask after the delete is counted.
        page.wait_for_load_state("networkidle")
        pictures = []
        page.on("request", lambda q: rid in q.url and "thumbnail" in q.url and pictures.append(q))
    finally:
        # Deleted by the other session, through the API.
        assert drop(h.c, "Docmt", path, confirm=True).status_code == 200
    expect(item).to_have_count(0)
    assert h.c.get(path).status_code == 404
    assert pictures == [], "its picture asked for once it was gone"
    assert problems == []
    page.close()

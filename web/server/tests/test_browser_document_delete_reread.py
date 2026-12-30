"""A document deleted while what reading filled in comes into its dialog (requirements S9.5,
S12.16): the dialog reads the document again while Delete asks first, and Yes deletes the
document as it now stands, saying so."""

import pytest
from browser import signed_in, upload_asked, wait
from playwright.sync_api import expect
from test_browser_cov_documents import uploaded  # noqa: F401 (a fixture)
from test_documents import png

from moolakata.dev.waits import eventually, until

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("document_delete_reread")]


def test_yes_deletes_the_document_read_again_while_delete_asked(browser, household, uploaded):  # noqa: F811
    h = household
    page, problems = signed_in(browser, h, "/ui/documents", ".gallery .document")
    page.locator("#f-document-files").set_input_files(
        {"name": "reread.png", "mimeType": "image/png", "buffer": png((10, 200, 30))}
    )
    upload_asked(page)
    wait(page, ".dialog footer .btn.danger", problems)
    rid = page.evaluate("new URLSearchParams(location.search).get('document')") or next(
        r["id"]
        for r in h.c.get("/ui/api/documents", params={"limit": 500}).json()["items"]
        if r["fileName"] == "reread.png"
    )
    path = f"/ui/api/documents/{rid}"
    # Its reading over, so the change below is the only one while the question is open.
    eventually(
        lambda: h.c.get(path).json()["readStatus"] not in ("waiting", "reading"),
        timeout=60,
        what="the uploaded document read",
    )
    got = []
    page.on(
        "response", lambda r: r.url.endswith(path) and r.request.method == "GET" and got.append(r)
    )
    page.locator(".dialog footer .btn.danger").click()
    ask = page.get_by_role("alertdialog", name="Delete This Document?")
    expect(ask).to_be_visible()
    # Read again meanwhile: its reading changes it, and the dialog, holding no change, reads it
    # again (the document, then its draft) while the question is open.
    assert h.c.post(f"{path}/read").status_code in (200, 202)
    eventually(
        lambda: h.c.get(path).json()["readStatus"] not in ("waiting", "reading"),
        timeout=60,
        what="the document read again",
    )
    last = h.c.get(path).json()["version"]
    until(
        page,
        lambda: sum(r.json()["version"] == last for r in got) >= 2,
        timeout=60,
        what="the dialog's document and draft as read again",
    )
    ask.get_by_role("button", name="Yes").click()
    page.locator(".toast", has_text="Document deleted").wait_for()
    wait(page, ".dialog", problems, state="detached")
    assert h.c.get(path).status_code == 404
    assert problems == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()

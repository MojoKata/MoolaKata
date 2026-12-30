"""The Documents screen driven in headless Chromium (requirements S9): files chosen or dropped
are uploaded, one opening its document, the count being read shown meanwhile; the inbox and the
search say what they found, and a list that fails to load says why. The documents a test
uploads are deleted after it, so the household is as it was."""

import base64
import json

import pytest
from browser import SAVED_TOAST, pass_on, press_in_dialog, row_by_id, signed_in, upload_asked, wait
from edits import drop
from test_documents import png

from moolakata.dev.waits import eventually, until

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_documents")]

FAILED = json.dumps(
    {"status": 500, "code": "internal", "detail": "Something broke.", "errorId": "err_t"}
)


def failing(route):
    route.fulfill(status=500, content_type="application/json", body=FAILED)


@pytest.fixture
def uploaded(household):
    """The ids of the documents a test uploaded, deleted once their reading ends."""
    h = household
    before = {r["id"] for r in h.c.get("/ui/api/documents", params={"limit": 500}).json()["items"]}
    yield
    after = h.c.get("/ui/api/documents", params={"limit": 500}).json()["items"]
    for r in after:
        if r["id"] in before:
            continue
        path = f"/ui/api/documents/{r['id']}"
        eventually(
            lambda path=path: h.c.get(path).json()["readStatus"] not in ("waiting", "reading"),
            timeout=60,
            what="the uploaded document read",
        )
        assert drop(h.c, "Docmt", path, confirm=True).status_code == 200


def test_one_file_chosen_is_uploaded_and_opens_its_document(browser, household, uploaded):
    h = household
    page, problems = signed_in(browser, h, "/ui/documents", ".gallery .document")
    page.locator("#f-document-files").set_input_files(
        {"name": "lunch.png", "mimeType": "image/png", "buffer": png((10, 200, 30))}
    )
    upload_asked(page)
    # The toast comes with the upload's answer and stays a few seconds; the dialog opens after
    # it, and may take longer than that to load (its lines, S9.8.9), so the toast first.
    page.locator(".toast", has_text="Uploaded 1 document").wait_for()
    wait(page, ".dialog", problems)
    press_in_dialog(page, "Escape")
    wait(page, ".dialog", problems, state="detached")
    page.get_by_role("button", name="Document lunch.png").wait_for()
    assert page.locator("#f-document-files").input_value() == ""  # the same file can come again
    assert problems == []
    page.close()


def test_files_dropped_are_uploaded_together(browser, household, uploaded):
    """S9.1: two files dropped upload together and open nothing; the drop zone shows a file
    over it, and not once it leaves."""
    h = household
    page, problems = signed_in(browser, h, "/ui/documents", ".gallery .document")
    zone = page.locator("label.drop")
    # Two pictures of their own: a file uploaded again is the document already kept.
    data = [base64.b64encode(png(c)).decode() for c in ((40, 40, 200), (200, 40, 40))]
    files = page.evaluate_handle(
        """(data) => {
            const t = new DataTransfer();
            data.forEach((d, i) => {
                const bytes = Uint8Array.from(atob(d), (c) => c.charCodeAt(0));
                t.items.add(new File([bytes], ['one.png', 'two.png'][i], { type: 'image/png' }));
            });
            return t;
        }""",
        data,
    )
    zone.dispatch_event("dragover", {"dataTransfer": files})
    page.locator("label.drop.over").wait_for()
    zone.dispatch_event("dragleave")
    page.locator("label.drop:not(.over)").wait_for()
    zone.dispatch_event("dragover", {"dataTransfer": files})
    zone.dispatch_event("drop", {"dataTransfer": files})
    upload_asked(page)
    page.locator(".toast", has_text="Uploaded 2 documents").wait_for()
    page.locator(".dialog:has(#f-upload-receipt)").wait_for(state="detached")
    page.locator("label.drop:not(.over)").wait_for()
    assert page.locator(".dialog").count() == 0
    for name in ("one.png", "two.png"):
        page.get_by_role("button", name=f"Document {name}").wait_for()
    assert problems == []
    page.close()


def test_the_uploads_shared_with_offers_a_linked_servers_people_at_read(
    browser, household, uploaded
):
    """S9.1.1, S11.5.1: beside the local users and groups, Shared With lists each linked
    server's people under its name, at None or Read; one given Read gets a share of each file
    of the upload, as the document's own Share dialog gives one."""
    h = household
    bart = "User_01aaaaaaaaaaaaaaaaaaaaaaaa"
    page, problems = signed_in(browser, h, "/ui/documents", ".gallery .document")

    def linked(route):
        got = pass_on(route).json()
        got["links"] = [{"linkId": "Link_01aaaaaaaaaaaaaaaaaaaaaaaa", "serverName": "doe-parents",
                         "householdName": "Doe Parents", "includeReceipts": False,
                         "includeDocuments": False,
                         "users": [{"id": bart, "displayName": "Bart", "avatar": None,
                                    "allow": "none", "via": []}]}]  # fmt: skip
        route.fulfill(status=200, content_type="application/json", body=json.dumps(got))

    sent = []

    def saving(route):
        sent.append(route.request.post_data_json)
        route.continue_()

    page.route("**/ui/api/shares/grantees", linked)
    page.route("**/ui/api/save", saving)
    page.locator("#f-document-files").set_input_files(
        {"name": "for-bart.png", "mimeType": "image/png", "buffer": png((12, 201, 31))}
    )
    box = page.locator(".dialog:has(#f-upload-receipt)")
    box.get_by_role("heading", name="On doe-parents").wait_for()
    seg = box.get_by_role("radiogroup", name="Access for Bart")
    assert seg.get_by_role("radio").all_inner_texts() == ["None", "Read"]
    seg.get_by_role("radio", name="Read").click()
    box.locator("footer .btn.primary").click()
    page.locator(".toast", has_text="Uploaded 1 document").wait_for()
    until(page, lambda: sent, what="the shares saved")
    grants = [op["fields"] for op in sent[0]["ops"] if op["entity"] == "DcShr"]
    assert {(g.get("userId"), g["allow"]) for g in grants} >= {(bart, "read")}
    page.close()
    # The made-up person is refused at the save; nothing else went wrong.
    assert [p for p in problems if "/ui/api/save" not in p] == []


def test_a_drop_of_nothing_uploads_nothing(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/documents", ".gallery .document")
    shown = page.locator(".gallery .document").count()
    page.locator("label.drop").dispatch_event("drop")  # no files with it at all
    empty = page.evaluate_handle("() => new DataTransfer()")
    page.locator("label.drop").dispatch_event("drop", {"dataTransfer": empty})
    page.locator("label.drop:not(.over)").wait_for()
    toasts = page.locator(SAVED_TOAST)
    assert toasts.count() == 0, toasts.all_inner_texts()
    assert page.locator(".gallery .document").count() == shown
    assert problems == []
    page.close()


def test_the_inbox_and_a_search_say_what_they_found(browser, household):
    """S12.19.2: a search that matches nothing says so, in the inbox too, where a document
    attached to nothing still waits; the document read off its file is found by its payee."""
    h = household
    page, problems = signed_in(browser, h, "/ui/documents", ".gallery .document")
    page.get_by_role("group", name="Show").get_by_role("button", name="Inbox").click()
    # The household's first document: those its tests upload since come before it.
    row_by_id(page, '[role=list][aria-label="Documents"]', h.extra["document"]["id"])
    search = page.get_by_label("Search documents")
    search.fill("no document says this")
    wait(page, "text=No document matches", problems)
    page.get_by_role("group", name="Show").get_by_role("button", name="All").click()
    wait(page, "text=No document matches", problems)
    search.fill("Blue Bottle")
    page.get_by_role("button", name="Document Blue Bottle").wait_for()
    page.get_by_role("button", name="Document Blue Bottle").click()
    wait(page, ".dialog", problems)
    press_in_dialog(page, "Escape")
    wait(page, ".dialog", problems, state="detached")
    assert problems == []
    page.close()


def test_a_list_that_fails_to_load_says_why(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/accounts", ".side")
    page.route("**/ui/api/documents?*", failing)
    page.locator(".side").get_by_role("link", name="Documents").click()
    wait(page, ".notice.bad", problems)
    assert page.locator(".notice.bad").inner_text() == "Something broke. (err_t)"
    assert [p for p in problems if "/ui/api/documents" not in p] == []
    page.close()


def test_the_documents_being_read_are_counted(browser, household):
    """S9.2: while documents are read, the toolbar counts them and each card says so. The
    reader is quicker than a test can look, so the list's answer says one is waiting."""
    h = household

    def waiting(route):
        answer = pass_on(route)
        body = answer.json()
        body["items"][0]["readStatus"] = "waiting"
        route.fulfill(response=answer, body=json.dumps(body))

    page, problems = signed_in(browser, h, "/ui/accounts", ".side")
    page.route("**/ui/api/documents?*", waiting)
    page.locator(".side").get_by_role("link", name="Documents").click()
    wait(page, ".toolbar .pill.info", problems)
    assert page.locator(".toolbar .pill.info").inner_text() == "1 being read"
    assert page.locator(".gallery .document .pill.info", has_text="Reading…").count() == 1
    assert problems == []
    page.close()


def test_no_documents_at_all_and_an_empty_inbox_say_so(browser, household):
    """S12.19.2: the list's answer stood in for a household with none."""
    h = household

    def none(route):
        answer = pass_on(route)
        route.fulfill(response=answer, body=json.dumps({**answer.json(), "items": [], "total": 0}))

    page, problems = signed_in(browser, h, "/ui/accounts", ".side")
    page.route("**/ui/api/documents?*", none)
    page.locator(".side").get_by_role("link", name="Documents").click()
    wait(page, "text=No documents yet", problems)
    page.get_by_role("group", name="Show").get_by_role("button", name="Inbox").click()
    wait(page, "text=The inbox is empty", problems)
    assert problems == []
    page.close()

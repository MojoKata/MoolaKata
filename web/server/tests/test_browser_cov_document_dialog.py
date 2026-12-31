"""A document's card and dialog driven in headless Chromium (requirements S9): an upload that
fails says why; a card names its kind, what it is kept with and what isn't shared, or that it is
filed; the dialog shows a PDF, how it was read or why it couldn't be, what it is kept with that
the reader can't see, a total the text and the scan disagree on, the matches it may belong to
(a receipt's alone), shares a filed document, and is read again or deleted, asked first. The
shapes a document takes are the server's answers, changed."""

import json

import pytest
from browser import pass_on, press_in_dialog, row_by_id, signed_in, upload_asked, wait
from test_browser_cov_documents import uploaded  # noqa: F401 (a fixture)
from test_documents import png

from moolakata import words as msg

# A reading that failed, as the server sends its words (S17.3.11).
TORN = {
    "text": msg.text("file-pdf-unread"),
    "code": "file-pdf-unread",
    "values": {},
    "parts": [msg.text("file-pdf-unread")],
}

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_document_dialog")]

FAILED = json.dumps(
    {"status": 500, "code": "internal", "detail": "Something broke.", "errorId": "err_t"}
)
DIALOG = ".dialog"


def answered(page, pattern: str, change) -> None:
    """The server's answer at `pattern`, changed by `change` (its body in, a body out)."""

    def fulfill(route):
        if route.request.method != "GET":
            return route.continue_()
        got = pass_on(route)
        return route.fulfill(response=got, body=json.dumps(change(got.json())))

    page.route(pattern, fulfill)


def done(page) -> None:
    """The page closed, a route still answering for it let go."""
    page.unroute_all(behavior="ignoreErrors")
    page.close()


def opened(browser, h, change):
    """The household's document opened from the Documents screen, its answer changed."""
    rid = h.extra["document"]["id"]
    page, problems = signed_in(browser, h, "/ui/documents", ".gallery .document")
    answered(page, f"**/ui/api/documents/{rid}", change)
    payee = h.c.get(f"/ui/api/documents/{rid}").json()["payee"]
    # The household's first document: those its tests upload since come before it.
    card = row_by_id(page, '[role=list][aria-label="Documents"]', rid)
    card.get_by_role("button", name=f"Document {payee}").click()
    wait(page, f"{DIALOG} footer", problems)
    return page, problems


def test_an_upload_that_fails_names_the_file_and_why(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/documents", ".gallery .document")
    page.route(
        "**/ui/api/documents",
        lambda route: route.fulfill(status=500, content_type="application/json", body=FAILED),
    )
    page.locator("#f-document-files").set_input_files(
        {"name": "lunch.png", "mimeType": "image/png", "buffer": png((10, 20, 30))}
    )
    upload_asked(page)
    page.locator(".toast", has_text="lunch.png: Something broke.").wait_for()
    page.locator(".dialog:has(#f-upload-receipt)").wait_for(state="detached")
    assert page.locator(DIALOG).count() == 0
    assert [p for p in problems if "500 for" not in p] == []
    done(page)


def test_a_card_names_its_kind_and_what_it_is_kept_with(browser, household):
    """S9.2: a card's pill names the account (or what) it is kept with, and how many more,
    those not shared counted too; one kept only with what isn't shared says so; a kind the
    app doesn't name shows none, and a thumbnail that can't be fetched shows the paper."""
    h = household

    def shaped(body):
        r = body["items"][0]
        link = {"label": "W-2 2025", "accountName": None}
        body["items"] = [
            {**r, "id": "Docmt_a", "payee": "Card A", "mediaType": "image/gif",
             "hasThumbnail": True, "readStatus": "done", "alsoKeptWith": 1,
             "links": [{**link, "accountName": "Checking"}, link]},
            {**r, "id": "Docmt_b", "payee": "Card B", "readStatus": "done", "alsoKeptWith": 0,
             "links": [link]},
            {**r, "id": "Docmt_c", "payee": "Card C", "readStatus": "done", "alsoKeptWith": 2,
             "links": []},
            {**r, "id": "Docmt_d", "payee": "Card D", "readStatus": "done", "alsoKeptWith": 0,
             "links": [], "filed": True},
            {**r, "id": "Docmt_e", "payee": "Card E", "readStatus": "done", "alsoKeptWith": 0,
             "links": [], "filed": False},
        ]  # fmt: skip
        body["total"] = len(body["items"])  # a list read in blocks: its total is its own
        return body

    page, problems = signed_in(browser, h, "/ui/accounts", ".side")
    answered(page, "**/ui/api/documents?*", shaped)
    page.route("**/ui/api/documents/Docmt_a/thumbnail", lambda route: route.fulfill(status=404))
    page.goto(h.base + "/ui/documents")
    wait(page, ".gallery .document", problems)

    def card(name):
        return page.get_by_role("button", name=f"Document {name}")

    assert card("Card A").locator(".pill.ok").inner_text() == "Checking +2"
    assert card("Card A").locator(".pill.kind").inner_text() == ""
    assert card("Card B").locator(".pill.ok").inner_text() == "W-2 2025"
    assert card("Card C").locator(".pill.ok").inner_text() == "+2 not shared"
    # Kept with nothing: filed on its own (S9.10), else waiting in the inbox.
    assert card("Card D").locator(".meta .pill").inner_text() == "filed"
    assert card("Card E").locator(".meta .pill.warn").inner_text() == "inbox"
    assert card("Card A").locator("img").count() == 0
    assert [p for p in problems if "404 for" not in p] == []
    done(page)


def test_a_pdf_read_from_its_text_kept_with_a_tax_document_and_someone_elses(browser, household):
    """S9.2, S9.8: a PDF shows its first page and opens; how it was read, the card it names;
    whose it is when not the reader's own; a tax document's file is listed but not a link of
    the draft's; one kept with a link its owner alone detaches, and with one thing not shared;
    Delete is off until it is detached."""
    h = household

    def shaped(body):
        tx = {
            "id": "DcLnk_x",
            "version": 1,
            "kind": "transaction",
            "itemId": "Txn_x",
            "transactionId": "Txn_x",
            "payee": None,
            "amount": "12.00",
            "accountName": "Checking",
            "date": "2026-01-02",
            "access": {"deletable": False},
        }
        doc = {"id": None, "kind": "taxdoc", "itemId": None, "label": "W-2 2025"}
        return {**body, "mediaType": "application/pdf", "hasThumbnail": True,
                "readMethod": "text", "readStatus": "done", "filePrunedAt": None,
                "suggested": {**body["suggested"], "card": {"value": "4242"}},
                "access": {**body["access"], "mine": False}, "ownerName": "Rita",
                "alsoKeptWith": 1, "links": [tx, doc], "matches": []}  # fmt: skip

    page, problems = opened(browser, h, shaped)
    d = page.locator(DIALOG)
    assert d.locator("a.pdf-open").get_attribute("href").endswith("/file")
    assert "Open the PDF" in d.locator("a.pdf-open").inner_text()
    said = d.locator(".toolbar .small.dim").first.inner_text()
    assert said == "Read from the PDF's text layer · card ending 4242"
    assert "by Rita" in d.locator("p.small.dim", has_text="uploaded").inner_text()
    assert d.locator(".list-item", has_text="W-2 2025").count() == 1
    tx = d.locator(".list-item", has_text="Transaction · ")
    assert tx.locator("button").get_attribute("data-tip") == "Only its owner detaches it"
    assert d.locator("#x-also-kept").inner_text() == "Also kept with 1 thing not shared with you."
    assert d.locator("footer .btn.danger").get_attribute("data-tip") == "Detach it first"
    assert [p for p in problems if "404 for" not in p] == []
    done(page)


def test_a_filed_certificate_offers_no_match_and_shares_from_its_dialog(browser, household):
    """S9.9, S9.10: a document that is not a receipt is matched to no transaction, even with
    matches, and has no lines; its text is read from it, not a receipt; Share opens the Share
    dialog under its file's name (S10.4)."""
    h = household
    rid = h.extra["document"]["id"]
    name = h.c.get(f"/ui/api/documents/{rid}").json()["fileName"]

    def shaped(body):
        match = {"transactionId": "Txn_x", "payee": "Corner Shop", "amount": "-12.00",
                 "date": "2026-01-02", "accountName": "Checking"}  # fmt: skip
        return {**body, "kind": "certificate", "filed": True, "text": "CERTIFICATE OF TITLE",
                "links": [], "alsoKeptWith": 0, "matches": [match],
                "access": {**body["access"], "shareable": True}}  # fmt: skip

    page, problems = opened(browser, h, shaped)
    d = page.locator(DIALOG)
    assert d.locator("summary", has_text="Text read from it").count() == 1
    assert d.locator(".notice", has_text="Attach to").count() == 0
    assert d.get_by_role("button", name="Add Line").count() == 0
    d.locator('[data-help="share"]').click()
    wait(page, f'{DIALOG}:has-text("Share “{name}”") footer', problems)
    press_in_dialog(page, "Escape")
    wait(page, f'{DIALOG}:has-text("Share “{name}”")', problems, state="detached")
    assert [p for p in problems if "404 for" not in p] == []
    done(page)


def test_one_that_could_not_be_read_offers_its_matches_and_is_read_again(browser, household):
    """S9.2, S9.4: a document that couldn't be read says why; read by both ways, it says so;
    kept only with things not shared, it lists nothing of its own and can't be deleted; its
    matches are offered, the first as Attach, the rest by payee and day; Read Again queues
    it."""
    h = household

    def shaped(body):
        m = {"transactionId": "Txn_m1", "payee": None, "amount": "12.00", "date": "2026-01-02",
             "accountName": "Checking"}  # fmt: skip
        return {**body, "mediaType": "application/pdf", "hasThumbnail": False,
                "readMethod": "both", "readStatus": "failed", "readError": TORN,
                "filePrunedAt": None, "alsoKeptWith": 2, "links": [],
                "matches": [m, {**m, "transactionId": "Txn_m2"}]}  # fmt: skip

    page, problems = opened(browser, h, shaped)
    d = page.locator(DIALOG)
    assert d.locator("a.pdf-open img").count() == 0
    assert "Read from the PDF's text layer and with OCR" in d.locator(".toolbar").first.inner_text()
    assert " ".join(d.locator(".notice.bad").inner_text().split()) == TORN["text"]
    assert d.locator("#x-also-kept").inner_text() == "Also kept with 2 things not shared with you."
    assert d.locator('.list-item button[aria-label="Detach"]').count() == 0
    danger = d.locator("footer .btn.danger")
    assert danger.get_attribute("data-tip") == "It is kept with something not shared with you"
    notice = d.locator(".notice", has_text="Attach to")
    assert "Attach to a transaction" in " ".join(notice.inner_text().split())
    buttons = notice.locator(".toolbar button")
    assert buttons.all_inner_texts() == ["Attach", "Transaction · Jan 2, 2026"]
    assert "primary" in buttons.first.get_attribute("class")
    # Refused, it says why; queued, it says so.
    answers = [(500, FAILED), (200, "{}")]
    page.route(
        "**/ui/api/documents/*/read",
        lambda route: route.fulfill(
            status=answers[0][0], content_type="application/json", body=answers.pop(0)[1]
        ),
    )
    d.locator("button", has_text="Read Again").click()
    page.locator(".toast", has_text="Something broke.").wait_for()
    d.locator("button", has_text="Read Again").click()
    page.locator(".toast", has_text="Queued to read again").wait_for()
    assert [p for p in problems if "500 for" not in p] == []
    done(page)


@pytest.mark.parametrize(
    ("text", "scan", "said", "offered"),
    [
        ("18.40", None, "scan reads no total", ["Use $18.40"]),
        (None, "18.00", "scan $18.00", ["Use $18.00"]),
    ],
)
def test_a_total_the_text_and_scan_disagree_on_offers_what_each_read(
    browser, household, text, scan, said, offered
):
    """S9.8.2.1.1: where the text's total and the scan disagree, each total read is offered,
    the scan's "reads no total" when it reads none; one picked is the person's, and the
    warning goes."""
    h = household

    def shaped(body):
        total = text and {"value": text, "confidence": 90}
        return {**body, "readStatus": "done", "totalChecked": False, "scanTotal": scan,
                "suggested": {**body["suggested"], "total": total}}  # fmt: skip

    page, problems = opened(browser, h, shaped)
    warn = page.locator(f"{DIALOG} .notice", has_text="check the total")
    assert said in " ".join(warn.inner_text().split())
    assert [" ".join(t.split()) for t in warn.locator("button").all_inner_texts()] == offered
    warn.locator("button").click()
    wait(page, f'{DIALOG} .notice:has-text("check the total")', problems, state="detached")
    assert page.locator("#x-document-amount, #f-document-amount").input_value() == offered[0][5:]
    assert problems == []
    done(page)


def test_a_document_is_deleted_once_asked_and_kept_when_the_delete_fails(
    browser,
    household,
    uploaded,  # noqa: F811
):
    """S9.5: Delete asks first; No keeps it; a delete the server refuses leaves it as it was;
    Yes deletes it, whenever its reading lands: a reading moves only the document's back-end
    counter, never the version the delete is made against (S13.8.6)."""
    h = household
    page, problems = signed_in(browser, h, "/ui/documents", ".gallery .document")
    page.locator("#f-document-files").set_input_files(
        {"name": "gone.png", "mimeType": "image/png", "buffer": png((240, 10, 10))}
    )
    upload_asked(page)
    wait(page, f"{DIALOG} footer .btn.danger", problems)
    page.locator(f"{DIALOG} footer .btn.danger").click()
    ask = page.get_by_role("alertdialog", name="Delete This Document?")
    ask.get_by_role("button", name="No").click()
    wait(page, ".dialog-ask-box", problems, state="detached")
    page.route(
        "**/ui/api/save",
        lambda route: route.fulfill(status=500, content_type="application/json", body=FAILED),
    )
    page.locator(f"{DIALOG} footer .btn.danger").click()
    ask.get_by_role("button", name="Yes").click()
    wait(page, f'{DIALOG} .info-bar:has-text("Something broke.")', problems)
    assert page.locator(f"{DIALOG} footer .btn.danger").is_enabled()
    page.unroute("**/ui/api/save")
    page.locator(f"{DIALOG} footer .btn.danger").click()
    ask.get_by_role("button", name="Yes").click()
    page.locator(".toast", has_text="Document deleted").wait_for()
    wait(page, DIALOG, problems, state="detached")
    assert page.get_by_role("button", name="Document gone.png").count() == 0
    assert [p for p in problems if "500 for" not in p] == []
    done(page)

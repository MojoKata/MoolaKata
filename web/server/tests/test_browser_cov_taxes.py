"""The Taxes screen's Summary driven in headless Chromium (requirements S8.14): a dependent
changed, added and removed through its dialog, an account shared with the filer added to the
book and left out again, and the book's Share. What a test changes in last year's book is put
back after it, so the book the other tests read is as it was."""

import re

import pytest
from browser import (
    PASSWORD,
    SAVED_TOAST,
    choices,
    choose,
    client,
    drawn_row,
    expect_choice,
    made,
    pass_on,
    press_in_dialog,
    signed_in,
    wait,
)
from edits import change, make, remove, share
from playwright.sync_api import expect

from moolakata import words as msg

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_taxes")]

TIA_PW = "a long passphrase for tia"


def on_summary(browser, h):
    page, problems = signed_in(browser, h, "/ui/taxes/summary", "#f-tax-book")
    choose(page.locator("#f-tax-book"), None, h.extra["book"]["id"])
    wait(page, "h3:has-text('Dependents')", problems)
    return page, problems


def dependents(h) -> list[dict]:
    return h.c.get(f"/ui/api/tax-books/{h.extra['book']['id']}").json()["dependents"]


def test_a_dependent_claimed_on_another_book_of_the_year_is_named(browser, household):
    """S8.14.5: a dependent another book of the same year claims too is named on Summary, with
    the year. The book's answer is changed in the page."""
    h = household
    book = h.extra["book"]["id"]

    def claimed(route):
        got = pass_on(route)
        route.fulfill(response=got, json={**got.json(), "claimedElsewhere": ["Lisa Doe"]})

    page, problems = signed_in(browser, h, "/ui/", "main")
    page.route(re.compile(rf"/ui/api/tax-books/{book}(\?|$)"), claimed)
    try:
        page.goto(h.base + "/ui/taxes/summary")
        wait(page, "#f-tax-book", problems)
        choose(page.locator("#f-tax-book"), None, book)
        year = h.c.get(f"/ui/api/tax-books/{book}").json()["year"]
        said = msg.text("note.claimed-on-another-book", {"name": "Lisa Doe", "year": year})
        expect(page.locator(".attention", has_text=said)).to_have_count(1)
    finally:
        page.unroute_all(behavior="ignoreErrors")
    assert problems == []
    page.close()


def test_a_dependent_is_changed_through_its_dialog(browser, household):
    """S8.14.5: the dependent's row opens its dialog, named for them; what lived with you and
    being a student are saved; put back after."""
    h = household
    [lisa] = dependents(h)
    page, problems = on_summary(browser, h)
    card = page.locator(".card", has=page.locator("h3:has-text('Dependents')"))
    row = card.locator(".list-item", has_text="Lisa Doe")
    assert "qualifying child · 12 months" in row.inner_text()
    row.locator(".row-tool").click()
    dialog = page.locator(".dialog")
    wait(page, ".dialog #f-months", problems)
    assert dialog.locator("#dialog-title").inner_text() == "Lisa Doe"
    try:
        dialog.locator("#f-months").fill("11")
        dialog.get_by_role("switch", name="Full-time student").click()
        dialog.locator("footer button.primary").click()
        page.locator(SAVED_TOAST, has_text="Dependent saved").wait_for()
        wait(page, ".dialog", problems, state="detached")
        row.filter(has_text="11 months").wait_for()
        assert "student" in row.inner_text()
    finally:
        [now] = dependents(h)
        made(change(h.c, "TxDep", {**now, "id": lisa["id"]}, months=12, student=False))
    assert problems == []
    page.close()


def test_a_dependent_added_is_suggested_how_claimed_and_removed_again(browser, household):
    """S8.14.5: Add stays off until a person is chosen; the person chosen suggests how they
    are claimed; Remove asks first."""
    h = household
    page, problems = on_summary(browser, h)
    page.get_by_role("button", name="Add Dependent").click()
    dialog = page.locator(".dialog")
    wait(page, ".dialog #f-person", problems)
    assert dialog.locator("#dialog-title").inner_text() == "Add Dependent"
    add = dialog.locator("footer button.primary")
    assert add.is_disabled()
    options = choices(dialog, "#f-person")
    assert "Lisa Doe" not in " ".join(options), "a dependent already is no choice"
    values = [v for v in choices(dialog, "#f-person", values=True) if v]
    if not values:
        pytest.skip("nobody else in the household to claim")
    choose(dialog.locator("#f-person"), None, values[0])
    expect(add).to_be_enabled()
    choose(dialog.locator("#f-claimed-as"), None, "qualifying relative")
    add.click()
    page.locator(SAVED_TOAST, has_text="Dependent added").wait_for()
    wait(page, ".dialog", problems, state="detached")
    added = [d for d in dependents(h) if d["personId"] == values[0]]
    try:
        assert [d["claimedAs"] for d in added] == ["qualifying relative"]
        card = page.locator(".card", has=page.locator("h3:has-text('Dependents')"))
        card.locator(".list-item", has_text="qualifying relative").locator(".row-tool").click()
        wait(page, ".dialog footer .btn.danger", problems)
        page.locator(".dialog").get_by_role("button", name="Remove").click()
        ask = page.get_by_role("alertdialog", name="Remove This Dependent?")
        ask.get_by_role("button", name="No").click()
        ask.wait_for(state="detached")
        page.locator(".dialog").get_by_role("button", name="Remove").click()
        ask.get_by_role("button", name="Yes").click()
        page.locator(SAVED_TOAST, has_text="Dependent removed").wait_for()
        assert [d for d in dependents(h) if d["personId"] == values[0]] == []
    finally:
        for d in [d for d in dependents(h) if d["personId"] == values[0]]:
            remove(h.c, "TxDep", d)
    assert problems == []
    page.close()


@pytest.fixture(scope="module")
def tia(household):
    """Tia, who has joined, and her savings account, shared with the admin to read."""
    h = household
    made(h.c.post("/ui/api/session", json={"login": "admin", "password": PASSWORD}))
    user = made(make(h.c, "User", displayName="Tia Berg", username="tia", email="tia@home.lan",
                     sex="female"))  # fmt: skip
    written = [m for m in h.c.get("/ui/api/settings/email").json()["outbox"]
               if m["state"] == "kept"]  # fmt: skip
    [mail] = [m for m in written if "tia@home.lan" in m["recipient"]]
    text = h.c.get(f"/ui/api/settings/email/outbox/{mail['id']}").json()["text"]
    token = re.search(r"https?://\S+#(\S+)", text).group(1)
    tia = client(h.base)
    made(tia.post("/ui/api/invitations/accept", json={"token": token, "password": TIA_PW}))
    acct = made(make(tia, "Acct", name="Tia's savings", type="savings"))
    made(share(tia, "account", acct["id"], users={h.c.get("/ui/api/session").json()["user"]["id"]:
                                                  "read"}))  # fmt: skip
    yield {**user, "account": acct}
    made(remove(tia, "Acct", tia.get(f"/ui/api/accounts/{acct['id']}").json(), confirm=True))
    tia.close()


def test_an_account_shared_with_the_filer_is_added_to_the_book_and_left_out(
    browser, household, tia
):
    """S8.14.3: an account the filer sees but doesn't own is offered to add; added, it is
    counted, and left out it is offered again; one of the filer's own left out waits under
    Left Out, and Count It counts it again."""
    h = household
    page, problems = on_summary(browser, h)
    counted = page.locator(".card", has=page.locator("h3:has-text('Accounts Counted')"))
    add = counted.get_by_role("button", name="Add", exact=True)
    assert add.is_disabled(), "nothing chosen yet"
    choose(counted.locator("#f-add-account"), None, tia["account"]["id"])
    add.click()
    mine = counted.locator(".list-item", has_text="Tia's savings")
    mine.get_by_role("button", name="Leave Out").wait_for()
    assert "Tia Berg" in mine.inner_text()
    # Left out, an account added goes back to those offered.
    mine.get_by_role("button", name="Leave Out").click()
    mine.wait_for(state="detached")
    expect_choice(counted, "#f-add-account", "Tia's savings")
    # One of the filer's own, left out, waits under Left Out to be counted again.
    checking = counted.locator(".list-item", has_text="Checking").first
    checking.get_by_role("button", name="Leave Out").click()
    left = counted.locator(".list-item", has=page.get_by_role("button", name="Count It"))
    try:
        left.filter(has_text="Checking").wait_for()
        assert counted.locator("h4", has_text="Left Out").count() == 1
    finally:
        left.filter(has_text="Checking").get_by_role("button", name="Count It").click()
    left.filter(has_text="Checking").wait_for(state="detached")
    assert problems == []
    page.close()


def test_share_opens_the_books_sharing(browser, household):
    h = household
    page, problems = on_summary(browser, h)
    page.locator(".toolbar").get_by_role("button", name="Share").click()
    wait(page, ".dialog", problems)
    assert "Tax book" in page.locator("#dialog-title").inner_text()
    press_in_dialog(page, "Escape")
    wait(page, ".dialog", problems, state="detached")
    assert problems == []
    page.close()


def on_tab(browser, h, tab: str, ready: str):
    page, problems = signed_in(browser, h, f"/ui/taxes/{tab}", "#f-tax-book")
    choose(page.locator("#f-tax-book"), None, h.extra["book"]["id"])
    wait(page, ready, problems)
    return page, problems


def test_a_filing_added_is_deleted_again_and_says_so(browser, household):
    """S8.14.4: a state filing added through its dialog is refused without its due date, at
    the field; saved, it shows on Filings; Delete asks first, and the toast names what was
    done."""
    h = household
    page, problems = on_tab(browser, h, "filings", "button:has-text('Add Filing')")
    page.get_by_role("button", name="Add Filing").click()
    dialog = page.locator(".dialog")
    wait(page, ".dialog #f-jurisdiction", problems)
    choose(dialog.locator("#f-jurisdiction"), None, "state")
    expect(dialog.locator("label[for=f-place]")).to_have_text("State")
    dialog.locator("#f-place").fill("Ohio")
    dialog.locator("#f-form").fill("IT 1040")
    dialog.locator("footer button.primary").click()
    wait(page, "#f-due-date-err", problems)
    assert dialog.locator("#f-due-date-err").inner_text() == msg.text("due-date-missing")
    dialog.locator("#f-due-date").fill("Apr 15, 2026")
    dialog.locator("footer button.primary").click()
    page.locator(SAVED_TOAST, has_text="Filing saved").wait_for()
    wait(page, ".dialog", problems, state="detached")
    card = page.locator(".card", has=page.locator("h3", has_text="IT 1040"))
    try:
        card.locator(".row-tool").click()
        wait(page, ".dialog footer .btn.danger", problems)
        page.locator(".dialog").get_by_role("button", name="Delete").click()
        ask = page.get_by_role("alertdialog", name="Delete This Filing?")
        ask.get_by_role("button", name="Yes").click()
        page.locator(SAVED_TOAST, has_text="Filing deleted").wait_for()
        card.wait_for(state="detached")
    finally:
        book = h.c.get(f"/ui/api/tax-books/{h.extra['book']['id']}").json()
        for f in [f for f in book["filings"] if f.get("form") == "IT 1040"]:
            remove(h.c, "Filng", f, confirm=True)
    assert [p for p in problems if "/ui/api/save" not in p] == []  # the refusal asked for
    page.close()


def test_a_filings_amount_shows_only_with_a_result_that_has_one(browser, household):
    """S8.15, R3.11: only a refund or an amount owed has an amount and the transaction that
    paid or received it: chosen, they show; switched to nothing due, they go, cleared, so the
    save never refuses them and keeps none."""
    h = household
    page, problems = on_tab(browser, h, "filings", "button:has-text('Add Filing')")
    page.get_by_role("button", name="Add Filing").click()
    dialog = page.locator(".dialog")
    wait(page, ".dialog #f-result-kind", problems)
    expect(dialog.locator("#f-result-amount")).to_have_count(0)
    choose(dialog.locator("#f-result-kind"), None, "refund")
    dialog.locator("#f-result-amount").fill("120")
    choose(dialog.locator("#f-result-kind"), None, "none")
    expect(dialog.locator("#f-result-amount")).to_have_count(0)
    expect(dialog.locator("#f-result-transaction")).to_have_count(0)
    choose(dialog.locator("#f-result-kind"), None, "owed")
    expect(dialog.locator("#f-result-amount")).to_have_value("")
    choose(dialog.locator("#f-result-kind"), None, "none")
    choose(dialog.locator("#f-jurisdiction"), None, "state")
    dialog.locator("#f-place").fill("Idaho")
    dialog.locator("#f-form").fill("ID 40")
    dialog.locator("#f-due-date").fill("Apr 15, 2026")
    dialog.locator("footer button.primary").click()
    page.locator(SAVED_TOAST, has_text="Filing saved").wait_for()
    book = h.c.get(f"/ui/api/tax-books/{h.extra['book']['id']}").json()
    [f] = [f for f in book["filings"] if f.get("form") == "ID 40"]
    try:
        assert (f["resultKind"], f["resultAmount"], f["resultTransactionId"]) == (
            "none",
            None,
            None,
        )
    finally:
        remove(h.c, "Filng", f, confirm=True)
    assert problems == []
    page.close()


def test_a_document_added_with_its_file_is_removed_again_and_says_so(browser, household):
    """S8.14.6: a received document is kept with its file, uploaded at once; Remove asks
    first, and the toast names what was done."""
    from test_documents import png

    h = household
    page, problems = on_tab(browser, h, "documents", "button:has-text('Add Document')")
    page.get_by_role("button", name="Add Document").click()
    dialog = page.locator(".dialog")
    wait(page, ".dialog #f-issuer", problems)
    dialog.locator("#f-issuer").fill("Cov Credit Union")
    dialog.locator("#f-file").set_input_files(
        files=[{"name": "1099-int.png", "mimeType": "image/png", "buffer": png((1, 2, 3))}]
    )
    dialog.locator(".field:has(#f-file) .hint", has_text="1099-int.png").wait_for()
    dialog.locator("footer button.primary").click()
    page.locator(SAVED_TOAST, has_text="Document kept").wait_for()
    wait(page, ".dialog", problems, state="detached")
    row = page.locator("[role=row]", has_text="Cov Credit Union")
    try:
        # The household's book, whose documents its tests add to: the row is scrolled to.
        grid = '[role=grid][aria-label="Documents received and expected"]'
        drawn_row(page, grid, "Cov Credit Union").locator('.row-tool[aria-label^="Edit "]').click()
        wait(page, ".dialog footer .btn.danger", problems)
        page.locator(".dialog").get_by_role("button", name="Remove").click()
        ask = page.get_by_role("alertdialog", name="Remove This Document?")
        ask.get_by_role("button", name="Yes").click()
        page.locator(SAVED_TOAST, has_text="Document removed").wait_for()
        row.wait_for(state="detached")
    finally:
        book = h.c.get(f"/ui/api/tax-books/{h.extra['book']['id']}").json()
        for d in [d for d in book["received"] if d.get("issuer") == "Cov Credit Union"]:
            remove(h.c, "TxDoc", d, confirm=True)
    assert problems == []
    page.close()

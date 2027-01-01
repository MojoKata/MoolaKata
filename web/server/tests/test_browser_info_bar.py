"""A dialog's info bar driven in headless Chromium (requirements S12.15.4, S12.15.5): every
refusal the dialog has no field for is said in a bar under its title, announced, never over the
body: a refusal of the whole record, one at a field the dialog doesn't draw, the fields marked
first, and the record changed meanwhile. It stays while fields are edited, until its ✕ or the
next Save; Copy shows from two lines and copies; past three lines it scrolls. Nothing is said
above the buttons."""

import json

import pytest
from browser import CHECKING_TXNS, made, row_by_id, signed_in, wait
from edits import edit, make
from playwright.sync_api import expect
from test_browser_cov_items import opened

from moolakata import words as msg

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("info_bar")]

BAR = ".dialog .info-bar"
READ_ONLY = msg.text("share-read-only", {"what": "account"})
TWO_LINES = (
    "You can read this account but not change it: its owner shared it with you to read only. "
    "Ask them to share it to write, and save again."
)
LONG = " ".join(
    f"Refusal {n}: this is one of many reasons the save was refused, none of them at a field."
    for n in range(1, 9)
)


def item_dialog(browser, h, account: str, name: str):
    """The item dialog of a new collectible, opened from its row."""
    coll = made(make(h.c, "Acct", name=account, type="collectibles"))
    it = made(make(h.c, "Item", accountId=coll["id"], name=name, acquiredOn="2020-01-01",
                   costBasis="100"))  # fmt: skip
    path = f"/ui/accounts/{coll['id']}/items"
    page, problems = signed_in(
        browser, h, path, f':is(tr, [role=row]):has-text("{name}") .row-tool'
    )
    opened(page, problems, name)
    return page, problems, it


def refusing(page, errors_of, status: int = 403, code: str = "share-read-only") -> None:
    """Each save refused with the errors `errors_of` gives for its ops."""

    def fulfill(route):
        errors = errors_of(json.loads(route.request.post_data)["ops"])
        body = {"status": status, "code": code, "detail": errors[0]["message"],
                "errorId": "err_t", "errors": errors}  # fmt: skip
        route.fulfill(status=status, content_type="application/problem+json", body=json.dumps(body))

    page.unroute_all(behavior="ignoreErrors")
    page.route("**/ui/api/save", fulfill)


def whole(message: str):
    return lambda ops: [{"field": None, "code": "share-read-only", "message": message,
                         "id": op["id"]} for op in ops]  # fmt: skip


def save(page) -> None:
    page.click(".dialog footer button.primary")


def above_buttons(page) -> int:
    """What is said after the dialog's fields, where a refusal no field showed used to be."""
    return page.locator(".dialog .body > .notice, .dialog .body > [role=alert]").count()


def test_a_whole_record_refusal_is_said_in_the_bar_under_the_title(browser, household):
    page, problems, _ = item_dialog(browser, household, "Bar coins", "Liberty dime")
    page.fill("#f-name", "Liberty dime 1916")
    refusing(page, whole(READ_ONLY))
    save(page)
    wait(page, BAR, problems)
    bar = page.locator(BAR)
    expect(bar).to_have_text(READ_ONLY)
    expect(bar).to_have_attribute("role", "alert")
    title = page.locator(".dialog header").bounding_box()
    box = bar.bounding_box()
    body = page.locator(".dialog .body").bounding_box()
    assert title["y"] + title["height"] <= box["y"]
    assert box["y"] + box["height"] <= body["y"], "nothing in the body is under it"
    assert above_buttons(page) == 0
    assert [p for p in problems if not p.startswith("403 for")] == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()


def test_the_bar_stays_while_fields_change_and_goes_with_its_x_or_the_next_save(browser, household):
    page, problems, it = item_dialog(browser, household, "Bar stamps", "Inverted Jenny")
    page.fill("#f-name", "Inverted Jenny 1918")
    refusing(page, whole(READ_ONLY))
    save(page)
    wait(page, BAR, problems)
    page.fill("#f-name", "Inverted Jenny, 1918")
    page.fill("#f-location", "Bank box")
    expect(page.locator(BAR)).to_have_text(READ_ONLY)
    page.click(f"{BAR} button[aria-label='Close the message']")
    expect(page.locator(BAR)).to_have_count(0)
    # The next Save says what it came to: the bar is back, with the new refusal alone.
    refusing(page, whole("The account was deleted."))
    save(page)
    expect(page.locator(BAR)).to_have_text("The account was deleted.")
    # A save that succeeds closes the dialog, its bar with it.
    page.unroute_all(behavior="ignoreErrors")
    save(page)
    wait(page, ".dialog", problems, state="detached")
    assert household.c.get(f"/ui/api/items/{it['id']}").json()["name"] == "Inverted Jenny, 1918"
    assert [p for p in problems if not p.startswith("403 for")] == []
    page.close()


def test_a_refusal_at_a_field_the_dialog_does_not_draw_is_in_the_bar(browser, household):
    page, problems, it = item_dialog(browser, household, "Bar watches", "Daytona")
    page.fill("#f-name", "Daytona 1969")
    said = {"most": 2000}
    refusing(page, lambda ops: [{"field": "description", "code": "note-link-too-long",
                                 "message": msg.text("note-link-too-long", said),
                                 "parts": msg.parts("note-link-too-long", said), "values": said,
                                 "id": it["id"]}], status=422, code="invalid")  # fmt: skip
    save(page)
    wait(page, BAR, problems)
    # Its field, which the dialog does not draw, as its subject (S12.15.4).
    words = "Description" + msg.joined(msg.parts("note-link-too-long", said)[1:])
    expect(page.locator(BAR)).to_have_text(words)
    assert above_buttons(page) == 0
    assert [p for p in problems if not p.startswith("422 for")] == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()


def test_fields_marked_first_are_said_in_the_bar(browser, household):
    page, problems, _ = item_dialog(browser, household, "Bar art", "Harbor print")
    page.fill("#f-cost-basis", "1.2.3")
    save(page)
    wait(page, BAR, problems)
    expect(page.locator(BAR)).to_have_text(msg.text("draft-fields-invalid"))
    assert above_buttons(page) == 0
    assert problems == []
    page.close()


def test_a_record_changed_meanwhile_is_said_in_the_bar_and_reload_clears_it(browser, household):
    page, problems, it = item_dialog(browser, household, "Bar wine", "Old vintage")
    page.fill("#f-name", "Old vintage 1982")
    assert edit(household.c, "Item", f"/ui/api/items/{it['id']}", location="Cellar").is_success
    save(page)
    wait(page, BAR, problems)
    expect(page.locator(BAR)).to_contain_text(
        "This item changed since you opened this, so nothing was saved. Reload shows the "
        "latest; what you changed here is lost."
    )
    assert above_buttons(page) == 0
    page.locator(".dialog footer").get_by_role("button", name="Reload").click()
    expect(page.locator(BAR)).to_have_count(0)
    expect(page.locator("#f-location")).to_have_value("Cellar")
    assert [p for p in problems if not p.startswith("412 for")] == []
    page.close()


def test_copy_shows_from_two_lines_and_past_three_the_text_scrolls(browser, household):
    page, problems, _ = item_dialog(browser, household, "Bar cards", "Topps card")
    page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=household.base)
    page.fill("#f-name", "Topps card PSA 9")
    refusing(page, whole(READ_ONLY))
    save(page)
    wait(page, BAR, problems)
    copy = page.locator(f"{BAR} button[aria-label='Copy the message']")
    expect(copy).to_have_count(0)
    refusing(page, whole(TWO_LINES))
    save(page)
    expect(page.locator(BAR)).to_have_text(TWO_LINES)
    expect(copy).to_be_visible()
    copy.click()
    expect(page.locator(".toast", has_text="Copied")).to_be_visible()
    assert page.evaluate("navigator.clipboard.readText()") == TWO_LINES
    refusing(page, whole(LONG))
    save(page)
    text = page.locator(f"{BAR} .info-text")
    expect(text).to_have_text(LONG)
    lines = text.evaluate("e => e.clientHeight / parseFloat(getComputedStyle(e).lineHeight)")
    assert round(lines) == 3
    assert text.evaluate("e => e.scrollHeight > e.clientHeight + 20"), "it scrolls"
    assert [p for p in problems if not p.startswith("403 for")] == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()


def test_a_transactions_dialog_has_the_bar_too(browser, household):
    """Every draft dialog draws it, not only the item's."""
    h = household
    path = f"/ui/accounts/{h.checking['id']}/transactions"
    page, problems = signed_in(browser, h, path, CHECKING_TXNS)
    row_by_id(page, CHECKING_TXNS, h.extra["bill"]["id"]).locator(".row-tool").click()
    wait(page, ".dialog footer button.primary:enabled", problems)
    page.fill("#f-memo", "Two nights")
    refusing(page, whole(READ_ONLY))
    save(page)
    wait(page, BAR, problems)
    expect(page.locator(BAR)).to_have_text(READ_ONLY)
    assert above_buttons(page) == 0
    assert [p for p in problems if not p.startswith("403 for")] == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()

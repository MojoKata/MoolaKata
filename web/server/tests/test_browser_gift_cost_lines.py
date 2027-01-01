"""A gift's cost from its receipt's lines (requirements S7.8.9), in headless Chromium: Cost from
Lines… over the gift's dialog, a line ticked whole with the discount under it, one of a line of
two, the cost filled and saved with the gift and its lines; and the button off, saying why,
while no receipt with lines is kept with the gift."""

import datetime as dt

import pytest
from browser import SAVED_TOAST, made, signed_in, wait
from edits import change, create, make
from playwright.sync_api import expect

from moolakata import words as msg

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("gift-cost-lines")]

DIALOG = ".dialog"
TOP = ".dialog-layer:not([inert]) .dialog"
SAVE = f"{DIALOG} footer button.primary"
YEAR = dt.date.today().year


def _document(c, color, lines, amount, tax):
    """A document of a file of its own (the same file is the same document), its amount, tax and
    lines typed as its dialog's draft types them."""
    from test_documents import png, upload

    rid = upload(c, png(color)).json()["id"]
    r = change(c, "Docmt", c.get(f"/ui/api/documents/{rid}").json(), amount=amount, tax=tax)
    assert r.status_code == 200, r.text
    for i, (description, quantity, line_amount) in enumerate(lines):
        made(create(c, "DcLin", documentId=rid, position=i, description=description,
                    quantity=quantity, amount=line_amount))  # fmt: skip
    return rid


def _gift(c, description, rid=None):
    person = made(make(c, "Persn", name=f"{description} Doe", sex="female"))["id"]
    return made(make(c, "Gift", description=description, people=[person], status="bought",
                     occasion="birthday", occasionYear=YEAR,
                     documentIds=[rid] if rid else []))  # fmt: skip


def _open(browser, h, description):
    row = f'main :is(tr, [role=row]):has-text("{description}")'
    page, problems = signed_in(browser, h, "/ui/gifts/gifts", row)
    page.locator(f"{row} .row-tool").click()
    wait(page, f"{SAVE}:enabled", problems)
    return page, problems


def test_a_gifts_cost_is_filled_from_the_lines_it_is_and_saved_with_them(browser, household):
    h = household
    # Lines 15.00 and tax 1.20: the book with its coupon (9.00) and one of two crayon sets
    # (3.00) are 12.00, with 0.96 of the tax.
    rid = _document(h.c, (77, 20, 140), [("BOOK", "1", "10.00"), ("COUPON", "1", "-1.00"),
                                        ("CRAYONS", "2", "6.00")], "16.20", "1.20")  # fmt: skip
    g = _gift(h.c, "Picture book", rid)
    page, problems = _open(browser, h, "Picture book")
    button = page.locator(DIALOG).get_by_role("button", name="Cost from Lines…")
    expect(button).not_to_have_attribute("aria-disabled", "true")
    button.click()
    wait(page, f'{TOP} h2:has-text("Cost from Lines")', problems)
    top = page.locator(TOP)
    book = top.locator("[role=row]", has_text="BOOK")
    crayons = top.locator("[role=row]", has_text="CRAYONS")
    # A discount is listed under its line, never ticked on its own.
    expect(top.locator("[role=row]", has_text="COUPON").get_by_role("checkbox")).to_be_disabled()
    book.get_by_role("checkbox", name="Select row").click()
    crayons.get_by_role("checkbox", name="Select row").click()
    # Ticked, a line of several takes all that is left; one is typed in its Qty cell.
    qty = crayons.locator("[role=gridcell]", has_text="2").last
    qty.dblclick()
    field = top.get_by_role("textbox", name="How many of CRAYONS")
    field.fill("1")
    field.press("Enter")
    expect(top.locator("#x-cost")).to_contain_text("$12.96")
    top.get_by_role("button", name="Done").click()
    wait(page, TOP + ' h2:has-text("Cost from Lines")', problems, state="detached")
    assert page.input_value(f"{DIALOG} #f-cost") == "12.96"
    page.click(SAVE)
    wait(page, f'{SAVED_TOAST}:has-text("Gift saved")', problems)
    got = h.c.get("/ui/api/gifts").json()["items"]
    [saved] = [x for x in got if x["id"] == g["id"]]
    assert str(saved["cost"]) == "12.96"
    lines = {
        x["id"]: x["description"] for x in h.c.get(f"/ui/api/documents/{rid}/lines").json()["items"]
    }
    used = h.c.get(f"/ui/api/gifts/{g['id']}/lines").json()["items"]
    assert sorted((lines[x["lineId"]], str(x["quantity"])) for x in used) == [
        ("BOOK", "1"),
        ("CRAYONS", "1"),
    ]
    assert problems == []
    page.close()


def test_cost_from_lines_is_off_saying_why_without_a_document_with_lines(browser, household):
    h = household
    _gift(h.c, "Paper plane")
    page, problems = _open(browser, h, "Paper plane")
    button = page.locator(DIALOG).get_by_role("button", name="Cost from Lines…")
    expect(button).to_have_attribute("aria-disabled", "true")
    expect(button).to_have_attribute("data-tip", "No receipt with lines is attached")
    assert problems == []
    page.close()


def test_a_quantity_of_none_or_more_than_is_left_is_refused_and_done_waits(browser, household):
    """S7.8.9.1, R3.11: a line of several takes a quantity above none and no more than is left,
    and a blank is missing; until then Done keeps the dialog open, the cell saying why."""
    h = household
    rid = _document(h.c, (78, 20, 140), [("MARKERS", "3", "9.00")], "9.00", None)
    _gift(h.c, "Markers", rid)
    page, problems = _open(browser, h, "Markers")
    page.locator(DIALOG).get_by_role("button", name="Cost from Lines…").click()
    wait(page, f'{TOP} h2:has-text("Cost from Lines")', problems)
    top = page.locator(TOP)
    markers = top.locator("[role=row]", has_text="MARKERS")
    markers.get_by_role("checkbox", name="Select row").click()
    # Ticked, its Qty is all that is left (as its Left, 3); refused, the cell is marked.
    qty = markers.locator("[role=gridcell]", has_text="3").last
    for typed, why in (
        ("", msg.text("gift-quantity-required")),
        ("0", msg.text("gift-quantity-not-positive")),
        ("5", msg.text("gift-quantity-over", {"most": "3"})),
    ):
        qty.dblclick()
        field = top.get_by_role("textbox", name="How many of MARKERS")
        field.fill(typed)
        field.press("Enter")
        cell = markers.locator("[role=gridcell][aria-invalid=true]")
        expect(cell).to_have_attribute("data-tip", why)
        qty = cell
        top.get_by_role("button", name="Done").click()
        expect(top.locator("h2", has_text="Cost from Lines")).to_be_visible()
    assert problems == []
    page.close()


def test_a_gifts_saved_lines_come_ticked_and_lines_that_dont_add_up_are_offered_none(
    browser, household
):
    """A gift opened again has its lines in its draft, ticked in Cost from Lines with their
    quantities; a document whose lines don't add up offers none, saying why."""
    h = household
    rid = _document(h.c, (79, 20, 140), [("PUZZLE", "2", "8.00")], "8.00", None)
    g = _gift(h.c, "Puzzle", rid)
    line = h.c.get(f"/ui/api/documents/{rid}/lines").json()["items"][0]["id"]
    made(create(h.c, "GfLin", giftId=g["id"], lineId=line, quantity="1"))
    page, problems = _open(browser, h, "Puzzle")
    page.locator(DIALOG).get_by_role("button", name="Cost from Lines…").click()
    wait(page, f'{TOP} h2:has-text("Cost from Lines")', problems)
    top = page.locator(TOP)
    puzzle = top.locator("[role=row]", has_text="PUZZLE")
    expect(puzzle.get_by_role("checkbox", name="Select row")).to_be_checked()
    expect(top.locator("#x-cost")).to_contain_text("$4.00")
    top.get_by_role("button", name="Discard").click()
    page.close()
    short = _document(h.c, (80, 20, 140), [("GLUE", "1", "2.00")], "3.00", None)
    _gift(h.c, "Glue", short)
    page, problems = _open(browser, h, "Glue")
    button = page.locator(DIALOG).get_by_role("button", name="Cost from Lines…")
    expect(button).to_have_attribute("data-tip", "The receipt's lines do not add up to its total")
    assert problems == []
    page.close()


def test_a_gifts_lines_ticked_again_are_changed_taken_away_and_put_back(browser, household):
    """S7.8.9.3: Done makes the gift's lines match what is ticked: a quantity changed, a line
    unticked taken away, and ticked again in a second visit, put back; a Qty cell left without
    typing keeps what it had."""
    h = household
    rid = _document(h.c, (81, 20, 140), [("BEADS", "3", "6.00"), ("STRING", "1", "1.00")],
                   "7.00", None)  # fmt: skip
    g = _gift(h.c, "Beads", rid)
    lines = {
        x["description"]: x["id"] for x in h.c.get(f"/ui/api/documents/{rid}/lines").json()["items"]
    }
    for what in ("BEADS", "STRING"):
        made(create(h.c, "GfLin", giftId=g["id"], lineId=lines[what], quantity="1"))
    page, problems = _open(browser, h, "Beads")
    button = page.locator(DIALOG).get_by_role("button", name="Cost from Lines…")
    button.click()
    wait(page, f'{TOP} h2:has-text("Cost from Lines")', problems)
    top = page.locator(TOP)
    beads = top.locator("[role=row]", has_text="BEADS")
    qty = beads.locator("[role=gridcell]", has_text="1").last
    qty.dblclick()
    top.get_by_role("textbox", name="How many of BEADS").press("Enter")  # nothing typed
    expect(top.locator("#x-cost")).to_contain_text("$3.00")
    qty.dblclick()
    field = top.get_by_role("textbox", name="How many of BEADS")
    field.fill("2")
    field.press("Enter")
    top.locator("[role=row]", has_text="STRING").get_by_role("checkbox", name="Select row").click()
    expect(top.locator("#x-cost")).to_contain_text("$4.00")
    top.get_by_role("button", name="Done").click()
    wait(page, f'{TOP} h2:has-text("Cost from Lines")', problems, state="detached")
    button.click()
    wait(page, f'{TOP} h2:has-text("Cost from Lines")', problems)
    top = page.locator(TOP)
    top.locator("[role=row]", has_text="STRING").get_by_role("checkbox", name="Select row").click()
    expect(top.locator("#x-cost")).to_contain_text("$5.00")
    top.get_by_role("button", name="Done").click()
    wait(page, f'{TOP} h2:has-text("Cost from Lines")', problems, state="detached")
    page.click(SAVE)
    wait(page, f'{SAVED_TOAST}:has-text("Gift saved")', problems)
    by_id = {v: k for k, v in lines.items()}
    used = h.c.get(f"/ui/api/gifts/{g['id']}/lines").json()["items"]
    assert sorted((by_id[x["lineId"]], str(x["quantity"])) for x in used) == [
        ("BEADS", "2"),
        ("STRING", "1"),
    ]
    assert problems == []
    page.close()

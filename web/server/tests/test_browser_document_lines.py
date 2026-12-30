"""A receipt's lines in headless Chromium (requirements S9.8.9): its dialog's Lines grid, a cell
changed by its own field, a line added and removed, the flag while they don't add up, saved with
the document; and a transaction split by its receipt's lines (S9.8.9.4), off while it can't be."""

import itertools
from decimal import Decimal as D

import pytest
from browser import choose, grid_cell, grid_named, grid_rows, made, signed_in, wait
from edits import attach, change, create, make
from playwright.sync_api import expect
from test_documents import png

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("document_lines")]

TOP = ".dialog-layer:not([inert]) .dialog"
_files = itertools.count(1)


def document(h, payee: str, amount: str, tax: str, lines: list[tuple[str, str]]) -> str:
    """A document of a file of its own, its amount, tax and lines typed as a person types them."""
    r = h.c.post(
        "/ui/api/documents",
        files={"file": (f"{payee}.png", png((next(_files), 90, 160)), "image/png")},
    )
    rid = r.json()["id"]
    got = h.c.get(f"/ui/api/documents/{rid}").json()
    assert change(h.c, "Docmt", got, payee=payee, amount=amount, tax=tax).status_code == 200
    for place, (what, much) in enumerate(lines):
        r = create(h.c, "DcLin", documentId=rid, position=place, description=what, amount=much)
        assert r.status_code == 200, r.text
    return rid


def lines_of(h, rid: str) -> list[tuple[str, D]]:
    items = h.c.get(f"/ui/api/documents/{rid}/lines").json()["items"]
    return [(x["description"], D(str(x["amount"]))) for x in items]


def test_the_lines_grid_edits_adds_and_removes_and_flags_what_doesnt_add_up(browser, household):
    h = household
    rid = document(h, "Lines Cafe", "8.40", "0.40", [("LATTE", "5.00"), ("SCONE", "3.00")])
    page, problems = signed_in(browser, h, "/ui/documents", ".gallery .document")
    page.get_by_role("button", name="Document Lines Cafe").click()
    wait(page, f"{TOP} footer", problems)
    dialog = page.locator(TOP)
    grid = grid_named(dialog, "Lines")
    expect(grid_rows(grid)).to_have_count(2)
    assert dialog.get_by_text("The lines do not add up to the total").count() == 0
    # A cell changed by its own field: the lines then don't add up.
    scone = grid_rows(grid).filter(has_text="SCONE")
    grid_cell(scone, 3).dblclick()
    dialog.get_by_label("Amount", exact=True).last.fill("3.50")
    page.keyboard.press("Enter")
    expect(dialog.get_by_text("The lines do not add up to the total")).to_be_visible()
    # A line added; then taken away again before Save.
    dialog.get_by_role("button", name="Add Line").click()
    expect(grid_rows(grid)).to_have_count(3)
    grid_rows(grid).nth(2).get_by_role("button", name="Remove the line").click()
    expect(grid_rows(grid)).to_have_count(2)
    dialog.locator("footer button.primary").click()
    wait(page, '.toast:has-text("Saved")', problems)
    assert lines_of(h, rid) == [("LATTE", D("5.00")), ("SCONE", D("3.50"))]
    assert h.c.get(f"/ui/api/documents/{rid}").json()["linesAddUp"] is False
    assert problems == []
    page.close()


def _open_transaction(page, problems, payee: str):
    page.fill("#f-search", payee)
    row = page.locator(".grid-item > .grid-row:not(.loading)", has_text=payee).first
    row.wait_for()
    row.locator(".row-tool").click()
    wait(page, f"{TOP} footer", problems)
    return page.locator(TOP)


def test_a_transaction_is_split_by_its_documents_lines(browser, household):
    """Each line's category chosen (a discount following its line), the parts made with the tax
    spread, filled into the draft and saved with the transaction; each line marked with its
    part."""
    h = household
    dining = made(make(h.c, "Cat", name="Lines Dining", kind="expense"))["id"]
    home = made(make(h.c, "Cat", name="Lines Home", kind="expense"))["id"]
    t = made(make(h.c, "Txn", accountId=h.checking["id"], date="2026-10-03", amount="-11.00",
                  payee="Lines Market", categoryId=dining))  # fmt: skip
    rid = document(h, "Lines Market", "11.00", "1.00",
                  [("BREAD", "4.00"), ("COUPON", "-1.00"), ("SOAP", "7.00")])  # fmt: skip
    assert attach(h.c, rid, t["id"]).status_code == 200
    page, problems = signed_in(browser, h, "/ui/transactions", ".grid-row")
    dialog = _open_transaction(page, problems, "Lines Market")
    dialog.get_by_role("button", name="Split by Lines…").click()
    # Its own dialog, over the transaction's (whose button has the same words).
    wait(page, f"{TOP} [data-help=parts]", problems)
    split = page.locator(TOP)
    expect(split.locator("[id$=x-line-2-category]:not(label)")).to_have_count(1)
    choose(split, "[id$=x-line-2-category]:not(label)", label="Lines Home")
    split.locator("footer button.primary").click()
    dialog = page.locator(TOP)
    expect(dialog.get_by_text("The parts add up.")).to_be_visible()
    dialog.locator("footer button.primary").click()
    wait(page, '.toast:has-text("Saved")', problems)
    parts = h.c.get(f"/ui/api/transactions/{t['id']}").json()["splits"]
    # Bread less its coupon, 3.00, and soap, 7.00: the tax of 1.00 spread 0.30 and 0.70.
    assert [(p["categoryId"], D(str(p["amount"]))) for p in parts] == [
        (dining, D("-3.30")),
        (home, D("-7.70")),
    ]
    items = h.c.get(f"/ui/api/documents/{rid}/lines").json()["items"]
    assert [x["splitId"] for x in items] == [parts[0]["id"], parts[0]["id"], parts[1]["id"]]
    assert problems == []
    page.close()


def test_a_discount_shows_the_category_of_the_line_it_follows(browser, household):
    """S9.8.9.4.1: a discount has no category of its own to choose: it shows its line's,
    Uncategorized while that line has none, and the one chosen for the line once chosen."""
    h = household
    made(make(h.c, "Cat", name="Lines Office", kind="expense"))
    t = made(make(h.c, "Txn", accountId=h.checking["id"], date="2026-10-06", amount="-2.00",
                  payee="Lines Stationer"))  # fmt: skip
    rid = document(h, "Lines Stationer", "2.00", "0.00", [("PEN", "3.00"), ("OFF", "-1.00")])
    assert attach(h.c, rid, t["id"]).status_code == 200
    page, problems = signed_in(browser, h, "/ui/transactions", ".grid-row")
    dialog = _open_transaction(page, problems, "Lines Stationer")
    dialog.get_by_role("button", name="Split by Lines…").click()
    wait(page, f"{TOP} [data-help=parts]", problems)
    split = page.locator(TOP)
    expect(split.locator("[id$=x-line-0-category]:not(label)")).to_have_count(1)
    expect(split.locator("[id$=x-line-1-category]")).to_have_count(0)
    follows = split.locator(".row", has_text="OFF").locator(".small.dim")
    expect(follows).to_have_text("Uncategorized")
    choose(split, "[id$=x-line-0-category]:not(label)", label="Lines Office")
    expect(follows).to_have_text("Lines Office")
    assert problems == []
    page.close()


def test_split_by_lines_is_off_saying_why_while_the_lines_dont_add_up(browser, household):
    h = household
    t = made(make(h.c, "Txn", accountId=h.checking["id"], date="2026-10-04", amount="-9.00",
                  payee="Lines Kiosk"))  # fmt: skip
    rid = document(h, "Lines Kiosk", "9.00", "0.00", [("GUM", "1.00")])
    assert attach(h.c, rid, t["id"]).status_code == 200
    page, problems = signed_in(browser, h, "/ui/transactions", ".grid-row")
    dialog = _open_transaction(page, problems, "Lines Kiosk")
    off = dialog.get_by_role("button", name="Split by Lines…")
    expect(off).to_have_attribute("aria-disabled", "true")
    expect(off).to_have_attribute("data-tip", "The receipt's lines do not add up to its total")
    assert problems == []
    page.close()


def test_the_flag_counts_no_tax_as_none_and_says_when_there_is_no_amount(browser, household):
    """S9.8.9.3: lines with no amount to add up to are flagged, the tax none."""
    h = household
    r = h.c.post(
        "/ui/api/documents",
        files={"file": ("bare.png", png((next(_files), 91, 160)), "image/png")},
    )
    rid = r.json()["id"]
    got = h.c.get(f"/ui/api/documents/{rid}").json()
    assert change(h.c, "Docmt", got, payee="Lines Bare", amount=None, tax=None).status_code == 200
    made_line = create(h.c, "DcLin", documentId=rid, position=0, description="TEA", amount="2.00")
    assert made_line.status_code == 200, made_line.text
    page, problems = signed_in(browser, h, "/ui/documents", ".gallery .document")
    page.get_by_role("button", name="Document Lines Bare").click()
    wait(page, f"{TOP} footer", problems)
    flag = page.locator(TOP).get_by_text("The lines do not add up to the total")
    expect(flag).to_contain_text("tax $0.00")
    expect(flag).to_contain_text("amount none")
    assert problems == []
    page.close()


def test_split_by_lines_waits_for_its_lines_and_replaces_the_parts_there_were(browser, household):
    """S9.8.9.4.3: Done does nothing until the lines have come; then the parts a transaction had
    give way to the lines' parts, and a contribution's deductible mark goes with its category,
    as Split… takes it (S8.6): here an IRA's deposit of money back, its parts money in."""
    from test_accounts import new_account

    h = household
    ira = new_account(h.c, name="Lines IRA", type="ira")["id"]
    t = made(make(h.c, "Txn", accountId=ira, date="2026-10-05", kind="deposit", amount="6.00",
                  payee="Lines Return", splits=[{"amount": "6.00"}]))  # fmt: skip
    rid = document(h, "Lines Return", "6.00", "0.00", [("MUG", "2.00"), ("BOWL", "4.00")])
    assert attach(h.c, rid, t["id"]).status_code == 200
    page, problems = signed_in(
        browser,
        h,
        f"/ui/accounts/{ira}/transactions",
        ':is(tr, [role=row]):has-text("Lines Return")',
    )
    page.click(':is(tr, [role=row]):has-text("Lines Return") .row-tool')
    wait(page, f"{TOP} footer button.primary:enabled", problems)
    held = []
    page.route("**/ui/api/documents/*/lines", lambda route: held.append(route))
    page.locator(TOP).get_by_role("button", name="Split by Lines…").click()
    split = page.locator(TOP)
    # Its lines held back, the page never settles: waited for by the dialog alone. Done keeps
    # it open until they come.
    expect(split.locator("[data-help=parts]")).to_be_visible()
    split.locator("footer button.primary").click()
    expect(split.locator("[data-help=parts]")).to_be_visible()
    for route in held:
        route.continue_()
    page.unroute("**/ui/api/documents/*/lines")
    expect(split.locator("[id$=x-line-1-category]:not(label)")).to_have_count(1)
    split.locator("footer button.primary").click()
    dialog = page.locator(TOP)
    expect(dialog.get_by_text("The parts add up.")).to_be_visible()
    dialog.locator("footer button.primary").click()
    wait(page, '.toast:has-text("Saved")', problems)
    parts = h.c.get(f"/ui/api/transactions/{t['id']}").json()["splits"]
    assert [D(str(p["amount"])) for p in parts] == [D("6.00")]
    items = h.c.get(f"/ui/api/documents/{rid}/lines").json()["items"]
    assert {x["splitId"] for x in items} == {parts[0]["id"]}
    assert problems == []
    page.close()

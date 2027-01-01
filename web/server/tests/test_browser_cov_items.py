"""A physical asset's items driven in headless Chromium (requirements S1.10): a new item as its
account's type has it, the Valuation tab of a home with the loan it secures and its equity, a
metal valued at spot, valuations and improvements added and refused at their lines, documents
uploaded and removed, a read receipt's figures offered and receipts that differ offering none,
a sale as recorded and undone, and what one who only reads is shown."""

import json
import re

import pytest
from browser import asked_discard, choices, choose, made, pass_on, press_in_dialog, signed_in, wait
from edits import edit, make
from playwright.sync_api import expect
from test_browser_cov_documents import uploaded  # noqa: F401 (a fixture)
from test_documents import png

from moolakata import words as msg
from moolakata.dev.waits import eventually, until

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_items")]


def opened(page, problems, name: str) -> None:
    """The item's dialog opened from its row, ready to save."""
    page.click(f':is(tr, [role=row]):has-text("{name}") .row-tool')
    wait(page, ".dialog footer button.primary:enabled", problems)


def tab(page, problems, name: str) -> None:
    page.click(f'.dialog [role=tab]:has-text("{name}")')
    wait(page, f'.dialog [role=tab][aria-selected=true]:has-text("{name}")', problems)


def sold(h, item_id: str, proceeds: str, fees: str = "0") -> None:
    """The item's sale recorded (S1.10.5), the questions it asks answered yes."""
    r = edit(h.c, "Item", f"/ui/api/items/{item_id}", confirm=True, soldOn="2025-02-01",
             proceeds=proceeds, saleFees=fees)  # fmt: skip
    assert r.status_code == 200, r.text


def answered(page, pattern: str, change) -> None:
    """The server's answer at `pattern`, changed by `change` (its body in, a body out)."""

    def fulfill(route):
        got = pass_on(route)
        route.fulfill(response=got, body=json.dumps(change(got.json())))

    page.route(pattern, fulfill)


@pytest.mark.parametrize(
    ("kind", "category", "valued", "depreciation"),
    [
        ("precious-metals", "Coin", "spot", None),
        ("vehicle", None, "depreciation", 12),
        ("real-estate", None, "valuations", None),
    ],
)
def test_a_new_item_starts_as_its_accounts_type_has_one(
    browser, household, kind, category, valued, depreciation
):
    """S1.10.1: a metal starts a gold coin of one troy ounce valued at spot, a vehicle
    depreciating 12% a year, a home on its valuations; each named by its own field."""
    h = household
    a = made(make(h.c, "Acct", name=f"New {kind}", type=kind))
    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}/items", "text=Add Item")
    page.click('button:has-text("Add Item")')
    wait(page, ".dialog footer button.primary:enabled", problems)
    page.fill("#f-name", f"A new {kind}")
    page.fill("#f-acquired-on", "2024-02-01")
    page.fill("#f-cost-basis", "1000")
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    page.locator(".toast", has_text=f"A new {kind} added").wait_for()
    [row] = h.c.get(f"/ui/api/accounts/{a['id']}/items").json()["items"]
    it = h.c.get(f"/ui/api/items/{row['id']}").json()
    assert (it["category"], it["valuation"]) == (category, valued)
    assert (it["depreciationRate"] and float(it["depreciationRate"])) == depreciation
    if kind == "precious-metals":
        assert (it["metal"], it["weightUnit"], float(it["unitWeight"])) == ("gold", "ozt", 1)
    assert problems == []
    page.close()


def test_a_vehicle_valued_otherwise_drops_its_depreciation(browser, household):
    """S1.10.2, R3.11: a rate is a depreciation's: a vehicle switched to its valuations
    leaves none behind, so the save refuses none and keeps none."""
    h = household
    a = made(make(h.c, "Acct", name="Cov valued otherwise", type="vehicle"))
    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}/items", "text=Add Item")
    page.click('button:has-text("Add Item")')
    wait(page, ".dialog #f-depreciation-rate", problems)
    page.fill("#f-name", "Cov wagon")
    page.fill("#f-acquired-on", "2024-02-01")
    page.fill("#f-cost-basis", "1000")
    choose(page, "#f-valuation", "valuations")
    wait(page, ".dialog #f-depreciation-rate", problems, state="detached")
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    [row] = h.c.get(f"/ui/api/accounts/{a['id']}/items").json()["items"]
    it = h.c.get(f"/ui/api/items/{row['id']}").json()
    assert (it["valuation"], it["depreciationRate"]) == ("valuations", None)
    assert problems == []
    page.close()


def test_a_homes_valuation_tab_names_the_loan_it_secures_and_its_equity(browser, household):
    """S1.10.3, S1.10.6: the home the mortgage is secured by names it, with what is owed, and
    its equity; its valuations and improvements are listed, nothing saved."""
    h = household
    path = f"/ui/accounts/{h.extra['homes']['id']}/items"
    page, problems = signed_in(
        browser, h, path, ':is(tr, [role=row]):has-text("1428 Elm St") .row-tool'
    )
    opened(page, problems, "1428 Elm St")
    tab(page, problems, "Valuation")
    wait(page, ".dialog .chart-box", problems)
    secures = page.locator(".dialog .list-item", has_text="Secures")
    assert secures.locator("a").inner_text() == "Mortgage"
    assert secures.locator("a").get_attribute("href") == f"/ui/accounts/{h.extra['mortgage']['id']}"
    assert page.locator(".dialog .list-item", has_text="Equity").count() == 1
    assert page.locator(".dialog .list-item", has_text="Kitchen remodel").count() == 1
    assert page.locator(".dialog h4", has_text="Improvements").count() == 1
    assert problems == []
    page.close()


def test_a_valuation_and_an_improvement_refused_show_why_on_their_lines(browser, household):
    """S1.10.6: a valuation or an improvement refused at Save shows why on its own line, and
    the Valuation tab, where they are, comes forward from whichever tab was open; each is
    removed from the draft by its line's button."""
    h = household
    homes = made(make(h.c, "Acct", name="Cov homes", type="real-estate"))
    made(make(h.c, "Item", accountId=homes["id"], name="Shore house", acquiredOn="2020-06-01",
              costBasis="300000"))  # fmt: skip
    path = f"/ui/accounts/{homes['id']}/items"
    page, problems = signed_in(
        browser, h, path, ':is(tr, [role=row]):has-text("Shore house") .row-tool'
    )
    opened(page, problems, "Shore house")
    tab(page, problems, "Valuation")
    ahead = "2999-01-01"
    page.fill("#x-valuation-value", "350000")
    page.fill("#x-valuation-date", ahead)
    choose(page, "#x-valuation-source", "appraisal")
    page.click('.dialog button:has-text("Add"):not(:has-text("Improvement"))')
    row = page.locator(".dialog .list-item", has_text="Appraisal")
    row.wait_for()
    page.fill("#x-improvement-description", "New roof")
    page.fill("#x-improvement-amount", "18000")
    page.fill("#x-improvement-date", ahead)
    page.click('.dialog button:has-text("Add Improvement")')
    roof = page.locator(".dialog .list-item", has_text="New roof")
    roof.wait_for()
    tab(page, problems, "Notes")
    page.click(".dialog footer button.primary")
    wait(page, '.dialog [role=tab][aria-selected=true]:has-text("Valuation")', problems)
    wait(page, '.dialog .list-item:has-text("Appraisal") .err', problems)
    assert row.locator(".err").inner_text() == msg.text("date-today-or-earlier-required")
    assert roof.locator(".err").inner_text() == msg.text("date-today-or-earlier-required")
    # Each taken out of the draft, the item saves as it was.
    page.click('.dialog button[aria-label="Remove New roof"]')
    page.click('.dialog button[aria-label^="Remove the "][aria-label$=" valuation"]')
    assert roof.count() == 0 and row.count() == 0
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    page.locator(".toast", has_text="Saved").wait_for()
    assert [p for p in problems if not p.startswith("422 for")] == []
    page.close()


def test_a_metal_valued_at_spot_shows_its_ounces_spot_and_premium(browser, household):
    """S1.10.2: a metal valued at spot shows its fine ounces at the spot price and its
    selling premium, or that it waits for a price; it keeps no valuations. The account's
    summary names each metal's spot and average cost, or that no spot price is in yet."""
    h = household
    vault = made(make(h.c, "Acct", name="Vault", type="precious-metals"))
    made(make(h.c, "Item", accountId=vault["id"], name="Eagles", acquiredOn="2021-03-01",
              costBasis="3800", valuation="spot", metal="gold", quantity="2", unitWeight="1",
              weightUnit="ozt", purity=".9167", sellPremium="2", category="Coin"))  # fmt: skip
    path = f"/ui/accounts/{vault['id']}/items"
    page, problems = signed_in(browser, h, path, ':is(tr, [role=row]):has-text("Eagles") .row-tool')
    card = page.locator(".card", has=page.locator("h3", has_text="Gold"))
    assert "no spot price yet" in card.locator("h3").inner_text()
    opened(page, problems, "Eagles")
    tab(page, problems, "Valuation")
    spot = page.locator(".dialog p.small.dim", has_text="fine oz")
    assert "spot, once a price is in" in spot.inner_text()
    assert "2.00% when selling" in spot.inner_text()
    assert page.locator(".dialog h4", has_text="Valuations").count() == 0
    press_in_dialog(page, "Escape")
    wait(page, ".dialog", problems, state="detached")

    # With a spot price in: the summary and the item at it, the premium left out at none.
    def priced(body):
        if "metals" in body:
            for m in body["metals"]:
                m.update(spot="2400", spotAsOf="2026-11-02", averageCost="1900")
            return body
        return {**body, "spot": "2400", "spotAsOf": "2026-11-02", "sellPremium": "0"}

    answered(page, f"**/ui/api/accounts/{vault['id']}/items", priced)
    answered(page, "**/ui/api/items/Item_*", priced)
    page.reload()
    wait(page, ':is(tr, [role=row]):has-text("Eagles") .row-tool', problems)
    assert "spot" in card.locator("h3").inner_text()
    assert "no spot price" not in card.locator("h3").inner_text()
    assert card.locator(".kv > div", has_text="Average cost").locator(".v").inner_text() != "—"
    opened(page, problems, "Eagles")
    tab(page, problems, "Valuation")
    text = spot.inner_text()
    assert "spot on Nov 2, 2026" in text and "when selling" not in text
    assert problems == []
    page.close()


def test_documents_are_uploaded_kept_with_the_item_and_removed(browser, household, uploaded):  # noqa: F811
    """S12.15.7: a file added is uploaded at once and listed by its name, kept with the item
    when it saves, of the kind its upload picked (S1.10.1); one removed is let go at the next
    save."""
    h = household
    coll = made(make(h.c, "Acct", name="Cov stamps", type="collectibles"))
    stamp = made(make(h.c, "Item", accountId=coll["id"], name="Penny Black",
                      acquiredOn="2019-04-01", costBasis="900"))  # fmt: skip
    path = f"/ui/accounts/{coll['id']}/items"
    page, problems = signed_in(
        browser, h, path, ':is(tr, [role=row]):has-text("Penny Black") .row-tool'
    )
    opened(page, problems, "Penny Black")
    assert page.locator(".dialog", has_text="No documents yet").count() == 1
    page.locator("#f-item-files").set_input_files(
        {"name": "stamp.png", "mimeType": "image/png", "buffer": png((90, 20, 160))}
    )
    doc = page.locator(".dialog .list-item", has_text="stamp.png")
    doc.wait_for()
    assert page.locator("#f-item-files").input_value() == ""
    # The next upload's kind is picked (S1.10.1): a photo unless another is named.
    kind = page.locator(".dialog #x-item-files-kind")
    assert choices(kind) == ["Photo", "Appraisal", "Certificate", "Receipt", "Other"]
    choose(kind, label="Receipt")
    page.locator("#f-item-files").set_input_files(
        {"name": "bill.png", "mimeType": "image/png", "buffer": png((91, 20, 160))}
    )
    page.locator(".dialog .list-item", has_text="bill.png").wait_for()
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    it = h.c.get(f"/ui/api/items/{stamp['id']}").json()
    kinds = {
        d["fileName"]: h.c.get(f"/ui/api/documents/{d['id']}").json()["kind"]
        for d in it["documents"]
    }
    assert kinds == {"stamp.png": "photo", "bill.png": "receipt"}
    # Opened again, it is listed by its name, and removed.
    opened(page, problems, "Penny Black")
    doc.wait_for()
    page.click('.dialog button[aria-label="Remove stamp.png"]')
    assert doc.count() == 0
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    it = h.c.get(f"/ui/api/items/{stamp['id']}").json()
    assert [d["fileName"] for d in it["documents"]] == ["bill.png"]
    # Let go, so the uploads are deleted after the test.
    r = edit(h.c, "Item", f"/ui/api/items/{stamp['id']}", documentIds=[])
    assert r.status_code == 200, r.text
    assert problems == []
    page.close()


def test_a_documents_refusal_shows_under_them_and_uploading_says_so(browser, household, uploaded):  # noqa: F811
    """S9.6, S12.15.7: while files upload, the button says so; a refusal of the documents kept
    (a document shared to read, which attaches nowhere) shows under them."""
    h = household
    coll = make(h.c, "Acct", name="Cov cards", type="collectibles").json()
    card = made(make(h.c, "Item", accountId=coll["id"], name="Rookie card",
                     acquiredOn="2019-04-01", costBasis="40"))  # fmt: skip
    path = f"/ui/accounts/{coll['id']}/items"
    page, problems = signed_in(
        browser, h, path, ':is(tr, [role=row]):has-text("Rookie card") .row-tool'
    )
    opened(page, problems, "Rookie card")
    held = []
    page.route("**/ui/api/documents", lambda route: held.append(route))
    page.locator("#f-item-files").set_input_files(
        {"name": "card.png", "mimeType": "image/png", "buffer": png((20, 160, 90))}
    )
    page.locator(".dialog label.btn", has_text="Uploading…").wait_for()
    until(page, lambda: held, what="the upload held")
    held[0].continue_()
    page.locator(".dialog .list-item", has_text="card.png").wait_for()
    page.unroute("**/ui/api/documents")
    why = msg.text("document-read-only")
    refused = {"status": 403, "code": "document-read-only", "detail": why,
               "errors": [{"id": card["id"], "field": "documentIds", "code": "document-read-only",
                           "message": why}]}  # fmt: skip
    page.route(
        "**/ui/api/save",
        lambda route: route.fulfill(
            status=403, content_type="application/problem+json", body=json.dumps(refused)
        ),
    )
    page.click(".dialog footer button.primary")
    wait(page, ".dialog .err", problems)
    assert page.locator(".dialog .err").inner_text() == why
    assert [p for p in problems if not p.startswith("403 for")] == []
    page.close()


def test_a_read_receipt_offers_a_new_items_cost_and_date_only_while_they_are_blank(
    browser,
    household,
    uploaded,  # noqa: F811
):
    """S1.10.1, S9.8: a receipt uploaded with a new item, once read, offers its total under a
    blank Cost basis and its date under a blank Date acquired, each filled in only by its Use;
    never for an item given or inherited, nor over what a field holds. Added, the item keeps
    the receipt. The reading is changed in the page."""
    h = household
    a = made(make(h.c, "Acct", name="Cov watches", type="collectibles"))
    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}/items", "text=Add Item")
    read = {"done": False}

    def reading(route):
        """The upload, and the document read again, still being read until `done`; then
        read, with a total and a date."""
        got = pass_on(route)
        body = got.json()
        if read["done"] and route.request.method == "GET":
            body = {**body, "readStatus": "read", "amount": "1240.00", "date": "2026-03-02",
                    "payee": "Hodinkee"}  # fmt: skip
        else:
            body = {**body, "readStatus": "waiting"}
        route.fulfill(response=got, body=json.dumps(body))

    page.route(re.compile(r"/ui/api/documents(/Docmt_[0-9a-z]+)?$"), reading)
    page.click('button:has-text("Add Item")')
    wait(page, ".dialog footer button.primary:enabled", problems)
    choose(page, ".dialog #x-item-files-kind", label="Receipt")
    page.locator("#f-item-files").set_input_files(
        {"name": "receipt.png", "mimeType": "image/png", "buffer": png((40, 90, 160))}
    )
    page.locator(".dialog .list-item", has_text="receipt.png").wait_for()
    cost = page.locator(".dialog .field:has(#f-cost-basis) .hint")
    day = page.locator(".dialog .field:has(#f-acquired-on) .hint")
    assert cost.count() == 0 and day.count() == 0
    # Read, and changed in another session once its reading ends: the live stream names it.
    [doc] = [
        d
        for d in h.c.get("/ui/api/documents", params={"limit": 500}).json()["items"]
        if d["fileName"] == "receipt.png"
    ]
    path = f"/ui/api/documents/{doc['id']}"
    eventually(
        lambda: h.c.get(path).json()["readStatus"] not in ("waiting", "reading"),
        timeout=60,
        what="the uploaded receipt read",
    )
    read["done"] = True
    assert edit(h.c, "Docmt", path, notes="Bought at the boutique").status_code == 200
    expect(cost).to_have_text("From the receipt: $1,240.00 Use")
    expect(day).to_have_text("From the receipt: Mar 2, 2026 Use")
    assert page.locator("#f-cost-basis").input_value() == ""
    choose(page, "#f-acquired-how", "gift")
    expect(cost).to_have_count(0)
    expect(day).to_have_count(0)
    choose(page, "#f-acquired-how", "bought")
    page.fill("#f-cost-basis", "1")
    expect(cost).to_have_count(0)
    page.fill("#f-cost-basis", "")
    cost.get_by_role("button", name="Use the receipt's total").click()
    assert page.locator("#f-cost-basis").input_value() == "1,240.00"
    expect(cost).to_have_count(0)
    day.get_by_role("button", name="Use the receipt's date").click()
    assert page.locator("#f-acquired-on").input_value() != ""
    expect(day).to_have_count(0)
    page.fill("#f-name", "Submariner")
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    [row] = h.c.get(f"/ui/api/accounts/{a['id']}/items").json()["items"]
    it = h.c.get(f"/ui/api/items/{row['id']}").json()
    assert (float(it["costBasis"]), it["acquiredOn"]) == (1240, "2026-03-02")
    assert [d["fileName"] for d in it["documents"]] == ["receipt.png"]
    # Let go, so the upload is deleted after the test.
    r = edit(h.c, "Item", f"/ui/api/items/{row['id']}", documentIds=[])
    assert r.status_code == 200, r.text
    assert problems == []
    page.close()


@pytest.mark.parametrize(
    ("kept", "cost_offer", "day_offer"),
    [
        ([("receipt", "1240.00", "2026-03-02")], "$1,240.00", "Mar 2, 2026"),
        (
            [("receipt", "1240.00", "2026-03-02"), ("receipt", "1240.0", "2026-03-02")],
            "$1,240.00",
            "Mar 2, 2026",
        ),
        (
            [("receipt", "1240.00", "2026-03-02"), ("receipt", "980.00", "2026-03-02")],
            None,
            "Mar 2, 2026",
        ),
        (
            [("receipt", "1240.00", "2026-03-02"), ("receipt", None, "2026-02-27")],
            "$1,240.00",
            None,
        ),
        (
            [("receipt", "1240.00", "2026-03-02"), ("photo", "980.00", "2026-02-27")],
            "$1,240.00",
            "Mar 2, 2026",
        ),
    ],
    ids=["one", "two-agree", "totals-differ", "one-without-a-total", "a-photo-apart"],
)
def test_receipts_offer_a_figure_only_when_every_one_giving_it_agrees(
    browser, household, kept, cost_offer, day_offer
):
    """S1.10.1: a blank Cost basis or Date acquired is offered the figure the item's read
    receipts give only when every one that gives it gives the same (one receipt's alone, two
    that agree, a total written to another scale); receipts that differ offer nothing, a
    receipt that gives no total takes no part in it, nor does a document of another kind.
    The item's documents are changed in the page."""
    h = household
    a = made(make(h.c, "Acct", name="Cov receipts", type="collectibles"))
    it = made(make(h.c, "Item", accountId=a["id"], name="Seamaster", acquiredOn="2026-03-02",
                   costBasis="1"))  # fmt: skip
    docs = [
        {"id": f"Docmt_cov{i}", "fileName": f"kept-{i}.png", "kind": kind, "readStatus": "read"}
        | {"amount": amount, "date": day}
        for i, (kind, amount, day) in enumerate(kept)
    ]
    page, problems = signed_in(
        browser, h, f"/ui/accounts/{a['id']}/items", ':is(tr, [role=row]):has-text("Seamaster")'
    )
    answered(page, f"**/ui/api/items/{it['id']}",
             lambda x: {**x, "costBasis": None, "acquiredOn": None, "documents": docs})  # fmt: skip
    opened(page, problems, "Seamaster")
    page.locator(".dialog .list-item", has_text=docs[-1]["fileName"]).wait_for()
    cost = page.locator(".dialog .field:has(#f-cost-basis) .hint")
    day = page.locator(".dialog .field:has(#f-acquired-on) .hint")
    # Each case offers one of the two at least: drawn, the other's absence is its answer too.
    for hint, offer in ((cost, cost_offer), (day, day_offer)):
        if offer:
            expect(hint).to_have_text(f"From the receipt: {offer} Use")
    for hint, offer in ((cost, cost_offer), (day, day_offer)):
        if not offer:
            expect(hint).to_have_count(0)
    assert problems == []
    page.close()


def test_a_sale_as_recorded_names_its_gain_and_pills_and_is_undone(browser, household):
    """S1.10.5, S8.13: a sale saved shows its day, proceeds less fees and its gain, a
    collectible's pill; a personal-use loss its pill and Loss. Undone in the draft, it says the
    sale goes once saved, and can be recorded again."""
    h = household
    coll = made(make(h.c, "Acct", name="Cov art", type="collectibles"))
    art = made(make(h.c, "Item", accountId=coll["id"], name="Etching", acquiredOn="2019-04-01",
                    costBasis="900"))  # fmt: skip
    sold(h, art["id"], "1500", "100")
    cars = made(make(h.c, "Acct", name="Cov cars", type="vehicle"))
    car = made(make(h.c, "Item", accountId=cars["id"], name="Sedan", acquiredOn="2019-04-01",
                    costBasis="30000", valuation="valuations", personalUse=True))  # fmt: skip
    sold(h, car["id"], "9000")

    page, problems = signed_in(browser, h, f"/ui/accounts/{coll['id']}/items",
                               ':is(tr, [role=row]):has-text("Etching") .row-tool')  # fmt: skip
    opened(page, problems, "Etching")
    tab(page, problems, "Valuation")
    wait(page, '.dialog h4:has-text("Sold")', problems)
    assert page.locator(".dialog .list-item", has_text="Gain").count() == 1
    assert page.locator(".dialog .pill", has_text="collectible").count() == 1
    assert page.locator(".dialog .pill", has_text="personal").count() == 0
    page.click('.dialog button:has-text("Undo Sale")')
    wait(page, '.dialog :text("The sale is undone when you save.")', problems)
    page.click('.dialog button:has-text("Record Sale…")')
    wait(page, "#x-proceeds", problems)
    page.keyboard.press("Escape")
    asked_discard(page).click()
    wait(page, ".dialog", problems, state="detached")

    page.goto(h.base + f"/ui/accounts/{cars['id']}/items")
    wait(page, ':is(tr, [role=row]):has-text("Sedan") .row-tool', problems)
    opened(page, problems, "Sedan")
    tab(page, problems, "Valuation")
    wait(page, '.dialog h4:has-text("Sold")', problems)
    assert page.locator(".dialog .list-item", has_text="Loss").count() == 1
    assert page.locator(".dialog .pill", has_text="personal").count() == 1
    assert page.locator(".dialog .pill", has_text="collectible").count() == 0
    assert problems == []
    page.close()


def test_one_who_only_reads_sees_the_valuation_tabs_adds_off(browser, household):
    """S12.19.1: an item read only shows its Add buttons off, with why, and no fields to add
    with, its documents' on General; a sale is not offered."""
    h = household

    def read_only(body):
        return {**body, "access": {**body["access"], "writable": False}}

    path = f"/ui/accounts/{h.extra['homes']['id']}/items"
    page, problems = signed_in(
        browser, h, path, ':is(tr, [role=row]):has-text("1428 Elm St") .row-tool'
    )
    answered(page, f"**/ui/api/items/{h.extra['home']['id']}", read_only)
    page.click(':is(tr, [role=row]):has-text("1428 Elm St") .row-tool')
    wait(page, ".dialog [role=tab]", problems)
    add = page.locator('.dialog button:text-is("Add")')
    add.wait_for()
    assert add.get_attribute("aria-disabled") == "true" and add.get_attribute("data-tip")
    assert page.locator("#f-item-files").count() == 0
    tab(page, problems, "Valuation")
    wait(page, ".dialog .chart-box", problems)
    for name in ("Add Valuation", "Add Improvement", "Record Sale…"):
        b = page.locator(f'.dialog button:text-is("{name}"), .dialog button:has-text("{name}")')
        assert b.first.get_attribute("aria-disabled") == "true", name
        assert b.first.get_attribute("data-tip"), name
    assert page.locator("#x-improvement-description").count() == 0
    assert page.locator("#x-valuation-value").count() == 0
    assert problems == []
    page.close()


def test_residence_lines_are_in_order_and_one_changed_to_no_end_runs_to_the_sale(
    browser, household
):
    """S1.10.4: a home's residence periods are listed by their start, whatever order they were
    added in; one changed with its end cleared runs to the sale."""
    h = household
    homes = made(make(h.c, "Acct", name="Cov lodges", type="real-estate"))
    made(make(h.c, "Item", accountId=homes["id"], name="Ski lodge", acquiredOn="2019-06-01",
              costBasis="200000"))  # fmt: skip
    path = f"/ui/accounts/{homes['id']}/items"
    page, problems = signed_in(
        browser, h, path, ':is(tr, [role=row]):has-text("Ski lodge") .row-tool'
    )
    opened(page, problems, "Ski lodge")
    for start, end in (("2023-01-01", "2023-06-30"), ("2020-01-01", "2020-06-30"),
                       ("2021-01-01", "2021-06-30")):  # fmt: skip
        page.fill("#x-lived-from", start)
        page.fill("#x-lived-until", end)
        page.click('.dialog button:has-text("Add Period")')
    lines = page.locator('.dialog .list-item:has(button[aria-label^="Change You, "])')
    until(page, lambda: lines.count() == 3, what="three lines")
    starts = [t.split(", ", 1)[1].split(" to ")[0] for t in lines.all_inner_texts()]
    assert starts == ["Jan 1, 2020", "Jan 1, 2021", "Jan 1, 2023"]
    page.click('.dialog button[aria-label^="Change You, Jan 1, 2023"]')
    page.fill("#x-lived-until", "")
    page.click('.dialog button:has-text("Change Period")')
    wait(page, '.dialog .list-item:has-text("Jan 1, 2023 to the sale")', problems)
    assert problems == []
    page.close()

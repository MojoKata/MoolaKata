"""A linked household's window driven in headless Chromium against the seeded dev server
(requirements S12.10): its copy refused with words that aren't its key, then opened; the
color chosen for it, a record of the chooser's; its sidebar folded; its positions and a
shared budget's tabs and months; and its Lock Now."""

import re

import pytest
from browser import RESET_RETRIES, choose, months_back, pass_on
from devapp import api_items, visit
from playwright.sync_api import expect

from moolakata import words as msg
from moolakata.dev.seed_links import words

# Its tests share one page and its dev server, one after another.
pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_linked")]


@pytest.fixture(scope="module")
def link(page) -> str:
    [home] = api_items(page, "/ui/api/linked")
    return home["linkId"]


def opened(page, link: str) -> None:
    visit(page, f"/ui/linked/{link}/")
    locked = page.locator(".locked-card")
    locked.or_(page.locator(".peer-strip")).first.wait_for()
    if locked.count():
        page.fill("#f-access-key", words())
        page.get_by_role("button", name="Open").click()
    page.wait_for_selector(".peer-strip")


def test_a_locked_copy_refuses_words_that_arent_its_key_then_opens(page, link):
    visit(page, f"/ui/linked/{link}/")
    page.wait_for_selector(".locked-card")
    open_ = page.get_by_role("button", name="Open")
    expect(open_).to_be_disabled()  # nothing typed yet
    page.fill("#f-access-key", "these are not the words of its key at all")
    open_.click()
    page.wait_for_selector("#f-access-key-err")
    assert page.inner_text("#f-access-key-err")
    page.fill("#f-access-key", words())
    open_.click()
    page.wait_for_selector(".peer-strip")
    # The words are the point here: the setting it locks after, in words (S11.9.4.5, J2).
    expect(page.locator(".peer-strip")).to_contain_text("locks after 1 hour unused")
    page.problems[:] = [p for p in page.problems if "/unlock" not in p]
    assert page.problems == []


# Two of the palette's colors, by name and key (S12.8.1).
HUE = {"teal": "c6", "violet": "c10"}


def tinted(key: str):
    """The window's style, tinted by the key's color."""
    return re.compile(rf"--peer:\s*var\(--{key}\)")


def test_the_color_chosen_for_the_window_is_kept(page, link):
    """S12.10.3.2, S17.3.10.9, S12.8.1: the palette button's menu holds the palette's twelve
    colors, the household's marked; a swatch chosen is saved as its key, the chooser's own
    record, and the window reads its state again and takes it. The window's color is what it
    reads, so each step waits for it there, never for the menu alone."""
    opened(page, link)
    tile = page.locator(".user-tile").get_by_role("button", name="Color for Jeremy & Candace")
    window = page.locator(".app.peer")
    menu = page.get_by_role("menu", name="Color for Jeremy & Candace")

    def chosen(color: str) -> None:
        tile.click()
        expect(menu).to_be_visible()
        with page.expect_response(
            lambda r: r.url.endswith("/ui/api/save") and r.request.method == "POST"
        ) as saved:
            menu.get_by_role("menuitemradio", name=color, exact=True).click()
        assert saved.value.ok, saved.value.text()
        expect(menu).to_have_count(0)
        expect(window).to_have_attribute("style", tinted(HUE[color]))

    # A color the same as the window's saves nothing: the test starts from another.
    if tinted(HUE["violet"]).search(window.get_attribute("style") or ""):
        chosen("teal")
    chosen("violet")
    expect(tile).to_have_attribute("aria-label", "Color for Jeremy & Candace: violet")
    tile.click()
    expect(menu.get_by_role("menuitemradio")).to_have_count(12)
    on = menu.get_by_role("menuitemradio", name="violet", exact=True)
    expect(on).to_have_attribute("aria-checked", "true")
    expect(on).to_be_focused()
    # Escape leaves it as it was, the focus back on the button.
    page.keyboard.press("Escape")
    expect(menu).to_have_count(0)
    expect(tile).to_be_focused()
    expect(window).to_have_attribute("style", tinted(HUE["violet"]))
    chosen("teal")
    assert page.problems == []


def test_the_sidebar_folds_and_the_amounts_hide(page, link):
    opened(page, link)
    fold = page.locator(".side .collapse-btn")
    fold.click()
    page.get_by_role("button", name="Open the sidebar").click()
    page.get_by_role("button", name="Collapse the sidebar").wait_for()
    eye = page.get_by_role("button", name="Hide amounts (privacy mode)")
    eye.click()
    page.get_by_role("button", name="Show amounts").click()
    page.get_by_role("button", name="Hide amounts (privacy mode)").wait_for()
    assert page.problems == []


def test_its_positions_and_a_budgets_tabs_show(page, link):
    """S12.10.3: Positions holds each shared investing account's holdings, under its name;
    a shared budget's month, trends, cash flow and recurring, each as its copy has it."""
    opened(page, link)
    items = api_items(page, f"/ui/api/linked/{link}/items")
    budget = next(i["id"] for i in items if i["kind"] == "budget")
    visit(page, f"/ui/linked/{link}/positions")
    page.wait_for_selector(".peer-strip")
    page.wait_for_selector('main .content h3:has-text("Mom\'s Retirement")')
    expect(page.locator("main .content h3", has_text="Joint checking")).to_have_count(0)
    page.wait_for_selector("main .content [role=grid] .grid-item > .grid-row")
    for tab in ("month", "trends", "cash-flow", "recurring"):
        visit(page, f"/ui/linked/{link}/budget/{budget}/{tab}")
        page.wait_for_selector(
            '[role=tablist] a[aria-current="page"], [role=tab][aria-selected=true]'
        )
        if tab == "month":
            # What entered from an account not shared with Jane, one sum under its name, and
            # the month's move, by who made it (S11.3, S7.1.1).
            moved = page.locator(".card", has=page.locator("h3", has_text="Left or Entered"))
            expect(moved.locator(".grid-row", has_text="Candace's savings")).to_contain_text(
                "entered the budget"
            )
            moves = page.locator(".card", has=page.locator("h3", has_text="Moves"))
            expect(moves.locator(".grid-row", has_text="Groceries")).to_contain_text("Candace Doe")
    page.get_by_role("button", name="Lock Now").click()
    page.wait_for_selector(".locked-card")
    # A tab the copy holds no answer for says it couldn't be loaded.
    page.problems[:] = [p for p in page.problems if not p.startswith("404 for ")]
    assert page.problems == []


def test_a_linked_budget_opens_a_month_18_months_back_as_at_its_source(page, link):
    """S11.3, S12.2.6: a linked budget's screens have the month list a reader at its source
    has: an address asking for a month 18 months back opens it, the list holding it, with the
    figures the copy holds for it; the list moves it back to this month, and the other tabs
    keep the month chosen."""
    opened(page, link)
    items = api_items(page, f"/ui/api/linked/{link}/items")
    budget = next(i["id"] for i in items if i["kind"] == "budget")
    back, now = months_back(18), months_back(0)
    visit(page, f"/ui/linked/{link}/budget/{budget}/month?month={back}")
    month = page.locator("#f-month")
    expect(month).to_have_attribute("data-value", back)
    grid = page.get_by_role("grid", name="This month", exact=True)
    groceries = grid.locator(".grid-row", has_text="Groceries")
    expect(groceries).to_contain_text("321.45")
    choose(page, "#f-month", now)
    expect(month).to_have_attribute("data-value", now)
    expect(groceries).to_contain_text("412.80")
    page.locator(".tabs a", has_text="Trends").click()
    page.wait_for_url(re.compile(r"/trends$"))
    expect(month).to_have_attribute("data-value", now)
    assert page.problems == []


def test_a_shared_accounts_transactions_are_its_whole_history_on_the_grid(page, link):
    """#932: a linked account's transactions are the grid's, read whole as the copy holds
    them, sorted, and filtered by their columns in the browser."""
    opened(page, link)
    items = api_items(page, f"/ui/api/linked/{link}/items")
    aid = next(i["id"] for i in items if i["kind"] == "account")
    visit(page, f"/ui/linked/{link}/account/{aid}/transactions")
    grid = page.get_by_role("grid", name="Transactions")
    grid.wait_for()
    rows = grid.locator(".grid-item > .grid-row:not(.loading)")
    expect(rows.first).to_be_visible()
    whole = rows.count()
    payee = rows.first.locator("[role=gridcell]").nth(1).inner_text().split("\n")[0]
    grid.locator(".grid-hcell", has_text="Payee").locator(".grid-hmenu").click()
    page.get_by_role("menu").first.get_by_role("menuitemcheckbox", name="Filter").hover()
    sub = page.get_by_role("menu", name="Filter")
    sub.get_by_role("menuitemradio", name="Equals").click()
    sub.get_by_role("textbox").fill(payee)
    page.keyboard.press("Enter")
    expect(grid.locator(".grid-funnel")).to_have_count(1)
    assert all(payee in t for t in rows.all_inner_texts())
    assert rows.count() <= whole
    assert page.problems == []


def test_what_left_or_entered_a_linked_budget_is_filtered_by_its_transfer(page, link):
    """S7.3.2, #932: the month's Left or Entered the Budget filters by its Transfer column's
    words in the browser: an account's name keeps its row, another's leaves none."""
    opened(page, link)
    items = api_items(page, f"/ui/api/linked/{link}/items")
    budget = next(i["id"] for i in items if i["kind"] == "budget")
    visit(page, f"/ui/linked/{link}/budget/{budget}/month")
    grid = page.get_by_role("grid", name="Left or entered the budget", exact=True)
    rows = grid.locator(".grid-item > .grid-row")
    expect(rows).to_have_count(1)

    def filtered(words: str) -> None:
        grid.locator(".grid-hcell", has_text="Transfer").locator(".grid-hmenu").click()
        page.get_by_role("menu").first.get_by_role("menuitemcheckbox", name="Filter").hover()
        sub = page.get_by_role("menu", name="Filter")
        sub.get_by_role("menuitemradio", name="Contains").click()
        sub.get_by_role("textbox").fill(words)
        page.keyboard.press("Enter")

    filtered("savings")
    expect(grid.locator(".grid-funnel")).to_have_count(1)
    expect(rows).to_have_count(1)
    expect(rows.first).to_contain_text("Candace's savings")
    filtered("Fidelity")
    expect(rows).to_have_count(0)
    assert page.problems == []


# The account Candace's portfolio is built from that isn't shared with Jane (the seed's).
NOT_SHARED_401K = "Acct_01m4parents401k0000000f"


def test_an_account_not_shared_is_named_in_a_portfolios_returns_and_a_budgets_recurring(page, link):
    """S5.1.1, S7.5.3, S10.3.4: in the window, the account a portfolio is built from that isn't
    shared with Jane is a row of its Returns by Period by its name, marked not shared, its
    periods dashes that say why, between the accounts shared with her and the portfolio's own
    row; and what recurs in such an account of a budget is a row of its money in and one of its
    money out, by its name alone."""
    opened(page, link)
    items = api_items(page, f"/ui/api/linked/{link}/items")
    pf = next(i["id"] for i in items if i["kind"] == "portfolio")
    budget = next(i["id"] for i in items if i["kind"] == "budget")
    visit(page, f"/ui/linked/{link}/portfolio/{pf}")
    returns = page.get_by_role("grid", name="Returns", exact=True)
    rows = returns.locator(".grid-item > .grid-row")
    expect(rows).to_have_count(3)
    ira = next(i["id"] for i in items if i["name"] == "Mom's Retirement")
    assert [rows.nth(n).get_attribute("data-id") for n in range(3)] == [ira, NOT_SHARED_401K, pf]
    unshared = returns.locator(f'.grid-row[data-id="{NOT_SHARED_401K}"]')
    expect(unshared).to_contain_text("Candace's 401(k)")
    expect(unshared).to_contain_text("not shared")
    dashes = unshared.locator('span[title="Not shared with you: left out of the figures"]')
    expect(dashes).to_have_count(5)
    expect(dashes.first).to_have_text("—")
    expect(returns.locator(f'.grid-row[data-id="{ira}"]')).to_contain_text("11.4%")
    visit(page, f"/ui/linked/{link}/budget/{budget}/recurring")
    recurring = page.get_by_role("grid", name="Recurring", exact=True)
    water = recurring.locator(".grid-row", has_text="City Water")
    expect(water).to_contain_text("Joint checking")
    # Its money in and its money out, an entry each, in that order.
    savings = recurring.locator(".grid-row", has_text="Candace's savings")
    expect(savings).to_have_count(2)
    for n, amount in enumerate(("12.40", "150.00")):
        expect(savings.nth(n)).to_contain_text("not shared")
        expect(savings.nth(n)).to_contain_text(amount)
        expect(savings.nth(n)).not_to_contain_text("City Water")
    assert page.problems == []


# The documents that crossed with what doe-parents shares with Jane (the seed's): Joint
# checking's receipt and statement, arrived; a receipt not yet arrived; a filed certificate.
KROGER = "Docmt_01m4parentskroger00001"
CVS = "Docmt_01m4parentscvs00000001"


def test_its_documents_are_listed_by_kind_each_named_by_what_holds_it(page, link):
    """S12.10, S11.5.1, S11.4: the window's Documents lists what crossed by kind, each with its
    date and what it is kept with in the copy (a transaction of an account, the account, or
    filed on its own); one arrived opens its file, one not arrived says so and opens nothing."""
    opened(page, link)
    nav = page.locator(".side").get_by_role("link", name="Documents")
    expect(nav).to_be_visible()
    nav.click()
    page.wait_for_url(re.compile(r"/documents$"))
    cards = page.locator(".content .card")
    expect(cards.locator("h3")).to_have_text(["Receipt", "Statement", "Certificate"])
    receipts = cards.filter(has=page.locator("h3", has_text="Receipt"))
    kroger = receipts.locator(f'a.list-item[href$="/files/{KROGER}"]')
    expect(kroger).to_contain_text("Kroger")
    expect(kroger).to_contain_text("a transaction of Joint checking")
    expect(kroger.locator("img")).to_have_count(1)  # its thumbnail
    cvs = receipts.locator(".list-item", has_text="CVS Pharmacy")
    expect(cvs.locator(".pill.warn")).to_have_text("not arrived")
    assert cvs.evaluate("(el) => el.tagName") == "DIV", "nothing to open yet"
    statement = cards.filter(has=page.locator("h3", has_text="Statement")).locator("a.list-item")
    expect(statement).to_contain_text("Fifth Third")
    expect(statement).to_contain_text("Joint checking")
    certificate = cards.filter(has=page.locator("h3", has_text="Certificate"))
    expect(certificate.locator("a.list-item")).to_contain_text("filed")
    got = page.request.get(page.base + kroger.get_attribute("href"), max_retries=RESET_RETRIES)
    assert got.ok and got.headers["content-type"] == "image/png"
    assert page.problems == []


def test_a_linked_tax_books_documents_open_their_files_once_arrived(page, link):
    """S11.5.1: a linked tax book's document opens its file when it crossed and arrived; one
    not arrived says so, one whose file stayed home says so, and one with no file has none.
    The book's answer is changed in the page; its files are the copy's."""
    book = {
        "id": "TaxBk_x",
        "documents": [
            {"form": "W-2", "issuer": "Acme Corp", "fileName": "w2.png", "documentId": KROGER},
            {"form": "1099-INT", "issuer": None, "fileName": "int.png", "documentId": CVS},
            {"form": "1098", "issuer": "Fifth Third", "fileName": "1098.pdf",
             "documentId": "Docmt_home"},
            {"form": "1099-DIV", "issuer": None, "fileName": None, "documentId": None},
        ],
    }  # fmt: skip

    def answered(route):
        if "path=%2Ftax-books%2FTaxBk_x" in route.request.url:
            return route.fulfill(status=200, json=book)
        return route.fallback()

    opened(page, link)
    page.route(f"**/ui/api/linked/{link}/doc?*", answered)
    try:
        visit(page, f"/ui/linked/{link}/tax-book/TaxBk_x/documents")
        rows = page.locator(".content .card .list-item")
        expect(rows).to_have_count(4)
        w2 = rows.filter(has_text="W-2 · Acme Corp")
        expect(w2.get_by_role("link", name="Open")).to_have_attribute(
            "href", f"/ui/api/linked/{link}/files/{KROGER}"
        )
        expect(rows.filter(has_text="1099-INT")).to_contain_text("not arrived")
        expect(rows.filter(has_text="1098 · Fifth Third")).to_contain_text("stays home")
        none = rows.filter(has_text="1099-DIV")
        expect(none).to_contain_text("no file")
        expect(none.locator("a, .small.dim[title]")).to_have_count(0)
    finally:
        page.unroute_all(behavior="ignoreErrors")
    assert page.problems == []


def test_a_gift_plans_linked_reader_is_named_with_what_the_plan_includes(page):
    """S7.8.5, S12.2.8: a plan's page lists its linked readers by name and server, and shows
    what it sends them, read only: its receipts, not its other documents (the seed's)."""
    plans = api_items(page, "/ui/api/gift-plans")
    plan = next(p for p in plans if p["readers"])
    visit(page, f"/ui/gifts/plans/{plan['id']}")
    readers = page.locator('main .card:has(h3:text-is("Linked Readers"))')
    expect(readers).to_contain_text("Candace Doe · doe-parents")
    receipts = readers.get_by_role("switch", name="Include receipts")
    expect(receipts).to_have_attribute("aria-checked", "true")
    documents = readers.get_by_role("switch", name="Include documents")
    expect(documents).to_have_attribute("aria-checked", "false")
    assert page.problems == []


def test_a_person_shared_on_their_own_shows_their_birth_date_or_who_shared_them(page, link):
    """S10.3, S12.10: Gifts lists the people shared on their own, each under their name with
    the birth date shared, else who shared them. The copy's answers are changed in the page."""
    people = {"Persn_x": ("Ada Doe", {"birthDate": "1950-03-14"}), "Persn_y": ("Bo Doe", {})}

    def items(route):
        got = pass_on(route)
        body = got.json()
        row = body["items"][0]
        body["items"] += [
            {**row, "id": i, "kind": "person", "name": n, "row": r, "ownerName": "Candace Doe"}
            for i, (n, r) in people.items()
        ]
        route.fulfill(response=got, json=body)

    def none(route):
        route.fulfill(status=200, json={"items": [], "total": 0, "offset": 0, "limit": 500})

    opened(page, link)
    page.route(re.compile(rf"/ui/api/linked/{link}/items(\?|$)"), items)
    page.route(re.compile(r"/doc\?path=%2Fpersons%2FPersn_[xy]%2Frelations"), none)
    try:
        visit(page, f"/ui/linked/{link}/gifts")
        card = page.locator(".content .card", has=page.locator("h3", has_text="People Shared"))
        expect(card.locator(".list-item", has_text="Ada Doe")).to_contain_text("born Mar 14, 1950")
        expect(card.locator(".list-item", has_text="Bo Doe")).to_contain_text(
            "shared by Candace Doe"
        )
    finally:
        page.unroute_all(behavior="ignoreErrors")
    assert page.problems == []


def test_a_giving_plan_shared_shows_its_years_giving_and_donations(page, link):
    """S12.10, S7.9.3: a giving plan shared shows what was given in its year against the
    target, and that year's donations. The copy's answers are changed in the page."""
    year = 2026
    giving = {"year": year, "given": "250.00", "target": "1000.00", "pledged": "0.00"}
    donation = {"id": "Dnatn_y", "date": f"{year}-05-01", "name": "Food Bank", "amount": "250.00"}
    donations = {"items": [donation], "total": 1, "offset": 0, "limit": 500}

    def items(route):
        got = pass_on(route)
        body = got.json()
        row = body["items"][0]
        body["items"] += [{**row, "id": "GvPln_y", "kind": "giving-plan", "name": "Giving",
                           "row": {"year": year}}]  # fmt: skip
        route.fulfill(response=got, json=body)

    opened(page, link)
    page.route(re.compile(rf"/ui/api/linked/{link}/items(\?|$)"), items)
    page.route(re.compile(r"/doc\?path=%2Fgiving%2Fdonations"),
               lambda route: route.fulfill(json=donations))  # fmt: skip
    page.route(
        re.compile(r"/doc\?path=%2Fgiving(%3F|&|$)"), lambda route: route.fulfill(json=giving)
    )
    try:
        visit(page, f"/ui/linked/{link}/giving")
        given = msg.text("label.given-in", {"year": year})
        expect(page.locator(".content .card.kpi .label", has_text=given)).to_have_count(1)
        heading = msg.text("title.donations-in", {"year": year})
        expect(page.locator(".content h3", has_text=heading)).to_have_count(1)
    finally:
        page.unroute_all(behavior="ignoreErrors")
    assert page.problems == []


def test_a_document_on_a_gift_or_a_donation_names_it_and_none_at_all_says_so(page, link):
    """S12.10, S11.5.1: a document that came with a gift plan names the gift of the plan it is
    on, one with a giving plan the donation; with no document at all the screen says none
    came. The copy's answers are changed in the page."""
    plans = {"GfPln_x": ("gift-plan", "Lisa's birthday"), "GvPln_x": ("giving-plan", "Giving")}
    on = {"GfPln_x": ("giftId", "Gift_x", "Toy Barn"), "GvPln_x": ("donationId", "Dnatn_x",
                                                                  "Food Bank")}  # fmt: skip
    files: dict = {"empty": False}

    def items(route):
        got = pass_on(route)
        body = got.json()
        row = body["items"][0]
        body["items"] += [{**row, "id": i, "kind": k, "name": n} for i, (k, n) in plans.items()]
        route.fulfill(response=got, json=body)

    def listed(route):
        got = pass_on(route)
        body = got.json()
        if files["empty"]:
            body["items"] = []
        else:
            body["items"] += [
                {"id": f"Docmt_{key}", "itemId": i, "contentType": "image/png", "length": 1,
                 "thumbnail": None, "arrived": False,
                 "meta": {"kind": "receipt", "payee": payee, key: record}}
                for i, (key, record, payee) in on.items()
            ]  # fmt: skip
        route.fulfill(response=got, json=body)

    opened(page, link)
    page.route(re.compile(rf"/ui/api/linked/{link}/items(\?|$)"), items)
    page.route(re.compile(rf"/ui/api/linked/{link}/files(\?|$)"), listed)
    try:
        visit(page, f"/ui/linked/{link}/documents")
        receipts = page.locator(".content .card", has=page.locator("h3", has_text="Receipt"))
        expect(receipts.locator(".list-item", has_text="Toy Barn")).to_contain_text(
            "a gift of Lisa's birthday"
        )
        expect(receipts.locator(".list-item", has_text="Food Bank")).to_contain_text(
            "a donation of Giving"
        )
        files["empty"] = True
        visit(page, f"/ui/linked/{link}/documents")
        expect(page.locator(".content")).to_contain_text(
            "No documents came with what is shared with you"
        )
    finally:
        page.unroute_all(behavior="ignoreErrors")
    assert page.problems == []


def test_a_persons_document_is_about_them_in_the_window_and_on_their_page(page, link):
    """S11.5.1.2: a document shared on its own that is about users of its server is named
    *about* them, in a list, on the window's Documents screen, and listed, read only, on the
    page of each person they are here, opening its file, one not arrived by what came with it;
    a locked copy's card says where to open it, and one that shares nothing about them says
    so. The answers are changed in the page."""
    candace = next(p for p in api_items(page, "/ui/api/persons") if p["name"] == "Candace Doe")
    doc = "Docmt_aboutcandace"

    def items(route):
        got = pass_on(route)
        body = got.json()
        row = body["items"][0]
        body["items"].append({**row, "id": doc, "kind": "document", "name": "passport.png"})
        route.fulfill(response=got, json=body)

    def listed(route):
        got = pass_on(route)
        body = got.json()
        body["items"].append({"id": doc, "itemId": doc, "contentType": "image/png", "length": 1,
                              "thumbnail": None,
                              "about": [{"name": "Candace Doe", "personId": candace["id"]},
                                        {"name": "Bill Doe", "personId": "Persn_bill"}],
                              "meta": {"kind": "certificate", "payee": "Passport"}})  # fmt: skip
        route.fulfill(response=got, json=body)

    card = {"linkId": link, "serverName": "doe-parents", "locked": False,
            "files": [{"id": doc, "itemId": doc, "contentType": "image/png", "length": 1,
                       "thumbnail": None,
                       "about": [{"name": "Candace Doe", "personId": candace["id"]}],
                       "meta": {"kind": "certificate", "payee": "Passport",
                                "date": "2026-05-14"}},
                      {"id": "Docmt_later", "itemId": "Docmt_later", "contentType": "image/png",
                       "length": 1, "thumbnail": None, "arrived": False,
                       "about": [{"name": "Candace Doe", "personId": candace["id"]}],
                       "meta": {"kind": "certificate", "date": "2026-01-03"}}]}  # fmt: skip
    answer = {"cards": [card]}

    def theirs(route):
        route.fulfill(status=200, json={"items": answer["cards"], "total": len(answer["cards"]),
                                        "offset": 0, "limit": 500})  # fmt: skip

    opened(page, link)
    page.route(re.compile(rf"/ui/api/linked/{link}/items(\?|$)"), items)
    page.route(re.compile(rf"/ui/api/linked/{link}/files(\?|$)"), listed)
    page.route(re.compile(rf"/ui/api/persons/{candace['id']}/linked-documents(\?|$)"), theirs)
    try:
        visit(page, f"/ui/linked/{link}/documents")
        certificates = page.locator(
            ".content .card", has=page.locator("h3", has_text="Certificate")
        )
        expect(certificates.locator(".list-item", has_text="Passport")).to_contain_text(
            "about Candace Doe and Bill Doe"
        )
        visit(page, f"/ui/gifts/people/{candace['id']}")
        linked = page.locator('main .card:has(h3:has-text("Documents on doe-parents"))')
        row = linked.locator("a.list-item", has_text="Passport")
        expect(row).to_contain_text("Certificate · May 14, 2026")
        assert row.get_attribute("href") == f"/ui/api/linked/{link}/files/{doc}"
        later = linked.locator(".list-item", has_text="not arrived")
        expect(later).to_contain_text("Certificate · Jan 3, 2026")
        assert later.evaluate("e => e.tagName") == "DIV"
        answer["cards"] = [{**card, "files": []}]
        visit(page, f"/ui/gifts/people/{candace['id']}")
        expect(linked).to_contain_text("Nothing shared about them")
        answer["cards"] = [{**card, "locked": True, "files": []}]
        visit(page, f"/ui/gifts/people/{candace['id']}")
        expect(linked).to_contain_text("Locked: open doe-parents to enter its access key")
        assert linked.get_by_role("link", name="open doe-parents").get_attribute("href") == (
            f"/ui/linked/{link}"
        )
    finally:
        page.unroute_all(behavior="ignoreErrors")
    assert page.problems == []

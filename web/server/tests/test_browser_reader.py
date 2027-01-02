"""What one who can only read sees (requirements S12.19.1), driven in headless Chromium: an
action not open to them is shown off, its reason its tooltip, and pressing it does nothing;
never hidden. A user is invited for the test, joins through the invitation's written email,
and is given the household's checking account to read."""

import re

import httpx
import pytest
from browser import (
    CHECKING_TXNS,
    PASSWORD,
    RESET_RETRIES,
    SAVED_TOAST,
    choices,
    client,
    drawn_row,
    expect_choice,
    grid_cell,
    grid_named,
    grid_rows,
    made,
    months_back,
    open_page,
    pass_on,
    picked,
    press_in_dialog,
    row_by_id,
    shown,
    signed_in,
    wait,
)
from edits import change, make, plan529, remove, saved, share
from playwright.sync_api import expect

from moolakata import words as msg
from moolakata.dev.waits import eventually, idle

# One after another on one worker: the reader and what it is given are undone after them, so
# the household the other browser tests share is as it was.
pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("reader")]

READER_PW = "a long reader passphrase"
# Lists of the household every test adds to: a row is scrolled to before it is used (`drawn_row`).
BROKERAGE_TXNS = '[role=grid][aria-label="Transactions of Brokerage"]'
GIFTS = '[role=grid][aria-label="Gifts"]'
ORGANIZATIONS = '[role=grid][aria-label="Organizations"]'
CATEGORIES = "[role=grid][aria-label=Categories]"
TAX_DOCUMENTS = '[role=grid][aria-label="Documents received and expected"]'
GROUPS = '[role=grid][aria-label="Groups"]'


@pytest.fixture(scope="module")
def reader(household):
    """A user who reads the household's checking account, signed in by their own password."""
    h = household
    # Reading a written email asks for the password again (S13.7.2): a fresh sign-in.
    r = h.c.post("/ui/api/session", json={"login": "admin", "password": PASSWORD})
    assert r.status_code == 200, r.text
    user = made(make(h.c, "User", displayName="Rita Reader", username="rita",
                     email="rita@home.lan", sex="female"))  # fmt: skip
    written = [m for m in h.c.get("/ui/api/settings/email").json()["outbox"]
               if m["state"] == "kept"]  # fmt: skip
    [mail] = [m for m in written if "rita@home.lan" in m["recipient"]]
    text = h.c.get(f"/ui/api/settings/email/outbox/{mail['id']}").json()["text"]
    token = re.search(r"https?://\S+#(\S+)", text).group(1)
    with httpx.Client(base_url=h.base, verify=False, headers={"Origin": h.base}) as anon:
        r = anon.post("/ui/api/invitations/accept", json={"token": token, "password": READER_PW})
        assert r.status_code == 200, r.text
    rita = {user["id"]: "read"}
    plan = h.c.get("/ui/api/giving", params={"year": int(months_back(0)[:4])}).json()["plan"]
    given = [("account", h.checking["id"]), ("account", h.extra["homes"]["id"]),
             ("budget", h.budget["id"]), ("giving-plan", plan["id"]),
             ("projection", h.extra["retire"]["id"]),
             ("tax-book", h.extra["book"]["id"]),
             ("account", h.extra["brokerage"]["id"])]  # fmt: skip
    # And a 529 of its own, for its contributions and expenses.
    a529 = made(make(h.c, "Acct", name="Reader's 529", type="529", institution="my529"))
    lisa = h.c.get(f"/ui/api/persons/{h.extra['lisa']['personId']}").json()
    saved(plan529(h.c, a529["id"], planState="Utah", planName="my529", beneficiaryId=lisa["id"],
                  openedOn="2018-05-02", stateDeduction="2410"))  # fmt: skip
    made(make(h.c, "Txn", accountId=a529["id"], date=f"{months_back(1)}-05", kind="deposit",
              amount="2500"))  # fmt: skip
    given.append(("account", a529["id"]))
    for kind, item in given:
        made(share(h.c, kind, item, users=rita))
    # A budget the reader may change, counting the account it only reads: its leave-outs are
    # the reader's own (S12.19.5).
    theirs = made(make(h.c, "Bdgt", name="Rita's spending", accountIds=[h.checking["id"]]))
    made(share(h.c, "budget", theirs["id"], users={user["id"]: "write"}))
    user["a529"] = a529
    yield user
    made(remove(h.c, "Bdgt", h.c.get(f"/ui/api/budgets/{theirs['id']}").json(), confirm=True))
    # Undone: nothing shared with the reader any more, and the 529 gone.
    for kind, item in given:
        made(share(h.c, kind, item, users={user["id"]: "none"}))
    made(remove(h.c, "Acct", h.c.get(f"/ui/api/accounts/{a529['id']}").json(), confirm=True))


def signed_in_as_reader(browser, h, path: str, ready: str):
    page, problems = open_page(browser, h.base + "/ui/")
    r = page.request.post(h.base + "/ui/api/session",
                          data={"login": "rita", "password": READER_PW},
                          headers={"Origin": h.base}, max_retries=RESET_RETRIES)  # fmt: skip
    assert r.ok, r.text()
    page.goto(h.base + path)
    wait(page, ready, problems)
    return page, problems


def test_actions_not_open_to_a_reader_are_shown_off_with_why(browser, household, reader):
    h = household
    page, problems = signed_in_as_reader(
        browser,
        h,
        f"/ui/accounts/{h.checking['id']}/transactions",
        ":is(table tbody tr, .grid-item > .grid-row:not(.loading))",
    )
    for name in ("Import", "Add"):
        b = page.get_by_role("button", name=name, exact=True)
        assert b.get_attribute("aria-disabled") == "true", name
        assert b.get_attribute("data-tip") == "Shared with you to read", name
        assert b.get_attribute("aria-description") == "Shared with you to read", name
    # Pressed, it opens nothing; reached by Tab, it shows its reason.
    page.get_by_role("button", name="Add", exact=True).click(force=True)
    idle(0.2, page=page, why="it opens nothing: time for a dialog to open")
    assert page.locator(".dialog").count() == 0
    page.get_by_role("button", name="Add", exact=True).focus()
    wait(page, '.tooltip:has-text("Shared with you to read")', problems)
    # On Accounts, the account it can only read: Share is shown, off, saying whose it is.
    page.goto(h.base + "/ui/accounts")
    share_btn = page.get_by_role("button", name="Share Checking")
    wait(page, "[role=grid]", problems)
    assert share_btn.get_attribute("aria-disabled") == "true"
    assert share_btn.get_attribute("data-tip") == "Only its owner shares it"
    assert problems == []
    page.close()


def test_what_a_transaction_holds_beyond_its_row_is_said_in_the_tables_words(
    browser, household, reader
):
    """S12.19.5: the line of what a transaction holds beyond its row says what is paid back and
    by whom, a contribution's year, a trade's fees and its basis, each in the table's words,
    amounts drawn as amounts. The transaction's answer is changed in the page."""
    h = household
    bill = h.extra["bill"]["id"]
    more = {"kind": "deposit", "reimbursable": "40.00", "owedBy": "Pat",
            "contributionYear": 2026, "fees": "1.50", "costBasis": "90.00"}  # fmt: skip

    def txn(route):
        got = pass_on(route)
        route.fulfill(response=got, json={**got.json(), **more})

    page, problems = signed_in_as_reader(
        browser, h, f"/ui/accounts/{h.checking['id']}/transactions", CHECKING_TXNS
    )
    page.route(re.compile(rf"/ui/api/transactions/{bill}(\?|$)"), txn)
    try:
        row_by_id(page, CHECKING_TXNS, bill).locator(".row-tool").click()
        wait(page, ".dialog [role=switch]", problems)
        beyond = page.locator(".dialog .body p.small").first
        for code, values in (
            ("label.to-be-paid-back", {"amount": "40.00", "owed": "yes", "by": "Pat"}),
            ("label.contribution-for", {"year": 2026}),
            ("label.fees-of", {"fees": "1.50"}),
            ("label.cost-basis-of", {"basis": "90.00"}),
        ):
            expect(beyond).to_contain_text(msg.text(code, values))
        page.locator('.dialog footer button:has-text("Close")').click()
        wait(page, ".dialog", problems, state="detached")
    finally:
        page.unroute_all(behavior="ignoreErrors")
    assert problems == []
    page.close()


def test_a_reader_with_a_budget_of_their_own_leaves_a_transaction_out_of_it(
    browser, household, reader
):
    """S12.19.5: on an account the reader only reads, counted in a budget they may change,
    the tool is a pencil for what is theirs: the dialog names the transaction once, then its
    budgets, theirs to leave it out of, the others off saying why; nothing the row shows."""
    h = household
    page, problems = signed_in_as_reader(
        browser,
        h,
        f"/ui/accounts/{h.checking['id']}/transactions",
        CHECKING_TXNS,
    )
    # The hotel bill, split in two: what it holds beyond its row is one line.
    tool = row_by_id(page, CHECKING_TXNS, h.extra["bill"]["id"]).locator(".row-tool")
    assert tool.get_attribute("aria-label") == "Leave Grand Hotel out of your budgets…"
    tool.click()
    wait(page, ".dialog [role=switch]", problems)
    dialog = page.locator(".dialog")
    beyond = dialog.locator(".body p.small").first.inner_text()
    said, parts = beyond.split(" · split: ")
    assert said == "Money out", beyond
    assert sorted(re.split(r", | and ", parts)) == ["Travel −$100.00", "Travel −$200.00"], beyond
    assert re.fullmatch(r".+ · [A-Z][a-z]{2} \d{1,2}, \d{4} · −?\$[\d,]+\.\d\d",
                        page.locator("#dialog-title").inner_text())  # fmt: skip
    assert dialog.locator(".in.read, input:not([type=file]), select, textarea").count() == 0
    theirs = dialog.get_by_role("switch", name="Leave out of Rita's spending")
    household_ = dialog.get_by_role("switch", name="Leave out of Household")
    assert theirs.get_attribute("aria-disabled") is None
    assert household_.get_attribute("aria-disabled") == "true"
    assert household_.get_attribute("data-tip") == READ
    save = dialog.locator("footer button.primary")
    assert save.is_disabled()
    theirs.click()
    assert save.is_enabled()
    theirs.click()
    assert save.is_disabled()
    dialog.locator('footer button:has-text("Close")').click()
    wait(page, ".dialog", problems, state="detached")
    assert problems == []
    page.close()


def test_a_reader_views_a_transaction_without_what_its_row_shows(browser, household, reader):
    """S12.18.6, S12.19.5: shares moved in, on an account read only: the eye opens it read,
    leaving out what the row shows and what is blank; its own actions off, saying why."""
    h = household
    page, problems = signed_in_as_reader(
        browser,
        h,
        f"/ui/accounts/{h.extra['brokerage']['id']}/transactions",
        BROKERAGE_TXNS,
    )
    tool = row_by_id(page, BROKERAGE_TXNS, h.extra["moved"]["id"]).locator(".row-tool")
    assert tool.get_attribute("aria-label") == "View transfer-in VTI…"
    tool.click()
    wait(page, ".dialog #f-kind", problems)
    dialog = page.locator(".dialog")
    assert page.locator("#dialog-title").inner_text() == "Transaction"
    for name in ("Delete", "Save", "Add Lot", "Attach…"):
        off(dialog, name)
    # Read, every field is its read persona: no control to type in or choose from.
    body = dialog.locator(".body")
    assert body.locator("input:not([type=file]), select, textarea").count() == 0
    # What its row shows is left out; a blank field isn't shown.
    for gone in ("#f-date", "#f-symbol", "#f-quantity", "#f-amount", "#f-account"):
        assert body.locator(gone).count() == 0, gone
    assert not body.locator("#f-memo").is_visible()
    kind = body.locator("#f-kind")
    assert kind.get_attribute("role") == "textbox"
    assert kind.get_attribute("aria-readonly") == "true"
    assert kind.get_attribute("aria-labelledby") == "lbl-f-kind"
    assert kind.inner_text() != "—"
    # Tab reaches a read value, and the help pane follows it.
    kind.focus()
    assert page.evaluate("document.activeElement.id") == "f-kind"
    dialog.locator('footer button:has-text("Close")').click()
    wait(page, ".dialog", problems, state="detached")
    assert problems == []
    page.close()


def test_a_readers_reconcile_tab_shows_its_checks_off(browser, household, reader):
    h = household
    page, problems = signed_in_as_reader(
        browser, h, f"/ui/accounts/{h.checking['id']}/reconcile", "h3:has-text('Balance Checks')"
    )
    for name in ("Type Today's Balance", "Tick Off against Statement"):
        b = page.get_by_role("button", name=name, exact=True).first
        assert b.get_attribute("aria-disabled") == "true", name
        assert b.get_attribute("data-tip") == "Shared with you to read", name
    assert problems == []
    page.close()


READ = "Shared with you to read"


def off(scope, name: str, why: str = READ) -> None:
    """The action is shown, off, its reason its tooltip (S12.19.1)."""
    b = scope.get_by_role("button", name=name, exact=True).first
    assert b.get_attribute("aria-disabled") == "true", name
    assert b.get_attribute("data-tip") == why, (name, b.get_attribute("data-tip"))


def read_only(dialog) -> None:
    """Every field of the dialog is its read persona (S12.18.6): nothing to type or choose."""
    assert dialog.locator("input:not([type=file]), select, textarea, .chip").count() == 0
    assert dialog.locator(".in.read").count() >= 3


def test_a_readers_item_shows_its_changes_off(browser, household, reader):
    h = household
    page, problems = signed_in_as_reader(
        browser, h, f"/ui/accounts/{h.extra['homes']['id']}/items", "text=1428 Elm St"
    )
    off(page, "Add Item")
    page.click('button[aria-label="View 1428 Elm St…"]')
    wait(page, ".dialog", problems)
    dialog = page.locator(".dialog")
    off(dialog, "Save")
    read_only(dialog)
    # Its row shows its name; the address isn't on the row; a blank condition isn't shown.
    assert dialog.locator("#f-name").count() == 0
    assert dialog.locator("#f-address").inner_text() == "1428 Elm St"
    assert not dialog.locator("#f-condition").is_visible()
    # Its residence periods are listed, never added to, by a reader (S1.10.4).
    assert dialog.locator('[data-help="residence-periods"]').is_visible()
    off(dialog, "Add Period")
    assert dialog.locator(".chips button").count() == 0
    # Its photos and documents follow its fields (S1.10.6), never added to by a reader.
    off(dialog, "Add")
    # What else belongs to it is on its Valuation tab, its changes off there too.
    dialog.locator('[role=tab]:has-text("Valuation")').click()
    for name in ("Add Valuation", "Add Improvement", "Record Sale…"):
        off(dialog, name)
    off(dialog, "Remove Kitchen remodel")
    assert problems == []
    page.close()


def test_a_received_gifts_other_receiver_reads_it_but_its_thank_you(browser, household, reader):
    """S7.8.3, S12.18: a gift the admin received with the reader, recorded by the admin: the
    reader's dialog reads, its own actions off saying why, its thank-you a live switch."""
    h = household
    tom = made(make(h.c, "Persn", name="Tom Giver", sex="male"))
    me = h.c.get("/ui/api/session").json()["user"]["id"]
    basket = made(make(h.c, "Gift", description="Fruit basket", people=[tom["id"]],
                       status="received", occasion="birthday",
                       occasionYear=int(months_back(0)[:4]),
                       receivers=[me, reader["id"]]))  # fmt: skip
    page, problems = signed_in_as_reader(browser, h, "/ui/gifts/gifts", GIFTS)
    row_by_id(page, GIFTS, basket["id"]).locator(".row-tool").click()
    wait(page, ".dialog #f-thank-you-sent", problems)
    dialog = page.locator(".dialog")
    why = "Only Admin, who recorded it, changes it."
    off(dialog, "Delete", why)
    assert dialog.locator("#f-year").get_attribute("aria-readonly") == "true"
    thanks = dialog.locator("#f-thank-you-sent")
    assert thanks.get_attribute("aria-readonly") is None
    thanks.click()
    dialog.locator("footer button.primary").click()
    wait(page, ".dialog", problems, state="detached")
    [g] = [x for x in h.c.get("/ui/api/gifts").json()["items"]
           if x["description"] == "Fruit basket"]  # fmt: skip
    assert g["thankYou"] is True
    assert problems == []
    page.close()


def test_a_readers_529_shows_its_contribution_and_expense_off(browser, household, reader):
    h = household
    a = reader["a529"]
    page, problems = signed_in_as_reader(
        browser, h, f"/ui/accounts/{a['id']}/contributions", "text=Add contribution"
    )
    off(page, "Add Contribution")
    # Who each came from reads as a value; its cell never opens to change it (S12.18.6).
    row = grid_rows(grid_named(page, "Contributions")).first
    expect(grid_cell(row, 1)).to_contain_text("Admin")
    grid_cell(row, 1).dblclick()
    expect(grid_cell(row, 1)).to_have_attribute("aria-readonly", "true")
    assert page.locator('[role=grid] .picker, [aria-label^="Who the"]').count() == 0
    page.goto(h.base + f"/ui/accounts/{a['id']}/withdrawals")
    wait(page, "text=Add qualified expense", problems)
    off(page, "Add Qualified Expense")
    assert problems == []
    page.close()


def test_a_readers_budget_shows_its_changes_off(browser, household, reader):
    h = household
    page, problems = signed_in_as_reader(
        browser, h, f"/ui/budgets/{h.budget['id']}/month", "text=Edit plan"
    )
    off(page, "Share", "Only its owner shares it")
    for name in ("Settings", "Estimate from History…", "Edit Plan"):
        off(page, name)
    page.goto(h.base + f"/ui/budgets/{h.budget['id']}/review")
    wait(page, "#f-month-reviewed", problems)
    page.wait_for_selector("button:has-text('Mark Reviewed'), button:has-text('Review Again')")
    b = page.locator("button:has-text('Mark Reviewed'), button:has-text('Review Again')").first
    assert b.get_attribute("aria-disabled") == "true"
    assert b.get_attribute("data-tip") == READ
    assert problems == []
    page.close()


def test_a_readers_giving_plan_shows_its_changes_off(browser, household, reader):
    h = household
    # Her own giving comes first; the plan shared with her is chosen beside the year (S7.9.1).
    page, problems = signed_in_as_reader(browser, h, "/ui/giving", "text=Set Target")
    page.click('.chips[aria-label="Plan"] button:not(:has-text("Mine"))')
    wait(page, "text=shared by", problems)
    off(page, "Edit")
    off(page, "Add Donation")
    page.goto(h.base + "/ui/giving/organizations")
    wait(page, '.chips[aria-label="Plan"]', problems)
    page.click('.chips[aria-label="Plan"] button:not(:has-text("Mine"))')
    wait(page, "[role=grid]", problems)
    off(page, "Add Organization")
    assert problems == []
    page.close()


def test_a_gift_plan_for_someone_she_cant_see_names_them_and_is_hers_to_change(
    browser, household, reader
):
    """R3.14: the admin makes Ann, whom the reader's plan is for, private: the reader's plan
    stays on Plans with Ann's name, its dialog naming Ann, and its budget hers to change."""
    h = household
    ann = made(make(h.c, "Persn", name="Bea Roe", sex="female", birthDate="2000-04-02"))
    with client(h.base) as rita:
        made(rita.post("/ui/api/session", json={"login": "rita", "password": READER_PW}))
        plan = made(make(rita, "GfPln", receivers=[ann["id"]], budget="40"))
        saved(change(h.c, "Persn", h.c.get(f"/ui/api/persons/{ann['id']}").json(), private=True))
        page, problems = signed_in_as_reader(browser, h, "/ui/gifts/plans", "text=Bea Roe")
        page.click('button[aria-label="Edit Bea Roe\'s birthday…"]')
        wait(page, ".dialog #f-budget", problems)
        dialog = page.locator(".dialog")
        assert dialog.locator('.tag[aria-label="Bea Roe"]').count() == 1
        page.fill("#f-budget", "75")
        page.click(".dialog footer button.primary")
        wait(page, ".dialog", problems, state="detached")
        assert float(rita.get(f"/ui/api/gift-plans/{plan['id']}").json()["budget"]) == 75
        assert problems == []
        page.close()
        made(remove(rita, "GfPln", rita.get(f"/ui/api/gift-plans/{plan['id']}").json()))
    made(remove(h.c, "Persn", h.c.get(f"/ui/api/persons/{ann['id']}").json(), confirm=True))


def test_a_gift_names_someone_she_cant_see_and_is_hers_to_change(browser, household, reader):
    """R3.14, S7.8.1: the admin makes Max, one of the people of the reader's gift, private, and
    no plan of hers is for him: the gift's dialog names him, and a change to it saves keeping
    him."""
    h = household
    ann = made(make(h.c, "Persn", name="Ann Roe", sex="female"))
    max_ = made(make(h.c, "Persn", name="Max Smith", sex="male"))
    with client(h.base) as rita:
        made(rita.post("/ui/api/session", json={"login": "rita", "password": READER_PW}))
        made(make(rita, "GfPln", receivers=[ann["id"]]))
        game = made(make(rita, "Gift", description="Board game", people=[ann["id"], max_["id"]]))
        saved(change(h.c, "Persn", h.c.get(f"/ui/api/persons/{max_['id']}").json(), private=True))
        page, problems = signed_in_as_reader(browser, h, "/ui/gifts/gifts", GIFTS)
        row_by_id(page, GIFTS, game["id"]).locator(".row-tool").click()
        wait(page, '.dialog .tag[aria-label="Max Smith"]', problems)
        page.fill("#f-description", "Chess set")
        page.click(".dialog footer button.primary")
        wait(page, ".dialog", problems, state="detached")
        [g] = [
            x for x in rita.get("/ui/api/gifts").json()["items"] if x["description"] == "Chess set"
        ]
        assert sorted(p["name"] for p in g["people"]) == ["Ann Roe", "Max Smith"]
        assert problems == []
        page.close()
        made(remove(rita, "Gift", g))
    # Undone: deleting them deletes Ann's plan.
    for p in (ann, max_):
        made(remove(h.c, "Persn", h.c.get(f"/ui/api/persons/{p['id']}").json(), confirm=True))


def test_her_529_names_its_beneficiary_she_cant_see(browser, household, reader):
    """R3.14: the admin makes Max, the beneficiary of the reader's own 529, private: its
    Overview and its Settings' Beneficiary name Max, and no more of him, and so does who his
    contribution was from; its plan is still hers to change."""
    h = household
    max_ = made(make(h.c, "Persn", name="Milo Smith", sex="male", birthDate="2015-01-01"))
    with client(h.base) as rita:
        made(rita.post("/ui/api/session", json={"login": "rita", "password": READER_PW}))
        a = made(make(rita, "Acct", name="Max's 529", type="529", institution="my529"))
        saved(plan529(rita, a["id"], planName="my529", beneficiaryId=max_["id"]))
        made(make(rita, "Cntrb", accountId=a["id"], date="2025-06-01", amount="300",
                  contributor=f"person:{max_['id']}"))  # fmt: skip
        saved(change(h.c, "Persn", h.c.get(f"/ui/api/persons/{max_['id']}").json(), private=True))
        path = f"/ui/accounts/{a['id']}"
        page, problems = signed_in_as_reader(browser, h, path, "text=Milo Smith")
        assert page.locator("text=born Jan 1, 2015").count() == 0
        page.goto(f"{h.base}{path}/contributions")
        # From shows its name at rest; changed in its cell, its picker still names him (R3.14).
        row = grid_rows(grid_named(page, "Contributions")).first
        expect(grid_cell(row, 1)).to_contain_text("Milo Smith")
        grid_cell(row, 1).dblclick()
        who = '[aria-label="Who the Jun 1, 2025 contribution was from"]'
        expect_choice(page, who, "Milo Smith")
        assert shown(page, who) == "Milo Smith"
        page.keyboard.press("Escape")
        page.goto(f"{h.base}{path}/settings")
        expect_choice(page, "#f-beneficiary", "Milo Smith")
        assert picked(page, "#f-beneficiary") == max_["id"]
        # Her plan is hers to change, keeping Max (S1.8.1).
        page.fill("#f-plan-name", "my529 Plus")
        page.click("form.draft-form button.primary")
        wait(page, SAVED_TOAST, problems)
        plan = rita.get(f"/ui/api/accounts/{a['id']}/plan529").json()
        assert (plan["planName"], plan["beneficiaryId"]) == ("my529 Plus", max_["id"])
        assert problems == []
        page.close()
        made(remove(rita, "Acct", rita.get(f"/ui/api/accounts/{a['id']}").json(), confirm=True))
    made(remove(h.c, "Persn", h.c.get(f"/ui/api/persons/{max_['id']}").json(), confirm=True))


def test_a_category_another_may_delete_shows_delete_off_with_why(browser, household, reader):
    """S12.19.1: a shipped category nothing uses is an admin's to delete; for anyone else its
    Delete is shown off, saying so, never replaced by a line."""
    h = household
    items = h.c.get("/ui/api/categories").json()["items"]
    cat = next(c for c in items if c["shipped"] and not c["inUse"] and not c["serverNamed"])
    page, problems = signed_in_as_reader(browser, h, "/ui/budgets/none/categories", CATEGORIES)
    row_by_id(page, CATEGORIES, cat["id"])
    page.click(f'button[aria-label="Edit {cat["path"]}…"]')
    wait(page, ".dialog #f-name", problems)
    off(page.locator(".dialog"), "Delete", "Only admins delete a shipped category")
    assert "Only admins delete" not in page.locator(".dialog .body").inner_text()
    assert problems == []
    page.close()


def test_a_readers_projection_shows_its_inputs_read_and_run_off(browser, household, reader):
    """S12.18.6: the inputs one may only read are read values; Run is off, saying why."""
    h = household
    page, problems = signed_in_as_reader(
        browser, h, f"/ui/projections/{h.extra['retire']['id']}", "h3:has-text('Inputs')"
    )
    card = page.locator("form.card:has(h3:has-text('Inputs'))")
    off(card, "Run")
    read_only(card)
    assert card.locator("#f-retirement-age").inner_text() == "62"
    # Its contributions are three amounts (S6.1.2), each read; a blank one reads as none.
    assert card.locator("#x-contribution-taxable").inner_text() == "$30,000.00"
    assert card.locator("#x-contribution-deferred").inner_text() == "None"
    # Its other income's taxed share too (S6.5.2).
    assert card.locator("#x-income-taxed-0").inner_text() == "85"
    # The portfolio it is built on isn't shared with the reader: named all the same, never by
    # its id (S10.3.4).
    label = h.c.get(f"/ui/api/projections/{h.extra['retire']['id']}").json()["builtOnLabel"]
    assert label.startswith("Portfolio: ")
    assert card.locator("#f-built-on").inner_text() == label
    assert problems == []
    page.close()


def test_a_writer_shared_none_of_its_accounts_sees_built_on_off_and_changes_the_rest(
    browser, household, reader
):
    """S6.1, S12.19.1, S10.3.4: a writer shared a projection but none of the accounts it is
    built on sees Built on read, by the account's name, saying why, never as the first option;
    what they may change stays theirs to, and a save keeps what it is built on."""
    h = household
    on = {"kind": "accounts", "ids": [h.extra["savings"]["id"]]}
    goal = {"target": 50000, "date": "2030-01-01", "monthly": 0, "fees": 0.1}
    p = made(make(h.c, "Prjct", name="Reader's house", goal="savings", builtOn=on, inputs=goal))
    try:
        made(share(h.c, "projection", p["id"], users={reader["id"]: "write"}))
        page, problems = signed_in_as_reader(
            browser, h, f"/ui/projections/{p['id']}", "h3:has-text('Inputs')"
        )
        card = page.locator("form.card:has(h3:has-text('Inputs'))")
        built = card.locator("#f-built-on")
        assert built.inner_text() == h.extra["savings"]["name"]
        assert built.get_attribute("data-tip").startswith("None of the accounts it is built on")
        page.fill("#f-monthly", "250")
        card.locator("button.primary").click()
        wait(page, '.toast:has-text("Recomputed")', problems)
        after = h.c.get(f"/ui/api/projections/{p['id']}").json()
        assert (after["builtOn"], after["inputs"]["monthly"]) == (on, 250)
        assert problems == []
        page.close()
    finally:
        made(remove(h.c, "Prjct", h.c.get(f"/ui/api/projections/{p['id']}").json(), confirm=True))


def test_a_writer_not_shared_its_portfolio_sees_built_on_off_and_changes_the_rest(
    browser, household, reader
):
    """S6.1, S12.19.1, S10.3.4: a writer shared a projection but not the portfolio it is built
    on sees Built on read, by the portfolio's name, saying why, never as the first option; a
    save of the rest keeps the portfolio, never refused as one they didn't choose."""
    h = household
    port = made(make(h.c, "Portf", name="Reader's nest egg", accountIds=[h.extra["savings"]["id"]]))
    on = {"kind": "portfolio", "id": port["id"]}
    goal = {"target": 50000, "date": "2030-01-01", "monthly": 0, "fees": 0.1}
    p = made(make(h.c, "Prjct", name="Reader's nest", goal="savings", builtOn=on, inputs=goal))
    try:
        made(share(h.c, "projection", p["id"], users={reader["id"]: "write"}))
        page, problems = signed_in_as_reader(
            browser, h, f"/ui/projections/{p['id']}", "h3:has-text('Inputs')"
        )
        card = page.locator("form.card:has(h3:has-text('Inputs'))")
        built = card.locator("#f-built-on")
        assert built.inner_text() == "Portfolio: Reader's nest egg"
        assert built.get_attribute("data-tip").startswith("The portfolio it is built on")
        page.fill("#f-monthly", "250")
        card.locator("button.primary").click()
        wait(page, '.toast:has-text("Recomputed")', problems)
        after = h.c.get(f"/ui/api/projections/{p['id']}").json()
        assert (after["builtOn"], after["inputs"]["monthly"]) == (on, 250)
        assert problems == []
        page.close()
    finally:
        made(remove(h.c, "Prjct", h.c.get(f"/ui/api/projections/{p['id']}").json(), confirm=True))
        made(remove(h.c, "Portf", h.c.get(f"/ui/api/portfolios/{port['id']}").json(), confirm=True))


def test_a_readers_tax_book_opens_what_holds_more_than_its_row(browser, household, reader):
    """S12.19.5: a dependent whose line shows all of them has no tool; a tax document with
    notes, and a filing, open read through the eye, leaving out what their row or card shows."""
    h = household
    page, problems = signed_in_as_reader(browser, h, "/ui/taxes/summary", "text=Lisa Doe")
    assert page.locator('button[aria-label="View Lisa Doe…"]').count() == 0
    page.goto(h.base + "/ui/taxes/documents")
    drawn_row(page, TAX_DOCUMENTS, "W-2").get_by_role("button", name="View W-2").click()
    wait(page, ".dialog #f-notes", problems)
    dialog = page.locator(".dialog")
    assert dialog.locator("#f-notes").inner_text() == "the corrected copy"
    for gone in ("#f-form", "#f-issuer", "#x-direction", "#f-file"):
        assert dialog.locator(gone).count() == 0, gone
    off(dialog, "Remove")
    off(dialog, "Save")
    dialog.locator('footer button:has-text("Close")').click()
    wait(page, ".dialog", problems, state="detached")
    page.goto(h.base + "/ui/taxes/filings")
    tool = page.locator('h3:has-text("1040") .row-tool')
    wait(page, 'h3:has-text("1040") .row-tool', problems)
    assert tool.get_attribute("aria-label").startswith("View ")
    tool.click()
    wait(page, ".dialog #f-confirmation", problems)
    dialog = page.locator(".dialog")
    assert dialog.locator("#f-confirmation").inner_text() == "IRS-123"
    for gone in ("#f-form", "#x-progress", "#f-filed-on"):
        assert dialog.locator(gone).count() == 0, gone
    off(dialog, "Add Payment")
    off(dialog, "Remove the payment")
    assert problems == []
    page.close()


def test_a_helper_with_write_sees_a_books_accounts_off_saying_why(browser, household, reader):
    """S8.14.3: a helper edits filings, never what the book counts: Leave Out and Count It are
    shown off to one with write, saying why, as the server refuses them (`filers-only`)."""
    h = household
    book = h.extra["book"]["id"]
    made(make(h.c, "TxBkA", bookId=book, accountId=h.checking["id"], counted=False))
    made(share(h.c, "tax-book", book, users={reader["id"]: "write"}))
    try:
        page, problems = signed_in_as_reader(
            browser, h, "/ui/taxes/summary", '.list-item button[aria-label="Count It"]'
        )
        why = "Only its owner changes its settings"
        for name in ("Count It", "Leave Out"):
            b = page.locator(f'.list-item button[aria-label="{name}"]').first
            assert b.get_attribute("aria-disabled") == "true", name
            assert b.get_attribute("data-tip") == why, name
        assert problems == []
        page.close()
    finally:
        made(share(h.c, "tax-book", book, users={reader["id"]: "read"}))
        row = h.c.get(f"/ui/api/tax-books/{book}").json()
        [a] = [x for x in row["leftOut"] if x["id"] == h.checking["id"]]
        made(remove(h.c, "TxBkA", {"id": a["rowId"], "version": a["rowVersion"]}))


def test_a_readers_giving_rows_that_show_all_have_no_tool(browser, household, reader):
    """S12.19.5: an organization with nothing more than its row, read, has no tool."""
    h = household
    page, problems = signed_in_as_reader(
        browser, h, "/ui/giving/organizations", '.chips[aria-label="Plan"]'
    )
    page.click('.chips[aria-label="Plan"] button:not(:has-text("Mine"))')
    church = row_by_id(page, ORGANIZATIONS, h.extra["church"]["id"])
    assert church.locator(".row-tool").count() == 0
    assert problems == []
    page.close()


def test_a_writer_of_a_shared_giving_plan_pays_from_its_owners_accounts(browser, household, reader):
    """S7.9.1: Rita writes the household's giving plan: a donation into it offers, From
    account, the owner's accounts she may write, never her own nor one she only reads; into
    her own, her own accounts."""
    h = household
    plan = h.c.get("/ui/api/giving", params={"year": int(months_back(0)[:4])}).json()["plan"]
    theirs = made(make(h.c, "Acct", name="Giving Checking", type="checking", institution="UMB"))
    with client(h.base) as rita:
        r = rita.post("/ui/api/session", json={"login": "rita", "password": READER_PW})
        assert r.status_code == 200, r.text
        hers = made(make(rita, "Acct", name="Rita's Checking", type="checking", institution="UMB"))
        try:
            made(share(h.c, "account", theirs["id"], users={reader["id"]: "write"}))
            made(share(h.c, "giving-plan", plan["id"], users={reader["id"]: "write"}))
            page, problems = signed_in_as_reader(
                browser, h, "/ui/giving/donations", '.chips[aria-label="Plan"]'
            )
            page.click('.chips[aria-label="Plan"] button:not(:has-text("Mine"))')
            wait(page, 'button:has-text("Add Donation"):not([aria-disabled="true"])', problems)
            page.click('button:has-text("Add Donation")')
            expect_choice(page, ".dialog #f-from-account", "Giving Checking")
            assert choices(page, ".dialog #f-from-account") == [
                "Not recorded here",
                "Giving Checking",
            ]
            page.click(".dialog-x")
            wait(page, ".dialog", problems, state="detached")
            page.click('.chips[aria-label="Plan"] button:has-text("Mine")')
            page.click('button:has-text("Add Donation")')
            expect_choice(page, ".dialog #f-from-account", "Rita's Checking")
            assert problems == []
            page.close()
        finally:
            made(share(h.c, "giving-plan", plan["id"], users={reader["id"]: "read"}))
            mine = rita.get(f"/ui/api/accounts/{hers['id']}").json()
            made(remove(rita, "Acct", mine, confirm=True))
            gone = h.c.get(f"/ui/api/accounts/{theirs['id']}").json()
            made(remove(h.c, "Acct", gone, confirm=True))


def test_a_group_and_a_kept_email_open_from_their_tools(browser, household, reader):
    """S12.19.5: Users › Groups and Settings › Email's kept emails open from the pencil and the
    eye (S19.7.3.4)."""
    h = household
    page, problems = signed_in(browser, h, "/ui/users", GROUPS)
    drawn_row(page, GROUPS, "Household").get_by_role("button", name="Edit Household").click()
    wait(page, ".dialog", problems)
    press_in_dialog(page, "Escape")
    wait(page, ".dialog", problems, state="detached")
    page.goto(h.base + "/ui/settings/email")
    outbox = "main .card:has(h3:text-is('Outbox')) .row-tool"
    eye = page.locator(outbox).first
    wait(page, outbox, problems)
    assert eye.get_attribute("aria-label") == "Open…"
    eye.click()
    wait(page, ".dialog", problems)
    assert problems == []
    page.close()


def test_actions_on_an_account_not_shared_with_a_writer_are_off_with_why(
    browser, household, reader
):
    """S7.1.1, S12.19.1, S10.3.4: Rita writes an envelope budget counting a card and a savings
    account neither shared with her. The card's line owed, not backed, is hers to cover, the
    budget naming the card; in Where the money is, the money landed in the savings and moved in
    from the budget's checking, transactions she isn't shared, show Assign and Keep as
    Account's Own off, each saying why."""
    from test_budgets import cats, save_plan
    from test_reserves import reserves_on

    h = household
    day = f"{months_back(0)}-01"
    accounts = [
        made(make(h.c, "Acct", name="Spare Checking", type="checking", institution="UMB")),
        made(make(h.c, "Acct", name="Spare Card", type="credit-card", institution="Chase")),
        made(make(h.c, "Acct", name="Spare Savings", type="savings", institution="Ally")),
    ]
    chk, card, savings = (a["id"] for a in accounts)
    b = made(make(h.c, "Bdgt", name="Spare envelopes", method="envelope",
                  accountIds=[chk, card, savings]))  # fmt: skip
    try:
        reserves_on(h.c, b)
        roof = cats(h.c)["Housing › Maintenance"]
        line = {"categoryId": roof, "amount": "50.00", "target": "900", "heldInId": savings}
        assert save_plan(h.c, b, day, [line]).status_code == 200
        made(make(h.c, "Txn", accountId=card, date=day, amount="-80.00", payee="Hardware"))
        made(make(h.c, "Txn", accountId=savings, date=day, amount="4.00", kind="interest"))
        made(make(h.c, "Txn", accountId=chk, date=day, amount="-100.00", payee="To savings"))
        made(make(h.c, "Txn", accountId=savings, date=day, amount="100.00", kind="deposit"))
        made(share(h.c, "budget", b["id"], users={reader["id"]: "write"}))
        page, problems = signed_in_as_reader(
            browser, h, f"/ui/budgets/{b['id']}/month", "text=owed, not backed"
        )
        cover = page.locator("[data-help=cover-from]")
        assert (
            cover.get_attribute("aria-disabled") is None and cover.get_attribute("data-tip") is None
        )
        page.goto(h.base + f"/ui/budgets/{b['id']}/where")
        wait(page, "text=Unassigned", problems)
        off(page, "Assign…", "Only someone this account is shared with can give what landed in it")
        off(
            page,
            "Keep as Account's Own",
            "Only someone this account is shared with can keep what moved into it as its own",
        )
        assert problems == []
        page.close()
    finally:
        made(remove(h.c, "Bdgt", h.c.get(f"/ui/api/budgets/{b['id']}").json(), confirm=True))
        for a in accounts:
            gone = h.c.get(f"/ui/api/accounts/{a['id']}").json()
            made(remove(h.c, "Acct", gone, confirm=True))


def test_a_reader_sees_a_portfolios_and_a_budgets_account_not_shared_by_its_name_alone(
    browser, household, reader
):
    """S5.1.1, S7.5.3, S10.3.4: Rita reads a portfolio and a budget built on the checking
    account she reads and a card she doesn't: the portfolio's returns name the card, marked
    not shared, with no figures; the budget's Recurring lists the card as one entry of what its
    payments come to a month, by its name, with no payee."""
    h = household
    card = made(make(h.c, "Acct", name="Unshared Visa", type="credit-card", institution="Chase"))
    for n in range(1, 5):
        made(make(h.c, "Txn", accountId=card["id"], date=f"{months_back(n)}-03",
                  amount="-20.00", payee="Streamly"))  # fmt: skip
    p = made(make(h.c, "Portf", name="Read and not", accountIds=[h.checking["id"], card["id"]]))
    b = made(make(h.c, "Bdgt", name="Read card", accountIds=[h.checking["id"], card["id"]]))
    try:
        made(share(h.c, "portfolio", p["id"], users={reader["id"]: "read"}))
        made(share(h.c, "budget", b["id"], users={reader["id"]: "read"}))
        page, problems = signed_in_as_reader(
            browser, h, f"/ui/portfolios/{p['id']}", "text=Returns by Period"
        )
        returns = grid_named(page, "Time-weighted returns by period")
        row = grid_rows(returns).filter(has_text="Unshared Visa")
        expect(row).to_have_count(1)
        pill = row.locator(".pill", has_text="not shared")
        assert pill.get_attribute("data-tip").startswith("Not shared with you")
        assert set(row.locator("[role=gridcell]").all_inner_texts()[1:]) == {"—"}
        page.goto(h.base + f"/ui/budgets/{b['id']}/recurring")
        recurring = grid_named(page, "Recurring")
        entry = grid_rows(recurring).filter(has_text="Unshared Visa")
        expect(entry).to_have_count(1)
        assert "not shared" in entry.inner_text() and "20.00" in entry.inner_text()
        assert "Streamly" not in recurring.inner_text()
        assert problems == []
        page.close()
    finally:
        made(remove(h.c, "Bdgt", h.c.get(f"/ui/api/budgets/{b['id']}").json(), confirm=True))
        made(remove(h.c, "Portf", h.c.get(f"/ui/api/portfolios/{p['id']}").json(), confirm=True))
        made(remove(h.c, "Acct", h.c.get(f"/ui/api/accounts/{card['id']}").json(), confirm=True))


def test_landed_moneys_actions_are_off_for_one_who_reads_the_budget(browser, household, reader):
    """S12.19.1: Rita reads an envelope budget whose savings and checking are shared with her:
    in Where the money is, Assign and Keep as Account's Own are moves she may not make,
    shown off, saying why."""
    from test_budgets import cats, save_plan
    from test_reserves import reserves_on

    h = household
    day = f"{months_back(0)}-01"
    accounts = [
        made(make(h.c, "Acct", name="Read Checking", type="checking", institution="UMB")),
        made(make(h.c, "Acct", name="Read Savings", type="savings", institution="Ally")),
    ]
    chk, savings = (a["id"] for a in accounts)
    b = made(make(h.c, "Bdgt", name="Read envelopes", method="envelope",
                  accountIds=[chk, savings]))  # fmt: skip
    try:
        reserves_on(h.c, b)
        roof = cats(h.c)["Housing › Maintenance"]
        line = {"categoryId": roof, "amount": "50.00", "target": "900", "heldInId": savings}
        assert save_plan(h.c, b, day, [line]).status_code == 200
        made(make(h.c, "Txn", accountId=savings, date=day, amount="4.00", kind="interest"))
        made(make(h.c, "Txn", accountId=chk, date=day, amount="-100.00", payee="To savings"))
        made(make(h.c, "Txn", accountId=savings, date=day, amount="100.00", kind="deposit"))
        for a in (chk, savings):
            made(share(h.c, "account", a, users={reader["id"]: "read"}))
        made(share(h.c, "budget", b["id"], users={reader["id"]: "read"}))
        page, problems = signed_in_as_reader(
            browser, h, f"/ui/budgets/{b['id']}/where", "text=Unassigned"
        )
        off(page, "Assign…")
        off(page, "Keep as Account's Own")
        assert problems == []
        page.close()
    finally:
        made(remove(h.c, "Bdgt", h.c.get(f"/ui/api/budgets/{b['id']}").json(), confirm=True))
        for a in accounts:
            gone = h.c.get(f"/ui/api/accounts/{a['id']}").json()
            made(remove(h.c, "Acct", gone, confirm=True))


def test_a_document_its_owner_deletes_leaves_the_readers_documents_with_no_404(
    browser, household, reader
):
    """S12.6, S9.6: Rita reads the checking account, so its transaction's document shows in her
    Documents; the owner detaches and deletes it in one save, and her open page drops its card
    at once, never asking for its picture once it is gone."""
    from edits import attach
    from test_documents import png

    h = household
    t = made(make(h.c, "Txn", accountId=h.checking["id"], date=f"{months_back(1)}-09",
                  amount="-6.40", payee="Reader's document", kind="withdrawal"))  # fmt: skip
    r = h.c.post(
        "/ui/api/documents",
        files={"file": ("readers.png", png((40, 160, 90)), "application/octet-stream")},
    )
    assert r.status_code in (200, 201), r.text
    rid = r.json()["id"]
    path = f"/ui/api/documents/{rid}"
    try:
        saved(attach(h.c, rid, t["id"]))
        eventually(
            lambda: h.c.get(path).json()["readStatus"] not in ("waiting", "reading"),
            timeout=60,
            what="the uploaded document read",
        )
        page, problems = signed_in_as_reader(browser, h, "/ui/documents", ".gallery .document")
        card = page.locator(f'.gallery [data-id="{rid}"]')
        expect(card).to_have_count(1)
        pictures = []
        page.on("request", lambda q: rid in q.url and "thumbnail" in q.url and pictures.append(q))
        rec = h.c.get(path).json()
        (link,) = rec["links"]
        ops = [
            {"op": "delete", "entity": "DcLnk", "id": link["id"], "version": link["version"]},
            {"op": "delete", "entity": "Docmt", "id": rid, "version": rec["version"]},
        ]
        assert h.c.post("/ui/api/save", json={"ops": ops}).status_code == 200
        expect(card).to_have_count(0)
        assert pictures == [], "its picture asked for once it was gone"
        assert problems == []
        page.close()
    finally:
        if h.c.get(path).status_code == 200:
            for x in h.c.get(path).json()["links"]:
                made(remove(h.c, "DcLnk", x))
            made(remove(h.c, "Docmt", h.c.get(path).json()))
        made(remove(h.c, "Txn", h.c.get(f"/ui/api/transactions/{t['id']}").json(), confirm=True))

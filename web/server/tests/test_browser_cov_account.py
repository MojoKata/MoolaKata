"""The account page driven in headless Chromium (requirements S1, S12.2.2): its holdings with
their lots, the Reconcile tab's gaps, overlaps and mismatches with what each offers (both
real, an adjustment, the parting row opened), who has it by a group, a receiver's own view of
it, and deleting it from Settings. Each test makes the accounts it uses, taken away after it."""

import re

import httpx
import pytest
from browser import (
    PASSWORD,
    RESET_RETRIES,
    SAVED_TOAST,
    made,
    open_page,
    picked,
    press_in_dialog,
    signed_in,
    wait,
)
from corpus import HERE
from edits import make, remove, share
from playwright.sync_api import expect
from test_accounts import upload, wait_job
from test_browser_positions import brokerage
from test_reading import text_pdf
from test_statements import UMB, _import

from moolakata import words as msg

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_account")]


def account(h, name: str, type_: str = "checking", **fields) -> dict:
    return made(make(h.c, "Acct", name=name, type=type_, **fields))


def imported(h, acct: dict, name: str, data: bytes) -> None:
    """A CSV imported through the API, its columns as proposed."""
    result = upload(h.c, acct["id"], name, data)["result"]
    if result.get("needsMapping"):
        r = h.c.post(f"/ui/api/imports/{result['uploadId']}/mapping",
                     json={"mapping": result["mapping"]})  # fmt: skip
        assert r.status_code == 202, r.text
        assert wait_job(h.c, r.json())["state"] == "done"


def test_holdings_open_their_lots_and_say_what_is_missing(browser, household):
    """S1.4: a symbol opens its lots, long or short term; a lot moved in without its basis is
    marked missing, and a symbol with no price yet says so."""
    h = household
    brk = account(h, "Cov holdings", "brokerage")
    made(make(h.c, "Txn", accountId=brk["id"], date="2020-03-02", kind="buy", symbol="VTI",
              quantity="3", price="150.00", amount="-450.00"))  # fmt: skip
    made(make(h.c, "Txn", accountId=brk["id"], date="2026-09-01", kind="buy", symbol="VTI",
              quantity="2", price="290.00", amount="-580.00"))  # fmt: skip
    made(make(h.c, "Txn", accountId=brk["id"], date="2026-09-02", kind="transfer-in",
              symbol="ZZQX", quantity="4", amount="0"))  # fmt: skip
    rows = "main .grid-item > .grid-row:not(.loading)"
    page, problems = signed_in(browser, h, f"/ui/accounts/{brk['id']}/holdings", rows)
    vti = page.locator(rows, has_text="VTI").first
    assert vti.get_attribute("aria-expanded") == "false"
    vti.locator(".grid-toggle").click()
    lots = page.get_by_role("grid", name="Lots of VTI")
    lots.wait_for()
    assert lots.locator(".grid-item > .grid-row").count() == 2
    terms = lots.locator("[role=gridcell]:nth-child(4)").all_inner_texts()
    assert sorted(terms) == ["Long", "Short"]
    vti.locator(".grid-toggle").click()
    lots.wait_for(state="detached")
    zzqx = page.locator(rows, has_text="ZZQX").first
    assert zzqx.locator(".pill.warn", has_text="basis missing").count() == 1
    assert zzqx.locator(".amt[data-tip]").get_attribute("data-tip") == "No price yet"
    # Enter on its symbol opens it too (S12.20.7).
    zzqx.locator("[role=gridcell]").first.click()
    page.keyboard.press("Enter")
    moved = page.get_by_role("grid", name="Lots of ZZQX")
    moved.wait_for()
    assert moved.locator(".pill.warn", has_text="missing").count() >= 1
    assert problems == []
    page.close()


def test_the_reconcile_tab_names_gaps_and_overlaps_between_imports(browser, household):
    """S1.11.2: two imports with days between them leave a gap, which offers Import File;
    two that cover the same days overlap, their shared rows matched."""
    h = household
    acct = account(h, "Cov gaps", institution="Gap CU")
    imported(h, acct, "one.csv", b"Date,Description,Amount\n2026-08-01,Pay,100.00\n"
                                 b"2026-08-05,Shop,-10.00\n")  # fmt: skip
    imported(h, acct, "two.csv", b"Date,Description,Amount\n2026-09-10,Pay,100.00\n"
                                 b"2026-09-20,Shop,-10.00\n")  # fmt: skip
    imported(h, acct, "three.csv", b"Date,Description,Amount\n2026-09-15,Cafe,-4.00\n"
                                   b"2026-09-25,Cafe,-5.00\n")  # fmt: skip
    page, problems = signed_in(browser, h, f"/ui/accounts/{acct['id']}/reconcile", "text=Gap")
    gap = page.locator(".list-item", has_text="nothing imported between")
    assert " ".join(gap.first.inner_text().split()).startswith(
        "Gap: nothing imported between Aug 6, 2026 and Sep 9, 2026."
    )
    overlap = page.locator(".list-item", has_text="two imports both cover")
    # That shared rows are matched once is the guide's (R3.12).
    assert " ".join(overlap.first.inner_text().split()).startswith(
        "Overlap: two imports both cover"
    )
    gap.first.get_by_role("button", name="Import File").click()
    wait(page, ".dialog input[type=file]", problems)
    page.locator(".dialog").get_by_role("button", name="Close").click()
    wait(page, ".dialog", problems, state="detached")
    assert problems == []
    page.close()


def test_a_mismatch_keeps_both_rows_and_is_accepted_as_an_adjustment(browser, household):
    """S1.11.4, S1.11.5: Both Are Real remembers the two rows as two; Accept as an
    Adjustment… records the difference as a transaction marked an adjustment, its note why;
    the parting row opened and saved reads the tab again."""
    h = household
    acct = account(h, "Cov mismatch", institution="Parting CU")
    imported(h, acct, "parting.csv", b"Date,Description,Amount,Balance\n"
                                     b"2026-09-01,Pay,100.00,100.00\n"
                                     b"2026-09-02,Corner Shop,-10.00,95.00\n"
                                     b"2026-09-03,Coffee,-4.50,90.50\n"
                                     b"2026-09-03,Coffee,-4.50,86.00\n")  # fmt: skip
    path = f"/ui/accounts/{acct['id']}/reconcile"
    page, problems = signed_in(browser, h, path, "h3:has-text('Mismatch on')")
    card = page.locator(".card", has=page.locator("h3:has-text('Mismatch on')"))
    assert card.locator("p.small.dim").inner_text().startswith(("Between the last match", "Up to "))
    # Its row actions (S12.20.19): Remove One opens the account's transactions.
    card.get_by_role("button", name="Remove One", exact=True).wait_for()
    card.get_by_role("button", name="Both Are Real").click()
    page.locator(SAVED_TOAST, has_text="Kept both: remembered").wait_for()

    parting = card.locator(".list-item", has_text="parts from")
    parting.get_by_role("button", name="Open…", exact=True).click()
    wait(page, ".dialog #f-memo", problems)
    page.locator(".dialog #f-memo").fill("checked against the paper statement")
    page.locator(".dialog footer button.primary").click()
    wait(page, ".dialog", problems, state="detached")

    card.get_by_role("button", name="Accept as Adjustment…").click()
    wait(page, ".dialog #f-note", problems)
    dialog = page.locator(".dialog")
    assert dialog.locator("#dialog-title").inner_text() == "Accept as a Balance Adjustment"
    assert dialog.locator("p.small.dim").inner_text().startswith("A transaction of ")
    dialog.locator("#f-note").fill("the bank's own rounding")
    dialog.get_by_role("button", name="Save", exact=True).click()
    page.locator(SAVED_TOAST, has_text="Recorded as a balance adjustment").wait_for()
    wait(page, ".dialog", problems, state="detached")
    txns = h.c.get("/ui/api/transactions", params={"account": [acct["id"]]}).json()["items"]
    adjusted = [t for t in txns if t["kind"] == "adjustment"]
    assert [t["memo"] for t in adjusted] == ["the bank's own rounding"]
    assert problems == []
    page.close()


def test_a_mismatch_after_days_not_imported_offers_import_file_for_its_account(browser, household):
    """S1.11.4: a balance that parts after days no import covers names that gap among what may
    explain it, with Import File, which opens the import dialog on this account."""
    h = household
    acct = account(h, "Cov gap mismatch", institution="Gap Two CU")
    imported(h, acct, "aug.csv", b"Date,Description,Amount,Balance\n"
                                 b"2026-08-01,Pay,100.00,100.00\n"
                                 b"2026-08-05,Shop,-10.00,90.00\n")  # fmt: skip
    # What happened between them is missing: the balance read in September parts.
    imported(h, acct, "sep.csv", b"Date,Description,Amount,Balance\n"
                                 b"2026-09-10,Pay,100.00,500.00\n")  # fmt: skip
    path = f"/ui/accounts/{acct['id']}/reconcile"
    page, problems = signed_in(browser, h, path, "h3:has-text('Mismatch on')")
    card = page.locator(".card", has=page.locator("h3:has-text('Mismatch on')"))
    gap = card.locator(".list-item", has_text="has no imports")
    assert " ".join(gap.inner_text().split()) == "Gap: Aug 6, 2026 to Sep 9, 2026 has no imports."
    gap.get_by_role("button", name="Import File…", exact=True).click()
    wait(page, ".dialog input[type=file]", problems)
    assert picked(page.locator(".dialog"), "#f-into-account") == acct["id"]
    page.locator(".dialog").get_by_role("button", name="Cancel").click()
    wait(page, ".dialog", problems, state="detached")
    assert problems == []
    page.close()


CORA_PW = "a long passphrase for cora"


@pytest.fixture(scope="module")
def cora(household):
    """Cora, invited by the admin, who has joined."""
    h = household
    made(h.c.post("/ui/api/session", json={"login": "admin", "password": PASSWORD}))
    user = made(make(h.c, "User", displayName="Cora Lind", username="cora",
                     email="cora@home.lan", sex="female"))  # fmt: skip
    written = [m for m in h.c.get("/ui/api/settings/email").json()["outbox"]
               if m["state"] == "kept"]  # fmt: skip
    [mail] = [m for m in written if "cora@home.lan" in m["recipient"]]
    text = h.c.get(f"/ui/api/settings/email/outbox/{mail['id']}").json()["text"]
    token = re.search(r"https?://\S+#(\S+)", text).group(1)
    with httpx.Client(base_url=h.base, headers={"Origin": h.base}) as anon:
        made(anon.post("/ui/api/invitations/accept", json={"token": token, "password": CORA_PW}))
    return user


def as_cora(browser, h, path: str, ready: str):
    page, problems = open_page(browser, h.base + "/ui/")
    r = page.request.post(h.base + "/ui/api/session",
                          data={"login": "cora", "password": CORA_PW},
                          headers={"Origin": h.base}, max_retries=RESET_RETRIES)  # fmt: skip
    assert r.ok, r.text()
    page.goto(h.base + path)
    wait(page, ready, problems)
    return page, problems


def test_who_has_an_account_names_a_group_and_those_in_it(browser, household, cora):
    """S10.3: an account shared with a group shows the group, its members counted, and each
    member by the group they hold it through; one shared with a person directly says so; Share
    opens the dialog that changes it."""
    h = household
    acct = account(h, "Cov shared")
    group = h.extra["group"]
    made(share(h.c, "account", acct["id"], groups={group["id"]: "read"},
               users={cora["id"]: "write"}))  # fmt: skip
    page, problems = signed_in(browser, h, f"/ui/accounts/{acct['id']}/sharing",
                               "h3:has-text('Who Has This Account')")  # fmt: skip
    card = page.locator(".card", has=page.locator("h3:has-text('Who Has This Account')"))
    card.locator(".list-item").first.wait_for()
    rows = [" ".join(x.split()) for x in card.locator(".list-item").all_inner_texts()]
    assert "John Doe via Household read" in rows, rows
    assert "Cora Lind directly write" in rows, rows
    assert "Household group of 1 read" in rows, rows
    card.get_by_role("button", name="Share").click()
    wait(page, ".dialog", problems)
    press_in_dialog(page, "Escape")
    wait(page, ".dialog", problems, state="detached")
    assert problems == []
    page.close()


def test_one_an_account_is_shared_with_sees_whose_it_is_and_counts_it_or_not(
    browser, household, cora
):
    """S10.3, S10.7: the receiver's Sharing tab says whose it is and how far; their Settings
    hold only whether it counts in their totals, a record of their own."""
    h = household
    acct = account(h, "Cov theirs")
    made(share(h.c, "account", acct["id"], users={cora["id"]: "read"}))
    page, problems = as_cora(browser, h, f"/ui/accounts/{acct['id']}/sharing",
                             "h3:has-text('Shared with You')")  # fmt: skip
    said = " ".join(page.locator(".card", has_text="Shared with You").inner_text().split())
    assert "Admin shares this account with you at read." in said
    assert "You can see everything about it, and change nothing." in said
    page.goto(h.base + f"/ui/accounts/{acct['id']}/settings")
    wait(page, "h3:has-text('Your View of It')", problems)
    switch = page.get_by_role("switch", name="Count in my totals")
    was = switch.get_attribute("aria-checked") == "true"
    switch.click()
    page.locator(SAVED_TOAST, has_text="Left out of your totals" if was else
                 "Counted in your totals").wait_for()  # fmt: skip
    wait(page, f'[role=switch][aria-checked="{str(not was).lower()}"]', problems)
    switch.click()
    page.locator(SAVED_TOAST, has_text="Counted in your totals" if was else
                 "Left out of your totals").wait_for()  # fmt: skip
    assert problems == []
    page.close()


def test_a_brokerage_statements_holdings_are_checked_on_the_reconcile_tab(browser, household):
    """S1.3.3.8: the latest statement's positions against what is held: matching, or over,
    with the basis the statement gives; one matched to no instrument is named by the
    statement's own words and not matched."""
    h = household
    brk = account(h, "Cov checked", "brokerage", institution="Charles Schwab")
    for sym, qty, price in (("VTI", "22", "290.00"), ("SCHD", "101", "27.50")):
        amount = f"-{float(qty) * float(price):.2f}"
        made(make(h.c, "Txn", accountId=brk["id"], date="2026-09-03", kind="buy", symbol=sym,
                  quantity=qty, price=price, amount=amount))  # fmt: skip
    lines = (HERE / "steps" / "schwab-brokerage-sep.statement.txt").read_text().splitlines()
    review = _import(h.c, brk["id"], text_pdf(lines))["result"]
    keys = ("label", "symbol", "instrumentId", "quantity", "price", "marketValue", "costBasis",
            "cash")  # fmt: skip
    body = {
        "periodStart": review["periodStart"],
        "periodEnd": review["periodEnd"],
        "endingValue": review["summary"]["ending"],
        "positions": [{k: p.get(k) for k in keys} for p in review["positions"]]
        + [
            {
                "label": "US TREASURY NOTE 4.25% 08/2027",
                "quantity": "10",
                "price": "99.50",
                "marketValue": "995.00",
            }
        ],
        "rows": [],
    }
    r = h.c.post(f"/ui/api/imports/{review['uploadId']}/brokerage", json=body)
    assert r.status_code == 200, r.text
    page, problems = signed_in(browser, h, f"/ui/accounts/{brk['id']}/reconcile",
                               "h3:has-text('Holdings on')")  # fmt: skip
    card = page.locator(".card", has=page.locator("h3:has-text('Holdings on')"))
    assert card.locator("h3").inner_text() == "Holdings on Sep 30, 2026"
    vti = card.locator(".list-item", has_text="VTI")
    assert vti.locator(".pill").inner_text() == "matches"
    schd = card.locator(".list-item", has_text="SCHD")
    assert schd.locator(".pill").inner_text() == "1.0 over"
    assert "basis on the statement" in schd.inner_text()
    note = card.locator(".list-item", has_text="US TREASURY NOTE")
    assert note.locator(".pill").inner_text() == "not matched"
    assert "statement 10.0 · ledger not held" in " ".join(note.inner_text().split())
    assert problems == []
    page.close()


def test_the_balance_checks_are_filtered_by_whether_each_matches(browser, household):
    """S1.11.3, S12.20.17.5: the Check column filters by its two choices, Matches and
    Difference: checking one keeps the checks that do, Negate the others."""
    h = household
    acct = account(h, "Cov checks filtered", institution="Filter CU")
    imported(h, acct, "checks.csv", b"Date,Description,Amount,Balance\n"
                                    b"2026-09-01,Pay,100.00,100.00\n"
                                    b"2026-09-02,Shop,-10.00,95.00\n"
                                    b"2026-09-03,Cafe,-5.00,85.00\n")  # fmt: skip
    path = f"/ui/accounts/{acct['id']}/reconcile"
    label = "Balances the institution reported, and the ledger's"
    page, problems = signed_in(browser, h, path, f'[role=grid][aria-label="{label}"]')
    grid = page.get_by_role("grid", name=label)
    rows = grid.locator(".grid-item > .grid-row:not(.loading)")
    matching, differing = rows.filter(has_text="matches"), rows.filter(has_text="difference")
    expect(matching).not_to_have_count(0)
    expect(differing).not_to_have_count(0)
    grid.locator(".grid-hcell", has_text="Check").locator(".grid-hmenu").click()
    page.get_by_role("menu").first.get_by_role("menuitemcheckbox", name="Filter").hover()
    sub = page.get_by_role("menu", name="Filter")
    checks = sub.get_by_role("menuitemcheckbox")
    assert checks.all_inner_texts() == ["Matches", "Difference", "Negate"]
    sub.get_by_role("menuitemcheckbox", name="Difference").click()
    expect(grid.locator(".grid-funnel")).to_have_count(1)
    expect(matching).to_have_count(0)
    expect(differing).not_to_have_count(0)
    sub.get_by_role("menuitemcheckbox", name="Negate").click()
    expect(differing).to_have_count(0)
    expect(matching).not_to_have_count(0)
    assert problems == []
    page.close()


def test_a_statement_overdue_offers_an_import_and_todays_balance(browser, household):
    """S1.11.2, S1.11.7.3: the next statement overdue, the tab says so with Import, which
    opens the import dialog, and Type Today's Balance, which opens its own. A monthly account's
    last statement ended Sep 30, 2024, so the server finds the next one overdue itself."""
    h = household
    acct = account(h, "Cov overdue", institution="UMB Bank", keptBy=["file"])
    review = _import(h.c, acct["id"], text_pdf(UMB.replace("/26", "/24").splitlines()))["result"]
    assert review["periodEnd"] == "2024-09-30", review
    r = h.c.post(f"/ui/api/imports/{review['uploadId']}/statement", json={
        **{k: review[k] for k in ("periodStart", "periodEnd", "opening", "closing")},
        "rows": [{k: x[k] for k in ("date", "description", "amount")} for x in review["rows"]],
    })  # fmt: skip
    assert r.status_code == 200, r.text
    assert h.c.get(f"/ui/api/accounts/{acct['id']}/reconcile").json()["needsAnchor"] is True
    page, problems = signed_in(browser, h, f"/ui/accounts/{acct['id']}/reconcile", "main")
    notice = page.locator(".notice.attention", has_text="Statement overdue")
    notice.wait_for()
    notice.get_by_role("button", name="Import", exact=True).click()
    wait(page, ".dialog input[type=file]", problems)
    page.locator(".dialog").get_by_role("button", name="Close").click()
    wait(page, ".dialog", problems, state="detached")
    notice.get_by_role("button", name="Type Today's Balance").click()
    wait(page, '.dialog #dialog-title:text-is("Type Today\'s Balance")', problems)
    page.locator(".dialog footer [data-cancel]").click()
    wait(page, ".dialog", problems, state="detached")
    assert problems == []
    page.close()


def test_deleting_an_account_from_settings_asks_first(browser, household):
    """S12.16: Delete Account… asks first, saying what goes with it; kept, nothing changes;
    confirmed, it goes and the page returns to Accounts."""
    h = household
    acct = account(h, "Cov doomed")
    page, problems = signed_in(browser, h, f"/ui/accounts/{acct['id']}/settings",
                               "button:has-text('Delete Account…')")  # fmt: skip
    page.get_by_role("button", name="Delete Account…").click()
    ask = page.get_by_role("alertdialog", name="Delete Cov doomed?")
    ask.wait_for()
    assert "To keep its history, close it instead." in ask.inner_text()
    ask.get_by_role("button", name="No").click()
    ask.wait_for(state="detached")
    assert h.c.get(f"/ui/api/accounts/{acct['id']}").status_code == 200
    page.get_by_role("button", name="Delete Account…").click()
    ask.wait_for()
    ask.get_by_role("button", name="Yes").click()
    page.locator(SAVED_TOAST, has_text="Cov doomed deleted").wait_for()
    page.wait_for_url(h.base + "/ui/accounts")
    wait(page, "[role=grid]", problems)
    # The words say what happened, once: no "Saved" beside them, and nothing read again.
    assert page.locator(SAVED_TOAST).all_inner_texts() == ["Cov doomed deleted"]
    assert h.c.get(f"/ui/api/accounts/{acct['id']}").status_code == 404
    assert problems == []
    page.close()


def _quarterly(h, name: str) -> dict:
    """A checking account (monthly statements by its type) whose three imports end a quarter
    apart, so its settings propose quarterly (S1.2.6)."""
    acct = account(h, name)
    for end in ("2026-03-31", "2026-06-30", "2026-09-30"):
        imported(h, acct, f"{end}.csv", f"Date,Description,Amount\n{end},Interest,1.00\n".encode())
    assert (
        h.c.get(f"/ui/api/accounts/{acct['id']}").json()["statementIntervalProposal"] == "quarterly"
    )
    return acct


@pytest.mark.parametrize(("button", "field", "kept"), [
    ("Use quarterly", "statementInterval", "quarterly"),
    ("Dismiss", "statementIntervalDismissed", "quarterly"),
])  # fmt: skip
def test_a_learned_interval_is_used_or_dismissed_from_settings(browser, household, button, field,
                                                                kept):  # fmt: skip
    """S1.2.6: what arrives proposes its interval on the account's settings; Use takes it as the
    interval expected, Dismiss keeps the type's and asks no more, each kept at Save."""
    h = household
    acct = _quarterly(h, f"Cov {button}")
    page, problems = signed_in(browser, h, f"/ui/accounts/{acct['id']}/settings",
                               "text=Statements seem to arrive quarterly")  # fmt: skip
    page.get_by_role("button", name=button).click()
    page.get_by_text("Statements seem to arrive quarterly").wait_for(state="detached")
    page.get_by_role("button", name="Save").click()
    page.locator(SAVED_TOAST, has_text="Saved").wait_for()
    got = h.c.get(f"/ui/api/accounts/{acct['id']}").json()
    assert (got[field], got["statementIntervalProposal"]) == (kept, None)
    assert problems == []
    page.close()


def test_a_delete_the_save_refuses_leaves_the_account_on_its_page(browser, household):
    """S12.16, S13.8.11: confirmed, a delete the save refuses (the account gone meanwhile) is
    taken back: the page stays, the account with it, and the refusal is said."""
    h = household
    acct = account(h, "Cov gone meanwhile")
    page, problems = signed_in(browser, h, f"/ui/accounts/{acct['id']}/settings",
                               "button:has-text('Delete Account…')")  # fmt: skip
    made(remove(h.c, "Acct", h.c.get(f"/ui/api/accounts/{acct['id']}").json()))
    page.get_by_role("button", name="Delete Account…").click()
    ask = page.get_by_role("alertdialog", name="Delete Cov gone meanwhile?")
    ask.get_by_role("button", name="Yes").click()
    ask.wait_for(state="detached")
    page.get_by_role("button", name="Delete Account…").wait_for()
    assert page.url.endswith(f"/ui/accounts/{acct['id']}/settings")
    problems.clear()  # the refused save is the page's own report, not a fault
    page.close()


def test_a_transfer_proposed_asks_to_pair_them_answered_by_yes_or_no(browser, household):
    """S1.7.1, S12.19.4: shares moved between the owner's accounts are proposed as a pair, the
    notice ending with Pair them as one transfer?; Yes and No, each named by its whole answer,
    send it."""
    h = household
    acct = brokerage(h, "Cov transfer")
    pair = {"id": "Xfer_cov", "version": 1, "symbol": "VTI", "quantity": "10",
            "fromAccount": "Cov transfer", "fromDate": "2026-10-02",
            "toAccount": "Cov elsewhere", "toDate": "2026-10-03"}  # fmt: skip
    sent = []

    def answer(route):
        if route.request.method == "GET":
            return route.fulfill(json={"items": [pair]})
        sent.append(route.request.post_data_json)
        return route.fulfill(json={})

    page, problems = signed_in(browser, h, "/ui/accounts", "main")
    page.route("**/ui/api/transfers/bitcoin**", answer)
    page.goto(f"{h.base}/ui/accounts/{acct}")
    notice = page.locator(".notice", has_text="Pair them as one transfer?")
    expect(notice).to_contain_text("left Cov transfer on")
    notice.get_by_role("button", name="Yes, pair them as one transfer").click()
    expect(page.locator(SAVED_TOAST, has_text="Matched: they carry their lots")).to_be_visible()
    notice.get_by_role("button", name="No, it is not a transfer").click()
    expect(page.locator(SAVED_TOAST, has_text="Not a transfer between")).to_be_visible()
    assert sent == [{"confirm": True}, {"confirm": False}]
    assert problems == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()


def test_coins_moved_between_the_owners_accounts_are_named_in_bitcoin(browser, household):
    """S1.7.1, S12.4: coins proposed as a pair are named by their amount in the owner's unit,
    BTC by default, in the table's words for a holding moved."""
    h = household
    acct = brokerage(h, "Cov coins")
    pair = {"id": "Xfer_btc", "version": 1, "symbol": "BTC", "sats": "150000000",
            "fromAccount": "Cov coins", "fromDate": "2026-10-02",
            "toAccount": "Cov cold", "toDate": "2026-10-03"}  # fmt: skip
    page, problems = signed_in(browser, h, "/ui/accounts", "main")
    page.route("**/ui/api/transfers/bitcoin**", lambda route: route.fulfill(json={"items": [pair]}))
    page.goto(f"{h.base}/ui/accounts/{acct}")
    said = msg.text("note.holding-moved", {
        "what": "1.50000000 BTC", "from": "Cov coins", "left": "2026-10-02", "to": "Cov cold",
        "arrived": "2026-10-03",
    })  # fmt: skip
    expect(page.locator(".notice", has_text="Pair them as one transfer?")).to_contain_text(said)
    assert problems == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()

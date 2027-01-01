"""Profile (requirements S12.2.16), in headless Chromium, as users who joined for each test: a
birth date refused at its field and saved; a marriage confirmed; relationships made and changed
from either side, and by an admin between two others; a new email address and a password,
each refused at its field, the password asked again where it must be; two-step sign-in turned
on, its codes made again, and turned off; the assumptions changed and a blank refused; the
statement lines ignored, taken back; and the screen's failed state."""

import re

import pytest
from browser import (
    RESET_RETRIES,
    SAVED_TOAST,
    TRACK_FETCHES,
    choices,
    choose,
    made,
    picked,
    signed_in,
    wait,
)
from edits import make, remove
from joined import JOINED_PW, join, signed_in_as, their_client
from jscoverage import keep
from playwright.sync_api import expect

from moolakata import words as msg
from moolakata.dev.waits import until

pytestmark = pytest.mark.browser

RELS = "[data-help=relationships]"
DIALOG = ".dialog"
AGAIN = {"code": "reauth-required", "detail": msg.text("reauth-required")}


def asks_once(page, pattern: str) -> list:
    """The first request to `pattern` answered as one that needs the password again (S13.7.2):
    the password was given long enough ago; the next goes through."""
    asked = []

    def answer(route):
        if asked:
            route.continue_()
        else:
            asked.append(route.request.url)
            route.fulfill(status=403, json=AGAIN)

    page.route(pattern, answer)
    return asked


def person_of(c) -> str:
    return c.get("/ui/api/profile").json()["personId"]


def test_a_birth_date_typed_otherwise_is_refused_at_its_field(browser, household):
    h = household
    join(h, "prue", "Prue Profile")
    page, problems = signed_in_as(browser, h, "prue", "/ui/profile", "#f-birth-date")
    # A file dialog closed with nothing chosen changes nothing.
    page.set_input_files("#f-avatar", files=[])
    page.fill("#f-birth-date", "May the 6th")
    form = "form.card:has(h3:text-is('Profile'))"
    page.click(f"{form} button.primary")
    err = ".field:has(#f-birth-date) .err"
    wait(page, err, problems)
    assert page.locator(err).inner_text() == msg.text("draft-date-unread")
    page.fill("#f-birth-date", "May 6, 1990")
    page.fill("#f-notes", "Collects blue glass.")
    page.click(f"{form} button.primary")
    wait(page, f'{SAVED_TOAST}:has-text("Saved")', problems)
    c = their_client(h, "prue")
    me = c.get(f"/ui/api/persons/{person_of(c)}").json()
    c.close()
    assert (me["birthDate"], me["notes"]) == ("1990-05-06", "Collects blue glass.")
    assert problems == []
    page.close()


def test_a_marriage_is_confirmed_and_relationships_are_made_and_changed(browser, household):
    h = household
    join(h, "rex", "Rex Rel")
    join(h, "rue", "Rue Rel")
    # Made by an admin, the marriage waits for either spouse to confirm it (S10.10.4).
    rue = their_client(h, "rue")
    rex = their_client(h, "rex")
    made(make(h.c, "Rltn", person1Id=person_of(rue), person2Id=person_of(rex), relation="spouse",
              fromDate="2015-06-20"))  # fmt: skip
    rue.close()
    rex.close()
    page, problems = signed_in_as(browser, h, "rex", "/ui/profile", f"{RELS} .list-item")
    row = page.locator(f"{RELS} .list-item", has_text="Rue Rel")
    assert "since Jun 20, 2015" in row.inner_text()
    row.get_by_role("button", name="Confirm").click()
    wait(page, f'{SAVED_TOAST}:has-text("Confirmed")', problems)
    wait(page, f'{RELS} .list-item:has-text("Rue Rel") .pill.ok', problems)
    # Child of John: from the other side, John is the first person.
    page.locator(RELS).get_by_role("button", name="Add", exact=True).click()
    wait(page, f'{DIALOG}:has-text("Add Relationship")', problems)
    assert page.locator(f"{DIALOG} label[for=f-relation]").inner_text() == "I am the"
    # Only family has a label (S10.10.4): it shows once chosen, and goes, cleared, when
    # another relation is (R3.11).
    label = page.locator(DIALOG).get_by_label("Label", exact=True)
    expect(label).to_have_count(0)
    choose(page, "#f-relation", "family")
    label.fill("Godfather")
    choose(page, "#f-relation", "child-of")
    expect(label).to_have_count(0)
    choose(page, "#f-relation", "family")
    expect(label).to_have_value("")
    choose(page, "#f-relation", "child-of")
    choose(page, "#f-other-person", label="John Doe")
    page.locator(DIALOG).get_by_role("button", name="Save", exact=True).click()
    wait(page, DIALOG, problems, state="detached")
    john = f'{RELS} .list-item:has-text("John Doe")'
    wait(page, john, problems)
    # Opened again, it reads from Rex's side; made parent of John, with a date.
    page.locator(john).locator('.row-tool[aria-label^="Edit "]').click()
    wait(page, f'{DIALOG}:has-text("A Relationship")', problems)
    assert picked(page, "#f-relation") == "child-of"
    choose(page, "#f-relation", "parent-of")
    page.fill("#f-from-date", "2001-02-03")
    page.locator(DIALOG).get_by_role("button", name="Save", exact=True).click()
    wait(page, DIALOG, problems, state="detached")
    # Rex first now: opened again, it reads parent of.
    wait(page, f'{RELS} .list-item:has-text("John Doe"):has-text("Feb 3, 2001")', problems)
    page.locator(john).locator('.row-tool[aria-label^="Edit "]').click()
    wait(page, f'{DIALOG}:has-text("A Relationship")', problems)
    assert picked(page, "#f-relation") == "parent-of"
    page.click(".dialog-x")
    wait(page, DIALOG, problems, state="detached")
    c = their_client(h, "rex")
    mine = [r for r in c.get("/ui/api/relationships").json()["items"]
            if "John Doe" in (r["person1"]["name"], r["person2"]["name"])]  # fmt: skip
    c.close()
    assert [(r["relation"], r["person1"]["name"], r["fromDate"]) for r in mine] == [
        ("child", "Rex Rel", "2001-02-03")
    ]
    assert problems == []
    page.close()


def test_an_admin_relates_two_others(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/profile", RELS)
    # The admin's own rows, as other tests have left them.
    rows = page.locator(f"{RELS} .list-item")
    before = rows.count()
    page.locator(RELS).get_by_role("button", name="Add", exact=True).click()
    wait(page, f'{DIALOG}:has-text("Add Relationship") #f-person', problems)
    choose(page, "#f-person", label="John Doe")
    assert page.locator(f"{DIALOG} label[for=f-relation]").inner_text() == "They are the"
    choose(page, "#f-relation", "friend")
    choose(page, "#f-other-person", label="Lisa Doe")
    page.locator(DIALOG).get_by_role("button", name="Save", exact=True).click()
    wait(page, DIALOG, problems, state="detached")
    wait(page, f'{SAVED_TOAST}:has-text("Saved")', problems)
    # Made as asked; not the admin's own, it is no row of theirs.
    lisa = h.extra["lisa"]["personId"]
    stored = [r for r in h.c.get("/ui/api/relationships", params={"person": lisa}).json()["items"]
              if r["relation"] == "friend"]  # fmt: skip
    assert {stored[0]["person1"]["name"], stored[0]["person2"]["name"]} == {"John Doe", "Lisa Doe"}
    mine = [r["id"] for r in h.c.get("/ui/api/relationships").json()["items"]]
    assert stored[0]["id"] not in mine
    expect(rows).to_have_count(before)
    made(remove(h.c, "Rltn", stored[0]))
    assert problems == []
    page.close()


def test_an_email_address_and_a_password_are_refused_then_changed(browser, household):
    h = household
    join(h, "eve", "Eve Email")
    page, problems = signed_in_as(browser, h, "eve", "/ui/profile", "#f-new-email-address")
    email = page.locator("form.card:has(h3:text-is('Email Address'))")
    page.fill("#f-new-email-address", "admin@home.lan")
    email.get_by_role("button", name="Send Confirmation Link").click()
    err = ".field:has(#f-new-email-address) .err"
    wait(page, err, problems)
    assert page.locator(err).inner_text() == msg.text("user-email-taken")
    # Asked for the password again, then sent.
    asked = asks_once(page, "**/ui/api/profile/email")
    page.fill("#f-new-email-address", "eve@new.lan")
    email.get_by_role("button", name="Send Confirmation Link").click()
    wait(page, "#f-reauth-password", problems)
    page.fill("#f-reauth-password", JOINED_PW)
    email.get_by_role("button", name="Send Confirmation Link").click()
    wait(page, f'{SAVED_TOAST}:has-text("A confirmation link went to eve@new.lan")', problems)
    wait(page, "#f-reauth-password", problems, state="detached")
    assert len(asked) == 1
    # The password: the current one wrong, then right.
    pw = page.locator("form.card:has(h3:text-is('Password'))")
    page.fill("#f-current-password", "not the one")
    page.fill("#f-new-password", "a newer joined passphrase")
    pw.get_by_role("button", name="Change Password").click()
    err = ".field:has(#f-current-password) .err"
    wait(page, err, problems)
    assert page.locator(err).inner_text() == msg.text("password-wrong")
    page.fill("#f-current-password", JOINED_PW)
    pw.get_by_role("button", name="Change Password").click()
    words = "Password changed: your other sessions were signed out"
    wait(page, f'{SAVED_TOAST}:has-text("{words}")', problems)
    # This browser goes on, signed in with its fresh session.
    wait(page, f'{SAVED_TOAST}:has-text("{words}")', problems, state="detached")
    assert page.input_value("#f-current-password") == ""
    expect(page.locator("main h3:text-is('Password')")).to_have_count(1)
    assert [p for p in problems if not p.startswith(("422 for", "403 for", "409 for"))] == []
    page.close()


# The page's own API client, the module its app loaded, so its holds are the page's.
CLIENT = """import(new URL('../api/client.js',
  document.querySelector('script[type=module][src$="/app/main.js"]').src).href)"""
# Joined to the other tabs: its channel's module loaded, after the first paint.
JOINED = "() => performance.getEntriesByType('resource').some((e) => /api.tabs.js$/.test(e.name))"
# When a page's request to `path` went out and when its answer began and ended, as the page
# itself timed them (Resource Timing), on one clock across tabs: Playwright's events of two
# pages come in no order of their own, and a response's waits for its headers' details.
TIMED = """(path) => performance.getEntriesByType('resource')
  .filter((e) => new URL(e.name).pathname === '/ui/api' + path)
  .map((e) => ({ sent: performance.timeOrigin + e.startTime,
    answered: performance.timeOrigin + e.responseStart,
    done: performance.timeOrigin + e.responseEnd }))"""


def test_a_request_in_flight_in_another_tab_is_answered_before_a_password_change(
    browser, household
):
    """S13.7.1: two tabs of one browser share its session. Tab A's password change waits for the
    request tab B has in flight, B holds what it asks for meanwhile and sends it with the new
    session, and B stays signed in."""
    h = household
    join(h, "tabitha", "Tabitha Tabs")
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, ignore_https_errors=True)
    ctx.add_init_script(TRACK_FETCHES)
    # Room for every request's timing: a page's modules alone pass the default 250.
    ctx.add_init_script("performance.setResourceTimingBufferSize(10000)")
    r = ctx.request.post(h.base + "/ui/api/session",
                         data={"login": "tabitha", "password": JOINED_PW},
                         headers={"Origin": h.base}, max_retries=RESET_RETRIES)  # fmt: skip
    assert r.ok, r.text()
    a, b = ctx.new_page(), ctx.new_page()
    problems, refused = [], []
    a.on("pageerror", lambda e: problems.append(f"page error: {e}"))
    b.on("response", lambda r: r.status >= 400 and refused.append(f"{r.status} for {r.url}"))
    b.on("pageerror", lambda e: refused.append(f"page error: {e}"))
    for tab in (a, b):
        tab.goto(h.base + "/ui/profile")
        wait(tab, "#f-current-password", problems)
        tab.wait_for_function(JOINED)
    sent = []
    a.context.on("request", lambda r: "/ui/api/" in r.url and sent.append(r.url))
    b.evaluate(
        "() => { window.__heard = []; new BroadcastChannel('mk-session').onmessage ="
        " (e) => window.__heard.push(e.data.kind); }"
    )
    held, let_go = [], []

    def badges(route):
        if let_go:
            route.continue_()
        else:
            held.append(route)

    b.route("**/ui/api/badges", badges)
    b.evaluate(
        f"() => {{ window.__inFlight = {CLIENT}.then((m) => m.api.get('/badges'))"
        ".then(() => 'answered', (e) => e.code); }"
    )
    until(b, lambda: held, what="the request in flight in tab B")
    a.fill("#f-current-password", JOINED_PW)
    a.fill("#f-new-password", "a newer joined passphrase")
    a.locator("form.card:has(h3:text-is('Password'))").get_by_role(
        "button", name="Change Password"
    ).click()
    b.wait_for_function("() => window.__heard.includes('changing')")
    b.evaluate(
        f"() => {{ window.__meanwhile = {CLIENT}.then((m) => m.api.get('/profile'))"
        ".then(() => 'answered', (e) => e.code); }"
    )
    assert not [u for u in sent if u.endswith("/profile/password")], "the change waits for tab B"
    let_go.append(True)
    for route in held:
        route.continue_()
    words = "Password changed: your other sessions were signed out"
    wait(a, f'{SAVED_TOAST}:has-text("{words}")', problems)
    assert b.evaluate("() => window.__inFlight") == "answered"
    assert b.evaluate("() => window.__meanwhile") == "answered", "sent with the new session"
    # The change went once B's request in flight was answered, and what B asked for meanwhile
    # once the change was answered, with its new session.
    # (B's own reads as it first drew went before: the last /badges is the one held.)
    badges = max(b.evaluate(TIMED, "/badges"), key=lambda t: t["sent"])
    [change] = a.evaluate(TIMED, "/profile/password")
    meanwhile = [t for t in b.evaluate(TIMED, "/profile") if t["sent"] > badges["sent"]]
    assert badges["done"] <= change["sent"], (badges, change)
    assert meanwhile, "the read asked meanwhile"
    assert all(change["answered"] <= t["sent"] for t in meanwhile), (change, meanwhile)
    expect(b.locator("main h3:text-is('Password')")).to_have_count(1)
    assert refused == [], "tab B was never signed out"
    ctx.close()


def test_two_step_sign_in_is_turned_on_its_codes_made_again_and_turned_off(browser, household):
    from moolakata.auth import twostep

    h = household
    join(h, "tom", "Tom Twostep")
    page, problems = signed_in_as(browser, h, "tom", "/ui/profile", "#two-step")
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    card = page.locator("#two-step")
    card.get_by_role("button", name="Turn On").click()
    wait(page, f"{DIALOG} code.key", problems)
    key = page.locator(f"{DIALOG} code.key").inner_text().replace(" ", "")
    page.fill("#f-two-step-code", twostep.code_at(key, twostep._step()))
    page.locator(DIALOG).get_by_role("button", name="Turn On").click()
    wait(page, f'{DIALOG}:has-text("Two-Step Sign-In Is On") .codes', problems)
    expect(page.locator(f"{DIALOG} .codes li")).to_have_count(10)
    page.check(f"{DIALOG} #f-codes-saved")
    page.locator(DIALOG).get_by_role("button", name="Done", exact=True).click()
    wait(page, f'{SAVED_TOAST}:has-text("Two-step sign-in is on")', problems)
    wait(page, "#two-step .pill.ok", problems)
    assert re.sub(r"\s+", " ", card.locator("p.small").inner_text()) == "10 recovery codes left."
    # New codes: the old ones no longer work; copied.
    card.get_by_role("button", name="New Recovery Codes").click()
    wait(page, f'{DIALOG}:has-text("New Recovery Codes")', problems)
    assert "The old ones no longer work." in page.locator(DIALOG).inner_text()
    page.locator(DIALOG).get_by_role("button", name="Copy").click()
    wait(page, f'{SAVED_TOAST}:has-text("Copied")', problems)
    page.check(f"{DIALOG} #f-codes-saved")
    page.locator(DIALOG).get_by_role("button", name="Done", exact=True).click()
    wait(page, DIALOG, problems, state="detached")
    # Off, once the password is given again.
    asks_once(page, "**/ui/api/profile/two-step/off")
    card.get_by_role("button", name="Turn Off").click()
    wait(page, "#f-two-step-password", problems)
    page.fill("#f-two-step-password", "not the password")
    card.get_by_role("button", name="Turn Off").click()
    wait(page, f'#two-step .notice.bad:has-text("{msg.text("sign-in-password-wrong")}")', problems)
    page.fill("#f-two-step-password", JOINED_PW)
    card.get_by_role("button", name="Turn Off").click()
    wait(page, f'{SAVED_TOAST}:has-text("Two-step sign-in is off")', problems)
    wait(page, "#two-step .pill:text-is('off')", problems)
    expect(page.locator("#f-two-step-password")).to_have_count(0)
    assert [p for p in problems if not p.startswith(("403 for", "401 for"))] == []
    page.close()


def test_the_assumptions_are_changed_and_a_blank_refused(browser, household):
    """S6.3: each of a set's figures is changed and saved, its tax rates among them; a blank
    one is refused at its field."""
    h = household
    join(h, "ada", "Ada Assumes")
    page, problems = signed_in_as(browser, h, "ada", "/ui/profile", "#f-general-inflation")
    form = "form.card:has(h3:text-is('Assumptions'))"
    first_return = page.locator(f'{form} input[aria-label$=" expected return"]').first
    first_volatility = page.locator(f'{form} input[aria-label$=" volatility"]').first
    first_return.fill("")
    page.click(f"{form} button.primary")
    wait(page, f"{form} td .err", problems)
    first_return.fill("6.5")
    first_volatility.fill("14")
    page.fill("#f-general-inflation", "2.8")
    page.fill("#f-education-inflation", "4.5")
    # A tax rate left blank is refused at its field, never read as the shipped one (S6.5.2).
    page.fill("#f-income-tax-rate", "")
    page.click(f"{form} button.primary")
    wait(page, f"{form} .field:has(#f-income-tax-rate) .err", problems)
    page.fill("#f-income-tax-rate", "24")
    page.fill("#f-gains-tax-rate", "18.5")
    models = choices(page, "#f-bitcoin-model", values=True)
    chosen = picked(page, "#f-bitcoin-model")
    other = next(m for m in models if m != chosen)
    choose(page, "#f-bitcoin-model", other)
    page.click(f"{form} button.primary")
    wait(page, f'{SAVED_TOAST}:has-text("Saved · projections recompute when opened")', problems)
    c = their_client(h, "ada")
    view = c.get("/ui/api/assumptions").json()
    c.close()
    figures = next(x for x in view["sets"] if x["isDefault"])["figures"]
    assert (figures["inflation"], figures["educationInflation"]) == (2.8, 4.5)
    assert (figures["incomeTaxRate"], figures["gainsTaxRate"]) == (24, 18.5)
    assert figures["bitcoinModel"] == other
    # The screen's first row is the view's first class; the figures are keyed, not ordered.
    first = figures["classes"][view["classes"][0][0]]
    assert (first["return"], first["volatility"]) == (6.5, 14)
    assert [p for p in problems if not p.startswith("422 for")] == []
    page.close()


def test_a_statement_line_ignored_is_taken_back(browser, household):
    # Lines are ignored from a statement's import (S1.3.3.4); the list here is the test's own.
    h = household
    lines = [{"institution": "Empower", "kind": "brokerage", "start": "employer match"},
             {"institution": "UMB Bank", "kind": "bank", "start": "daily balance"}]  # fmt: skip
    page, problems = signed_in(browser, h, "/ui/", "main")
    page.route(
        "**/ui/api/statement-layouts/ignored",
        lambda route: route.fulfill(json={"items": lines, "total": len(lines)}),
    )
    forgot = []

    def forget(route):
        forgot.append(route.request.post_data_json)
        if len(forgot) == 1:  # the first refused, as a server busy elsewhere would
            route.fulfill(status=409, json={"code": "busy", "detail": "Try again in a moment."})
            return
        lines.pop(0)
        route.continue_()

    page.route("**/ui/api/statement-layouts/ignored/forget", forget)
    page.goto(h.base + "/ui/profile")
    card = "[data-help=ignored-statement-lines]"
    wait(page, f"{card} .list-item", problems)
    rows = page.locator(f"{card} .list-item").all_inner_texts()
    assert [re.sub(r"\s+", " ", x) for x in rows] == [
        "“employer match” Empower · brokerage statements",
        "“daily balance” UMB Bank · bank and card statements",
    ]
    page.locator(f"{card} .list-item").first.get_by_role("button", name="Remove").click()
    assert page.locator("#confirm-title").inner_text() == (
        "Stop Ignoring Lines Starting “employer match”?"
    )
    page.get_by_role("button", name="No", exact=True).click()
    assert forgot == []
    page.locator(f"{card} .list-item").first.get_by_role("button", name="Remove").click()
    page.get_by_role("button", name="Yes", exact=True).click()
    wait(page, f'{SAVED_TOAST}:has-text("Try again in a moment.")', problems)
    page.locator(f"{card} .list-item").first.get_by_role("button", name="Remove").click()
    page.get_by_role("button", name="Yes", exact=True).click()
    words = "Lines starting “employer match” are read again"
    wait(page, f'{SAVED_TOAST}:has-text("{words}")', problems)
    wait(page, f'{card} .list-item:has-text("employer match")', problems, state="detached")
    assert forgot == 2 * [
        {"institution": "Empower", "kind": "brokerage", "start": "employer match"}
    ]
    assert [p for p in problems if not p.startswith("409 for")] == []
    page.close()


def test_a_profile_that_fails_to_load_says_so(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/", "main")
    page.route("**/ui/api/profile", lambda route: route.fulfill(status=500, json={}))
    page.goto(h.base + "/ui/profile")
    wait(page, "main .notice.bad", problems)
    assert [p for p in problems if "500 for" not in p] == []
    page.close()


def test_reset_state_forgets_what_this_browser_keeps_after_asking(browser, household):
    """S12.2.16: This Browser's Reset State asks first; No keeps everything, Yes forgets each
    grid's sort and columns and the browser's preferences, and the page starts again, still
    signed in."""
    page, problems = signed_in(browser, household, "/ui/profile", "[data-help=this-browser]")
    page.evaluate("""() => {
      localStorage.setItem('mk-grid-transactions', '{"sort":[{"id":"amount","desc":false}]}');
      localStorage.setItem('mk-sidebar-collapsed', 'true');
      localStorage.setItem('someone-else', 'kept');
    }""")
    card = page.locator("[data-help=this-browser]")
    card.get_by_role("button", name="Reset State").click()
    ask = page.get_by_role("alertdialog")
    expect(ask).to_contain_text("Reset This Browser’s State?")
    ask.get_by_role("button", name="No", exact=True).click()
    assert page.evaluate("localStorage.getItem('mk-grid-transactions')") is not None
    card.get_by_role("button", name="Reset State").click()
    keep(page)  # the reload Yes starts takes what the page ran with it
    with page.expect_navigation():
        page.get_by_role("alertdialog").get_by_role("button", name="Yes", exact=True).click()
    wait(page, "[data-help=this-browser]", problems)
    grids = page.evaluate("Object.keys(localStorage).filter((k) => k.startsWith('mk-grid-'))")
    assert grids == [], grids
    # A preference starts again at its default, which the page writes back as it loads.
    assert page.evaluate("localStorage.getItem('mk-sidebar-collapsed')") == "false"
    assert page.evaluate("localStorage.getItem('someone-else')") == "kept"
    assert problems == []
    page.close()

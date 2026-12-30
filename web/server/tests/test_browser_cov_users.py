"""Users and Groups (requirements S10.1, S10.2), in headless Chromium: inviting a user into the
groups ticked and a taken username refused at its field; an invitation sent again; the active
switch, the last admin's refused, and one who asked to be made active again; sign-up requests
approved (the password asked again) or turned down; a user's two-step sign-in reset; groups
made, switched off, and the Admins group kept with an admin; and the screen's failed state."""

import pytest
from browser import (
    GRID_ROWS,
    PASSWORD,
    SAVED_TOAST,
    choose,
    client,
    drawn_row,
    grid_cell,
    row_by_id,
    signed_in,
    wait,
)
from joined import JOINED_PW, join, their_client
from playwright.sync_api import expect

pytestmark = pytest.mark.browser

# The Users and the Groups, each a list on the grid (#932).
USERS = '[role=grid][aria-label="Users"]'
GROUPS = '[role=grid][aria-label="Groups"]'
DIALOG = ".dialog"


def row(table: str, name: str) -> str:
    return f'{table} {GRID_ROWS}:has-text("{name}")'


def user(h, username: str) -> dict:
    return next(u for u in h.c.get("/ui/api/users").json()["items"] if u["username"] == username)


def test_a_new_user_is_invited_into_the_groups_ticked_and_a_taken_name_refused(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/users", USERS)
    page.get_by_role("button", name="New User").click()
    wait(page, f'{DIALOG} :text("Email address")', problems)
    dialog = page.locator(DIALOG)
    dialog.get_by_label("Name", exact=True).fill("Nia New")
    choose(dialog.get_by_label("Sex", exact=True), None, "female")
    dialog.get_by_label("Username", exact=True).fill("john")
    dialog.get_by_label("Email address", exact=True).fill("nia@home.lan")
    # A group ticked and unticked is left out; Household, ticked, is kept.
    dialog.get_by_label("Admins").check()
    dialog.get_by_label("Admins").uncheck()
    dialog.get_by_label("Household").check()
    page.click(f"{DIALOG} footer button.primary")
    wait(page, f"{DIALOG} #f-username-err", problems)
    assert (
        page.locator(f"{DIALOG} #f-username-err").inner_text()
        == "Already taken: choose another username."
    )
    dialog.get_by_label("Username", exact=True).fill("nia")
    page.click(f"{DIALOG} footer button.primary")
    wait(page, f'{SAVED_TOAST}:has-text("Invitation sent to nia@home.lan")', problems)
    drawn_row(page, USERS, "Nia New")
    assert page.locator(row(USERS, "Nia New")).locator(".pill").all_inner_texts() == [
        "Household",
        "invited",
    ]
    household_id = next(g["id"] for g in h.c.get("/ui/api/groups").json()["items"]
                        if g["name"] == "Household")  # fmt: skip
    assert user(h, "nia")["groupIds"] == [household_id]
    # Sent again from the row.
    page.locator(row(USERS, "Nia New")).get_by_role("button", name="Resend Invitation").click()
    wait(page, f'{SAVED_TOAST}:has-text("Invitation sent again")', problems)
    assert [p for p in problems if not p.startswith("422 for")] == []
    page.close()


def test_the_active_switch_ends_a_users_sessions_and_brings_them_back(browser, household):
    h = household
    otto = join(h, "otto", "Otto Off")
    page, problems = signed_in(browser, h, "/ui/users", USERS)
    row_by_id(page, USERS, otto["id"])
    page.click("#x-active-otto")
    wait(page, f'{SAVED_TOAST}:has-text("Otto Off is inactive: their sessions ended")', problems)
    wait(page, row(USERS, "Otto Off"), problems, state="detached")
    page.get_by_role("button", name="All, with inactive").click()
    row_by_id(page, USERS, otto["id"])
    assert page.get_attribute("#x-active-otto", "aria-checked") == "false"
    # Turned away at sign-in, they ask to be made active again.
    with client(h.base) as anon:
        body = {"login": "otto", "password": JOINED_PW}
        assert anon.post("/ui/api/reactivation-requests", json=body).status_code == 204
    page.reload()
    asked = '.card:has(h3:has-text("Asked to Be Made Active Again"))'
    wait(page, asked, problems)
    assert page.locator(f"{asked} .pill.warn").inner_text() == "1"
    assert "Otto Off · otto@home.lan" in page.locator(asked).inner_text()
    # Activate, a check: the star is a budget's Make Active, the play glyph Resume's alone.
    activate = page.locator(asked).get_by_role("button", name="Activate", exact=True)
    assert activate.locator("use").get_attribute("href").endswith("#i-check")
    activate.click()
    wait(page, f'{SAVED_TOAST}:has-text("Otto Off is active again")', problems)
    wait(page, asked, problems, state="detached")
    assert user(h, "otto")["active"] is True
    # Put into a group from their own dialog.
    row_by_id(page, USERS, otto["id"]).locator('.row-tool[aria-label^="Edit "]').click()
    wait(page, f"{DIALOG} footer button.primary:enabled", problems)
    page.locator(DIALOG).get_by_label("Household").check()
    page.click(f"{DIALOG} footer button.primary")
    wait(page, f'{SAVED_TOAST}:text-is("Saved")', problems)
    household_id = next(g["id"] for g in h.c.get("/ui/api/groups").json()["items"]
                        if g["name"] == "Household")  # fmt: skip
    assert user(h, "otto")["groupIds"] == [household_id]
    assert problems == []
    page.close()


def test_the_last_admin_cant_be_switched_off(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/users", USERS)
    drawn_row(page, USERS, "admin@home.lan")
    page.click("#x-active-admin")
    words = "Cannot make the last active admin inactive: make someone else an admin first."
    wait(page, f'{SAVED_TOAST}:has-text("{words}")', problems)
    assert page.get_attribute("#x-active-admin", "aria-checked") == "true"
    assert [p for p in problems if not p.startswith("409 for")] == []
    page.close()


REQUEST = {"id": "Sgnup_00000000000000000000000001", "displayName": "Erin Shaw",
           "username": "erin", "email": "erin@shaw.family",
           "confirmedAt": "2026-01-02T10:00:00Z"}  # fmt: skip


def requests_answered(page, answers: dict):
    """Sign-up requests waiting (S10.1.4): one only a sign-up with SMTP set up makes, so its
    list and the answers to its buttons are the test's own."""
    waiting = [dict(REQUEST)]
    sent = []

    def listed(route):
        route.fulfill(json={"items": waiting, "total": len(waiting)})

    def decided(route):
        what = route.request.url.rsplit("/", 1)[1]
        sent.append((what, route.request.post_data_json))
        status, body = answers[what].pop(0)
        if status < 300:
            waiting.clear()
        route.fulfill(status=status, json=body)

    page.route("**/ui/api/signup-requests?*", listed)
    page.route("**/ui/api/signup-requests", listed)
    page.route("**/ui/api/signup-requests/*/approve", decided)
    page.route("**/ui/api/signup-requests/*/reject", decided)
    return sent


def test_a_sign_up_request_is_approved_into_a_group_once_the_password_is_given(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/users", USERS)
    again = {"code": "reauth-required", "detail": "Your password is required again to do this."}
    taken = {"code": "email-taken", "detail": "erin@shaw.family already has an account."}
    sent = requests_answered(
        page, {"approve": [(409, taken), (403, again), (200, {**REQUEST, "groupIds": []})]}
    )
    page.reload()
    card = '.card:has(h3:has-text("Requests"))'
    wait(page, card, problems)
    assert page.locator(f"{card} .pill.warn").inner_text() == "1"
    assert "Erin Shaw · erin@shaw.family" in page.locator(card).inner_text()
    assert "erin · sign-up · " in page.locator(card).inner_text()
    group = next(g for g in h.c.get("/ui/api/groups").json()["items"] if g["name"] == "Household")
    choose(page.get_by_label("Group for Erin Shaw"), None, group["id"])
    page.locator(card).get_by_role("button", name="Approve").click()
    # Refused: its words beside the request.
    wait(page, f'{card} .err:has-text("erin@shaw.family already has an account.")', problems)
    page.locator(card).get_by_role("button", name="Approve").click()
    wait(page, '.dialog:has-text("Your Password Again")', problems)
    page.fill("#f-reauth-password", PASSWORD)
    page.get_by_role("button", name="Continue").click()
    wait(page, f'{SAVED_TOAST}:has-text("Erin Shaw can sign in now")', problems)
    wait(page, card, problems, state="detached")
    assert [s for s in sent if s[0] == "approve"][-1][1] == {"groupIds": [group["id"]]}
    assert [p for p in problems if not p.startswith(("409 for", "403 for"))] == []
    page.close()


def test_a_sign_up_request_turned_down_says_so(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/users", USERS)
    sent = requests_answered(page, {"reject": [(204, None)]})
    page.reload()
    card = '.card:has(h3:has-text("Requests"))'
    wait(page, card, problems)
    page.locator(card).get_by_role("button", name="Reject").click()
    wait(page, f'{SAVED_TOAST}:has-text("Erin Shaw\'s request was turned down")', problems)
    wait(page, card, problems, state="detached")
    assert [s[0] for s in sent] == ["reject"]
    assert problems == []
    page.close()


def test_a_users_two_step_sign_in_is_reset_once_the_password_is_given(browser, household):
    from moolakata.auth import twostep

    h = household
    tess = join(h, "tess", "Tess Twostep")
    c = their_client(h, "tess")
    setup = c.post("/ui/api/profile/two-step").json()
    code = twostep.code_at(setup["secret"], twostep._step())
    r = c.post("/ui/api/profile/two-step/confirm", json={"code": code})
    assert r.status_code == 200, r.text
    c.close()
    page, problems = signed_in(browser, h, "/ui/users", USERS)
    theirs = row_by_id(page, USERS, tess["id"])
    assert theirs.locator(".pill.ok").inner_text() == "two-step"
    theirs.locator('.row-tool[aria-label^="Edit "]').click()
    wait(page, f"{DIALOG} footer button.primary:enabled", problems)
    # The email of one who joined is theirs to change.
    expect(page.locator(f"{DIALOG} #f-email")).to_be_disabled()
    page.get_by_role("button", name="Reset Two-Step").click()
    wait(page, '.dialog:has-text("Reset Two-Step Sign-In")', problems)
    assert "This turns off two-step sign-in for Tess Twostep" in page.locator(DIALOG).inner_text()
    page.get_by_role("button", name="Back").click()
    wait(page, f"{DIALOG} #f-display-name", problems)
    page.get_by_role("button", name="Reset Two-Step").click()
    # The password was given long enough ago to be asked again.
    asked = []

    def first_asks(route):
        if not asked:
            asked.append(route.request.url)
            route.fulfill(
                status=403,
                json={
                    "code": "reauth-required",
                    "detail": "Your password is required again to do this.",
                },
            )
        else:
            route.continue_()

    page.route("**/two-step/reset", first_asks)
    page.get_by_role("button", name="Turn It Off").click()
    wait(page, f"{DIALOG} #f-reauth-password", problems)
    page.fill("#f-reauth-password", "not the password")
    page.get_by_role("button", name="Turn It Off").click()
    wait(page, f'{DIALOG} .notice.bad:has-text("That is not your password.")', problems)
    page.fill("#f-reauth-password", PASSWORD)
    page.get_by_role("button", name="Turn It Off").click()
    wait(page, f'{SAVED_TOAST}:has-text("Two-step sign-in is off for Tess Twostep")', problems)
    wait(page, DIALOG, problems, state="detached")
    assert user(h, "tess")["twoStep"] is False
    assert [p for p in problems if not p.startswith(("403 for", "401 for"))] == []
    page.close()


def test_a_group_is_made_switched_off_and_the_admins_keep_an_admin(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/users", GROUPS)
    page.get_by_role("button", name="New Group").click()
    wait(page, f"{DIALOG} footer button.primary:enabled", problems)
    dialog = page.locator(DIALOG)
    dialog.get_by_label("Name", exact=True).fill("Cousins")
    dialog.get_by_label("John Doe").check()
    page.click(f"{DIALOG} footer button.primary")
    wait(page, f'{SAVED_TOAST}:has-text("Saved")', problems)
    drawn_row(page, GROUPS, "Cousins")
    assert grid_cell(page.locator(row(GROUPS, "Cousins")), 3).inner_text() == "yes"
    # Switched off from its own dialog.
    page.locator(row(GROUPS, "Cousins")).locator(".row-tool").click()
    wait(page, f"{DIALOG} footer button.primary:enabled", problems)
    page.locator(DIALOG).get_by_role("switch", name="Active").click()
    page.click(f"{DIALOG} footer button.primary")
    wait(page, DIALOG, problems, state="detached")
    expect(grid_cell(page.locator(row(GROUPS, "Cousins")), 3)).to_have_text("no")
    # The built-in Admins group: its name fixed, no switch, and its last admin kept.
    drawn_row(page, GROUPS, "Admins").locator(".row-tool").click()
    wait(page, f"{DIALOG} footer button.primary:enabled", problems)
    expect(page.locator(DIALOG).get_by_label("Name", exact=True)).to_be_disabled()
    expect(page.locator(DIALOG).get_by_role("switch", name="Active")).to_have_count(0)
    page.locator(f'{DIALOG} label:has(span.grow:text-is("Admin")) input').uncheck()
    page.click(f"{DIALOG} footer button.primary")
    words = "The Admins group must keep at least one active admin."
    wait(page, f'{DIALOG} fieldset .err:has-text("{words}")', problems)
    page.keyboard.press("Escape")
    assert [p for p in problems if not p.startswith("409 for")] == []
    page.close()


def test_users_that_fail_to_load_say_so(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/", "main")
    page.route("**/ui/api/groups?*", lambda route: route.fulfill(status=500, json={}))
    page.route("**/ui/api/groups", lambda route: route.fulfill(status=500, json={}))
    page.goto(h.base + "/ui/users")
    wait(page, "main .notice.bad", problems)
    expect(page.locator(USERS)).to_have_count(0)
    assert [p for p in problems if "500 for" not in p] == []
    page.close()

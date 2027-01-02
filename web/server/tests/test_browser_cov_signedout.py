"""The pages outside the frame, driven in headless Chromium as a person reaches them (requirements
S10.1): an invitation's link, a reset link, an email change's link, a sign-up's link gone bad,
Forgot password?, the disabled account's request, the two-step code, Sign up, and an address
that names no screen. One server of their own, so the users they make and the sign-ins they
count leave the shared household as it was."""

import re
import time

import httpx
import pytest
from browser import PASSWORD, client, made, open_page, pass_on, start, stop, unlocked, wait
from edits import change, make, save_settings
from jscoverage import keep

from moolakata import words as msg
from moolakata.auth import twostep
from moolakata.config import load
from moolakata.dev.waits import eventually
from moolakata.keys import master, phrase

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_signedout")]

GOOD = "a long enough passphrase"


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    """A server with its first admin, the admin's API client, and links built from its own
    address (S16.1)."""
    base, proc = unlocked(tmp_path_factory.mktemp("signedout"))
    c = client(base)
    made(
        c.post(
            "/ui/api/welcome/admin",
            json={"password": PASSWORD, "email": "admin@home.lan", "displayName": "Admin",
                  "sex": "female"},
        )
    )  # fmt: skip
    made(save_settings(c, {"publicUrl": base}))
    yield base, c
    c.close()
    stop(proc)


def link(c: httpx.Client, to: str, path: str) -> str:
    """The token of the newest kept email to `to` whose link opens `path`. Opening a kept
    email asks for the password again (S13.7.2): a fresh sign-in first."""
    made(c.post("/ui/api/session", json={"login": "admin", "password": PASSWORD}))
    outbox = c.get("/ui/api/settings/email").json()["outbox"]
    for mail in outbox:
        if mail["state"] == "kept" and to in mail["recipient"]:
            text = c.get(f"/ui/api/settings/email/outbox/{mail['id']}").json()["text"]
            found = re.search(r"https?://\S+" + re.escape(path) + r"#(\S+)", text)
            if found:
                return found.group(1)
    raise AssertionError(f"no email to {to} with {path}")


def member(site, username: str, password: str = GOOD) -> dict:
    """A user invited by the admin who has accepted, so they sign in with `password`."""
    base, c = site
    user = made(make(c, "User", displayName=f"{username.title()} Shaw", username=username,
                     email=f"{username}@home.lan", sex="female"))  # fmt: skip
    token = link(c, f"{username}@home.lan", "/ui/welcome")
    with httpx.Client(base_url=base, headers={"Origin": base}) as anon:
        made(anon.post("/ui/api/invitations/accept", json={"token": token, "password": password}))
    return user


def heading(page, text: str):
    page.get_by_role("heading", name=text, exact=True).wait_for()


def sub(page) -> str:
    return page.locator("main.auth .card > p.small").inner_text()


def unexpected(problems: list, *allowed: str) -> list:
    """What went wrong on a page beyond the refusals the test asks for."""
    return [p for p in problems if not any(a in p for a in allowed)]


def test_an_invitations_link_refuses_a_short_password_then_signs_in(site, browser):
    """S10.1.3: a link gone bad says so; a good one greets the person by name with their
    username, refuses a password under the rule at its field, and joins with a good one."""
    base, c = site
    made(make(c, "User", displayName="Erin Shaw", username="erin", email="erin@home.lan",
              sex="female"))  # fmt: skip
    token = link(c, "erin@home.lan", "/ui/welcome")

    page, problems = open_page(browser, base + "/ui/welcome#not-a-token")
    heading(page, "This Link Has Expired")
    assert sub(page) == "Ask an admin to send a new one."
    assert page.get_by_role("link", name="Sign In").get_attribute("href") == "/ui/"
    assert unexpected(problems, "/invitations/lookup") == []
    page.close()

    page, problems = open_page(browser, base + "/ui/welcome#" + token)
    heading(page, "Welcome, Erin Shaw")
    assert sub(page) == "You are invited to Our household's server. Your username is erin."
    page.locator("#f-password").fill("too short")
    page.get_by_role("button", name="Join").click()
    wait(page, "#f-password-err", problems)
    assert page.locator("#f-password-err").inner_text() == msg.text(
        "password-too-short", {"min_length": 12}
    )
    assert page.locator(".notice.bad").count() == 0  # the field says it, not the form too
    page.locator("#f-password").fill(GOOD)
    keep(page)  # joined, the page replaces itself with the app's
    page.get_by_role("button", name="Join").click()
    page.wait_for_url(base + "/ui/")
    wait(page, ".side", problems)
    assert unexpected(problems, "/invitations/accept") == []
    page.close()


def test_a_reset_link_refuses_a_short_password_then_changes_it(site, browser):
    """S10.1.5: the new password is judged at its field; once changed, the page says every
    session ended, and the new password signs in."""
    base, c = site
    member(site, "rosa")
    with httpx.Client(base_url=base, headers={"Origin": base}) as anon:
        assert anon.post("/ui/api/password-reset", json={"login": "rosa"}).status_code == 204
    token = link(c, "rosa@home.lan", "/ui/reset")
    page, problems = open_page(browser, base + "/ui/reset#" + token)
    heading(page, "Choose a New Password")
    page.locator("#f-password").fill("short")
    page.get_by_role("button", name="Change Password").click()
    wait(page, "#f-password-err", problems)
    assert page.locator("#f-password-err").inner_text() == msg.text(
        "password-too-short", {"min_length": 12}
    )
    page.locator("#f-password").fill("another long passphrase")
    page.get_by_role("button", name="Change Password").click()
    heading(page, "Password Changed")
    assert sub(page) == "Every session was signed out. Sign in with the new password."
    page.get_by_role("link", name="Sign In").click()
    page.locator("#f-username-or-email").fill("rosa")
    page.locator("#f-password").fill("another long passphrase")
    page.get_by_role("button", name="Sign In", exact=True).click()
    wait(page, ".side", problems)
    assert unexpected(problems, "/password-reset/confirm") == []
    page.close()


def test_a_reset_link_gone_bad_says_why_on_the_form(site, browser):
    """A token the server doesn't know is refused on the form, in its words."""
    base, _ = site
    page, problems = open_page(browser, base + "/ui/reset#not-a-token")
    heading(page, "Choose a New Password")
    page.locator("#f-password").fill(GOOD)
    page.get_by_role("button", name="Change Password").click()
    wait(page, ".notice.bad", problems)
    said = page.locator(".notice.bad").inner_text()
    assert said and "#f-password-err" not in said
    heading(page, "Choose a New Password")
    assert unexpected(problems, "/password-reset/confirm") == []
    page.close()


def test_an_email_changes_link_confirms_the_new_address_once(site, browser):
    """S10.1.5: the link confirms the new address, which is in use from then on; a link gone
    bad says to ask for a new one in Profile."""
    base, _ = site
    member(site, "nora")
    nora = client(base)
    made(nora.post("/ui/api/session", json={"login": "nora", "password": GOOD}))
    assert (
        nora.post("/ui/api/profile/email", json={"email": "nora.new@home.lan"}).status_code == 204
    )
    _, c = site
    token = link(c, "nora.new@home.lan", "/ui/confirm-email")
    page, problems = open_page(browser, base + "/ui/confirm-email#" + token)
    heading(page, "Email Address Confirmed")
    assert sub(page) == "Your new address is in use from now on."
    assert nora.get("/ui/api/profile").json()["email"] == "nora.new@home.lan"
    assert problems == []
    page.close()
    nora.close()

    page, problems = open_page(browser, base + "/ui/confirm-email#" + token)
    heading(page, "This Link Has Expired")
    assert sub(page) == "Ask for a new one in Profile."
    assert page.get_by_role("link", name="Continue").get_attribute("href") == "/ui/"
    assert unexpected(problems, "/email-change/confirm") == []
    page.close()


def test_a_sign_up_link_gone_bad_says_to_ask_again(site, browser):
    """S10.1.4: a sign-up's link the server doesn't know (or no longer) says so."""
    base, _ = site
    page, problems = open_page(browser, base + "/ui/signup/confirm#not-a-token")
    heading(page, "This Link Has Expired")
    assert sub(page) == "Ask for an account again from the sign-in screen."
    assert page.get_by_role("link", name="Back to Sign In").get_attribute("href") == "/ui/signin"
    assert unexpected(problems, "/signup/confirm") == []
    page.close()


def signed_in(site, browser, path: str):
    base, _ = site
    page, problems = open_page(browser, base + "/ui/")
    page.locator("#f-username-or-email").fill("admin")
    page.locator("#f-password").fill(PASSWORD)
    page.get_by_role("button", name="Sign In", exact=True).click()
    wait(page, ".side", problems)
    page.goto(base + path)
    return page, problems


def test_an_address_that_names_no_screen_says_so_and_leads_home(site, browser):
    base, _ = site
    page, problems = signed_in(site, browser, "/ui/nowhere")
    wait(page, "text=There is nothing here.", problems)
    page.get_by_role("link", name="Back to the dashboard").click()
    page.wait_for_url(base + "/ui/")
    assert problems == []
    page.close()


def test_forgot_password_sends_a_link_whoever_is_named(site, browser):
    """S10.1.5: Back to sign in from the form and from what it said; the answer is the same
    whether or not the account exists."""
    base, _ = site
    page, problems = open_page(browser, base + "/ui/")
    heading(page, "Sign In")
    page.get_by_role("button", name="Forgot password?").click()
    heading(page, "Forgot Password")
    page.get_by_role("button", name="Back to sign in").click()
    heading(page, "Sign In")
    page.get_by_role("button", name="Forgot password?").click()
    page.locator("#f-username-or-email").fill("nobody-here")
    page.get_by_role("button", name="Send Link").click()
    status = page.locator(".notice[role=status]")
    status.wait_for()
    assert status.inner_text() == "If nobody-here has an account here, an email is on its way."
    page.get_by_role("button", name="Back to sign in").click()
    heading(page, "Sign In")
    assert problems == []
    page.close()


def test_a_disabled_account_asks_to_be_made_active_again(site, browser):
    """S10.1.7: signing in to a disabled account turns the card into its request, which refuses
    a blank username at its field in the server's words (S12.15.4, as Sign In does), and then
    says the admins will see it."""
    base, c = site
    user = member(site, "dina")
    row = next(u for u in c.get("/ui/api/users").json()["items"] if u["id"] == user["id"])
    made(change(c, "User", row, active=False))
    page, problems = open_page(browser, base + "/ui/")
    page.locator("#f-username-or-email").fill("dina")
    page.locator("#f-password").fill(GOOD)
    page.get_by_role("button", name="Sign In", exact=True).click()
    heading(page, "This Account Is Disabled")
    assert sub(page) == "An admin switched it off."
    page.locator("#f-username-or-email").fill("")
    page.get_by_role("button", name="Ask to Be Made Active Again").click()
    wait(page, "#f-username-or-email-err", problems)
    assert page.locator("#f-username-or-email-err").inner_text() == msg.text("login-missing")
    assert page.locator(".notice.bad").count() == 0  # at its field, not the form's foot too
    page.locator("#f-username-or-email").fill("dina")
    page.get_by_role("button", name="Ask to Be Made Active Again").click()
    status = page.locator(".notice[role=status]")
    status.wait_for()
    assert status.inner_text() == (
        "If that is a disabled account here, the admins will see your request."
    )
    page.get_by_role("button", name="Back to sign in").click()
    heading(page, "Sign In")
    assert unexpected(problems, "/reactivation-requests") == []
    page.close()


def test_the_two_step_code_switches_to_a_recovery_code_and_back(site, browser):
    """S10.1.6.3: a wrong code is refused at its field; the recovery code's field takes its
    place and back; Back to sign in asks for the password again; an ended token sends the
    person back to sign in, the password asked for again."""
    base, _ = site
    member(site, "tess")
    tess = client(base)
    made(tess.post("/ui/api/session", json={"login": "tess", "password": GOOD}))
    seed = made(tess.post("/ui/api/profile/two-step"))["secret"]
    code = twostep.code_at(seed, int(time.time()) // 30)
    made(tess.post("/ui/api/profile/two-step/confirm", json={"code": code}))
    tess.close()

    page, problems = open_page(browser, base + "/ui/")

    def to_the_code():
        page.locator("#f-username-or-email").fill("tess")
        page.locator("#f-password").fill(GOOD)
        page.get_by_role("button", name="Sign In", exact=True).click()
        heading(page, "Two-Step Sign-In")

    to_the_code()
    assert page.locator("#f-code").get_attribute("autocomplete") == "one-time-code"
    page.locator("#f-code").fill("000000")
    page.get_by_role("button", name="Sign In", exact=True).click()
    wait(page, "#f-code-err", problems)
    assert page.locator("#f-code-err").inner_text() == msg.text("sign-in-code-wrong")
    page.get_by_role("button", name="Use a recovery code").click()
    page.locator("#f-recovery-code").wait_for()
    assert page.locator("#f-code-err").count() == 0  # the code's refusal goes with it
    assert page.locator("#f-recovery-code").get_attribute("inputmode") == "text"
    page.get_by_role("button", name="Use a code from the app").click()
    page.locator("#f-code").wait_for()
    page.get_by_role("button", name="Back to sign in").click()
    heading(page, "Sign In")
    assert page.locator("#f-password").input_value() == ""

    # Five wrong codes end the token (S10.1.6.3): the answer stood in for here, as five
    # wrong codes count toward the address's lockout.
    to_the_code()
    page.route(
        "**/ui/api/session/two-step",
        lambda route: route.fulfill(
            status=401,
            content_type="application/json",
            body='{"status": 401, "code": "two-step-expired", '
            '"detail": "Too many wrong codes. Sign in again."}',
        ),
    )
    page.locator("#f-code").fill("123456")
    page.get_by_role("button", name="Sign In", exact=True).click()
    heading(page, "Sign In")
    # The card says why, in the server's words, and the form starts over from the password.
    said = page.locator("main.auth .notice.bad")
    said.wait_for()
    assert said.inner_text() == "Too many wrong codes. Sign in again."
    assert page.locator("#f-password").input_value() == ""
    assert page.locator("#f-username-or-email").input_value() == "tess"
    page.locator("#f-password").fill(GOOD)
    page.get_by_role("button", name="Sign In", exact=True).click()
    heading(page, "Two-Step Sign-In")
    assert page.locator("#f-code").input_value() == ""
    assert page.locator("main.auth .notice.bad").count() == 0
    assert unexpected(problems, "/ui/api/session/two-step") == []
    page.close()


def test_sign_up_shows_once_open_with_its_domains_and_leads_back(site, browser):
    """S10.1.4: Sign up shows on the sign-in card only while sign-up is open (with SMTP and
    the public address set up); its email field names the domains it takes."""
    base, c = site
    made(save_settings(c, {"smtpHost": "mail.home.lan", "signupEnabled": True,
                           "signupDomains": ["home.lan", "shaw.family"]}))  # fmt: skip
    try:
        page, problems = open_page(browser, base + "/ui/")
        page.get_by_role("button", name="Sign up").click()
        heading(page, "Request Account")
        assert page.locator(".field:has(#f-email) .hint").inner_text() == (
            "Addresses at home.lan and shaw.family."
        )
        page.get_by_role("button", name="Back to sign in").click()
        heading(page, "Sign In")
        assert problems == []
        page.close()
    finally:
        made(save_settings(c, {"smtpHost": None, "signupEnabled": False, "signupDomains": []}))


def test_a_session_ended_elsewhere_says_so_on_the_sign_in_card(site, browser):
    """S13.7: a session that ends while a screen is open (its cookie gone) brings the sign-in
    card back saying the session ended; an account an admin disables meanwhile brings the
    disabled account's card (S10.1.7)."""
    base, c = site
    page, problems = signed_in(site, browser, "/ui/accounts")
    wait(page, ".side", problems)
    page.context.clear_cookies()
    # The next thing the app asks for meets no session. Its live stream may find out first and
    # redraw the frame, so no link of it is waited on: the address moves within the app, as a
    # link's click moves it, and either way the card comes back.
    page.evaluate(
        "() => { history.pushState(null, '', '/ui/budgets');"
        " dispatchEvent(new PopStateEvent('popstate')); }"
    )
    heading(page, "Sign In")
    assert sub(page) == "Your session ended. Sign in again."
    page.close()

    user = member(site, "vera")
    page, problems = open_page(browser, base + "/ui/")
    page.locator("#f-username-or-email").fill("vera")
    page.locator("#f-password").fill(GOOD)
    page.get_by_role("button", name="Sign In", exact=True).click()
    wait(page, ".side", problems)
    row = next(u for u in c.get("/ui/api/users").json()["items"] if u["id"] == user["id"])
    made(change(c, "User", row, active=False))
    # Its sessions end with it, and the page hears so at once (S12.15).
    heading(page, "This Account Is Disabled")
    page.close()


def test_a_new_servers_welcome_offers_a_new_phrase_once_its_own_is_gone(tmp_path, browser):
    """S15.4.4: words typed back for a phrase no longer on offer (twenty newer ones pushed it
    out) offer a new phrase in place of Make Key; a key made meanwhile elsewhere turns
    the welcome into the locked screen, whose phrase opens it to the first admin's setup."""
    import os

    base, proc, _ = start(tmp_path, keyed=False)
    try:
        page, problems = open_page(browser, base + "/ui/")
        page.get_by_role("button", name="Show My Recovery Phrase").click()
        heading(page, "Your Recovery Phrase")
        words = page.locator("ol.phrase li").all_inner_texts()
        page.check("#f-phrase-written")
        page.get_by_role("button", name="Continue", exact=True).click()
        heading(page, "Check What You Wrote")
        for _ in range(20):
            assert httpx.post(base + "/ui/api/welcome/phrase", headers={"Origin": base}).is_success
        fields = page.locator("input[id^=x-word-]")
        for i in range(fields.count()):
            n = int(fields.nth(i).get_attribute("id").removeprefix("x-word-"))
            fields.nth(i).fill(words[n - 1])
        page.get_by_role("button", name="Make Key").click()
        wait(page, ".notice.bad", problems)
        assert (
            page.locator(".notice.bad")
            .inner_text()
            .startswith(msg.text("phrase-gone", {"what": "words"}))
        )
        assert page.get_by_role("button", name="Make Key").count() == 0
        page.get_by_role("button", name="Show New Phrase").click()
        heading(page, "Your Recovery Phrase")
        words = page.locator("ol.phrase li").all_inner_texts()
        page.check("#f-phrase-written")
        page.get_by_role("button", name="Continue", exact=True).click()
        heading(page, "Check What You Wrote")
        key = os.urandom(16)
        master.create_keyring(load(tmp_path / "moolakata.toml"), key)
        for i in range(fields.count()):
            n = int(fields.nth(i).get_attribute("id").removeprefix("x-word-"))
            fields.nth(i).fill(words[n - 1])
        page.get_by_role("button", name="Make Key").click()
        heading(page, "The Server Is Locked")
        page.locator("#f-recovery-phrase").fill(" ".join(phrase.to_words(key)))
        page.get_by_role("button", name="Unlock").click()
        heading(page, "Set Up the Admin Account")
        assert unexpected(problems, "/ui/api/welcome/key") == []
        page.close()
        # The new database's first backup runs once it opens: a stop waits for it.
        log = tmp_path / "server.log"
        eventually(lambda: "made and verified" in log.read_text(), timeout=60, what="the backup")
    finally:
        stop(proc)


def test_a_locked_server_says_why_its_last_unlock_failed(tmp_path, browser):
    """S15.4.3: the locked screen says why the last unlock could not open the store, its words
    after the reason, above the phrase to try again (screens/locked.js). The failure is stood in
    for in the server's answer, as making the store fail to open would take its files."""
    import json

    base, proc, _ = start(tmp_path, keyed=True)
    try:
        page, problems = open_page(browser, base + "/ui/")

        def failed(route):
            if route.request.method != "GET":
                route.continue_()
                return
            got = pass_on(route)
            body = {**got.json(), "error": "the database file is not this server's"}
            route.fulfill(response=got, body=json.dumps(body))

        page.route("**/ui/api/unlock", failed)
        page.reload()
        heading(page, "The Server Is Locked")
        notice = page.locator('.notice.bad[role="status"]')
        wait(page, '.notice.bad[role="status"]', problems)
        assert (
            notice.inner_text() == "The last unlock failed: the database file is not this server's"
        )
        assert page.locator("#f-recovery-phrase").is_visible()
        assert problems == []
        page.close()
    finally:
        stop(proc)

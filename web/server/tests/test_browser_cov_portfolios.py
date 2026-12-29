"""Portfolios and the portfolio dialog driven in headless Chromium (requirements S5.1,
S12.2.4): what is shared with a user says by whom and how far, a writer of a shared portfolio
changes its name but not its accounts, an account no longer shared is refused at the accounts
when saved, and a list that fails to load says why. A user is invited for the tests, and what
is shared with them is undone after."""

import json
import re

import httpx
import pytest
from browser import PASSWORD, RESET_RETRIES, asked_discard, made, open_page, signed_in, wait
from edits import make, remove, share
from playwright.sync_api import expect

from moolakata.dev.waits import until

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_portfolios")]

PW = "a long passphrase for pia"


def escaped(page, dialog) -> None:
    """Escape closes `dialog`, through Discard when it asks first (S12.15.6): whichever comes
    is waited for, never read at once."""
    page.keyboard.press("Escape")
    discard = asked_discard(page)
    until(page, lambda: discard.is_visible() or dialog.count() == 0, what="closed or asked")
    if discard.is_visible():
        discard.click()
    expect(dialog).to_have_count(0)


@pytest.fixture(scope="module")
def pia(household):
    """Pia, who reads the Retirement portfolio and the checking account, and may change the
    Joint portfolio, made for her."""
    h = household
    made(h.c.post("/ui/api/session", json={"login": "admin", "password": PASSWORD}))
    user = made(make(h.c, "User", displayName="Pia Lund", username="pia", email="pia@home.lan",
                     sex="female"))  # fmt: skip
    written = [m for m in h.c.get("/ui/api/settings/email").json()["outbox"]
               if m["state"] == "kept"]  # fmt: skip
    [mail] = [m for m in written if "pia@home.lan" in m["recipient"]]
    text = h.c.get(f"/ui/api/settings/email/outbox/{mail['id']}").json()["text"]
    token = re.search(r"https?://\S+#(\S+)", text).group(1)
    with httpx.Client(base_url=h.base, verify=False, headers={"Origin": h.base}) as anon:
        made(anon.post("/ui/api/invitations/accept", json={"token": token, "password": PW}))
    joint = made(make(h.c, "Portf", name="Joint", accountIds=[h.extra["brokerage"]["id"]]))
    given = [("portfolio", h.extra["portfolio"]["id"], "read"), ("portfolio", joint["id"], "write"),
             ("account", h.checking["id"], "read")]  # fmt: skip
    for kind, item, level in given:
        made(share(h.c, kind, item, users={user["id"]: level}))
    user["joint"] = joint
    yield user
    for kind, item, _ in given:
        made(share(h.c, kind, item, users={user["id"]: "none"}))
    made(remove(h.c, "Portf", h.c.get(f"/ui/api/portfolios/{joint['id']}").json(), confirm=True))


def as_pia(browser, h, path: str, ready: str):
    page, problems = open_page(browser, h.base + "/ui/")
    r = page.request.post(h.base + "/ui/api/session", data={"login": "pia", "password": PW},
                          headers={"Origin": h.base}, max_retries=RESET_RETRIES)  # fmt: skip
    assert r.ok, r.text()
    page.goto(h.base + path)
    wait(page, ready, problems)
    return page, problems


def card(page, name: str):
    return page.locator("a.card", has=page.locator("h3", has_text=name))


def test_portfolios_shared_with_me_say_by_whom_and_how_far(browser, household, pia):
    h = household
    page, problems = as_pia(browser, h, "/ui/portfolios", "a.card")
    mine = card(page, "All my accounts")
    assert mine.locator(".small.dim").inner_text() == "Your accounts, and shared ones you count"
    assert mine.locator(".mark").count() == 0
    read = card(page, "Retirement").locator(".mark")
    assert read.get_attribute("data-tip") == "Shared with me by Admin (read)"
    # Its account isn't shared with her, but it is named to her all the same (S10.3.4): the
    # count is of every account it is built from, its figures only of hers (S5.1.1).
    assert card(page, "Retirement").locator(".small.dim").inner_text() == "1 account"
    write = card(page, "Joint").locator(".mark")
    assert write.get_attribute("data-tip") == "Shared with me by Admin (write)"
    assert read.locator("[aria-label=read]").count() + write.locator("[aria-label=write]").count()
    assert problems == []
    page.close()


def test_a_writer_of_a_shared_portfolio_changes_its_name_not_its_accounts(browser, household, pia):
    """S5.1: only the owner chooses the accounts; the writer's dialog has none to choose, and
    the name saves though the writer sees none of its accounts (S5.1.1)."""
    h = household
    joint = pia["joint"]
    page, problems = as_pia(browser, h, f"/ui/portfolios/{joint['id']}", "h1, h2")
    page.get_by_role("button", name="Edit", exact=True).click()
    wait(page, ".dialog #f-name", problems)
    assert page.locator(".dialog legend", has_text="Accounts").count() == 0
    page.locator(".dialog #f-name").fill("Joint savings")
    page.locator(".dialog footer button.primary").click()
    wait(page, ".dialog", problems, state="detached")
    assert h.c.get(f"/ui/api/portfolios/{joint['id']}").json()["name"] == "Joint savings"
    page.close()


def test_a_refusal_at_a_field_the_dialog_doesnt_draw_shows_in_its_bar(browser, household, pia):
    """S12.15.4: a reason that belongs to a field the dialog has none of (the accounts, in a
    writer's portfolio dialog) is said in the bar under its title, in the server's words. The
    save's answer stands in for the refusal."""
    h = household
    joint = pia["joint"]
    refused = json.dumps({
        "status": 422, "code": "save-refused",
        "detail": "Nothing was saved: not every change is accepted.",
        "errors": [{"field": "accountIds", "code": "owner-only",
                    "message": "Only the owner chooses the accounts.", "id": joint["id"]}],
    })  # fmt: skip
    page, problems = as_pia(browser, h, f"/ui/portfolios/{joint['id']}", "h1, h2")
    page.get_by_role("button", name="Edit", exact=True).click()
    dialog = page.locator(".dialog")
    wait(page, ".dialog #f-name", problems)
    page.route(
        "**/ui/api/save",
        lambda route: route.fulfill(status=422, content_type="application/json", body=refused),
    )
    dialog.locator("#f-name").fill("Joint fund")
    dialog.locator("footer button.primary").click()
    said = dialog.locator(".info-bar[role=alert]", has_text="Only the owner chooses the accounts.")
    said.wait_for()
    # The field the dialog does not draw is named by its words already: no label (S12.15.4).
    assert said.inner_text().strip() == "Only the owner chooses the accounts."
    assert dialog.locator(".err").count() == 0, "no field of the dialog's holds it"
    page.unroute("**/ui/api/save")
    escaped(page, page.locator(".dialog"))
    assert [p for p in problems if "/ui/api/save" not in p] == []
    page.close()


def test_new_portfolio_refuses_an_account_no_longer_shared_at_the_accounts(browser, household, pia):
    """S5.1, S12.15.4: an account shared when the dialog opened and not when it is saved is
    refused at the accounts, in the server's words; closing the dialog makes nothing."""
    h = household
    page, problems = as_pia(browser, h, "/ui/portfolios", "a.card")
    page.get_by_role("button", name="New Portfolio").click()
    dialog = page.locator(".dialog")
    wait(page, ".dialog fieldset .list-item", problems)
    checking = dialog.locator("label.list-item", has_text="Checking")
    assert checking.locator(".pill").inner_text() == "shared"
    dialog.locator("#f-name").fill("Pia's")
    checking.locator("input[type=checkbox]").check()
    made(share(h.c, "account", h.checking["id"], users={pia["id"]: "none"}))
    try:
        dialog.locator("footer button.primary").click()
        wait(page, ".dialog fieldset .err", problems)
        assert dialog.locator("fieldset .err").inner_text() == (
            "Must be accounts you own or that are shared with you."
        )
    finally:
        made(share(h.c, "account", h.checking["id"], users={pia["id"]: "read"}))
    checking.locator("input[type=checkbox]").uncheck()
    escaped(page, page.locator(".dialog"))
    assert page.url == h.base + "/ui/portfolios"
    assert [p for p in problems if "/ui/api/save" not in p] == []
    page.close()


def test_new_portfolio_saved_opens_its_page(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/portfolios", "a.card")
    page.get_by_role("button", name="New Portfolio").click()
    dialog = page.locator(".dialog")
    wait(page, ".dialog fieldset .list-item", problems)
    dialog.locator("#f-name").fill("Short term")
    dialog.locator("label.list-item", has_text="Savings").locator("input").check()
    dialog.locator("label.list-item", has_text="Savings").locator("input").uncheck()
    dialog.locator("label.list-item", has_text="Savings").locator("input").check()
    dialog.locator("footer button.primary").click()
    page.wait_for_url(re.compile(r".*/ui/portfolios/Portf_\w+$"))
    pid = page.url.rsplit("/", 1)[1]
    try:
        got = h.c.get(f"/ui/api/portfolios/{pid}").json()
        assert got["name"] == "Short term"
        assert got["accountIds"] == [h.extra["savings"]["id"]]
    finally:
        made(remove(h.c, "Portf", h.c.get(f"/ui/api/portfolios/{pid}").json(), confirm=True))
    assert problems == []
    page.close()


def test_a_list_that_fails_to_load_says_why(browser, household):
    h = household
    failed = json.dumps({"status": 500, "code": "internal", "detail": "Something broke.",
                         "errorId": "err_t"})  # fmt: skip
    page, problems = signed_in(browser, h, "/ui/accounts", ".side")
    page.route(
        re.compile(r".*/ui/api/portfolios(\?.*)?$"),
        lambda route: route.fulfill(status=500, content_type="application/json", body=failed),
    )
    page.locator(".side").get_by_role("link", name="Portfolios").click()
    wait(page, ".notice.bad", problems)
    assert page.locator(".notice.bad").inner_text() == "Something broke. (err_t)"
    assert [p for p in problems if "/ui/api/portfolios" not in p] == []
    page.close()

"""The app's frame driven in headless Chromium: the server's word that a new alert came, with
none open to name, says so (S12.11.4); its word that the session ended goes to sign-in
(S12.6); an account switched off meanwhile shows This Account Is Disabled (S10.3); a route
that would move a filed year's gains asks first, naming the amounts, and No sends nothing
again (S2.8.2); the theme that follows the system changes with it (S12.1.5). The server's
words are its answers, stood in for."""

import json

import pytest
from browser import pass_on, signed_in, wait
from playwright.sync_api import expect

from moolakata.dev.waits import until

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_app")]


def events(page, *said: tuple[str, str]) -> None:
    """The event stream answered with `said`, (event, data) each, once."""
    body = "".join(f"event: {e}\ndata: {d}\n\n" for e, d in said)
    sent = []

    def answer(route):
        if sent:
            return route.abort()
        sent.append(1)
        return route.fulfill(status=200, content_type="text/event-stream", body=body)

    page.route("**/ui/api/events", answer)


def test_a_new_alert_with_none_open_and_the_session_ending(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/accounts", "main")
    page.route(
        "**/ui/api/alerts",
        lambda route: route.fulfill(
            status=200, content_type="application/json", body=json.dumps({"open": [], "closed": []})
        ),
    )
    events(page, ("alert", "{}"), ("session", "{}"))
    page.reload()
    page.locator(".toast", has_text="A new alert").wait_for()
    wait(page, 'input[autocomplete="username"]', problems)
    assert problems == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()


def test_an_account_switched_off_meanwhile_shows_it_is_disabled(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/accounts", "main")
    off = json.dumps({"status": 401, "code": "account-disabled", "detail": "Switched off."})
    page.route(
        "**/ui/api/budgets*",
        lambda route: route.fulfill(status=401, content_type="application/json", body=off),
    )
    page.locator(".side").get_by_role("link", name="Budgets").click()
    wait(page, 'text="This Account Is Disabled"', problems)
    assert [p for p in problems if "401 for" not in p] == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()


def _closed_year(move: str) -> dict:
    """A closed year's refusal as the server answers it (S2.8.2): its words, values and pieces,
    each year's move an entry of a list (S17.3.11)."""
    from moolakata import questions
    from moolakata import words as msg

    values = {"moves": [msg.entry("entry.year-move", year=2025, move=move)], "n": 1,
              "deleted": "no"}  # fmt: skip
    return {"confirm": [questions.asked("", "question.filed-gains-changed", values)]}


@pytest.mark.parametrize(
    ("amounts", "said"),
    [(["1234.50"], _closed_year("1234.50")), ([], _closed_year("0"))],
)
def test_a_route_that_moves_a_filed_year_asks_first(browser, household, amounts, said):
    h = household

    def some(route):
        got = pass_on(route)
        route.fulfill(response=got, body=json.dumps({**got.json(), "uncategorized": 2}))

    sent = []

    def closed(route):
        sent.append(route.request.headers.get("x-confirm"))
        body = {"status": 409, "code": "confirmation-needed", "years": [2025], **said}
        route.fulfill(
            status=409, content_type="application/problem+json", body=json.dumps(body, default=str)
        )

    page, problems = signed_in(browser, h, "/ui/accounts", "main")
    page.route("**/ui/api/rules", some)
    page.route("**/ui/api/rules/apply", closed)
    page.goto(h.base + "/ui/transactions/rules")
    page.click('button:has-text("Apply to 2 Uncategorized")')
    ask = page.locator('.dialog-ask-box.question[data-code="question.filed-gains-changed"]')
    ask.wait_for()
    shown = " ".join(ask.inner_text().split())
    assert ("$1,234.50" in shown) == bool(amounts), shown
    ask.get_by_role("button", name="Cancel").click()
    wait(page, ".dialog-ask-box", problems, state="detached")
    assert len(sent) == 1
    assert [p for p in problems if "409 for" not in p] == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()


def test_a_theme_that_follows_the_system_changes_with_it(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/accounts", "main")
    page.add_init_script("localStorage.setItem('mk-theme', JSON.stringify('system'))")
    page.emulate_media(color_scheme="dark")
    page.reload()
    wait(page, "main", problems)
    theme = "document.documentElement.dataset.theme"
    until(page, f"{theme} === 'dark'")
    page.emulate_media(color_scheme="light")
    until(page, f"{theme} === 'light'")
    page.emulate_media(color_scheme="dark")
    until(page, f"{theme} === 'dark'")
    assert problems == []
    page.close()


# ---------- a module that did not load (S17.3.4) ----------

# The notice, by its code: its words made from the table when they load, and Reload.
NOT_LOADED = '[data-code="module-not-loaded"]'
SCREEN_WORDS = (
    "Screen not loaded: the connection to the server dropped while it came (reload the page)"
)
PART_WORDS = (
    "Part of the page not loaded: the connection to the server dropped while it came "
    "(reload the page)"
)


def _cut(page, *patterns: str) -> list:
    """Each module at `patterns` cut off at every fetch, as a dropped connection does, until
    `_lift` takes the routes away: each fetch cut, in order."""
    cut = []

    def answer(route):
        cut.append(route.request.url)
        route.abort("internetdisconnected")

    for p in patterns:
        page.route(p, answer)
    return cut


def _reloaded(page, said, *patterns: str) -> None:
    """The routes lifted, then the notice's Reload pressed: what the page ran is kept first, as
    the page's own reload takes its scripts' coverage with it."""
    import jscoverage

    for p in patterns:
        page.unroute(p)
    jscoverage.keep(page)
    said.get_by_role("button", name="Reload", exact=True).click()


def test_a_screen_whose_module_did_not_load_says_so_and_reload_draws_it(browser, household):
    """The browser keeps a failed import() for the page's life, so a screen whose module was
    cut off says so in its place, by its code, with Reload; Reload once the connection is back
    draws the screen."""
    h = household
    page, problems = signed_in(browser, h, "/ui/", "main")
    cut = _cut(page, "**/screens/alerts.js")
    page.locator(".side").get_by_role("link", name="Alerts").click()
    said = page.locator(f"main {NOT_LOADED}")
    expect(said).to_contain_text(SCREEN_WORDS)
    assert len(cut) == 1, "fetched once: the browser keeps the failure"
    _reloaded(page, said, "**/screens/alerts.js")
    wait(page, 'main .card h3:text-is("Open")', problems)
    expect(page.locator(NOT_LOADED)).to_have_count(0)
    assert problems == []
    page.close()


def test_a_notice_whose_words_do_not_load_either_is_reload_alone(browser, household):
    """The notice's words come from the table, loaded when it is drawn; a page whose table was
    cut off too draws Reload alone, and Reload draws the screen."""
    h = household
    page, problems = signed_in(browser, h, "/ui/", "main")
    both = ("**/screens/alerts.js", "**/kit/words.js")
    _cut(page, *both)
    page.goto(h.base + "/ui/alerts")
    said = page.locator(f"main {NOT_LOADED}")
    said.get_by_role("button", name="Reload", exact=True).wait_for()
    expect(said.locator(".grow")).to_have_text("")
    _reloaded(page, said, *both)
    wait(page, 'main .card h3:text-is("Open")', problems)
    assert [p for p in problems if "Failed to fetch dynamically imported" not in p] == []
    page.close()


def test_a_tab_whose_module_did_not_load_says_so_in_its_place(browser, household):
    """A part loaded after the first paint (an account's Reconcile tab) whose module was cut
    off says so in its place, the rest of the screen as it is; Reload draws it."""
    h = household
    page, problems = signed_in(browser, h, "/ui/", "main")
    _cut(page, "**/screens/account-reconcile.js")
    page.goto(f"{h.base}/ui/accounts/{h.checking['id']}/reconcile")
    said = page.locator(f"main {NOT_LOADED}")
    expect(said).to_contain_text(PART_WORDS)
    expect(page.locator("main .tabs")).to_be_visible()
    _reloaded(page, said, "**/screens/account-reconcile.js")
    wait(page, 'main h3:has-text("Balance Checks")', problems)
    assert problems == []
    page.close()


def test_a_dialog_whose_module_did_not_load_says_so_in_a_dialogs_frame(browser, household):
    """A dialog loaded at its use (a projection's Share) whose module was cut off says so in a
    dialog's frame, which Close takes away; opened again it says so again, and its Reload
    draws the page, where the dialog opens."""
    h = household
    retire = h.extra["retire"]
    # Cut before the screen opens: its dialogs' modules load ahead, at its first quiet moment.
    page, problems = signed_in(browser, h, "/ui/", "main")
    _cut(page, "**/components/share.js")
    page.goto(f"{h.base}/ui/projections/{retire['id']}")
    wait(page, "text=Retire at 62", problems)
    share = page.get_by_role("button", name="Share", exact=True)
    frame = page.get_by_role("dialog", name="Not loaded")
    share.click()
    expect(frame.locator(NOT_LOADED)).to_contain_text(PART_WORDS)
    frame.get_by_role("button", name="Close", exact=True).click()
    expect(frame).to_have_count(0)
    share.click()
    said = frame.locator(NOT_LOADED)
    expect(said).to_contain_text(PART_WORDS)
    _reloaded(page, said, "**/components/share.js")
    wait(page, "text=Retire at 62", problems)
    page.get_by_role("button", name="Share", exact=True).click()
    wait(page, ".dialog", problems)
    expect(frame).to_have_count(0)
    assert problems == []
    page.close()


def test_the_overlays_whose_modules_did_not_load_say_so_where_the_toasts_are(browser, household):
    """The kit's dialogs, menus and pickers, loaded at the first quiet moment, cut off (the
    menus' module): none opens until a reload, said where the toasts are; Reload draws the
    page, where a dialog opens."""
    h = household
    retire = h.extra["retire"]
    page, problems = signed_in(browser, h, f"/ui/projections/{retire['id']}", "text=Retire at 62")
    _cut(page, "**/kit/menu.js")
    page.reload()
    said = page.locator(f".toasts {NOT_LOADED}")
    expect(said).to_contain_text(PART_WORDS)
    _reloaded(page, said, "**/kit/menu.js")
    wait(page, "text=Retire at 62", problems)
    expect(page.locator(NOT_LOADED)).to_have_count(0)
    page.get_by_role("button", name="Share", exact=True).click()
    wait(page, ".dialog", problems)
    assert problems == []
    page.close()

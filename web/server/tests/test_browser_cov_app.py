"""The app's frame driven in headless Chromium: the server's word that a new alert came, with
none open to name, says so (S12.11.4); its word that the session ended goes to sign-in
(S12.6); an account switched off meanwhile shows This Account Is Disabled (S10.3); a route
that would move a filed year's gains asks first, naming the amounts, and No sends nothing
again (S2.8.2); the theme that follows the system changes with it (S12.1.5). The server's
words are its answers, stood in for."""

import json

import pytest
from browser import pass_on, signed_in, wait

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
    from moolakata import words as msg

    values = {"moves": [msg.entry("said-year-move", year=2025, move=move)], "n": 1,
              "deleted": "no"}  # fmt: skip
    return {"detail": msg.text("closed-year", values), "values": msg.wire("closed-year", values),
            "parts": msg.wire_parts("closed-year", values)}  # fmt: skip


@pytest.mark.parametrize(
    ("amounts", "said"),
    [
        (["1234.50"], _closed_year("1234.50")),
        ([], {"detail": "This changes the realized gains of 2025."}),
        ([], {"detail": None}),
    ],
)
def test_a_route_that_moves_a_filed_year_asks_first(browser, household, amounts, said):
    h = household

    def some(route):
        got = pass_on(route)
        route.fulfill(response=got, body=json.dumps({**got.json(), "uncategorized": 2}))

    sent = []

    def closed(route):
        sent.append(route.request.headers.get("x-confirm"))
        body = {"status": 409, "code": "closed-year", "years": [2025], **said}
        route.fulfill(
            status=409, content_type="application/problem+json", body=json.dumps(body, default=str)
        )

    page, problems = signed_in(browser, h, "/ui/accounts", "main")
    page.route("**/ui/api/rules", some)
    page.route("**/ui/api/rules/apply", closed)
    page.goto(h.base + "/ui/transactions/rules")
    page.click('button:has-text("Apply to 2 Uncategorized")')
    ask = page.get_by_role("alertdialog", name="Change a Filed Year?")
    ask.wait_for()
    shown = " ".join(ask.inner_text().split())
    assert ("$1,234.50" in shown) == bool(amounts), shown
    ask.get_by_role("button", name="No").click()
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

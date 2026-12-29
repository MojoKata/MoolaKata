"""The frame driven in headless Chromium against the seeded dev server (requirements S12.1,
S12.10.1, S17.10): the households that share with you, listed from the avatar's menu; and a
new version of the server, which asks for a reload."""

import json

import pytest
from browser import pass_on
from devapp import visit
from playwright.sync_api import expect

from moolakata.dev.waits import until

# Its tests share one page and its dev server, one after another.
pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_frame")]


def test_the_avatar_lists_the_households_that_share_with_you(page):
    visit(page, "/ui/")
    page.get_by_role("button", name="Linked households").click()
    menu = page.get_by_role("menu")
    item = menu.get_by_role("menuitem").first
    expect(item).to_contain_text("Jeremy & Candace")
    expect(item).to_contain_text("items shared with you · synced")
    page.locator(".topbar h1").click()  # a click elsewhere closes it
    expect(menu).to_have_count(0)
    # A household sharing one item says so in the singular.

    def one(route):
        v = pass_on(route).json()
        v["items"][0]["items"] = 1
        route.fulfill(json=v)

    page.route("**/ui/api/linked", one)
    visit(page, "/ui/")
    page.get_by_role("button", name="Linked households").click()
    expect(menu.get_by_role("menuitem").first).to_contain_text("1 item shared with you")
    page.locator(".topbar h1").click()
    expect(menu).to_have_count(0)
    page.unroute_all(behavior="ignoreErrors")
    assert page.problems == []


def test_a_new_version_asks_for_a_reload(page):
    """S17.10: the stream's hello names another version: the frame offers a reload."""
    hello = "event: hello\ndata: " + json.dumps({"version": "99.0.0", "badges": {}}) + "\n\n"
    page.route(
        "**/ui/api/events",
        lambda route: route.fulfill(body=hello, content_type="text/event-stream"),
    )
    visit(page, "/ui/")
    reload = page.get_by_role("button", name="New Version: Reload")
    expect(reload).to_be_visible()
    page.unroute_all()
    # The page's own reload answered 204, so its document stays: what it ran, the click's
    # handler too, is taken as the test's reload leaves it.
    held = []

    def hold(route):
        if route.request.is_navigation_request() and not held:
            held.append(route.request.url)
            route.fulfill(status=204)
        else:
            route.fallback()

    page.route("**/ui/**", hold)
    reload.click()
    until(page, lambda: held, what="the page reloads itself")
    page.unroute_all()
    page.reload()
    expect(page.locator(".side")).to_be_visible()
    expect(reload).to_have_count(0)
    assert page.problems == []

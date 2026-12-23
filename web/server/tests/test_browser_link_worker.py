"""A linked copy's release, as the screens show it, against the seeded dev server (requirements
S11.7.3, S11.10, S12.10.6): Settings › Linked Servers says whether doe-parents' release runs
here, with Allow Downloads while downloads aren't allowed, and *waiting for an unlock* at the
inbox's cap; the household's window says what's missing while no worker can run it. The
server's answers are changed in the page, so no release is fetched."""

import json

import pytest
from browser import GRID_ROWS
from devapp import api_items, toast, visit, wait_guide
from playwright.sync_api import expect

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("link_worker")]

COPIES = '.card:has(h3:text-is("Linked Copies"))'


def _links(page, **copy) -> list[str]:
    """Settings' list of links answered with doe-parents' copy changed; returns what was
    posted to Allow Downloads."""
    posted: list[str] = []

    def listed(route):
        r = route.fetch()
        body = r.json()
        for link in body["links"]:
            if link.get("linkedCopy") and link["peerName"] == "doe-parents":
                link["linkedCopy"].update(copy)
        route.fulfill(response=r, body=json.dumps(body))

    def allow(route):
        posted.append(route.request.url)
        route.fallback()

    page.route("**/ui/api/settings/links", listed)
    page.route("**/ui/api/settings/links/*/downloads", allow)
    return posted


def test_settings_says_a_release_cant_show_yet_and_allows_downloads(page):
    posted = _links(
        page,
        release="1.6.0",
        releaseState="no-consent",
        releaseMissing="allow downloads in Settings › Linked Servers",
        downloadsAllowed=False,
    )
    try:
        visit(page, "/ui/settings/links")
        row = page.locator(f"{COPIES} {GRID_ROWS}", has_text="doe-parents")
        line = row.locator('[data-help="its-release"]')
        expect(line).to_contain_text("MoolaKata 1.6.0")
        expect(line.locator(".pill")).to_have_text("can’t show yet")
        line.get_by_role("button", name="Allow Downloads").click()
        toast(page, "Downloads allowed: fetching the release doe-parents runs")
        assert len(posted) == 1
    finally:
        page.unroute("**/ui/api/settings/links")
        page.unroute("**/ui/api/settings/links/*/downloads")
    assert page.problems == []


def test_settings_says_a_release_runs_here_and_a_full_inbox_waits_for_an_unlock(page):
    _links(page, waitingForUnlock=True, waiting=1000)
    try:
        visit(page, "/ui/settings/links")
        row = page.locator(f"{COPIES} {GRID_ROWS}", has_text="doe-parents")
        expect(row.locator('[data-help="its-release"] .pill')).to_have_text("ready")
        expect(row.get_by_role("button", name="Allow Downloads")).to_have_count(0)
        expect(row.locator('[data-help="waiting-for-an-unlock"] .pill')).to_have_text(
            "waiting for an unlock"
        )
    finally:
        page.unroute("**/ui/api/settings/links")
    assert page.problems == []


def test_the_window_says_whats_missing_while_no_worker_can_run_its_release(page):
    (home,) = api_items(page, "/ui/api/linked")
    link = home["linkId"]

    def state(route):
        r = route.fetch()
        body = r.json()
        body.update(release="1.6.0", releaseMissing="a release more than 12 months old isn't shown")
        route.fulfill(response=r, body=json.dumps(body))

    page.route(f"**/ui/api/linked/{link}", state)
    try:
        visit(page, f"/ui/linked/{link}/")
        card = page.locator('.content [data-help="cant-show"]')
        expect(card).to_contain_text(
            "doe-parents runs MoolaKata 1.6.0, which this server can’t show yet: "
            "a release more than 12 months old isn't shown."
        )
        expect(page.locator(".side nav .nav-item")).to_have_count(0)
        expect(page.locator(".topbar h1")).to_contain_text("Can’t Show Yet")
        wait_guide(page, "linked-cant-show")
    finally:
        page.unroute(f"**/ui/api/linked/{link}")
    assert page.problems == []

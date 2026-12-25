"""A linked copy's release, as the screens show it, against the seeded dev server (requirements
S11.7.3, S11.10, S12.10.6): Settings › Linked Servers says whether doe-parents' release runs
here, with Allow Downloads while downloads aren't allowed, and *inbox full* (waiting for an
unlock) at the inbox's cap; the household's window says what's missing while no worker can run
it. The server's answers are changed in the page, so no release is fetched."""

import json
import re

import pytest
from browser import GRID_ROWS, pass_on
from devapp import api_items, toast, visit, wait_guide
from playwright.sync_api import expect

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("link_worker")]

COPIES = '.card:has(h3:text-is("Linked Copies"))'


def _unroute(page) -> None:
    """This test's changed answers taken off, any still running let finish, so the next test's
    never meet them (Settings asks for its list again as it reloads)."""
    page.unroute_all(behavior="wait")


def _links(page, **copy) -> list[str]:
    """Settings' list of links answered with doe-parents' copy changed; returns what was
    posted to Allow Downloads."""
    posted: list[str] = []

    def listed(route):
        r = pass_on(route)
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
        expect(line.locator(".pill")).to_have_text("cannot show yet")
        line.get_by_role("button", name="Allow Downloads").click()
        toast(page, "Downloads allowed for doe-parents: fetching MoolaKata 1.6.0")
        assert len(posted) == 1
    finally:
        _unroute(page)
    assert page.problems == []


def test_settings_says_a_release_runs_here_and_a_full_inbox_waits_for_an_unlock(page):
    _links(page, inboxFull="inbox full: waiting for an unlock", waiting=1000)
    try:
        visit(page, "/ui/settings/links")
        row = page.locator(f"{COPIES} {GRID_ROWS}", has_text="doe-parents")
        expect(row.locator('[data-help="its-release"] .pill')).to_have_text("ready")
        expect(row.get_by_role("button", name="Allow Downloads")).to_have_count(0)
        pill = row.locator('[data-help="inbox-full"] .pill')
        expect(pill).to_have_text("inbox full")
        expect(pill).to_have_attribute("data-tip", re.compile(r"^Waiting for an unlock: "))
    finally:
        _unroute(page)
    assert page.problems == []


def test_settings_says_a_full_inbox_waits_for_what_its_release_is_missing(page):
    # S11.9.5.4, S11.10.4: at the cap with no worker for its release, unlocked or not, the
    # pill says what applying the inbox needs.
    _links(page, inboxFull="inbox full: allow downloads in Settings › Linked Servers", waiting=1000)
    try:
        visit(page, "/ui/settings/links")
        row = page.locator(f"{COPIES} {GRID_ROWS}", has_text="doe-parents")
        pill = row.locator('[data-help="inbox-full"] .pill')
        expect(pill).to_have_text("inbox full")
        expect(pill).to_have_attribute(
            "data-tip",
            "No more data is pulled until its changes are applied, which needs the release "
            "doe-parents runs: allow downloads in Settings › Linked Servers. What is shared and "
            "removed still arrives, and the next pull after the changes are applied carries on "
            "from here.",
        )
    finally:
        _unroute(page)
    assert page.problems == []


def test_settings_says_a_full_inbox_its_worker_couldnt_apply_is_tried_again(page):
    # S11.9.5.3, S11.9.5.5: unlocked with its release ready, a full inbox waits on its worker,
    # which couldn't start or open the copy; each exchange tries again.
    _links(page, inboxFull="inbox full: its worker could not apply it", waiting=1000)
    try:
        visit(page, "/ui/settings/links")
        row = page.locator(f"{COPIES} {GRID_ROWS}", has_text="doe-parents")
        expect(row.locator('[data-help="its-release"] .pill')).to_have_text("ready")
        pill = row.locator('[data-help="inbox-full"] .pill')
        expect(pill).to_have_text("inbox full")
        expect(pill).to_have_attribute(
            "data-tip",
            "No more data is pulled until its changes are applied: its worker could not apply "
            "them, and each exchange tries again. What is shared and removed still arrives, and "
            "the next pull after the changes are applied carries on from here.",
        )
    finally:
        _unroute(page)
    assert page.problems == []


def test_settings_says_a_locked_full_inbox_waits_for_an_unlock_and_its_release(page):
    # S11.9.5.5: locked, and no worker for its release, the pill names both steps, the unlock
    # first.
    both = "inbox full: waiting for an unlock, and allow downloads in Settings › Linked Servers"
    _links(page, inboxFull=both, waiting=1000)
    try:
        visit(page, "/ui/settings/links")
        row = page.locator(f"{COPIES} {GRID_ROWS}", has_text="doe-parents")
        pill = row.locator('[data-help="inbox-full"] .pill')
        expect(pill).to_have_attribute(
            "data-tip",
            "Waiting for an unlock, and for the release doe-parents runs: allow downloads in "
            "Settings › Linked Servers. No more data is pulled until its changes are applied. "
            "What is shared and removed still arrives, and the next pull after the changes are "
            "applied carries on from here.",
        )
    finally:
        _unroute(page)
    assert page.problems == []


def test_the_window_says_whats_missing_while_no_worker_can_run_its_release(page):
    (home,) = api_items(page, "/ui/api/linked")
    link = home["linkId"]

    def state(route):
        r = pass_on(route)
        body = r.json()
        body.update(release="1.6.0-dev", releaseMissing="it is not a published release")
        body.update(inboxFull="inbox full: it is not a published release", waiting=1000)
        route.fulfill(response=r, body=json.dumps(body))

    page.route(f"**/ui/api/linked/{link}", state)
    try:
        visit(page, f"/ui/linked/{link}/")
        card = page.locator('.content [data-help="cant-show"]')
        expect(card).to_contain_text(
            "doe-parents runs MoolaKata 1.6.0-dev, which this server cannot show yet: "
            "it is not a published release."
        )
        # Its sync line at the inbox's cap says what applying it needs (S11.9.5.5, S12.10.6).
        expect(card.locator("p.small")).to_have_text(
            re.compile(r"^synced .+ · inbox full: it is not a published release$")
        )
        expect(page.locator(".side nav .nav-item")).to_have_count(0)
        expect(page.locator(".topbar h1")).to_contain_text("Cannot Show Yet")
        wait_guide(page, "linked-cant-show")
    finally:
        _unroute(page)
    assert page.problems == []


NOTICE = "doe-parents runs MoolaKata 1.2.0 from March 2025: ask them to update"


def test_an_old_release_is_shown_with_its_notice_in_settings_and_its_window(page):
    from moolakata.dev.seed_links import words

    _links(page, release="1.2.0", releaseNotice=NOTICE)
    try:
        visit(page, "/ui/settings/links")
        row = page.locator(f"{COPIES} {GRID_ROWS}", has_text="doe-parents")
        expect(row.locator('[data-help="its-release"] .pill')).to_have_text("ready")
        expect(row.locator('[data-help="old-release"]')).to_have_text(NOTICE)
    finally:
        _unroute(page)
    (home,) = api_items(page, "/ui/api/linked")
    link = home["linkId"]

    def state(route):
        r = pass_on(route)
        body = r.json()
        body.update(release="1.2.0", releaseNotice=NOTICE)
        route.fulfill(response=r, body=json.dumps(body))

    def drawn_by_it(route):
        # The window's page as 1.2.0's own would be (S11.10.1): this server's files, named
        # as that release's, so the page doesn't ask for its release's own page again.
        r = pass_on(route)
        html = re.sub(r'(name="mk-version" content=")[^"]*', r"\g<1>1.2.0", r.text())
        route.fulfill(response=r, body=html)

    page.route(f"**/ui/api/linked/{link}", state)
    page.route(f"**/ui/linked/{link}/", drawn_by_it)
    try:
        visit(page, f"/ui/linked/{link}/")
        if page.locator(".locked-card").count():
            page.fill("#f-access-key", words())
            page.get_by_role("button", name="Open").click()
        expect(page.locator(".content .peer-strip")).to_be_visible()
        expect(page.locator(".content .notice.attention")).to_contain_text(NOTICE)
    finally:
        _unroute(page)
    assert page.problems == []

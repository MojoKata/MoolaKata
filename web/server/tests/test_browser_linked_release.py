"""A linked window drawn by its source's release, in headless Chromium (requirements S11.10.1,
S12.10.3, S12.10.4): locked, this server's own page asks for the access key; once it opens,
the page is asked for again and comes from the release's worker, every file it loads from
that release's own path, under a policy that refuses anything else, and the window draws.

The release is a fixture: this checkout's pages, marked, installed as a release's bundle
would install them, its worker running this server's own code. Every request the page sends
is answered by a test server signed in as jane, at https://mk.test, the origin its policy
names."""

import datetime as dt
import json
import shutil
from urllib.parse import urlsplit

import pytest
from browser import browser  # noqa: F401 - the fixture
from conftest import BUILD, put_release
from playwright.sync_api import expect
from test_copies import setup  # noqa: F401 - the fixture
from test_link_worker import _jane_id, _set, _shared, _words

from moolakata import paths
from moolakata.dev.waits import until
from moolakata.links import workers
from moolakata.releases import catalog, this_arch
from moolakata.ui import linked

pytestmark = [
    pytest.mark.browser,
    pytest.mark.xdist_group("linked_release"),
    pytest.mark.skipif(this_arch() is None, reason="no release is built for this machine"),
]

FIXTURE = "1.6.0"
ORIGIN = "https://mk.test"
# What a request may carry to the server, as the page sent it.
SENT = ("accept", "content-type", "if-match", "idempotency-key", "x-moolakata-confirm")
DROPPED = ("content-encoding", "content-length", "transfer-encoding")


@pytest.fixture
def release(server, monkeypatch):
    """This checkout's pages as the fixture release's, marked, installed where a bundle's go:
    its entry's id."""
    at = dt.datetime(2026, 6, 1, tzinfo=dt.UTC)
    entry = put_release(server, FIXTURE, published=at)
    d = catalog.folder(server.config.data_dir, entry)
    shutil.copytree(
        paths.UI, d / "ui", ignore=shutil.ignore_patterns("tests", "mockup", "*.tgz", "shots")
    )
    index = d / "ui" / "index.html"
    index.write_text(
        index.read_text().replace(
            "<title>", '<meta name="mk-fixture" content="1.6.0, its own pages">\n    <title>'
        )
    )
    own = workers.command(server, server.version)
    monkeypatch.setattr(
        workers, "command", lambda srv, v, e=None: own if e in (None, entry) else None
    )
    return entry


def _served_by(client):
    """A route handler answering every request from `client`, as the server would, but the
    page's reload of itself (S11.10.1) while `answer.hold` is set: that is answered 204, so its
    document stays for the test to take what it ran (`_reloaded_itself`). Nothing of the page
    can be read from here: a page's call made in the handler of its own navigation waits on
    that navigation, which waits on the handler."""
    pages = []

    def answer(route):
        req = route.request
        url = urlsplit(req.url)
        if req.is_navigation_request():
            if pages and answer.hold:
                answer.hold = False
                answer.held.append(url.path)
                route.fulfill(status=204)
                return
            pages.append(url.path)
        if url.path == "/ui/api/events":
            # The live stream's hello alone: a test client answers a whole response, never
            # one that stays open.
            hello = json.dumps({"version": FIXTURE, "badges": {}})
            route.fulfill(
                status=200,
                headers={"content-type": "text/event-stream", "cache-control": "no-store"},
                body=f"retry: 60000\nevent: hello\ndata: {hello}\n\n",
            )
            return
        headers = {k: v for k, v in req.headers.items() if k.lower() in SENT}
        r = client.request(
            req.method,
            url.path + (f"?{url.query}" if url.query else ""),
            headers=headers,
            content=req.post_data_buffer,
        )
        kept = {k: v for k, v in r.headers.items() if k.lower() not in DROPPED}
        route.fulfill(status=r.status_code, headers=kept, body=r.content)

    answer.hold, answer.held = False, []
    return answer


def _reloaded_itself(page, answer) -> None:
    """Once the page asked to reload itself, held by `answer`: what its document ran taken
    (the reload's own wrapper, `jscoverage`), and the reload made."""
    until(page, lambda: answer.held, timeout=30, what="the page reloads itself")
    page.reload()


def test_an_opened_window_is_drawn_by_its_sources_release(server, setup, release, browser):  # noqa: F811
    link_id, admin, jane, _ = setup
    _set(server, link_id, peerVersion=FIXTURE, peerBuild=BUILD)
    words = _words(admin, link_id)
    base = f"{ORIGIN}/ui/linked/{link_id}/v/{FIXTURE}/"
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    problems, loaded = [], []
    page.on("pageerror", lambda e: problems.append(f"page error: {e}"))
    page.on("console", lambda m: m.type == "error" and problems.append(f"console: {m.text}"))
    page.on(
        "request",
        lambda r: (
            r.resource_type in ("script", "stylesheet", "font", "image") and loaded.append(r.url)
        ),
    )
    served = _served_by(jane)
    page.route("**/*", served)
    try:
        page.goto(f"{ORIGIN}/ui/linked/{link_id}/")
        card = page.locator(".locked-card")
        expect(card.get_by_role("button", name="Open")).to_be_visible()
        version = page.locator('meta[name="mk-version"]')
        expect(version).to_have_attribute("content", server.version)
        loaded.clear()
        page.fill("#f-access-key", words)
        served.hold = True
        card.get_by_role("button", name="Open").click()
        _reloaded_itself(page, served)
        expect(page.locator(".peer-strip")).to_be_visible()
        expect(version).to_have_attribute("content", FIXTURE)
        expect(page.locator('meta[name="mk-fixture"]')).to_have_count(1)
        expect(page.locator('meta[name="mk-base"]')).to_have_attribute(
            "content", base.removeprefix(ORIGIN).rstrip("/")
        )
        files = [u for u in loaded if not u.startswith(("data:", "blob:"))]
        assert files, "its files loaded"
        assert all(u.startswith(base) for u in files), [u for u in files if not u.startswith(base)]
        assert workers.workers(server).by_release[release].proc.poll() is None
        # Something shared with jane, as an applied change leaves it, drawn by its screens.
        _shared(server, link_id, _jane_id(jane))
        page.reload()
        expect(page.locator(".side nav .nav-item", has_text="Accounts")).to_be_visible()
        expect(version).to_have_attribute("content", FIXTURE)
    finally:
        page.close()
    assert problems == []


def test_a_window_its_release_couldnt_draw_says_so(server, setup, release, browser, monkeypatch):  # noqa: F811
    """Its release's page asked for again and this server's own given once more (its worker
    couldn't give it): the window says so, and reads nothing of the copy."""
    link_id, admin, jane, _ = setup
    _set(server, link_id, peerVersion=FIXTURE, peerBuild=BUILD)
    r = jane.post(f"/ui/api/linked/{link_id}/unlock", json={"words": _words(admin, link_id)})
    assert r.status_code == 200, r.text
    monkeypatch.setattr(linked, "release_page", lambda request, link_id: None)
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    problems, asked = [], []
    page.on("pageerror", lambda e: problems.append(f"page error: {e}"))
    page.on("request", lambda r: "/items" in r.url and asked.append(r.url))
    served = _served_by(jane)
    served.hold = True
    page.route("**/*", served)
    try:
        page.goto(f"{ORIGIN}/ui/linked/{link_id}/")
        _reloaded_itself(page, served)
        failed = page.locator(".content .notice.bad")
        expect(failed).to_have_text("Version 1.6.0 could not draw this window: reload the page.")
        expect(page.locator('meta[name="mk-version"]')).to_have_attribute("content", server.version)
        assert asked == [], "nothing of the copy read by another release's code"
    finally:
        page.close()
    assert problems == []

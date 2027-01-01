"""A linked window drawn by its source's release, in headless Chromium (requirements S11.10.1,
S12.10.3, S12.10.4): locked, this server's own page asks for the access key; once it opens,
the page is asked for again and comes from the release's worker, every file it loads from
that release's own path, under a policy that refuses anything else, and the window draws. A
file is the document's that was in the page when it was asked for: one this server's own page
asks for late (its help pane's Markdown, held until the access key is typed) is never counted
as the release's.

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
from moolakata import words as msg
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
# What a document loads as files: what its policy and its release's path govern.
FILES = ("script", "stylesheet", "font", "image")


class Documents:
    """The files each document of a page asks for, told apart by the navigation that commits
    the next: a request belongs to the document in the page when it is sent, so one the page
    before sends late (a module its `import()` reaches) is never the next one's. A 204 to a
    reload commits nothing, so the document asking stays."""

    def __init__(self, page):
        self.files: list[list[str]] = [[]]
        self.expected = False
        page.on("request", self._asked)
        page.on("framenavigated", lambda f: f == page.main_frame and self._committed())

    def _asked(self, r) -> None:
        if r.resource_type in FILES and not r.url.startswith(("data:", "blob:")):
            self.files[-1].append(r.url)

    def _committed(self) -> None:
        # A navigation within the document (its router's) commits none: only the one expected.
        if self.expected:
            self.expected = False
            self.files.append([])

    def expect_next(self) -> None:
        self.expected = True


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


def _served_by(page, client, stall=()):
    """A route handler of `page` answering every request from `client`, as the server would,
    but the page's reload of itself (S11.10.1) while `answer.hold` is set: that is answered
    204, so its document stays for the test to take what it ran (`_reloaded_itself`); and a
    request for a path in `stall`, which waits until `answer.let_go()`. Nothing of the page can
    be read from here: a page's call made in the handler of its own navigation waits on that
    navigation, which waits on the handler. A request the browser is done with, finished or
    failed (a navigation answered 204 is aborted), is in `answer.ended`."""
    pages, stalled = [], []

    def answer(route):
        req = route.request
        url = urlsplit(req.url)
        if url.path in answer.stall:
            stalled.append(route)
            return
        if req.is_navigation_request():
            if pages and answer.hold:
                answer.hold = False
                answer.held.append(req)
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

    def let_go():
        answer.stall = set()
        while stalled:
            answer(stalled.pop(0))

    answer.hold, answer.held, answer.stall, answer.let_go = False, [], set(stall), let_go
    answer.ended = []
    page.on("requestfinished", lambda r: answer.ended.append(r))
    page.on("requestfailed", lambda r: answer.ended.append(r))
    page.route("**/*", answer)
    return answer


def _reloaded_itself(page, answer, documents=None) -> None:
    """Once the page asked to reload itself, held by `answer`, and the browser is done with
    that navigation: what its document ran taken (the reload's own wrapper, `jscoverage`), and
    the reload made, the next document's files told apart from then on. A reload made while
    the held navigation is still ending is aborted by its end (`ERR_ABORTED`), which Playwright
    reads as the reload's own."""
    until(page, lambda: answer.held, timeout=30, what="the page reloads itself")
    held = answer.held[-1]
    until(page, lambda: held in answer.ended, timeout=30, what="its held reload ends")
    if documents:
        documents.expect_next()
    page.reload()


def test_an_opened_window_is_drawn_by_its_sources_release(server, setup, release, browser):  # noqa: F811
    link_id, admin, jane, _ = setup
    _set(server, link_id, peerVersion=FIXTURE, peerBuild=BUILD)
    words = _words(admin, link_id)
    base = f"{ORIGIN}/ui/linked/{link_id}/v/{FIXTURE}/"
    own = f"/ui/v/{server.version}/components/"
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    problems = []
    page.on("pageerror", lambda e: problems.append(f"page error: {e}"))
    page.on("console", lambda m: m.type == "error" and problems.append(f"console: {m.text}"))
    documents = Documents(page)
    # This server's own page draws its help pane, whose Markdown (and term.js, which it
    # imports) comes after the access key is asked for: late, but its own page's.
    served = _served_by(page, jane, stall={own + "markdown.js"})
    try:
        page.goto(f"{ORIGIN}/ui/linked/{link_id}/")
        card = page.locator(".locked-card")
        expect(card.get_by_role("button", name="Open")).to_be_visible()
        version = page.locator('meta[name="mk-version"]')
        expect(version).to_have_attribute("content", server.version)
        page.fill("#f-access-key", words)
        served.let_go()
        until(
            page,
            lambda: any(u.endswith(own + "term.js") for u in documents.files[0]),
            what="this server's page asks for its help pane's term.js",
        )
        served.hold = True
        card.get_by_role("button", name="Open").click()
        _reloaded_itself(page, served, documents)
        expect(page.locator(".peer-strip")).to_be_visible()
        expect(version).to_have_attribute("content", FIXTURE)
        expect(page.locator('meta[name="mk-fixture"]')).to_have_count(1)
        expect(page.locator('meta[name="mk-base"]')).to_have_attribute(
            "content", base.removeprefix(ORIGIN).rstrip("/")
        )
        assert len(documents.files) == 2, "this server's page, then the release's"
        files = documents.files[1]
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
    served = _served_by(page, jane)
    served.hold = True
    try:
        page.goto(f"{ORIGIN}/ui/linked/{link_id}/")
        _reloaded_itself(page, served)
        failed = page.locator(".content .notice.bad")
        expect(failed).to_have_text(msg.text("linked-window-failed", {"release": "1.6.0"}))
        expect(page.locator('meta[name="mk-version"]')).to_have_attribute("content", server.version)
        assert asked == [], "nothing of the copy read by another release's code"
    finally:
        page.close()
    assert problems == []

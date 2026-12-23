"""The browser app's coverage from the browser tests (requirements S17.5.8): when MK_JS_COVERAGE
names a directory, every page the tests open in Chromium records V8's precise coverage, and
before it closes, each of the app's files it ran is written there in the form `deno test
--coverage` writes, so `deno coverage` reads both together.

Pages are found by wrapping Playwright's `new_page` and `close`: a page opened another way (a
pop-up) is not measured. A page's `goto` and `reload` take what it ran first, since the
document it leaves takes its scripts' coverage with it."""

import contextlib
import json
import os
import re
import uuid
from pathlib import Path

from moolakata import paths
from moolakata.dev.settled import SETTLED

UI = paths.UI

_started: set = set()
# The app's own files, under /ui/v/<version>/, or a linked window's release's under
# /ui/linked/<id>/v/<version>/ (S11.10.1): a test's fixture release serves this checkout's.
SERVED = re.compile(r"/ui/(?:linked/[^/]+/)?v/[^/]+/([^?#]*)")


def _start(page) -> None:
    cdp = page.context.new_cdp_session(page)
    cdp.send("Profiler.enable")
    cdp.send("Profiler.startPreciseCoverage", {"callCount": True, "detailed": True})
    page._mk_coverage = cdp
    _started.add(page)


def _take(page, out: Path, leaving: bool = True) -> None:
    """The page's coverage so far, of the app's own files (`SERVED`); a page staying open
    (navigating on) keeps being measured."""
    if page not in _started or page.is_closed():
        return
    if leaving:
        _started.discard(page)
    # Settled first, as browser.wait() does, so a page counts the same each run; a page gone
    # elsewhere or never settling gives what ran.
    with contextlib.suppress(Exception):
        page.wait_for_function(SETTLED, timeout=5_000)
    try:
        scripts = page._mk_coverage.send("Profiler.takePreciseCoverage")["result"]
    except Exception:  # a page that crashed has nothing to give
        return
    for sc in scripts:
        m = SERVED.search(sc["url"])
        rel = m[1] if m else ""
        if not rel or rel.startswith("vendor/") or not (UI / rel).is_file():
            continue
        sc["url"] = (UI / rel).as_uri()
        (out / f"{uuid.uuid4()}.json").write_text(json.dumps(sc))


def keep(page) -> None:
    """What the page ran so far, taken now: before a step of the page's own that leaves its
    document (a `location.replace`), which takes its scripts' coverage with it."""
    out = os.environ.get("MK_JS_COVERAGE")
    if out:
        _take(page, Path(out), leaving=False)


def install() -> None:
    out = os.environ.get("MK_JS_COVERAGE")
    if not out:
        return
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    from playwright.sync_api import Browser, BrowserContext, Page

    def opened(new_page):
        def wrapped(self, *a, **kw):
            page = new_page(self, *a, **kw)
            _start(page)
            return page

        return wrapped

    def closing(close, pages):
        def wrapped(self, *a, **kw):
            for page in pages(self):
                _take(page, out)
            return close(self, *a, **kw)

        return wrapped

    Browser.new_page = opened(Browser.new_page)
    BrowserContext.new_page = opened(BrowserContext.new_page)
    Page.close = closing(Page.close, lambda p: [p])

    def navigating(go):
        def wrapped(self, *a, **kw):
            if "/ui/" in self.url:  # a blank page has run nothing of the app's yet
                _take(self, out, leaving=False)
            return go(self, *a, **kw)

        return wrapped

    Page.goto = navigating(Page.goto)
    Page.reload = navigating(Page.reload)
    BrowserContext.close = closing(BrowserContext.close, lambda c: list(c.pages))
    Browser.close = closing(Browser.close, lambda b: [p for c in b.contexts for p in c.pages])

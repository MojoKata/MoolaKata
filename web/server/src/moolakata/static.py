"""The browser app's files (requirements S17.3) and the public demo.

The app is served under /ui/v/<version>/, with a one-year cache in a release; a build between
releases (a -dev version) and the dev server send no-cache, since their files change under one
version. Its page, index.html, is templated with the version and a fresh nonce for the import
map, and never cached. Any other path under /ui is a screen of the app, so it gets the page
too. /demo serves the hand-written clickable mockup under a sandbox of its own.

A linked household's window (/ui/linked/<id>/) is drawn by its source's release (S11.10.1):
its page and its files, under /ui/linked/<id>/v/<version>/, come from that release's worker
(`ui/linked.py`); this server's own page draws it while it is locked or can't show yet, and
always for a source on this server's own release.
"""

import secrets
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response

from . import pages, paths
from .errors import Problem
from .pages import KIT_NOT_SERVED, RELEASE, SERVED_DIRS, TYPES, YEAR  # noqa: F401 - its rules

DEMO_CSP = (
    "sandbox allow-scripts allow-popups; default-src 'none'; "
    "script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; "
    "font-src data:; connect-src 'none'; form-action 'none'; base-uri 'none'; "
    "frame-ancestors 'none'"
)


def page_csp(nonce: str) -> str:
    return (
        f"default-src 'self'; script-src 'self' 'nonce-{nonce}'; style-src 'self'; "
        "img-src 'self' data: blob:; connect-src 'self'; font-src 'self'; object-src 'none'; "
        "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    )


def release_csp(origin: str, base: str, link_id: str, nonce: str) -> str:
    """A linked window drawn by its source's release (S11.10.1, S17.3.3): its scripts, styles
    and fonts from that release's files alone, so this server's own never load in it; its
    requests to this server's API and those files; its pictures from them and the copy's
    documents. A source with a path is matched by its prefix, and on its origin whether the
    page is http or https."""
    files = f"{origin}{base}/"
    return (
        f"default-src 'none'; script-src {files} 'nonce-{nonce}'; style-src {files}; "
        f"img-src {files} {origin}/ui/api/linked/{link_id}/ data: blob:; "
        f"connect-src {origin}/ui/api/ {files}; font-src {files}; object-src 'none'; "
        "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    )


class Static:
    def __init__(self, version: str, dev: bool, ui: Path = paths.UI, demo: Path = paths.DEMO):
        self.version = version
        self.dev = dev
        self.ui = ui.resolve()
        self.demo = demo
        self.template = (ui / "index.html").read_text()
        self._cache: dict[Path, bytes] = {}

    def shots(self) -> bool:
        return pages.has_shots(self.ui)

    def page(self) -> HTMLResponse:
        # 18 random bytes (144 bits): a size S17.3.3 doesn't name.
        nonce = secrets.token_urlsafe(18)  # pragma: no mutate
        html = pages.fill(
            self.template,
            version=self.version,
            base=f"/ui/v/{self.version}",
            nonce=nonce,
            dev=self.dev,
            shots=self.shots(),
        )
        return HTMLResponse(
            html,
            headers={
                "Cache-Control": "no-store",
                "Content-Security-Policy": page_csp(nonce),
            },
        )

    def file(self, version: str, rel: str) -> Response:
        if version != self.version:
            # A page from before an upgrade asking for an old file: the update pill reloads it.
            raise Problem(
                404,
                "old-version",
                "This page is not from the app's current version: reload it.",
                headers={"Cache-Control": "no-store"},
            )
        target = pages.served(self.ui, rel)
        if target is None:
            raise Problem(404, "not-found", "Not found")
        # Served from memory, on the event loop: a file read on a worker thread would wait
        # behind the API's requests when they are busy, and the page couldn't load.
        if self.dev:
            body = target.read_bytes()
        else:
            body = self._cache.get(target)
            if body is None:
                body = self._cache[target] = target.read_bytes()
        return Response(
            body,
            media_type=TYPES[target.suffix],
            headers={"Cache-Control": pages.cache(self.version, self.dev)},
        )

    def demo_page(self) -> Response:
        if not self.demo.is_file():
            raise Problem(404, "not-found", "The demo is not part of this installation.")
        return FileResponse(
            self.demo,
            media_type="text/html; charset=utf-8",
            headers={
                "Cache-Control": "no-cache",
                "Content-Security-Policy": DEMO_CSP,
            },
        )


def router(static: Static) -> APIRouter:
    from .ui import linked

    r = APIRouter(include_in_schema=False)

    @r.get("/")
    def root():
        return RedirectResponse("/ui/", status_code=307)

    @r.get("/demo")
    def demo():
        return static.demo_page()

    @r.get("/ui")
    def ui_root():
        return RedirectResponse("/ui/", status_code=307)

    # Async, so a file is served on the event loop (`Static.file`): a plain def runs on a
    # worker thread, behind the API's requests.
    @r.get("/ui/v/{version}/{rel:path}")
    async def ui_file(version: str, rel: str):
        return static.file(version, rel)

    @r.api_route("/ui/api/{rest:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"])
    def api_unknown(rest: str):
        # Registered after every API route (app.py includes this router last).
        raise Problem(404, "not-found", "Not found")

    @r.get("/ui/linked/{link_id}/v/{version}/{rel:path}")
    def linked_file(link_id: str, version: str, rel: str, request: Request):
        return linked.release_file(request, link_id, version, rel)

    @r.get("/ui/linked/{link_id}")
    @r.get("/ui/linked/{link_id}/{rest:path}")
    def linked_page(link_id: str, request: Request, rest: str = ""):
        return linked.release_page(request, link_id) or static.page()

    @r.get("/ui/{rest:path}")
    def ui_page(rest: str):
        return static.page()

    return r

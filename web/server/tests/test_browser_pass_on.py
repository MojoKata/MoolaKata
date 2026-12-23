"""A request a test sends through Playwright, passed on from a route (`browser.pass_on`) or
sent from a page's own `request` (requirements S17.5), survives the server closing the
kept-alive connection it goes out on, as Hypercorn closes one idle for 5 s: the close is forced
here, on every connection's second request, so the race a busy runner meets now and then
happens every time. (See GH #770)"""

import ast
import socket
import threading
from pathlib import Path

import pytest
from browser import pass_on
from playwright.sync_api import Error as PlaywrightError
from test_waits import TEST_DIRS, calls

from moolakata import paths

THIS = Path(__file__).name


class Closing:
    """An HTTP server that answers each connection's first request, kept alive, and drops the
    connection on its second unanswered: with a FIN ("socket hang up") or a RST
    ("read ECONNRESET"), the two ways CI met it."""

    def __init__(self, reset: bool):
        self.reset = reset
        self.answered: list[str] = []
        self.dropped = 0
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.base = f"http://127.0.0.1:{self.listener.getsockname()[1]}"
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self) -> None:
        while True:
            try:
                conn, _ = self.listener.accept()
            except OSError:
                return  # closed: the test is over
            threading.Thread(target=self.connection, args=(conn,), daemon=True).start()

    def connection(self, conn: socket.socket) -> None:
        with conn:
            first = read_request(conn)
            if not first:
                return
            self.answered.append(first)
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nKeep-Alive: timeout=60\r\n"
                         b"Content-Type: text/plain\r\n\r\nok")  # fmt: skip
            if not read_request(conn):
                return
            self.dropped += 1
            if self.reset:
                # A linger of 0 s: the close sends a RST, not a FIN.
                conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\1\0\0\0\0\0\0\0")

    def close(self) -> None:
        self.listener.close()


def read_request(conn: socket.socket) -> str:
    """A request's first line, read up to the end of its head ('' when the client closed)."""
    got = b""
    while b"\r\n\r\n" not in got:
        chunk = conn.recv(4096)
        if not chunk:
            return ""
        got += chunk
    return got.split(b"\r\n", 1)[0].decode()


def drive(browser, server: Closing, fetch) -> tuple[list[str], list[str]]:
    """Two requests the page sends one after the other, each routed and passed on by `fetch`:
    what the page got, and what passing them on raised."""
    page = browser.new_page()
    raised: list[str] = []

    def through(route):
        if "/api/" not in route.request.url:
            route.fulfill(body="<p>page</p>", content_type="text/html")
            return
        try:
            route.fulfill(response=fetch(route))
        except PlaywrightError as e:
            raised.append(str(e))
            route.abort()

    page.route("**/*", through)
    try:
        page.goto(server.base + "/")
        got = [
            page.evaluate("(u) => fetch(u).then((r) => r.text(), () => 'failed')", server.base + u)
            for u in ("/api/one", "/api/two")
        ]
    finally:
        page.close()
    return got, raised


@pytest.mark.browser
@pytest.mark.parametrize("reset", [False, True], ids=["hang up", "reset"])
def test_a_request_passed_on_is_sent_again_when_its_connection_drops(browser, reset):
    server = Closing(reset)
    try:
        got, raised = drive(browser, server, pass_on)
    finally:
        server.close()
    assert got == ["ok", "ok"], raised
    # The second went out on the first's connection, was dropped, and was sent again.
    assert server.dropped == 1
    assert server.answered == ["GET /api/one HTTP/1.1", "GET /api/two HTTP/1.1"]


@pytest.mark.browser
@pytest.mark.parametrize("reset", [False, True], ids=["hang up", "reset"])
def test_a_bare_route_fetch_fails_on_the_dropped_connection(browser, reset):
    # The case above, without the helper: what CI met (GH #770), so the server above drops a
    # connection the way that breaks a request.
    server = Closing(reset)
    try:
        got, raised = drive(browser, server, lambda route: route.fetch())
    finally:
        server.close()
    assert got == ["ok", "failed"]
    assert len(raised) == 1
    assert "socket hang up" in raised[0] or "ECONNRESET" in raised[0], raised


# What Playwright's request context sends, by the name it is called by.
SENDS = {"get", "post", "put", "patch", "delete", "head", "fetch"}


def _from_request(node) -> bool:
    """A call on a request context (`page.request.post`), not a route's."""
    v = node.func.value
    return isinstance(v, ast.Attribute) and v.attr == "request"


def _imported(path: Path) -> set[str]:
    """The names a file binds by importing them (`from moolakata.releases import catalog`)."""
    return {
        (a.asname or a.name).split(".")[0]
        for node in ast.walk(ast.parse(path.read_text(), str(path)))
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for a in node.names
    }


def fetches(path: Path) -> list[int]:
    """Where a route's request is fetched (`route.fetch`), not a module's own `fetch`
    (`catalog.fetch`), which is no route's."""
    modules = _imported(path)
    return [
        n.lineno
        for name, n in calls(path)
        if name == "fetch"
        and not _from_request(n)
        and not (isinstance(n.func.value, ast.Name) and n.func.value.id in modules)
    ]


def bare_requests(path: Path) -> list[int]:
    """Where a request context sends without being told to send again on a reset."""
    return [
        n.lineno
        for name, n in calls(path)
        if name in SENDS
        and isinstance(n.func, ast.Attribute)
        and _from_request(n)
        and not any(k.arg == "max_retries" for k in n.keywords)
    ]


def scanned() -> list[Path]:
    files = sorted(
        p
        for d in TEST_DIRS
        for p in d.rglob("*.py")
        if "__pycache__" not in p.parts and p.name not in (THIS, "browser.py")
    )
    assert len(files) > 100, "the tests are where this looks for them"
    return files


def test_every_request_passed_on_goes_through_the_helper():
    """A test passes a routed request on with `pass_on`, never `route.fetch` of its own."""
    bare = [f"{p.relative_to(paths.ROOT)}:{n}" for p in scanned() for n in fetches(p)]
    assert bare == [], f"pass a routed request on with browser.pass_on: {bare}"
    # browser.py's own is the helper's, and only that.
    assert len(fetches(Path(__file__).parent / "browser.py")) == 1


def test_every_request_a_page_sends_is_sent_again_on_a_reset():
    """`page.request` sends on the same kept-alive connections as `route.fetch`: each call
    says `max_retries=RESET_RETRIES`."""
    files = [*scanned(), Path(__file__).parent / "browser.py"]
    bare = [f"{p.relative_to(paths.ROOT)}:{n}" for p in files for n in bare_requests(p)]
    assert bare == [], f"send it with max_retries=RESET_RETRIES: {bare}"


def test_the_scan_finds_each_way_to_send(tmp_path):
    src = tmp_path / "t.py"
    src.write_text(
        "route.fetch()\nr.fetch(url)\npage.request.post(u)\npage.context.request.get(u)\n"
        "page.request.fetch(u)\npage.request.post(u, max_retries=RESET_RETRIES)\n"
        "pass_on(route)\nhttpx.post(u)\nfrom moolakata.releases import catalog\n"
        "catalog.fetch(srv, v)\n"
    )
    assert fetches(src) == [1, 2]
    assert bare_requests(src) == [3, 4, 5]

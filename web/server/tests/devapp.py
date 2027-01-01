"""A seeded dev server and jane's pages on it, for the browser tests that drive the whole app
(test_app.py, test_app_guides.py): opening a screen as a person would, and checking a
screen's or a dialog's guide (S12.7.6)."""

import contextlib
import json
import re
import subprocess
import sys
import time
from collections import deque
from pathlib import Path

import httpx
import pytest
from browser import SERVER_LOG, press_in_dialog, reserved_port

from moolakata.dev.settled import SETTLED, TRACK_FETCHES, WAITING
from moolakata.dev.waits import eventually, idle, until

# A failed request shows in the console without its address; failed responses are checked by
# address instead, where the session check before signing in may answer 401.
LOAD_FAILED = re.compile(r"Failed to load resource")
EXPECTED_FAILURES = re.compile(r"/ui/api/session$")
# The API allows a session 600 requests a minute (S13.7.5); a test opens screens far faster
# than a person, so it keeps under that instead.
API_PER_MINUTE = 500
SETTINGS_SECTIONS = (
    "general",
    "email",
    "sessions",
    "signup",
    "passwords",
    "prices",
    "bitcoin",
    "imports",
    "links",
    "connector",
    "courier",
    "documents",
    "tax-tables",
    "bitcoin-models",
    "past-returns",
    "backups",
    "keys",
    "network",
    "alerts",
)


# The dev server's data directory, where its emails are written.
DEV: dict[str, Path] = {}


@pytest.fixture(scope="module")
def dev_server(tmp_path_factory):
    data = tmp_path_factory.mktemp("dev")
    port = reserved_port()
    log = open(data / "server.log", "wb")  # noqa: SIM115 - closed below
    SERVER_LOG.append(data / "server.log")
    # A file, not a pipe: a pipe nobody reads fills up and stops the server mid-request.
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "moolakata.main",
            "dev",
            "--seed",
            "--stubs",
            "--port",
            str(port),
            "--data",
            str(data),
        ],
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    base = f"https://127.0.0.1:{port}"
    DEV["data"] = data

    def up() -> bool:
        try:
            if httpx.get(base + "/healthz", verify=False).status_code == 200:
                return True
        except httpx.TransportError:
            pass
        if proc.poll() is not None:
            pytest.fail("dev server exited: " + (data / "server.log").read_text())
        return False

    eventually(up, timeout=60, what=f"the dev server up at {base}")
    yield base
    proc.terminate()
    proc.wait(timeout=15)
    log.close()


@contextlib.contextmanager
def as_jane(base: str):
    """A page in a Chromium of its own, signed in as jane, with what went wrong on it in
    `problems`: a session of its own, so its own share of the API's limit."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(ignore_https_errors=True, viewport={"width": 1440, "height": 900})
        ctx.add_init_script(TRACK_FETCHES)
        pg = ctx.new_page()
        pg.problems = []
        pg.api_times = deque()
        track_requests(pg)
        pg.on("request", lambda r: "/ui/api/" in r.url and pg.api_times.append(time.monotonic()))
        pg.on("pageerror", lambda e: pg.problems.append(f"page error on {pg.url}: {e}"))
        pg.on(
            "console",
            lambda m: (
                m.type == "error"
                and not LOAD_FAILED.search(m.text)
                and pg.problems.append(f"console on {pg.url}: {m.text}")
            ),
        )
        pg.on(
            "response",
            lambda r: (
                r.status >= 400
                and not EXPECTED_FAILURES.search(r.url)
                and pg.problems.append(f"{r.status} for {r.url}")
            ),
        )
        pg.goto(base + "/ui/")
        pg.fill("#f-username-or-email", "jane")
        pg.fill("#f-password", "moolakata-dev")
        pg.click("button.btn.primary")
        pg.wait_for_selector(".side")
        pg.base = base
        yield pg
        browser.close()


def track_requests(pg) -> None:
    """What the page asked for and has no answer to yet, and what failed: a screen that
    draws nothing names what it waited on (See GH #998)."""
    pg.in_flight = {}
    pg.failed = deque(maxlen=10)
    pg.on("request", lambda r: pg.in_flight.__setitem__(r, time.monotonic()))
    pg.on("requestfinished", lambda r: pg.in_flight.pop(r, None))

    def failed(r) -> None:
        pg.in_flight.pop(r, None)
        pg.failed.append(f"{r.url}: {r.failure}")

    pg.on("requestfailed", failed)


def stalled(pg) -> str:
    now = time.monotonic()
    waiting = sorted(
        (f"{r.url.removeprefix(pg.base)} for {now - t:.0f} s" for r, t in pg.in_flight.items()),
    )
    return f"waiting on {waiting}, failed {list(pg.failed)}, problems {pg.problems}"


@pytest.fixture(scope="module")
def page(dev_server):
    """One page for a module's tests, which run one after another."""
    with as_jane(dev_server) as pg:
        yield pg


GUIDE_CHECK = r"""(scope) => {
  const root = document.querySelector(scope);
  const guide = document.querySelector('.help .guide');
  if (!root || !guide) return { error: 'no ' + (!root ? scope : 'help pane') };
  const anchors = [...guide.querySelectorAll('[data-anchor]')].map((h) => h.dataset.anchor);
  // A field's refusal (its .err line, id f-<field>-err) is part of its field, not one. A dialog
  // over another puts "d1-" before its fields' ids (S12.15.7).
  const fields = [...root.querySelectorAll('[id]:not(.err), [data-help]')]
    .filter((el) => el.dataset.help || /^(d\d+-)?f-/.test(el.id))
    .map((el) => el.dataset.help || el.id.replace(/^d\d+-/, '').slice(2))
    .filter((id, i, all) => all.indexOf(id) === i);
  const missing = fields.filter((f) => !anchors.includes(f));
  // A heading reads as what it names (S12.7.4): a field's as its label; a button's, a tab's or
  // a header's as it is drawn. Words that are a field's label here too are judged as one.
  const norm = (t) => t.replace(/\s+/g, ' ').replace(/…$/, '').trim();
  const heads = [...guide.querySelectorAll('[data-anchor]')]
    .map((h) => ({ id: h.dataset.anchor, text: norm(h.textContent).replace(/^▶\s*/, '') }));
  const cased = [];
  const labels = new Set();
  // A switch, and a field drawn without its label (a table's cell), is named by aria-label.
  for (const el of root.querySelectorAll(
    '[role=switch][aria-label], [role=combobox][aria-label], [data-help][aria-label], ' +
      'input[aria-label], select[aria-label], textarea[aria-label]',
  )) {
    labels.add(norm(el.getAttribute('aria-label')).toLowerCase());
  }
  for (const el of root.querySelectorAll('label[for]')) {
    const m = /^(?:d\d+-)?f-(.*)$/.exec(el.htmlFor);
    const text = norm(el.textContent);
    labels.add(text.toLowerCase());
    const h = m && heads.find((x) => x.id === m[1]);
    if (h && h.text.toLowerCase() === text.toLowerCase() && h.text !== text) {
      cased.push(`${h.text} → ${text}`);
    }
  }
  const drawn = [...root.querySelectorAll('button, [role=tab], th, h1, h2, h3, h4, .label')]
    .map((e) => norm(e.textContent)).filter(Boolean);
  for (const h of heads) {
    const low = h.text.toLowerCase();
    const d = drawn.find((t) => t.toLowerCase() === low);
    if (d && d !== h.text && !labels.has(low)) cased.push(`${h.text} → ${d}`);
  }
  const order = fields.filter((f) => anchors.includes(f)).map((f) => anchors.indexOf(f));
  const backwards = order.findIndex((v, i) => i > 0 && v < order[i - 1]);
  return {
    key: guide.dataset.guide,
    missingGuide: guide.textContent.includes("guide is missing"),
    missing, fields, cased,
    backwards: backwards < 0 ? null : fields.filter((f) => anchors.includes(f))[backwards],
  };
}"""


def check_guide(page, scope: str, where: str) -> None:
    """The guide shown has a heading for each field, in the fields' order, each reading as what
    it names (S12.7.4). Judged once what the screen or dialog loads has arrived (S17.5.8): a
    form still waiting on its record draws none of its fields, and a guide judged against no
    fields can't be wrong, so the check would pass or fail by how fast the record came. Asked
    again until it is right or 30 s pass, for a field an effect draws after that; the last
    answer is the one judged, by what it lacks."""
    settle(page, where)
    answers = []

    def right() -> bool:
        answers.append(page.evaluate(GUIDE_CHECK, scope))
        a = answers[-1]
        return "error" not in a and not a["missing"] and a["backwards"] is None and not a["cased"]

    with contextlib.suppress(AssertionError):
        until(page, right, what=f"{where}'s guide")
    r = answers[-1]
    assert "error" not in r, f"{where}: {r}"
    assert not r["missingGuide"], f"{where}: no guide {r['key']}"
    assert r["missing"] == [], f"{where} ({r['key']}): fields without a heading: {r['missing']}"
    assert r["backwards"] is None, f"{where} ({r['key']}): {r['backwards']} sends the guide up"
    assert r["cased"] == [], f"{where} ({r['key']}): headings in another case: {r['cased']}"


def visit(page, path: str) -> None:
    """Open a screen and wait until what it loads has arrived, as a person would, so the
    server isn't left with a queue of abandoned requests."""
    pace(page)
    page.goto(page.base + path)
    try:
        page.wait_for_selector(".content > *", timeout=60000)
    except Exception:
        page.screenshot(path=str(Path(__file__).parent.parent / ".pytest_cache" / "stuck.png"))
        raise AssertionError(f"{path} drew nothing in 60 s: {stalled(page)}") from None
    # Settled, so the next screen never tears this one down half-loaded (S17.5.8).
    settle(page, path)


def settle(page, where: str) -> None:
    """Wait until what the page asked for has arrived and is drawn (S17.5.8). A generous wait
    on the condition, never a fixed one: a slow runner takes longer, not a wrong turn."""
    try:
        page.wait_for_function(SETTLED, timeout=60000)
    except Exception:
        waiting = page.evaluate(WAITING)
        raise AssertionError(f"{where} did not settle in 60 s, waiting on {waiting}") from None


def toast(page, words: str) -> None:
    """Wait for the toast saying `words`."""
    from playwright.sync_api import expect

    expect(page.locator(".toast", has_text=words).last).to_be_visible()


def pace(page) -> None:
    """Wait while this session is near the API's limit."""
    times = page.api_times
    while times and time.monotonic() - times[0] > 60:
        times.popleft()
    if len(times) >= API_PER_MINUTE:
        idle(
            61 - (time.monotonic() - times[0]),
            page=page,
            why="the API's limit per session: until the oldest request leaves its minute",
        )


def api_items(page, path: str) -> list[dict]:
    """A list route's items, fetched in the page as the app fetches them. A 429 (the API's
    limit per session, S13.7.5) is waited out as its Retry-After says, at most three times;
    any other failure names its status and answer instead of reading `.items` of an error."""
    for _ in range(4):
        r = page.evaluate(
            """async (p) => { const r = await fetch(p);
                return { status: r.status, wait: r.headers.get('retry-after'),
                         body: await r.text() }; }""",
            path,
        )
        if r["status"] == 429:
            idle(min(int(r["wait"] or 1), 60), page=page, why="the API's Retry-After")
            continue
        assert r["status"] == 200, f"{path}: {r['status']} {r['body'][:300]}"
        return json.loads(r["body"])["items"]
    raise AssertionError(f"{path}: still 429 after waiting three times")


def account_ids(page) -> dict[str, str]:
    return {a["type"]: a["id"] for a in api_items(page, "/ui/api/accounts")}


def wait_guide(page, key: str) -> None:
    """Wait for the help pane to show a guide. Polled from outside the page: a string
    evaluated inside it is refused by the app's CSP, which is the point."""
    until(
        page,
        lambda: page.evaluate("document.querySelector('.help .guide')?.dataset.guide") == key,
        what=f"the help pane showing {key}",
    )


def open_dialog(page, path: str, button: str, guide: str) -> None:
    assert page.problems == [], page.problems
    visit(page, path)
    page.get_by_role("button", name=button).first.click()
    page.wait_for_selector(".dialog")
    wait_guide(page, guide)
    check_guide(page, ".dialog", f"{path} › {button}")


def close_dialog(page) -> None:
    """Escape; a dialog the sweep changed (a part added to see its guide) asks first."""
    press_in_dialog(page, "Escape")
    page.wait_for_function(
        "!document.querySelector('.dialog') || !!document.querySelector('.dialog-ask')"
    )
    asked = page.locator(".dialog-ask")
    if asked.count():
        asked.get_by_role("button", name="Discard").click()
    page.wait_for_selector(".dialog", state="detached")

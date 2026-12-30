"""Every request of the API goes through its client (`web/ui/api/`): it holds them while a
password change swaps the session (requirements S13.7.1), so none goes with the ended one. No
`fetch(` appears in the browser app's code outside it; the few that ask for no session are
listed in FETCHES with their reasons."""

import re

from moolakata import paths

UI = paths.ROOT / "web" / "ui"

# Each file that calls fetch itself, outside the API's client, with why it may.
FETCHES = {
    "components/help.js": "a guide's text, a static file that needs no session (S12.7)",
    "components/tour.js": "a tour's text, a static file that needs no session (S12.17)",
    "kit/pages/theme.js": "the ui-kit's own page reads its icon sheet, a static file (S17.3.10)",
    "kit/pages/grid.js": "the ui-kit's page names `fetch(` in its words, calling none",
}

# A call of the global fetch: not a method's (`this.fetch(`), nor a name ending in it.
CALL = re.compile(r"(?<![.\w$])fetch\(")


def _ours():
    for path in sorted(UI.rglob("*.js")):
        rel = path.relative_to(UI).as_posix()
        # The vendored libraries are not ours; the tests stand in for fetch.
        if rel.startswith(("vendor/", "api/")) or "/tests/" in f"/{rel}":
            continue
        yield rel, path.read_text()


def test_no_fetch_outside_the_api_client():
    found = {rel for rel, text in _ours() if CALL.search(text)}
    assert not found - set(FETCHES), f"fetch outside web/ui/api/: {sorted(found - set(FETCHES))}"


def test_each_listed_fetch_is_still_there():
    found = {rel for rel, text in _ours() if CALL.search(text)}
    assert set(FETCHES) <= found, f"no fetch left: take off FETCHES {sorted(set(FETCHES) - found)}"


def test_a_call_is_told_from_a_method_and_a_longer_name():
    assert CALL.search("x = fetch(url)") and CALL.search("await fetch(u)")
    assert not CALL.search("this.fetch(u)") and not CALL.search("prefetch(u)")
    assert not CALL.search("globalThis.fetch = f")

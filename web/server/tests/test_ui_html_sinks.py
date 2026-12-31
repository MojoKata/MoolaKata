"""A message's words are text, never markup (requirements S17.3.11): the browser app puts every
piece on the page as text, a text node or Preact's own escaping, and never through an HTML sink.
No `innerHTML =`, `outerHTML =`, `insertAdjacentHTML(` or `dangerouslySetInnerHTML` appears in
its code outside the vendored libraries; reading `innerHTML` is no sink (`kit/note-paste.js`
reads a paste's), so only a write is matched, as test_ui_fetch holds `fetch(`."""

import re

from moolakata import paths

UI = paths.ROOT / "web" / "ui"

# A write into an element's HTML, or Preact's door around its escaping.
SINK = re.compile(
    r"\.(?:inner|outer)HTML\s*(?:\+?=)(?!=)|\binsertAdjacentHTML\s*\(|\bdangerouslySetInnerHTML\b"
)
COMMENT = re.compile(r"/\*.*?\*/|(?<![:\\\w'\"`])//[^\n]*", re.S)


def _ours():
    for path in sorted([*UI.rglob("*.js"), *UI.rglob("*.html")]):
        rel = path.relative_to(UI).as_posix()
        if rel.startswith("vendor/"):  # not ours
            continue
        yield rel, COMMENT.sub("", path.read_text())


def test_no_html_sink_in_the_browser_app():
    found = [f"{rel}: {m[0]}" for rel, text in _ours() for m in SINK.finditer(text)]
    assert not found, "an HTML sink (S17.3.11); put the words in as text:\n" + "\n".join(found)


def test_a_write_is_told_from_a_read_and_a_comment():
    assert SINK.search("el.innerHTML = x") and SINK.search("el.outerHTML+=x")
    assert SINK.search("el.insertAdjacentHTML('beforeend', x)")
    assert SINK.search("h(Div, { dangerouslySetInnerHTML: { __html: x } })")
    assert not SINK.search("const html = el.innerHTML;") and not SINK.search("a.innerHTML === b")
    assert not SINK.search(COMMENT.sub("", "// never through innerHTML = x"))

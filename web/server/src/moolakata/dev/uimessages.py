"""The browser's own codes (requirements S17.3.11): `web/ui/kit/messages.json`, made from the one
message file by `web/dev.sh codegen` and held to it by `web/check static`, so a first paint loads
only the templates the browser makes words of itself (S17.3.4).

A code is the browser's when `web/ui/` names it outright where the words module (kit/words.js)
makes words of it, in one of these forms:
    text('code', …)  said('code')  parts('code', …)  shown('code', …)  names('code')  known('code')
the names imported from kit/words.js, or the same as a namespace's (`msg.text('code', …)`,
`import * as msg`, or `import('…/words.js').then((msg) => …)`); and `data-code="code"`, a
refusal's code on its element for a test to read. A call whose code is built at runtime
(`text('question.' + x)`, a variable, a template with `${…}`) names no code: the file would
miss it, so the rule test (test_messages) refuses it, and each such code is named outright."""

import json
import re
from pathlib import Path

from .. import paths, words

UI = paths.UI
OUT = UI / "kit" / "messages.json"
# The words module's functions that take a code first.
TAKES_CODE = ("text", "said", "parts", "names", "known", "shown")
SKIPPED = ("vendor/", "mockup/", "api/", "kit/words.js", "kit/messages.js")

_IMPORT_NAMED = re.compile(r"import\s*\{([^}]*)\}\s*from\s*['\"][./]*(?:kit/)?words\.js['\"]")
_IMPORT_ALL = re.compile(r"import\s*\*\s*as\s+([\w$]+)\s+from\s*['\"][./]*(?:kit/)?words\.js['\"]")
_IMPORT_LATER = re.compile(
    r"import\(\s*['\"][./]*(?:kit/)?words\.js['\"]\s*\)\s*\.then\(\s*\(?\s*([\w$]+)"
)
_LITERAL = re.compile(r"""\s*(?:'([a-z0-9.-]+)'|"([a-z0-9.-]+)"|`([a-z0-9.-]+)`)\s*[,)]""")
_DATA_CODE = re.compile(r"""data-code=["']([a-z0-9.-]+)["']""")


def sources(ui: Path = UI):
    """Each module of the app and the kit, as (its path from web/ui, its text): not the vendored
    libraries, the mockup's builder, the generated API, the tests, or the words module itself."""
    for f in sorted(ui.rglob("*.js")):
        rel = f.relative_to(ui).as_posix()
        if rel.startswith(SKIPPED) or "/tests/" in f"/{rel}":
            continue
        yield rel, f.read_text()


# Any call, by its name or a namespace's member: which are the words module's is told by the
# names the module imports (`_callers`), never a pattern built from its text.
_CALL = re.compile(r"(?<![\w$.])([\w$]+)(?:\s*\.\s*([\w$]+))?\(")


def _callers(src: str) -> tuple[set[str], set[str]]:
    """The names one module calls the words module's code-taking functions by: those it
    imports by name, and the namespaces it imports the module as."""
    names = set()
    for m in _IMPORT_NAMED.finditer(src):
        for one in m.group(1).split(","):
            theirs, _, ours = one.strip().partition(" as ")
            if theirs.strip() in TAKES_CODE:
                names.add((ours or theirs).strip())
    spaces = {m.group(1) for m in (*_IMPORT_ALL.finditer(src), *_IMPORT_LATER.finditer(src))}
    return names, spaces


def scan(ui: Path = UI) -> tuple[dict[str, list[str]], list[str]]:
    """The codes web/ui names, each with where; and each call whose code is built at runtime."""
    named: dict[str, list[str]] = {}
    built: list[str] = []
    for rel, src in sources(ui):
        for m in _DATA_CODE.finditer(src):
            named.setdefault(m.group(1), []).append(_where(rel, src, m.start()))
        names, spaces = _callers(src)
        if not names and not spaces:
            continue
        for m in _CALL.finditer(src):
            first, member = m.groups()
            if not (
                (member is None and first in names) or (member in TAKES_CODE and first in spaces)
            ):
                continue
            lit = _LITERAL.match(src, m.end())
            if lit is None:
                call = src[m.start() : m.end() + 40].split("\n")[0]
                built.append(f"{_where(rel, src, m.start())}: {call}")
                continue
            code = next(g for g in lit.groups() if g)
            named.setdefault(code, []).append(_where(rel, src, m.start()))
    return named, built


def _where(rel: str, src: str, at: int) -> str:
    return f"{rel}:{src.count(chr(10), 0, at) + 1}"


def table(ui: Path = UI) -> dict:
    """The browser's file: the one file's templates of the codes web/ui names."""
    data = json.loads(words.TABLE_FILE.read_text())
    ours = words.own(data["messages"])
    named, _ = scan(ui)
    messages = {c: ours[c] for c in sorted(named) if c in ours}
    tags = [t for t in data.get("tags", ()) if any(f"<{t}>" in m for m in messages.values())]
    return {
        "about": (
            "Made from messages/messages.json by web/dev.sh codegen (moolakata.dev.uimessages), "
            "never edited: the codes web/ui names where kit/words.js makes their words "
            "(requirements S17.3.11)."
        ),
        "tags": tags,
        "messages": messages,
    }


def file_text(ui: Path = UI) -> str:
    return json.dumps(table(ui), indent=2, ensure_ascii=False) + "\n"

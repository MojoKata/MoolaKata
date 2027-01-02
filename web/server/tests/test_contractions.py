"""MoolaKata's own words are written out whole, never contracted: "cannot", "is not", "does not",
"it is", "they are", "I have", never "can't", "isn't", "doesn't", "it's", "they're", "I've". This
reads every place those words are written for a person to read:

- the server's and the connector's strings, by their syntax trees (a docstring, or a string that
  stands alone as a statement, is a note for the code's readers, not words a person sees);
- the browser's strings: each literal of its scripts, with the text of its templates, never a
  comment;
- the pages written whole: the help guides, the hand-written mockup (its screens and its guides)
  and the browser's own HTML;
- the words the requirements and the link protocol quote: each span set in italics or in quotes;
- our shell scripts' output: each string they write or pass on (`echo`, `printf`, `die`) and each
  here-document (a usage, a body sent on), never a comment.

A possessive ("the account's") is no contraction. A contraction found fails, named with its file
and line. Words from outside (a standard's, a third party's) are allowed in OUTSIDE with their
reason."""

import ast
import bisect
import re
from dataclasses import dataclass
from pathlib import Path

from moolakata import paths

# A negative ("can't", "doesn't", "won't"), a pronoun's "is" or "has" ("it's", "that's"), and a
# pronoun's "are", "have", "will", "would" or "am" ("they're", "you've", "I'm"). An apostrophe
# may be straight, curly or escaped (`'can\'t'`). A negative stitched from pieces
# (`f"{'isn' if one else 'aren'}'t."`) is found by its "'t" after no letter.
APOS = r"(?:\\?['’])"
CONTRACTION = re.compile(
    rf"(?i)\b(?:[a-z]+n{APOS}t"
    rf"|(?:it|that|there|here|what|who|where|when|how|why|let|he|she){APOS}s"
    rf"|(?:I|you|we|they|he|she|it|that|there|who|what){APOS}(?:re|ve|ll|d|m))\b"
    rf"|(?<![A-Za-z'\"]){APOS}t(?![\w'\"]|\.[\w\"])"
)

# Words from outside that keep their own form: each with its reason. Matched in the text, case
# ignored, before the contractions are read.
OUTSIDE: dict[str, str] = {
    # Not a word the app shows: the release notes' heading, written in docs/RELEASE.md §4 and
    # each docs/release/notes-<version>.md, which `web/release.sh prepare` finds by its words.
    "## What's new": "the release notes' own heading, which prepare looks for",
}

# Where the words are, from the repository's root.
PYTHON = (
    "web/server/src/moolakata/",
    "connector/moolakata_connector/",
    "courier/moolakata_courier/",
)
BROWSER = "web/ui/"
# Not the browser's words: its vendored libraries, the API's types generated from the routes, and
# its tests.
BROWSER_SKIP = ("web/ui/vendor/", "web/ui/api/types.js", "web/ui/api/fields.js")
# Copied byte for byte from agents/ at its pin, its own words kept (S17.3.11): the message
# formatters, which test_messages holds to the pin.
COPIED = (
    "web/server/src/moolakata/messages.py",
    "web/ui/kit/messages.js",
    "courier/moolakata_courier/messages.py",
    "connector/moolakata_connector/messages.py",
)
# The message file, every word of each program's messages (S17.3.11), and the browser's codes
# made from it: read whole.
TABLES = (
    "web/ui/kit/messages.json",
    "messages/messages.json",
)
WHOLE = ("web/ui/guides/", "docs/mockups/MoolaKata-mock.html", "web/ui/index.html")
QUOTED = ("docs/requirements/", "docs/link-protocol.md")


@dataclass(frozen=True)
class Hit:
    line: int
    word: str


def _lines(text: str):
    """The line of each place in the text, from where its lines start."""
    starts = [0] + [m.end() for m in re.finditer("\n", text)]
    return lambda at: bisect.bisect_right(starts, at)


def found_in(text: str) -> list[str]:
    """The contractions in some words."""
    if OUTSIDE:
        text = re.sub("|".join(map(re.escape, OUTSIDE)), " ", text, flags=re.IGNORECASE)
    return [m[0] for m in CONTRACTION.finditer(text)]


def _hits(text: str, spans) -> list[Hit]:
    """The contractions in the spans (start, words) of a text, by their lines in it."""
    line = _lines(text)
    out = []
    for start, words in spans:
        if OUTSIDE:
            words = re.sub(
                "|".join(map(re.escape, OUTSIDE)),
                lambda m: " " * len(m[0]),
                words,
                flags=re.IGNORECASE,
            )
        out += [Hit(line(start + m.start()), m[0]) for m in CONTRACTION.finditer(words)]
    return out


# ---------- Python: the strings of its syntax tree ----------


def _notes(tree: ast.AST) -> set[int]:
    """The strings that stand alone as statements: docstrings and the like, for the code's
    readers."""
    return {
        id(n.value)
        for n in ast.walk(tree)
        if isinstance(n, ast.Expr)
        and isinstance(n.value, ast.Constant)
        and isinstance(n.value.value, str)
    }


def python_spans(text: str) -> list[tuple[int, str]]:
    """Each string of a module as (where it starts in the text, its source), but not a note."""
    tree = ast.parse(text)
    notes = _notes(tree)
    starts = [0] + [m.end() for m in re.finditer("\n", text)]
    lines = text.split("\n")

    def at(line: int, col: int) -> int:
        # The tree's columns count the line's bytes in UTF-8, not its characters.
        return starts[line - 1] + len(lines[line - 1].encode()[:col].decode())

    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in notes:
            if n.end_lineno is None or n.end_col_offset is None:
                continue
            a, b = at(n.lineno, n.col_offset), at(n.end_lineno, n.end_col_offset)
            out.append((a, text[a:b]))
    return out


# ---------- JavaScript: its literals and its templates' text, never a comment ----------

# After these a "/" starts a regular expression; after a name, a number or a closing bracket it
# divides.
REGEX_AFTER = set("(,=:[!&|?{};+-*%<>~^") | {
    "",
    "return",
    "typeof",
    "case",
    "in",
    "of",
    "delete",
    "void",
    "throw",
    "new",
    "else",
    "do",
    "yield",
    "await",
}
NAME = re.compile(r"[A-Za-z0-9_$]+")


def js_spans(s: str) -> list[tuple[int, str]]:
    """Each string literal of a script, and each run of a template's text, as (where it starts,
    its source)."""
    out: list[tuple[int, str]] = []
    n = len(s)

    def code(i: int, nested: bool) -> int:
        depth, prev = 0, ""
        while i < n:
            c = s[i]
            if c in " \t\r\n":
                i += 1
            elif s.startswith("//", i):
                j = s.find("\n", i)
                i = n if j < 0 else j
            elif s.startswith("/*", i):
                j = s.find("*/", i + 2)
                i = n if j < 0 else j + 2
            elif c in "'\"":
                j = i + 1
                while j < n and s[j] not in (c, "\n"):
                    j += 2 if s[j] == "\\" else 1
                out.append((i + 1, s[i + 1 : j]))
                i, prev = j + 1, '"'
            elif c == "`":
                i, prev = template(i + 1), "`"
            elif c == "/" and prev in REGEX_AFTER:
                j, klass = i + 1, False
                while j < n and s[j] != "\n" and (klass or s[j] != "/"):
                    if s[j] == "\\":
                        j += 1
                    elif s[j] == "[":
                        klass = True
                    elif s[j] == "]":
                        klass = False
                    j += 1
                i, prev = j + 1, "/"
            elif m := NAME.match(s, i):
                i, prev = m.end(), m[0]
            else:
                if nested and c == "{":
                    depth += 1
                elif nested and c == "}":
                    if depth == 0:
                        return i + 1
                    depth -= 1
                i, prev = i + 1, c
        return i

    def template(i: int) -> int:
        start = i
        while i < n:
            if s[i] == "\\":
                i += 2
            elif s[i] == "`":
                out.append((start, s[start:i]))
                return i + 1
            elif s.startswith("${", i):
                out.append((start, s[start:i]))
                i = start = code(i + 2, True)
            else:
                i += 1
        out.append((start, s[start:i]))
        return i

    code(0, False)
    return out


# ---------- shell: its strings and here-documents, never a comment ----------

# Our shell scripts without a `.sh` of their own.
SHELL = ("web/check",)
HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")


def shell_spans(s: str) -> list[tuple[int, str]]:
    """Each quoted string of a script (what `echo`, `printf`, `die` or `say` write) and each
    here-document's body, as (where it starts, its words); never a comment."""
    out: list[tuple[int, str]] = []
    waiting: list[str] = []  # the here-documents a line opened, their bodies after it
    n, i = len(s), 0
    while i < n:
        c = s[i]
        if c == "\n":
            i += 1
            for end in waiting:
                start = i
                while i < n:
                    j = s.find("\n", i)
                    j = n if j < 0 else j
                    if s[i:j].strip() == end:
                        out.append((start, s[start:i]))
                        i = j + 1
                        break
                    i = j + 1
                else:
                    out.append((start, s[start:]))
            waiting = []
        elif c == "\\":
            i += 2
        elif c == "#" and (i == 0 or s[i - 1] in " \t\n;("):
            j = s.find("\n", i)
            i = n if j < 0 else j
        elif c == "'":
            j = s.find("'", i + 1)
            j = n if j < 0 else j
            out.append((i + 1, s[i + 1 : j]))
            i = j + 1
        elif c == '"':
            j = i + 1
            while j < n and s[j] != '"':
                j += 2 if s[j] == "\\" else 1
            out.append((i + 1, s[i + 1 : j]))
            i = j + 1
        elif s.startswith("<<", i) and not s.startswith("<<<", i):
            m = HEREDOC.match(s, i)
            if m:
                waiting.append(m[2])
                i = m.end()
            else:
                i += 2
        else:
            i += 1
    return out


# ---------- Markdown: the words it quotes ----------

# A span may run on to the paragraph's next line, never past it.
QUOTE = re.compile(
    r"(?<![*\w\\])\*(?![\s*])(?:[^*\n]|\n(?![ \t]*\n)|\*\*[^*\n]+\*\*)+?(?<![\s*\\])\*(?![*\w])"
    r'|"(?:[^"\n]|\n(?![ \t]*\n))+"'
    r"|“(?:[^”\n]|\n(?![ \t]*\n))+”"
)


def quoted_spans(text: str) -> list[tuple[int, str]]:
    """Each span the text sets in italics or in quotes, as (where it starts, its words); never in
    code."""
    blank = re.sub(r"```.*?```|`[^`\n]*`", lambda m: re.sub(r"[^\n]", " ", m[0]), text, flags=re.S)
    return [(m.start(), text[m.start() : m.end()]) for m in QUOTE.finditer(blank)]


def reader(name: str):
    """How a file's words for a person are found, or None for a file that holds none."""
    if name in COPIED:
        return None
    if name in TABLES:
        return lambda text: [(0, text)]
    if name.startswith(PYTHON) and name.endswith(".py"):
        return python_spans
    if (
        name.startswith(BROWSER)
        and name.endswith(".js")
        and not name.startswith(BROWSER_SKIP)
        and "/tests/" not in name
        and not name.endswith(".test.js")
    ):
        return js_spans
    if name.startswith(WHOLE) and name.endswith((".md", ".html")):
        return lambda text: [(0, text)]
    if name.startswith(QUOTED) and name.endswith(".md"):
        return quoted_spans
    if name.endswith(".sh") or name in SHELL:
        return shell_spans
    return None


def scan(root: Path, names: list[str]) -> dict[str, list[Hit]]:
    """Each file with contractions in its words for a person, and its hits."""
    found = {}
    for name in names:
        if (read := reader(name)) is None:
            continue
        try:
            text = (root / name).read_text()
        except FileNotFoundError, IsADirectoryError:
            continue
        if h := _hits(text, sorted(read(text))):
            found[name] = h
    return found


def tracked() -> list[str]:
    import subprocess

    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=paths.ROOT, capture_output=True, check=True
    ).stdout
    return [n for n in out.decode().split("\0") if n]


def problems(found: dict[str, list[Hit]]) -> list[str]:
    return [
        f"{name}:{h.line}: '{h.word}' is a contraction: write it out"
        for name in sorted(found)
        for h in found[name]
    ]


def test_moolakatas_words_are_written_out_whole():
    found = problems(scan(paths.ROOT, tracked()))
    assert not found, "\n".join(found)


# The test's own rules.


def test_each_contraction_is_found_and_a_possessive_is_not():
    text = (
        "Can't, isn't, doesn't, won't, it's, That's, there's, let's, they're, you've, I'm, "
        "we'll, you'd, can’t, it’s, can\\'t; the account's, an owner's, its, cant, it is"
    )
    assert found_in(text) == [
        "Can't",
        "isn't",
        "doesn't",
        "won't",
        "it's",
        "That's",
        "there's",
        "let's",
        "they're",
        "you've",
        "I'm",
        "we'll",
        "you'd",
        "can’t",
        "it’s",
        "can\\'t",
    ]


def test_python_strings_are_read_but_not_its_notes_or_comments():
    text = '''"""It's a module's note."""


def f():
    """It's a function's note."""
    "It's a string standing alone."
    # It's a comment.
    return f"Can't {x} it." + "That's all"


g = "a › b " + "it’ll"  # a character of three bytes before a string
h = f"{'isn' if one else 'aren'}'t." + 't'
'''
    assert _hits(text, sorted(python_spans(text))) == [
        Hit(8, "Can't"),
        Hit(8, "That's"),
        Hit(11, "it’ll"),
        Hit(12, "'t"),
    ]


def test_javascript_literals_and_template_text_are_read_but_not_comments():
    text = """// It's a comment.
/* It isn't read,
   it's a comment. */
const a = "Can't save.", b = 'Isn\\'t it';
const c = x / 2 / y; // division, then "it's" in a comment
const d = /it's a pattern/.test(s);
html`<p>Don't ${cond ? "it's" : `that's ${"won't"}`} go.</p>`;
"""
    assert _hits(text, js_spans(text)) == [
        Hit(4, "Can't"),
        Hit(4, "Isn\\'t"),
        Hit(7, "Don't"),
        Hit(7, "it's"),
        Hit(7, "that's"),
        Hit(7, "won't"),
    ]


def test_shell_strings_and_here_documents_are_read_but_not_comments():
    text = """#!/usr/bin/env bash
# It's a comment, and so is this: don't.
echo "It's an echo."  # can't be read
die 'That isn'
cat <<'USAGE'
A usage that can't be wrong.
USAGE
x=$# y=${#z} # won't be read either
printf '%s\\n' "they're" >&2
"""
    assert _hits(text, sorted(shell_spans(text))) == [
        Hit(3, "It's"),
        Hit(6, "can't"),
        Hit(9, "they're"),
    ]


def test_the_requirements_quoted_words_are_read_but_not_their_prose_or_code():
    text = (
        "The screen says *Can't reach the server*; prose that isn't quoted may stay.\n"
        "A button \"Don't show again\", `can't` in code, and **bold isn't quoted**.\n"
    )
    assert _hits(text, quoted_spans(text)) == [Hit(1, "Can't"), Hit(2, "Don't")]


def test_a_file_is_read_by_where_it_is(tmp_path):
    files = {
        "web/server/src/moolakata/a.py": 'X = "It\'s here."\n',
        "web/server/tests/test_a.py": 'X = "It\'s a test."\n',
        "web/ui/screens/a.js": 'const x = "Can\'t";\n',
        "web/ui/tests/a.test.js": 'const x = "Can\'t";\n',
        "web/ui/vendor/lib.js": 'const x = "Can\'t";\n',
        "web/ui/guides/a.md": "It's a guide.\n",
        "docs/requirements/S1-a.md": "It's prose. *Can't* is quoted.\n",
        "docs/schema.md": "It's not read.\n",
        "web/a.sh": "# It's a comment.\necho \"Don't.\"\n",
        "web/check": 'echo "Won\'t."\n',
    }
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    assert problems(scan(tmp_path, list(files))) == [
        "docs/requirements/S1-a.md:1: 'Can't' is a contraction: write it out",
        "web/a.sh:2: 'Don't' is a contraction: write it out",
        "web/check:1: 'Won't' is a contraction: write it out",
        "web/server/src/moolakata/a.py:1: 'It's' is a contraction: write it out",
        "web/ui/guides/a.md:1: 'It's' is a contraction: write it out",
        "web/ui/screens/a.js:1: 'Can't' is a contraction: write it out",
    ]


def test_every_outside_name_holds_a_contraction():
    for name in OUTSIDE:
        assert CONTRACTION.search(name) and found_in(name) == [], name

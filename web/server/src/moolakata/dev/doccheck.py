"""The mechanical checks a review starts with (docs/REVIEW.md, Phase 0).

    web/dev.sh uv run python -m moolakata.dev.doccheck [--cites FILE] [--quiet]

Reads the requirements, the other documents under docs/ and the code's comments, and reports:

1. ids cited that name nothing: a requirement item (S9.8.7, R1.16) that no section numbers,
   a question (Q8) that is not open, a gap or later-work id (G8, L8), which are issues now,
   or an issue link whose text and address name different issues;
2. the README's tables of sections and questions against the files;
3. section files past 500 lines;
4. words and dates a statement doesn't carry (docs/requirements and docs/schema.md), for a
   reader to judge: some are fine in context;
5. the schema's table of prefixes out of byte order, or a prefix listed twice;
6. the next free Q number, counted over the files and the requirements' history (a floor: a
   question asked while building may have taken a number no file shows).

--cites writes, for every requirement item, the code files that cite it (tab separated), the
start of Phase 0's map. Exits 1 if any of 1, 2, 3 or 5 found something; 4 never fails.
--quiet prints only those problems: `web/check` runs it so (requirements S17.5).
"""

import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

from .. import paths

ROOT = paths.ROOT
REQ = ROOT / "docs" / "requirements"
SCHEMA = ROOT / "docs" / "schema.md"
MAX_LINES = 500

# Documents whose citations must resolve. The handoff records history, so it may cite what has
# since gone.
DOCS = [p for p in sorted((ROOT / "docs").glob("*.md")) if p.name != "handoff.md"]
DOCS += [*sorted(REQ.glob("*.md")), ROOT / "README.md", ROOT / "docs/mockups/MoolaKata-mock.html"]
CODE_DIRS = ["web/server/src", "connector", "web/ui"]
CODE_SKIP = ("web/ui/vendor/",)

ITEM = re.compile(r"(?<![\w.])([SR]\d+(?:\.\d+)*)(?![\w])")
DOTTED = re.compile(r"(?<![\w.])([SR]\d+\.\d+(?:\.\d+)*)(?![\w])")
TRACKED = re.compile(r"(?<![\w-])Q(\d+)(?![\w])")
RANGE = re.compile(r"(?<![\w-])Q(\d+)\s*[–-]\s*Q?(\d+)(?![\w])")
# Not citations: examples (`Q8`, "Q1, Q2, …") and where numbering stands ("after Q24").
NOT_CITED = re.compile(r"`Q\d+`|\bQ1, Q?2, …|\bafter Q\d+")
# Gaps, later work and what is out of scope are GitHub issues, cited by number
# (`[G#581](…/issues/581)`), its kind in a prefix: G a gap, F later work, NO out of scope, none
# any other issue. The old G and L ids are not cited (README, "How the requirements are
# organised").
RETIRED = re.compile(r"(?<![\w-])[GL]\d+(?![\w])")
ISSUE = re.compile(r"\[([A-Z]*)#(\d+)\](\(([^)\s]*)\))?")
KINDS = ("", "G", "F", "NO")
ISSUES = "https://github.com/MojoKata/MoolaKata/issues/"
LIST_ITEM = re.compile(r"^( *)(\d+)\. ")
CHANGELOG = re.compile(
    r"\b(now|no longer|revised|proposed|approved|previously|formerly|used to|"
    r"(?:19|20)\d\d-\d\d-\d\d|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* "
    r"(?:\d{1,2}, )?(?:19|20)\d\d)\b",
    re.IGNORECASE,
)
# What a version holds is a status, in a label as much as in prose (**Not in this version**):
# a limit is later work or out of scope, each an issue (README rule 3).
VERSIONED = re.compile(r"\b(?:(?:this|a later|a future|the next) version|this release)\b", re.I)


def numbered_items(path: Path, top: str) -> set[str]:
    """Every id a file's numbered lists give, nested by indentation: S7.1, S7.1.2, …"""
    ids = {top}
    stack: list[tuple[int, int, int]] = []  # (indent, number, content indent)
    fenced = False
    for line in path.read_text().splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        m = LIST_ITEM.match(line)
        if fenced or not m:
            continue
        indent, number = len(m.group(1)), int(m.group(2))
        while stack and indent < stack[-1][2]:
            stack.pop()
        ids.add(".".join([top] + [str(s[1]) for s in stack] + [str(number)]))
        stack.append((indent, number, m.end()))
    return ids


def requirement_ids() -> set[str]:
    ids: set[str] = set()
    for path in REQ.glob("S*.md"):
        # A split item's own file keeps the item's number on it, so it numbers from the top too.
        ids |= numbered_items(path, re.match(r"S\d+", path.name).group(0))
    readme = (REQ / "README.md").read_text().split("\n# ")
    for part in readme[1:]:
        head = re.match(r"(R\d+)\.", part)
        if head:
            tmp = REQ / ".readme-part"
            tmp.write_text(part.split("\n", 1)[1])
            try:
                ids |= numbered_items(tmp, head.group(1))
            finally:
                tmp.unlink()
    return ids


def open_questions() -> set[int]:
    text = (REQ / "questions.md").read_text()
    return {int(n) for n in re.findall(r"^## Q(\d+):", text, re.M)}


def issue_link_problems(line: str) -> list[str]:
    """An issue cited as `[G#n]`, `[F#n]`, `[NO#n]` or `[#n]` links to that same issue."""
    found = []
    for m in ISSUE.finditer(line):
        cited, target = f"[{m.group(1)}#{m.group(2)}]", m.group(4)
        if m.group(1) not in KINDS:
            found.append(f"{cited}: the prefix is G, F, NO or none")
        if target is None:
            found.append(f"{cited} links to no issue")
        elif target != f"{ISSUES}{m.group(2)}":
            found.append(f"{cited} links to {target}, not issue {m.group(2)}")
    return found


def statement_words(line: str) -> list[str]:
    """Words and dates a statement doesn't carry (item 4), for a reader to judge."""
    # Labels, examples and code (*Lock now*, `2026-10-09`) are not the text's own words.
    prose = re.sub(r"`[^`]*`|\*\*[^*]*\*\*|\*[^*]*\*", " ", line)
    found = [m.group(0) for m in CHANGELOG.finditer(prose)]
    return found + [m.group(0) for m in VERSIONED.finditer(line)]


def prefix_problems(schema: str) -> list[str]:
    """schema.md §3, one table of prefixes: in byte order, and each prefix once."""
    section = schema.split("## 3. Prefixes", 1)[1].split("\n## ", 1)[0]
    prefixes = re.findall(r"^\| ([A-Z][A-Za-z]{0,4}) +\|", section, re.M)
    prefixes = [p for p in prefixes if p != "Prefix"]
    problems = []
    if prefixes != sorted(prefixes):
        first = next(a for a, b in zip(prefixes, sorted(prefixes), strict=True) if a != b)
        problems.append(f"docs/schema.md: §3: prefixes out of byte order at {first}")
    problems += [
        f"docs/schema.md: §3: prefix {p} is listed twice"
        for i, p in enumerate(prefixes)
        if p in prefixes[:i]
    ]
    return problems


def git(*args: str) -> str:
    return subprocess.run(  # noqa: S603 (fixed arguments)
        ["git", *args],  # noqa: S607 (git from PATH)
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def code_files() -> list[Path]:
    out = git("ls-files", *CODE_DIRS).split()
    return [ROOT / f for f in out if not f.startswith(CODE_SKIP) and (ROOT / f).is_file()]


def rel(p: Path) -> str:
    return str(p.relative_to(ROOT))


def main(argv: list[str]) -> int:
    problems: list[str] = []
    warnings: list[str] = []
    items = requirement_ids()
    questions = open_questions()

    # 1. Citations that name nothing.
    def check_text(path: Path, text: str, pattern: re.Pattern) -> None:
        own = path.name == "questions.md"
        for n, line in enumerate(text.splitlines(), 1):
            for m in pattern.finditer(line):
                ident = m.group(1)
                # A cited item resolves if it, or the item it is under, is numbered.
                if ident not in items and not ident.startswith(("S0", "R0")):
                    problems.append(f"{rel(path)}:{n}: {ident} is numbered by no section")
            if own and "answered" in line:
                continue
            if path.suffix != ".md":  # the mockup's Q1 is a quarter
                continue
            problems.extend(f"{rel(path)}:{n}: {p}" for p in issue_link_problems(line))
            for m in RETIRED.finditer(line):
                problems.append(
                    f"{rel(path)}:{n}: {m.group(0)}: cite the gap or later work's issue"
                )
            spans = [r.span() for r in RANGE.finditer(line)]
            spans += [r.span() for r in NOT_CITED.finditer(line)]
            for m in TRACKED.finditer(line):
                if any(a <= m.start() < b for a, b in spans):
                    continue
                if int(m.group(1)) not in questions:
                    problems.append(f"{rel(path)}:{n}: Q{m.group(1)} is not open in its file")

    for path in DOCS:
        check_text(path, path.read_text(), ITEM)
    cites: dict[str, set[str]] = defaultdict(set)
    for path in code_files():
        try:
            text = path.read_text()
        except UnicodeDecodeError:
            continue
        for n, line in enumerate(text.splitlines(), 1):
            for m in DOTTED.finditer(line):
                ident = m.group(1)
                cites[ident].add(rel(path))
                if ident not in items:
                    problems.append(f"{rel(path)}:{n}: {ident} is numbered by no section")

    # 2. The README's tables against the files.
    readme = (REQ / "README.md").read_text()
    listed = set(re.findall(r"^\| \*\*(S\d+)\*\* \| \[[^]]+\]\((S\d+-[\w-]+\.md)\)", readme, re.M))
    files = {
        (re.match(r"S\d+", p.name).group(0), p.name)
        for p in REQ.glob("S*.md")
        if not re.match(r"S\d+-[\w-]+?-\d+-", p.name)
    }
    for sid, name in sorted(files - listed):
        problems.append(f"docs/requirements/README.md: section {sid} ({name}) is not in its table")
    for sid, name in sorted(listed - files):
        problems.append(f"docs/requirements/README.md: {sid} links {name}, which is not there")
    in_table = {int(n) for n in re.findall(r"^\| \*\*Q(\d+)\*\* \|", readme, re.M)}
    for n in sorted(questions - in_table):
        problems.append(f"docs/requirements/README.md: Q{n} is open but not in its table")
    for n in sorted(in_table - questions):
        problems.append(f"docs/requirements/README.md: Q{n} is in its table but not open")

    # 3. Section files past the limit.
    for path in sorted(REQ.glob("S*.md")):
        lines = len(path.read_text().splitlines())
        if lines > MAX_LINES:
            problems.append(f"{rel(path)}: {lines} lines, past {MAX_LINES}: split it (README)")

    # 4. Words and dates a statement doesn't carry.
    for path in [*sorted(REQ.glob("*.md")), SCHEMA]:
        for n, line in enumerate(path.read_text().splitlines(), 1):
            for word in statement_words(line):
                warnings.append(f'{rel(path)}:{n}: "{word}": {line.strip()[:90]}')

    # 5. The schema's prefixes.
    problems += prefix_problems(SCHEMA.read_text())

    # 6. The next free question number: past every one ever used, in the files or the history.
    history = git("log", "-p", "--format=", "--", "docs/requirements")
    corpus = history + "".join(p.read_text() for p in REQ.glob("*.md"))
    used = [int(n) for n in re.findall(r"(?<![\w-])Q(\d+)(?![\w])", corpus)]

    # The report. --quiet, as web/check runs it, prints only what fails.
    if "--quiet" in argv:
        if problems:
            print("\n".join(f"   {r}" for r in problems))
        return 1 if problems else 0
    for title, rows in (("Problems", problems), ("To read (words and dates)", warnings)):
        print(f"## {title}: {len(rows)}\n")
        print("\n".join(f"- {r}" for r in rows) or "- none")
        print()
    print("## Next free question id, at least\n")
    print(f"Q{max(used, default=0) + 1}")
    print("\nA question asked while building takes a Q number without reaching the files, so")
    print("take the higher of this and the last one the handoff or the commits name.")
    never = sorted(
        (i for i in items if i.count(".") == 1 and i.startswith("S") and i not in cites),
        key=lambda s: [int(x) for x in s[1:].split(".")],
    )
    print(f"\n## First-level items no code cites: {len(never)}\n")
    print(", ".join(never) or "none")

    if "--cites" in argv:
        out = Path(argv[argv.index("--cites") + 1])
        order = sorted(items, key=lambda s: (s[0], [int(x) for x in s[1:].split(".")]))
        out.write_text("".join(f"{i}\t{' '.join(sorted(cites.get(i, ())))}\n" for i in order))
        print(f"\nCitations by item written to {out}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

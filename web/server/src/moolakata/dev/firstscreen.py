"""The first paint of each screen (requirements S17.3.4), held per screen.

    web/dev.sh first-screen           write web/ui/first-screen.json from the app as it is
    web/dev.sh first-screen report    each screen's size and its change from the file

What the browser fetches before a screen first draws: the frame (app/main.js, the import map
resolving bare names to the vendored copies, and the stylesheets the page links, with theirs),
then the screen's own module and its static import graph. Everything reached only through
`import()` waits for its first use or a quiet moment after the paint, and is not counted. Each
file is gzipped on its own, as each is its own response.

first-screen.json records the frame's modules and size, and for each screen the router names
(and sign-in, the locked screen and a linked household's window, which the entry point names)
the modules it adds to the frame and its first paint's whole size. test_first_screen holds each
screen to it: no module added that the file does not list, no more than GROWTH bytes over its
size, and none past BACKSTOP. A change that adds to a first paint updates the file in the same
change, so the growth shows in its diff.
"""

import gzip
import json
import re
import sys
from pathlib import Path

from .. import paths

UI = paths.UI
FILE = UI / "first-screen.json"
GROWTH = 2_000  # bytes, gzipped, a screen may grow past its recorded size
# Bytes, gzipped, no screen's first paint may pass: the frame and the data grid alone (TanStack
# Table and Virtual, the kit's grid) come to some 208 KB, so a list page cannot keep under 200.
BACKSTOP = 400_000
SERVED = "{{base}}/"
# A static import or re-export: `import x from '…'`, `import '…'`, `export { y } from '…'`;
# never `import('…')`, whose module waits for its first use.
# A statement starts a line or follows another (minified vendor code).
STATIC = re.compile(
    r"""(?:^|[;}])[ \t]*(?:import|export)\b\s*(?:[\w$*\s{},]+?\s*from\s*)?["']([^"']+)["']""",
    re.M,
)
CSS_IMPORT = re.compile(r"""@import\s+url\(\s*["']?([^"')]+)["']?\s*\)""")
DYNAMIC = re.compile(r"""\bimport\(\s*["']([^"']+)["']\s*\)""")
# The screens the router names (app/router.js) and the entry point loads (app/main.js).
NAMED = re.compile(r"""screen\('([\w-]+)'\)|import\('\.\./screens/([\w-]+)\.js'\)""")


def page() -> str:
    return (UI / "index.html").read_text()


def import_map() -> dict[str, Path]:
    block = re.search(r'<script type="importmap"[^>]*>(.*?)</script>', page(), re.S)
    assert block, "index.html has no import map"
    served = json.loads(block[1])["imports"]
    return {name: UI / at.removeprefix(SERVED) for name, at in served.items()}


MAP = import_map()


def resolve(spec: str, at: Path) -> Path:
    if spec in MAP:
        return MAP[spec]
    assert spec.startswith((".", "/")), f"{at.relative_to(UI)}: {spec} is not in the import map"
    return (UI / spec.removeprefix(SERVED) if spec.startswith("/") else at.parent / spec).resolve()


def walk(starts, pattern=STATIC) -> dict[Path, Path | None]:
    """Each module reached, with the one that first imports it (None for a start)."""
    by: dict[Path, Path | None] = {}
    todo = [(s.resolve(), None) for s in starts]
    while todo:
        f, parent = todo.pop(0)
        if f in by:
            continue
        assert f.is_file(), f"{f} is imported but missing"
        by[f] = parent
        todo += [(resolve(spec, f), f) for spec in pattern.findall(f.read_text())]
    return by


def sheets() -> dict[Path, Path | None]:
    linked = re.findall(r'<link rel="stylesheet" href="([^"]+)"', page())
    assert linked, "index.html links no stylesheet"
    return walk([UI / h.removeprefix(SERVED) for h in linked], CSS_IMPORT)


def gz(f: Path) -> int:
    return len(gzip.compress(f.read_bytes(), compresslevel=6))


def name(f: Path) -> str:
    return f.relative_to(UI).as_posix()


def screens() -> list[str]:
    """Every screen the router and the entry point name, by its module."""
    text = (UI / "app/router.js").read_text() + (UI / "app/main.js").read_text()
    found = {a or b for a, b in NAMED.findall(text)}
    return sorted(f"screens/{s}.js" for s in found)


def frame() -> dict[Path, Path | None]:
    return {**walk([UI / "app/main.js"]), **sheets()}


def first_paint(screen: str) -> dict[Path, Path | None]:
    """A screen's first paint: the frame and the screen's own static graph."""
    return {**walk([UI / "app/main.js", UI / screen]), **sheets()}


def measure() -> dict:
    """The frame's modules and size, and each screen's added modules and whole size."""
    base = frame()
    out = {
        "frame": {"total": sum(gz(f) for f in base), "modules": sorted(map(name, base))},
        "screens": {},
    }
    for s in screens():
        files = first_paint(s)
        out["screens"][s] = {
            "total": sum(gz(f) for f in files),
            "modules": sorted(name(f) for f in files if f not in base),
        }
    return out


def recorded() -> dict:
    return json.loads(FILE.read_text())


def write() -> None:
    FILE.write_text(json.dumps(measure(), indent=2) + "\n")


def report() -> list[str]:
    """Each first paint's size, its change from the file, and how much of the backstop is left."""
    now, was = measure(), recorded()
    kb = lambda n: f"{n / 1000:.1f} KB"  # noqa: E731
    rows = [("frame", now["frame"]["total"], was["frame"]["total"])]
    rows += [
        (s, v["total"], was["screens"].get(s, {}).get("total")) for s, v in now["screens"].items()
    ]
    lines = [f"{'first paint':<34}{'size':>10}{'change':>11}"]
    for label, n, old in rows:
        change = "new" if old is None else f"{(n - old) / 1000:+.1f} KB"
        lines.append(f"{label:<34}{kb(n):>10}{change:>11}")
    lines.append(f"backstop {kb(BACKSTOP)}, growth allowed {kb(GROWTH)} over the file")
    return lines


if __name__ == "__main__":
    if sys.argv[1:] == ["report"]:
        print("\n".join(report()))
    elif not sys.argv[1:]:
        write()
        print(f"wrote {FILE.relative_to(paths.ROOT)}")
    else:
        sys.exit("usage: python -m moolakata.dev.firstscreen [report]")

"""The first screen's size budget (requirements S17.3.4): what the browser fetches before the
first screen draws, compressed, stays under 150 KB, and ECharts is reached only through
`import()`. The first screen is the frame (app/main.js) with whichever of sign-in and the
Dashboard shows: the static import graph of the two, the import map resolving bare names to the
vendored copies, and the stylesheets the page links, with theirs. Each file is gzipped on its
own, as each is its own response."""

import gzip
import json
import re
from pathlib import Path

import pytest

from moolakata import paths

UI = paths.UI
BUDGET = 150_000  # bytes, gzipped (S17.3.4)
SCREENS = ("screens/signin.js", "screens/dashboard.js")
PAGE = (UI / "index.html").read_text()
# A static import or re-export: `import x from '…'`, `import '…'`, `export { y } from '…'`;
# never `import('…')`, whose module waits for its first use.
# A statement starts a line or follows another (minified vendor code).
STATIC = re.compile(
    r"""(?:^|[;}])[ \t]*(?:import|export)\b\s*(?:[\w$*\s{},]+?\s*from\s*)?["']([^"']+)["']""",
    re.M,
)
CSS_IMPORT = re.compile(r"""@import\s+url\(\s*["']?([^"')]+)["']?\s*\)""")
DYNAMIC = re.compile(r"""\bimport\(\s*["']([^"']+)["']\s*\)""")
SERVED = "/ui/v/{{version}}/"


def _import_map() -> dict[str, Path]:
    block = re.search(r'<script type="importmap"[^>]*>(.*?)</script>', PAGE, re.S)
    assert block, "index.html has no import map"
    served = json.loads(block[1])["imports"]
    return {name: UI / at.removeprefix(SERVED) for name, at in served.items()}


MAP = _import_map()


def _resolve(spec: str, at: Path) -> Path:
    if spec in MAP:
        return MAP[spec]
    assert spec.startswith((".", "/")), f"{at.relative_to(UI)}: {spec} isn't in the import map"
    return (UI / spec.removeprefix(SERVED) if spec.startswith("/") else at.parent / spec).resolve()


def _walk(starts, pattern) -> list[Path]:
    seen: list[Path] = []
    todo = [s.resolve() for s in starts]
    while todo:
        f = todo.pop()
        if f in seen:
            continue
        assert f.is_file(), f"{f} is imported but missing"
        seen.append(f)
        todo += [_resolve(spec, f) for spec in pattern.findall(f.read_text())]
    return seen


def _sheets() -> list[Path]:
    linked = re.findall(r'<link rel="stylesheet" href="([^"]+)"', PAGE)
    assert linked, "index.html links no stylesheet"
    return _walk([UI / h.removeprefix(SERVED) for h in linked], CSS_IMPORT)


def first_screen(screen: str) -> list[Path]:
    return _walk([UI / "app/main.js", UI / screen], STATIC) + _sheets()


def gz(f: Path) -> int:
    return len(gzip.compress(f.read_bytes(), compresslevel=6))


@pytest.mark.parametrize("screen", SCREENS)
def test_the_first_screen_is_under_150_kb_compressed(screen):
    files = first_screen(screen)
    sizes = sorted(((gz(f), f.relative_to(UI).as_posix()) for f in files), reverse=True)
    total = sum(n for n, _ in sizes)
    biggest = ", ".join(f"{name} {n // 1000} KB" for n, name in sizes[:8])
    assert total < BUDGET, f"{total // 1000} KB in {len(files)} files; the largest: {biggest}"


def test_echarts_is_reached_only_through_import():
    echarts = MAP["echarts"].resolve()
    for screen in SCREENS:
        assert echarts not in first_screen(screen), f"a static import from {screen} reaches it"
    # Nor from any other module of the app: a chart loads it when it first draws.
    app = [f for f in UI.rglob("*.js") if "vendor" not in f.parts and "tests" not in f.parts]
    static = [f.relative_to(UI).as_posix() for f in app
              if "echarts" in STATIC.findall(f.read_text())]  # fmt: skip
    assert static == []
    assert any("echarts" in DYNAMIC.findall(f.read_text()) for f in app), "no chart loads it"


def test_the_walk_follows_every_kind_of_static_import(tmp_path, monkeypatch):
    """The walk itself: a default, named, namespace and side-effect import, a re-export and a
    bare name are followed; `import()` and a word in a comment are not."""
    (tmp_path / "a.js").write_text(
        "import x from './b.js';\nimport {\n  y,\n  z,\n} from './c.js';\n"
        "import * as w from './d.js';\nimport './e.js';\nexport { v } from './f.js';\n"
        "import{u}from\"preact\";\nconst later = () => import('./g.js');\n"
        "// what to import next\nuse(['import', 'share']);\n"
    )
    for name in "bcdefg":
        (tmp_path / f"{name}.js").write_text("")
    (tmp_path / "preact.mjs").write_text("")
    monkeypatch.setitem(MAP, "preact", tmp_path / "preact.mjs")
    monkeypatch.setattr(__import__(__name__), "UI", tmp_path)
    got = {f.name for f in _walk([tmp_path / "a.js"], STATIC)}
    assert got == {"a.js", "b.js", "c.js", "d.js", "e.js", "f.js", "preact.mjs"}

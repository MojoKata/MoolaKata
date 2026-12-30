"""The first paint of each screen (requirements S17.3.4), read from the browser app's source: the
frame and the screen's own static import graph (moolakata.dev.firstscreen), held to what
web/ui/first-screen.json records for it. A screen fails when its first paint gains a module the
file does not list (named, with the module that imports it), when it grows more than 2 KB over
its recorded size, or when it passes the 400 KB backstop. `web/dev.sh first-screen` writes the
file, in the change that adds to a first paint, so the growth shows in its diff. The first
screen (sign-in, the Dashboard) stays under 150 KB, and ECharts is reached only through
`import()`."""

import pytest

from moolakata.dev import firstscreen as fs

BUDGET = 150_000  # bytes, gzipped: the first screen (S17.3.4)
FIRST = ("screens/signin.js", "screens/dashboard.js")
SCREENS = fs.screens()
RECORD = fs.recorded()
UPDATE = "if it is meant to, run web/dev.sh first-screen and commit first-screen.json"


def _added(files, base, listed):
    return [
        f"{fs.name(f)} (imported by {fs.name(by) if by else 'nothing'})"
        for f, by in files.items()
        if f not in base and fs.name(f) not in listed
    ]


def test_the_record_names_every_screen_and_no_other():
    assert sorted(RECORD["screens"]) == SCREENS, UPDATE


def test_the_frame_loads_only_the_modules_its_record_lists():
    base = fs.frame()
    new = _added(base, {}, set(RECORD["frame"]["modules"]))
    assert not new, "the frame's first paint gains:\n" + "\n".join(new) + f"\n{UPDATE}"


@pytest.mark.parametrize("screen", SCREENS)
def test_a_screens_first_paint_loads_only_the_modules_its_record_lists(screen):
    listed = set(RECORD["screens"].get(screen, {}).get("modules", []))
    new = _added(fs.first_paint(screen), fs.frame(), listed)
    assert not new, f"{screen}'s first paint gains:\n" + "\n".join(new) + f"\n{UPDATE}"


@pytest.mark.parametrize("screen", ["frame", *SCREENS])
def test_a_first_paint_grows_at_most_2_kb_over_its_record(screen):
    files = fs.frame() if screen == "frame" else fs.first_paint(screen)
    now = sum(fs.gz(f) for f in files)
    was = (RECORD["frame"] if screen == "frame" else RECORD["screens"][screen])["total"]
    assert now <= was + fs.GROWTH, f"{screen}: {now} bytes, {now - was} over its record; {UPDATE}"


@pytest.mark.parametrize("screen", SCREENS)
def test_no_first_paint_passes_the_backstop(screen):
    files = fs.first_paint(screen)
    sizes = sorted(((fs.gz(f), fs.name(f)) for f in files), reverse=True)
    total = sum(n for n, _ in sizes)
    biggest = ", ".join(f"{name} {n // 1000} KB" for n, name in sizes[:8])
    assert total <= fs.BACKSTOP, f"{total // 1000} KB in {len(files)} files; the largest: {biggest}"


@pytest.mark.parametrize("screen", FIRST)
def test_the_first_screen_is_under_150_kb_compressed(screen):
    files = fs.first_paint(screen)
    total = sum(fs.gz(f) for f in files)
    assert total < BUDGET, f"{total // 1000} KB in {len(files)} files"


def test_echarts_is_reached_only_through_import():
    echarts = fs.MAP["echarts"].resolve()
    for screen in SCREENS:
        assert echarts not in fs.first_paint(screen), f"a static import from {screen} reaches it"
    # Nor from any other module of the app: a chart loads it when it first draws.
    app = [f for f in fs.UI.rglob("*.js") if "vendor" not in f.parts and "tests" not in f.parts]
    static = [fs.name(f) for f in app if "echarts" in fs.STATIC.findall(f.read_text())]
    assert static == []
    assert any("echarts" in fs.DYNAMIC.findall(f.read_text()) for f in app), "no chart loads it"


def test_the_walk_follows_every_kind_of_static_import(tmp_path, monkeypatch):
    """The walk itself: a default, named, namespace and side-effect import, a re-export and a
    bare name are followed; `import()` and a word in a comment are not; each module found names
    the one that imports it."""
    (tmp_path / "a.js").write_text(
        "import x from './b.js';\nimport {\n  y,\n  z,\n} from './c.js';\n"
        "import * as w from './d.js';\nimport './e.js';\nexport { v } from './f.js';\n"
        "import{u}from\"preact\";\nconst later = () => import('./g.js');\n"
        "// what to import next\nuse(['import', 'share']);\n"
    )
    for name in "bcdefg":
        (tmp_path / f"{name}.js").write_text("")
    (tmp_path / "preact.mjs").write_text("")
    monkeypatch.setitem(fs.MAP, "preact", tmp_path / "preact.mjs")
    monkeypatch.setattr(fs, "UI", tmp_path)
    got = fs.walk([tmp_path / "a.js"])
    assert {f.name for f in got} == {"a.js", "b.js", "c.js", "d.js", "e.js", "f.js", "preact.mjs"}
    assert got[(tmp_path / "c.js").resolve()] == (tmp_path / "a.js").resolve()


def test_a_module_added_is_named_with_its_importer(tmp_path, monkeypatch):
    """What a failure says: the module a first paint gains and the one that imports it."""
    a, b, c = (tmp_path / f"{n}.js" for n in "abc")
    monkeypatch.setattr(fs, "UI", tmp_path)
    assert _added({a: None, b: a, c: b}, {a: None}, {"b.js"}) == ["c.js (imported by b.js)"]

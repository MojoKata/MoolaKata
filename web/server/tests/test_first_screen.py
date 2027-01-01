"""The first paint of each screen (requirements S17.3.4), read from the browser app's source and
measured in parts (moolakata.dev.firstscreen): the frame, the grid (the kit's grid and the
TanStack modules every list screen shares), and each screen's own modules beyond them, each held
to what web/ui/first-screen.json records for it. A part fails when it gains a module the file
does not list (named, with the module that imports it), when it grows more than 2 KB over its
recorded size, or when it passes its own backstop: the frame 100 KB, the grid 150 KB, a
screen's own 300 KB. A screen whose first paint starts or stops drawing the grid fails until
the file says so. `web/dev.sh first-screen` writes the file, in the change that adds to a first
paint, so the growth shows in its diff. The first screen (sign-in, the Dashboard) stays under
150 KB whole, ECharts is reached only through `import()`, and an account's tab loaded on its
first use brings the cards it draws."""

import re

import pytest

from moolakata import paths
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


def _part(label):
    """A part's modules as the app has them, and its record."""
    if label in fs.PARTS:
        return (fs.frame() if label == "frame" else fs.grid()), RECORD[label]
    return fs.own(label), RECORD["screens"][label]


def _sizes(files):
    sizes = sorted(((fs.gz(f), fs.name(f)) for f in files), reverse=True)
    biggest = ", ".join(f"{name} {n // 1000} KB" for n, name in sizes[:8])
    return sum(n for n, _ in sizes), biggest


def test_the_record_names_every_screen_and_no_other():
    assert sorted(RECORD["screens"]) == SCREENS, UPDATE


def test_the_grid_is_every_list_screens_shared_part():
    """The grid's part is what every screen that draws the grid loads of it: none of its
    modules is left out of a list screen's first paint, and some screen draws it."""
    drawn = [s for s in SCREENS if fs.draws_grid(s)]
    assert drawn, "no screen draws the grid"
    for s in drawn:
        missing = set(fs.grid()) - set(fs.first_paint(s))
        assert not missing, (s, sorted(map(fs.name, missing)))


@pytest.mark.parametrize("label", [*fs.PARTS, *SCREENS])
def test_a_part_loads_only_the_modules_its_record_lists(label):
    files, record = _part(label)
    new = _added(files, {}, set(record["modules"]))
    assert not new, f"{label}'s part gains:\n" + "\n".join(new) + f"\n{UPDATE}"


@pytest.mark.parametrize("screen", SCREENS)
def test_a_screen_draws_the_grid_as_its_record_says(screen):
    drawn = fs.draws_grid(screen)
    assert drawn == RECORD["screens"][screen]["grid"], (
        f"{screen}'s first paint {'now draws' if drawn else 'no longer draws'} the grid; {UPDATE}"
    )


@pytest.mark.parametrize("label", [*fs.PARTS, *SCREENS])
def test_a_part_grows_at_most_2_kb_over_its_record(label):
    files, record = _part(label)
    now, was = sum(fs.gz(f) for f in files), record["total"]
    assert now <= was + fs.GROWTH, f"{label}: {now} bytes, {now - was} over its record; {UPDATE}"


def test_the_backstops_are_the_ones_s17_3_4_names():
    """The requirement and the code name the same three backstops, so raising one in either
    fails until the other follows."""
    text = " ".join((paths.ROOT / "docs/requirements/S17-implementation-03-browser-app.md")
                    .read_text().split())
    named = re.search(r"its own backstop: the frame (\d+) KB, the grid (\d+) KB, "
                      r"a screen's own (\d+) KB\.", text)
    assert named, "S17.3.4 no longer names the three backstops"
    frame, grid, screen = (int(n) * 1000 for n in named.groups())
    assert fs.BACKSTOP == {"frame": frame, "grid": grid, "screen": screen}


@pytest.mark.parametrize("label", [*fs.PARTS, *SCREENS])
def test_no_part_passes_its_backstop(label):
    files, _ = _part(label)
    stop = fs.BACKSTOP[label if label in fs.PARTS else "screen"]
    total, biggest = _sizes(files)
    assert total <= stop, (
        f"{label}: {total // 1000} KB in {len(files)} files, past {stop // 1000} KB; "
        f"the largest: {biggest}"
    )


# An account's tabs loaded on their first use, each by the component the account's page draws,
# and a card it draws, which comes with it rather than popping in after it.
ACCOUNT_TABS = {
    "AccountPositions": "Open",  # Positions, its open positions' table
    "EducationGoal": "EducationAnswer",  # a 529's Goal, its funded answer
    "Settings": "SyncCard",  # Settings, its sync using the connector
    "Holdings": "HoldingsGrid",  # Holdings, what is held with its lots
    "Transactions": "TxGrid",  # Transactions, the account's on the grid
    "AccountDocuments": "DocumentsList",  # Documents, those kept with the account
    "Reconcile": "Reconcile",  # Reconcile, whose cards are its own module's
    "Sharing": "Sharing",  # Sharing, whose card is its own module's
    "Payoff": "Payoff",  # a loan's Payoff, whose cards are its own module's
}


@pytest.mark.parametrize(("tab", "card"), ACCOUNT_TABS.items())
def test_an_account_tab_loaded_on_first_use_brings_its_cards(tab, card):
    """S17.3.4: a tab the account's page loads when it is opened loads whole: its module is
    left out of the page's first paint, and the card it draws is in its static graph."""
    page = fs.UI / "screens/account.js"
    [spec] = re.findall(rf"later\(\(\) => import\('([^']+)'\), '{tab}'[,)]", page.read_text())
    module = fs.resolve(spec, page)
    assert module not in fs.first_paint("screens/account.js"), f"{fs.name(module)} is static"
    graph = fs.walk([module])
    assert any(f"export function {card}(" in f.read_text() for f in graph), (
        f"{card} is not in the static graph of {fs.name(module)}"
    )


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


def test_the_parts_split_a_first_paint_once(tmp_path, monkeypatch):
    """The parts themselves: a screen that draws the grid has its own part beyond the frame and
    the grid, which a module both import counts in once, in the frame; one that does not draw
    it keeps a grid module it imports alone in its own part."""
    files = {
        "main.js": "import './shared.js';",
        "shared.js": "",
        "kit/grid/grid.js": "import './source.js';\nimport '../../shared.js';",
        "kit/grid/source.js": "",
        "screens/list.js": "import '../kit/grid/grid.js';\nimport './mine.js';",
        "screens/mine.js": "",
        "screens/plain.js": "import '../kit/grid/source.js';",
    }
    for at, text in files.items():
        (tmp_path / at).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / at).write_text(text)
    monkeypatch.setattr(fs, "UI", tmp_path)
    monkeypatch.setattr(fs, "GRID", tmp_path / "kit/grid/grid.js")
    monkeypatch.setattr(fs, "sheets", dict)
    monkeypatch.setattr(fs, "frame", lambda: fs.walk([tmp_path / "main.js"]))
    monkeypatch.setattr(fs, "first_paint", lambda s: fs.walk([tmp_path / "main.js", tmp_path / s]))
    names = lambda d: sorted(map(fs.name, d))  # noqa: E731
    assert names(fs.frame()) == ["main.js", "shared.js"]
    assert names(fs.grid()) == ["kit/grid/grid.js", "kit/grid/source.js"]
    assert fs.draws_grid("screens/list.js") and not fs.draws_grid("screens/plain.js")
    assert names(fs.own("screens/list.js")) == ["screens/list.js", "screens/mine.js"]
    assert names(fs.own("screens/plain.js")) == ["kit/grid/source.js", "screens/plain.js"]


def test_a_module_added_is_named_with_its_importer(tmp_path, monkeypatch):
    """What a failure says: the module a first paint gains and the one that imports it."""
    a, b, c = (tmp_path / f"{n}.js" for n in "abc")
    monkeypatch.setattr(fs, "UI", tmp_path)
    assert _added({a: None, b: a, c: b}, {a: None}, {"b.js"}) == ["c.js (imported by b.js)"]

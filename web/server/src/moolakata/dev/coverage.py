"""What the tests reach (requirements S17.5.8), from what `web/check` or `web/dev.sh coverage`
measured into web/.dev/coverage/: coverage.py's data for the server, the servers the browser
tests start and the connector; V8's for the browser app, from `deno test --coverage` and the
browser tests' pages (tests/jscoverage.py), read through `deno coverage`.

    python -m moolakata.dev.coverage report [--check]   totals by area, the changed lines, HTML
    python -m moolakata.dev.coverage floor              raise web/coverage-floor.json to them
    python -m moolakata.dev.coverage site               the site: the reports and their history

`report` prints line and branch coverage by area and of the lines changed since the base (the
merge base with main; in CI the commit before), and writes the HTML reports, summary.md and
files.json. In GitHub Actions it also writes the job summary and annotations (the headline, and
the changed lines no test reaches, inline). `--check` fails when an area falls below its floor.
`floor` raises each area's floor to what was measured less its side's SLACK in lines and in
branches, rounded down to a tenth of a point, so run-to-run jitter doesn't fail however small
the area; it never lowers one (that is done by hand, with the reason in the commit). `site`
builds the coverage site (coverage_site.py)."""

import json
import math
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .. import paths
from . import impact

OUT = paths.WEB / ".dev" / "coverage"
FLOOR = paths.WEB / "coverage-floor.json"
SERVER = paths.WEB / "server" / "src" / "moolakata"
CONNECTOR = paths.ROOT / "connector" / "moolakata_connector"
# The browser app's own code: the served directories (static.SERVED_DIRS) that hold scripts,
# less the vendored libraries; api/types.js holds type definitions only.
BROWSER_DIRS = ("kit", "app", "api", "store", "screens", "components", "charts", "account-types")
NOT_CODE = {"api/types.js"}
# The ui-kit's tests and pages drive its code; they aren't code of the app.
NOT_CODE_DIRS = ("kit/tests/", "kit/pages/")
# The ui-kit is an area of its own, outside the browser app's: its tests run in a job of their own,
# skipped on a pull request that leaves it alone (S17.10.1).
KIT_AREA = "kit"
ANNOTATIONS = 9  # GitHub shows 10 notices a step: the headline and the nine largest gaps
# The lines or branches an area's measure may move by between runs: a count, not points, since
# one branch is a point of a one-file area. The server's and the connector's tests measure the
# same each run; the browser's move 10 or more lines and branches with their timing.
SLACK = {"server": 3, "connector": 3, "courier": 3, "browser": 40, "kit": 40}
BAR = 10  # the job summary's bars, in characters
# How well an area is tested, whatever its floor (S17.5.8): a star from 95%, green from 80%, red
# under 60%; each band has one mark in the job summary and its own look on the site.
BANDS = ((95.0, "top", "⭐"), (80.0, "good", "🟢"), (60.0, "fair", "🟡"), (0.0, "low", "🔴"))
# Where each side's files sit, for the shorter names the site shows.
ROOTS = (
    "web/server/src/moolakata/",
    "connector/moolakata_connector/",
    "courier/moolakata_courier/",
    "web/ui/",
)
# A route module of ui/ counts in the area it serves: the package of its own name, or the one
# named here. The routes that serve no package (accounts' lists, settings, sharing, …) stay in
# server/ui.
ROUTE_AREAS = {
    "accounts": "ledger",
    "connections": "connector",
    "imports": "importers",
    "items": "assets",
    "linked": "links",
    "positions": "options",
    "profile": "auth",
    "rules": "ledger",
    "session": "auth",
    "strategies": "options",
    "taxpanels": "taxes",
    "tokens": "auth",
    "transactions": "ledger",
    "unlock": "keys",
    "users": "auth",
    "wallets": "bitcoin",
    "welcome": "keys",
}


@dataclass
class File:
    """One file's measure: the lines that run and those that don't, and its branches."""

    area: str
    covered: set[int] = field(default_factory=set)
    missed: set[int] = field(default_factory=set)
    branches: int = 0
    branches_taken: int = 0


def area_of(rel: str) -> str | None:
    """The area a repository path counts in: a server package (with the routes that serve it),
    the server's top-level modules, a directory of the browser app, the ui-kit, or the connector."""
    parts = rel.split("/")
    if rel.startswith("web/server/src/moolakata/"):
        inner = parts[4:]
        if len(inner) == 1:
            return "server/core"
        if inner[0] == "ui" and len(inner) == 2:
            name = inner[1].removesuffix(".py")
            if name in ROUTE_AREAS:
                return f"server/{ROUTE_AREAS[name]}"
            if (SERVER / name / "__init__.py").exists():
                return f"server/{name}"
        return f"server/{inner[0]}"
    if rel.startswith("connector/moolakata_connector/"):
        return "connector"
    if rel.startswith("courier/moolakata_courier/"):
        return "courier"
    if rel.startswith("web/ui/") and len(parts) > 3 and parts[2] in BROWSER_DIRS:
        if rel.removeprefix("web/ui/").startswith(NOT_CODE_DIRS):
            return None
        return KIT_AREA if parts[2] == "kit" else f"browser/{parts[2]}"
    return None


def short(rel: str) -> str:
    """A file's path from its side's root: ledger/post.py, components/share.js."""
    for root in ROOTS:
        if rel.startswith(root):
            return rel.removeprefix(root)
    return rel


def _rel(name: str, base: Path) -> str:
    return (base / name).resolve().relative_to(paths.ROOT).as_posix()


# ---------- the server and the connector: coverage.py ----------


def server_files() -> dict[str, File]:
    import coverage

    data = OUT / "server"
    if not any(data.glob(".coverage*")):
        return {}
    os.chdir(paths.WEB / "server")
    cov = coverage.Coverage(
        data_file=str(data / ".coverage"), config_file=str(paths.WEB / "server" / "pyproject.toml")
    )
    # Each process wrote its own file (parallel); they are joined once, into .coverage.
    if any(data.glob(".coverage.*")):
        cov.combine()
        cov.save()
    cov.load()
    shutil.rmtree(OUT / "html" / "server", ignore_errors=True)
    cov.html_report(directory=str(OUT / "html" / "server"), title="MoolaKata: the server")
    cov.json_report(outfile=str(OUT / "server.json"))
    report = json.loads((OUT / "server.json").read_text())
    out = {}
    for name, f in report["files"].items():
        rel = _rel(name, Path.cwd())
        area = area_of(rel)
        if area is None:
            continue
        s = f["summary"]
        out[rel] = File(
            area,
            set(f["executed_lines"]),
            set(f["missing_lines"]),
            s.get("num_branches", 0),
            s.get("covered_branches", 0),
        )
    return out


# ---------- the browser app: V8's coverage through deno coverage ----------


def _utf16_length(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def unloaded(js: Path) -> None:
    """A coverage entry for each of the app's files that no test loaded, so it counts as not
    reached instead of not counting (V8 reports only the scripts it ran)."""
    seen = set()
    for f in js.glob("*.json"):
        seen.add(json.loads(f.read_text())["url"])
    for d in BROWSER_DIRS:
        for f in sorted((paths.UI / d).rglob("*.js")):
            rel = f.relative_to(paths.UI).as_posix()
            if rel in NOT_CODE or rel.startswith(NOT_CODE_DIRS) or f.as_uri() in seen:
                continue
            length = _utf16_length(f.read_text())
            entry = {
                "scriptId": "0",
                "url": f.as_uri(),
                "functions": [
                    {
                        "functionName": "",
                        "ranges": [{"startOffset": 0, "endOffset": length, "count": 0}],
                        "isBlockCoverage": True,
                    }
                ],
            }
            (js / f"unloaded-{rel.replace('/', '-')}.json").write_text(json.dumps(entry))


def deno(*args: str) -> subprocess.CompletedProcess:
    args_ = [str(paths.WEB / "dev.sh"), "deno", *args]
    return subprocess.run(args_, capture_output=True, text=True, check=True)  # noqa: S603


def git(*args: str) -> subprocess.CompletedProcess:
    args_ = [shutil.which("git") or "git", *args]
    return subprocess.run(args_, cwd=paths.ROOT, capture_output=True, text=True)  # noqa: S603


def browser_files() -> dict[str, File]:
    js = OUT / "js"
    if not any(js.glob("*.json")):
        return {}
    unloaded(js)
    include = "^" + re.escape(paths.UI.as_uri()) + "/(" + "|".join(BROWSER_DIRS) + ")/"
    # Deno's own default (test files), and the ui-kit's tests and pages.
    exclude = r"/kit/(tests|pages)/|test\.(js|mjs|ts|jsx|tsx)$"
    deno(
        "coverage",
        "--quiet",
        f"--include={include}",
        f"--exclude={exclude}",
        "--lcov",
        f"--output={OUT / 'browser.lcov'}",
        str(js),
    )
    html = js / "html"
    shutil.rmtree(html, ignore_errors=True)
    deno("coverage", "--quiet", f"--include={include}", f"--exclude={exclude}", "--html", str(js))
    shutil.rmtree(OUT / "html" / "browser", ignore_errors=True)
    shutil.move(str(html), str(OUT / "html" / "browser"))
    out: dict[str, File] = {}
    f = None
    for line in (OUT / "browser.lcov").read_text().splitlines():
        if line.startswith("SF:"):
            rel = _rel(line[3:].removeprefix("file://"), paths.ROOT)
            area = area_of(rel)
            f = out.setdefault(rel, File(area)) if area else None
        elif f is None:
            continue
        elif line.startswith("DA:"):
            n, hits = line[3:].split(",")[:2]
            (f.covered if int(hits) > 0 else f.missed).add(int(n))
        elif line.startswith("BRDA:"):
            f.branches += 1
            f.branches_taken += line.rsplit(",", 1)[1] not in ("-", "0")
    for f in out.values():
        f.missed -= f.covered
    return out


# ---------- totals, the changed lines, and what is shown ----------


def pct(part: int, whole: int) -> float | None:
    return round(100 * part / whole, 1) if whole else None


def counted(files: int, lines: int, reached: int, branches: int, taken: int) -> dict:
    return {
        "files": files,
        "lines": pct(reached, lines),
        "branches": pct(taken, branches),
        "lineCount": lines,
        "linesReached": reached,
        "branchCount": branches,
        "branchesReached": taken,
    }


def totals(files: dict[str, File]) -> dict[str, dict]:
    by: dict[str, list[File]] = {}
    for f in files.values():
        by.setdefault(f.area, []).append(f)
    out = {}
    for area in sorted(by):
        fs = by[area]
        out[area] = counted(
            len(fs),
            sum(len(f.covered) + len(f.missed) for f in fs),
            sum(len(f.covered) for f in fs),
            sum(f.branches for f in fs),
            sum(f.branches_taken for f in fs),
        )
    return out


def in_sum(area: str, prefix: str) -> bool:
    """Whether `area` counts under `prefix`: every area under "", those under "server/", or the
    one area a prefix with no slash names (the kit)."""
    return area.startswith(prefix) if prefix.endswith("/") or not prefix else area == prefix


def total(areas: dict, prefix: str = "") -> dict:
    """The areas under `prefix` (all of them by default) as one, summed from their counts; a
    prefix with no slash is that one area."""
    rows = [t for a, t in areas.items() if in_sum(a, prefix)]
    return counted(
        *(
            sum(t[k] for t in rows)
            for k in ("files", "lineCount", "linesReached", "branchCount", "branchesReached")
        )
    )


def file_rows(files: dict[str, File]) -> list[dict]:
    """Each file's counts, and its line-by-line report's path within the HTML reports:
    coverage.py names its own (status.json says which is which), deno's follow the source."""
    reports = {}
    status = OUT / "html" / "server" / "status.json"
    if status.exists():
        for f in json.loads(status.read_text())["files"].values():
            rel = _rel(f["index"]["file"], paths.WEB / "server")
            reports[rel] = "server/" + f["index"]["url"]
    out = []
    for rel, f in sorted(files.items()):
        if rel.startswith("web/ui/"):
            reports[rel] = "browser/" + rel.removeprefix("web/ui/") + ".html"
        lines = len(f.covered) + len(f.missed)
        row = counted(1, lines, len(f.covered), f.branches, f.branches_taken)
        out.append({"path": rel, "area": f.area, "report": reports.get(rel), **row})
    return out


def base_ref() -> str | None:
    """What the changed lines are counted from: MK_COVERAGE_BASE; in CI the commit before (a
    pull request's merge commit's first parent is its base; on main, the merge before);
    otherwise the merge base with main."""
    if os.environ.get("MK_COVERAGE_BASE"):
        return os.environ["MK_COVERAGE_BASE"]
    if os.environ.get("GITHUB_ACTIONS") == "true":
        return "HEAD^1"
    for main in ("upstream/main", "origin/main", "main"):
        r = git("merge-base", "HEAD", main)
        if r.returncode == 0:
            return r.stdout.strip()
    return None


HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def changed_lines(base: str) -> dict[str, set[int]]:
    """The lines added or changed since `base`, in the working tree, by repository path."""
    r = git(
        "diff", "-U0", "--no-color", base, "--", "web/server/src", "web/ui", "connector", "courier"
    )
    if r.returncode != 0:
        return {}
    out: dict[str, set[int]] = {}
    name = None
    for line in r.stdout.splitlines():
        if line.startswith("+++ "):
            name = line[6:] if line.startswith("+++ b/") else None
        elif name and (m := HUNK.match(line)):
            start, count = int(m[1]), int(m[2] if m[2] is not None else 1)
            out.setdefault(name, set()).update(range(start, start + count))
    return out


def ranges(lines: list[int]) -> list[tuple[int, int]]:
    out: list[list[int]] = []
    for n in sorted(lines):
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return [(a, b) for a, b in out]


def diff(files: dict[str, File], changed: dict[str, set[int]]) -> dict:
    covered = missed = 0
    gaps = []
    for rel, lines in sorted(changed.items()):
        f = files.get(rel)
        if f is None:
            continue
        covered += len(lines & f.covered)
        miss = lines & f.missed
        missed += len(miss)
        gaps += [(rel, a, b) for a, b in ranges(list(miss))]
    return {"covered": covered, "lines": covered + missed, "gaps": gaps}


def show(v: float | None) -> str:
    return "—" if v is None else f"{v:.1f}%"


def band(v: float) -> tuple[str, str]:
    """A percentage's band: its name and its dot."""
    return next((name, dot) for least, name, dot in BANDS if v >= least)


def bar(v: float | None) -> str:
    """A percentage as its band's dot, a bar of BAR characters, each a tenth, and the figure."""
    if v is None:
        return "—"
    n = round(v * BAR / 100)
    return f"{band(v)[1]} `{'█' * n}{'░' * (BAR - n)}` {show(v)}"


def reached(t: dict, kind: str) -> str:
    count, got = (t["lineCount"], t["linesReached"]) if kind == "lines" else (
        t["branchCount"], t["branchesReached"])  # fmt: skip
    return f"{got:,} of {count:,}" if count else "—"


def summary(
    areas: dict, floors: dict, d: dict | None, base: str | None, below: list, kit: bool = True
) -> str:
    """The table by area and the sums; `kit` False when the ui-kit's tests didn't run, whose
    sums are then shown as not run rather than measured from the app's use of the kit alone."""
    out = ["## Coverage", ""]
    if d is not None and d["lines"]:
        out.append(
            f"**Changed lines** (since `{base}`): {d['covered']} of {d['lines']} reached, "
            f"{show(pct(d['covered'], d['lines']))}."
        )
    elif d is not None:
        out.append(f"**Changed lines** (since `{base}`): none that run.")
    out += [
        "",
        "| Area | Files | Lines | Lines reached | Branches | Branches reached | Floor (lines / "
        "branches) |",
        "|---|---:|---|---:|---|---:|---|",
    ]

    def row(name: str, t: dict, floor: str) -> str:
        cells = [name, f"{t['files']:,}", bar(t["lines"]), reached(t, "lines")]
        cells += [bar(t["branches"]), reached(t, "branches"), floor]
        return "| " + " | ".join(cells) + " |"

    for area, t in areas.items():
        fl = floors.get(area)
        floor = f"{show(fl.get('lines'))} / {show(fl.get('branches'))}" if fl else "—"
        out.append(row(area + (" ⚠" if area in below else ""), t, floor))
    for name, prefix in SUMS:
        if kit or name not in WITH_KIT:
            out.append(row(f"**{name}**", total(areas, prefix), ""))
        else:
            out.append(f"| **{name}** | — | {NOT_RUN} | — | — | — | |")
    if d and d["gaps"]:
        out += ["", "**Changed lines no test reaches:**", ""]
        out += [f"- `{rel}`: {a}" + (f"–{b}" if b > a else "") for rel, a, b in d["gaps"]]
    if below:
        out += ["", f"**Below the floor:** {', '.join(below)}."]
    return "\n".join(out) + "\n"


# The rows that sum areas, last in each table, the same four on every run: the server's areas,
# the browser app's, the ui-kit, and everything (the connector too).
SUMS = (("Server", "server/"), ("Browser", "browser/"), ("Kit", KIT_AREA), ("Overall", ""))
# The sums the ui-kit counts in, not shown on a run that skipped its tests.
WITH_KIT = ("Kit", "Overall")
NOT_RUN = "not run (kit unchanged)"


def overall(areas: dict, kind: str, prefix: str) -> float | None:
    """The areas under `prefix` as one."""
    return total(areas, prefix)[kind]


def annotate(areas: dict, d: dict | None) -> None:
    """GitHub's workflow commands: a notice with the headline, and one on each of the largest
    stretches of changed lines no test reaches, shown on those lines in the pull request."""
    server, browser = (show(overall(areas, "lines", p)) for p in ("server/", "browser/"))
    head = f"server {server} of lines, browser {browser}"
    if KIT_AREA in areas:
        head += f", kit {show(areas[KIT_AREA]['lines'])}"
    if d is not None and d["lines"]:
        head += f"; changed lines {d['covered']} of {d['lines']} reached"
    print(f"::notice title=Coverage::{head}")
    if d:
        for rel, a, b in sorted(d["gaps"], key=lambda g: g[1] - g[2])[:ANNOTATIONS]:
            where = f"file={rel},line={a},endLine={b}"
            print(f"::notice {where},title=Not reached::no test runs these lines")


def measure() -> tuple[dict[str, File], dict]:
    OUT.mkdir(parents=True, exist_ok=True)
    files = server_files() | browser_files()
    return files, totals(files)


def floors() -> dict:
    return json.loads(FLOOR.read_text()) if FLOOR.exists() else {}


def under(areas: dict, fl: dict) -> list[str]:
    out = []
    for area, f in fl.items():
        t = areas.get(area)
        if t is None:
            continue
        if any(
            t[k] is not None and f.get(k) is not None and t[k] < f[k] for k in ("lines", "branches")
        ):
            out.append(area)
    return out


def cmd_report(check: bool) -> int:
    files, areas = measure()
    if not areas:
        print("nothing measured: run web/check or web/dev.sh coverage first")
        return 1
    fl = floors()
    kit = os.environ.get("MK_KIT_TESTED") != "0"
    if not kit:
        # A pull request that leaves the ui-kit alone skips its own tests (S17.10.1): the app's
        # tests reach the kit only as far as they use it, so it isn't measured this run, its
        # floor isn't held, and the sums it counts in aren't shown.
        files = {rel: f for rel, f in files.items() if f.area != KIT_AREA}
        areas = totals(files)
        fl = {area: f for area, f in fl.items() if area != KIT_AREA}
    base = base_ref()
    d = diff(files, changed_lines(base)) if base else None
    below = under(areas, fl)
    text = summary(areas, fl, d, base, below, kit)
    (OUT / "summary.md").write_text(text)
    (OUT / "totals.json").write_text(json.dumps(areas, indent=2) + "\n")
    # The same in agents' shape, with each area's group, for a pull request's coverage impact
    # table (`web/dev.sh coverage-impact`, CI's coverage-impact artifact).
    (OUT / "impact").mkdir(exist_ok=True)
    (OUT / "impact" / "totals.json").write_text(
        json.dumps(impact.agents_totals(areas), indent=2) + "\n"
    )
    (OUT / "files.json").write_text(json.dumps(file_rows(files), indent=1) + "\n")
    print(text)
    print(
        f"HTML: {OUT / 'html' / 'server' / 'index.html'}, {OUT / 'html' / 'browser' / 'index.html'}"
    )
    if os.environ.get("GITHUB_ACTIONS") == "true":
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
                f.write(text)
        annotate(areas, d)
    return 1 if check and below else 0


def slack_floor(area: str, reached: int, total: int) -> float:
    """What was reached less the area's slack, as a percentage rounded down to a tenth."""
    slack = SLACK[area.split("/")[0]]
    return math.floor(1000 * max(0, reached - slack) / total) / 10


def cmd_floor() -> int:
    totals_file = OUT / "totals.json"
    if not totals_file.exists():
        print("nothing measured: run web/check or web/dev.sh coverage first")
        return 1
    areas = json.loads(totals_file.read_text())
    if any("linesReached" not in t for t in areas.values()):
        print("measured before the counts were kept: run web/check or web/dev.sh coverage again")
        return 1
    old = floors()
    new = {}
    for area, t in areas.items():
        was = old.get(area, {})
        counts = {
            "lines": (t["linesReached"], t["lineCount"]),
            "branches": (t["branchesReached"], t["branchCount"]),
        }
        new[area] = {
            k: max(was.get(k) or 0, slack_floor(area, reached, total))
            for k, (reached, total) in counts.items()
            if total
        }
    FLOOR.write_text(json.dumps(new, indent=2, sort_keys=True) + "\n")
    print(f"{FLOOR.relative_to(paths.ROOT)}: {len(new)} areas")
    return 0


def main(argv: list[str]) -> int:
    what = argv[1] if len(argv) > 1 else "report"
    if what == "floor":
        return cmd_floor()
    if what == "site":
        from . import coverage_site

        return coverage_site.build()
    return cmd_report("--check" in argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv))

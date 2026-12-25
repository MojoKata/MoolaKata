"""A CI run's times, checked before a hardening step is signed off (REVIEW.md §11.7): each
job's wall time, slowest first, the run's own, and how evenly each family of parts (server
tests 1 of 6, …) splits its work. A job past BUDGET, or parts more uneven than SPREAD whose
slowest is the run's slowest job (balancing others would save nothing), is a reason to split
the tests further in that step, by more parts: the number of parts, and a change to what a
test does to make it quicker, are the user's to decide (REVIEW.md §11.7).

    web/dev.sh ci-times [RUN | --pr N]

With no argument, the run on the current branch's last pushed commit. It reads GitHub's API
through the gh CLI.

    web/dev.sh ci-durations [RUN...] [--pr N] [--last K]

gathers what each test took in several runs (their `durations-*` artifacts), and the checks a
part runs beside its tests, into web/server/tests/durations.json, by which CI's parts are split
(tests/parts.py): each the mean of the runs that measured it, so a refresh, made when ci-times
finds the parts uneven, evens them out rather than moving the slowest part with one runner's
pace. With no run named, main's last LAST passing runs (every part runs there); a run whose
artifacts are gone (after 30 days) is passed over. That file is the fallback: CI's parts split
by what `timings` hands them.

    python -m moolakata.dev.citimes timings OUT

is CI's first job (S17.10.1): main's last LAST passing runs' times, gathered the same way,
written to OUT for every part of the run to split by, so each makes the same split; when they
can't be had (no runs yet, their artifacts gone, the API refusing, a fork's token that can't
read them), the committed durations.json instead. It never fails for want of them, and says in
the log and in OUT's `from` which it used."""

import argparse
import datetime as dt
import json
import re
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .. import paths

REPO = "MojoKata/MoolaKata"
WORKFLOW = "check"
LAST = 5  # runs ci-durations gathers by default
BUDGET = 6 * 60  # seconds: a job past it is split further
SPREAD = 1.4  # the slowest part over the quickest: past it, the parts are split by time
PART = re.compile(r"^(.*?) (\d+) of (\d+)\b")
DURATIONS = paths.WEB / "server" / "tests" / "durations.json"


def gh(*args: str) -> str:
    cmd = [shutil.which("gh") or "gh", *args]
    return subprocess.run(cmd, capture_output=True, text=True, check=True).stdout  # noqa: S603


def seconds(start: str | None, end: str | None) -> int | None:
    if not start or not end:
        return None
    a, b = (dt.datetime.fromisoformat(x.replace("Z", "+00:00")) for x in (start, end))
    return int((b - a).total_seconds())


def clock(s: int | None) -> str:
    return "—" if s is None else f"{s // 60}m{s % 60:02d}s"


def report(jobs: list[dict]) -> tuple[list[str], list[str]]:
    """The run's lines, and what to do about it: each job past the budget, and each family of
    parts whose slowest is more than SPREAD times its quickest and is the run's slowest job."""
    ran = [j for j in jobs if j.get("conclusion") not in ("skipped", None) and j.get("started_at")]
    times = {j["name"]: seconds(j["started_at"], j["completed_at"]) for j in ran}
    starts = [j["started_at"] for j in ran]
    ends = [j["completed_at"] for j in ran if j.get("completed_at")]
    wall = seconds(min(starts), max(ends)) if starts and ends else None
    lines = [f"run: {clock(wall)} from the first job's start to the last one's end"]
    for name, s in sorted(times.items(), key=lambda kv: -(kv[1] or 0)):
        mark = "  ⚠ over budget" if s is not None and s > BUDGET else ""
        lines.append(f"  {clock(s):>8}  {name}{mark}")
    todo = [f"{n}: {clock(s)}, past the {clock(BUDGET)} budget" for n, s in times.items()
            if s is not None and s > BUDGET]  # fmt: skip
    families: dict[str, list[int]] = {}
    for name, s in times.items():
        if (m := PART.match(name)) and s:
            families.setdefault(m[1], []).append(s)
    longest = max((s for s in times.values() if s is not None), default=0)
    for family, ts in sorted(families.items()):
        if len(ts) > 1 and max(ts) > SPREAD * min(ts) and max(ts) == longest:
            todo.append(f"{family}: parts from {clock(min(ts))} to {clock(max(ts))}, uneven")
    return lines, todo


def find_run(pr: int | None) -> str:
    if pr is not None:
        sha = gh("pr", "view", str(pr), "-R", REPO, "--json", "headRefOid", "-q", ".headRefOid")
    else:
        git = [shutil.which("git") or "git", "rev-parse", "@{push}"]
        sha = subprocess.run(git, capture_output=True, text=True).stdout  # noqa: S603
    runs = json.loads(gh("api", f"repos/{REPO}/actions/runs?head_sha={sha.strip()}"))
    found = [r for r in runs["workflow_runs"] if r["name"] == WORKFLOW]
    if not found:
        raise SystemExit(f"no {WORKFLOW} run for {sha.strip()[:7]} yet")
    return str(found[0]["id"])


def mean(xs: list[float]) -> float:
    return round(sum(xs) / len(xs), 1)


def gathered(runs: list[dict[str, dict]]) -> dict:
    """Runs' files (each run's by file name) as durations.json keeps them: each long test's
    time the mean of the runs that named it, what a short one takes on average over them all,
    and each check beside the tests (`*.checks.json`) the mean of the runs that measured it."""
    tests: dict[str, list[float]] = defaultdict(list)
    ahead: dict[str, list[float]] = defaultdict(list)
    total, count = 0.0, 0
    for files in runs:
        for name, data in files.items():
            if name.endswith(".checks.json"):
                for check, s in data.items():
                    ahead[check].append(s)
                continue
            for test, s in data["tests"].items():
                tests[test].append(s)
            total += data["shortTotal"]
            count += data["shortCount"]
    return {"short": round(total / count, 3) if count else 1.0,
            "ahead": {c: mean(s) for c, s in sorted(ahead.items())},
            "tests": {t: mean(s) for t, s in sorted(tests.items())}}  # fmt: skip


def last_runs(k: int) -> list[str]:
    """The last k passing runs of the check workflow on main: a failed run's timed-out tests
    would skew the mean."""
    out = gh("run", "list", "-R", REPO, "--workflow", f"{WORKFLOW}.yml", "--branch", "main",
             "--event", "push", "--status", "success", "-L", str(k), "--json", "databaseId",
             "-q", ".[].databaseId")  # fmt: skip
    return out.split()


# What gh says when a run keeps no artifact by the pattern: they're gone (after 30 days).
GONE = ("no valid artifacts found", "no artifact matches")


def said(e: subprocess.CalledProcessError) -> str:
    """What a failed gh command said: its last line on stderr."""
    lines = (e.stderr or "").strip().splitlines()
    return lines[-1] if lines else str(e)


def kept(run: str, into: Path) -> dict[str, dict]:
    """A run's durations files by name; none once its artifacts are gone. A download refused
    otherwise (a token that can't read them, the API failing) raises."""
    try:
        gh("run", "download", run, "-R", REPO, "-p", "durations-*", "-D", str(into))
    except subprocess.CalledProcessError as e:
        if any(g in said(e) for g in GONE):
            return {}
        raise
    return {f.name: json.loads(f.read_text()) for f in sorted(into.rglob("*.json"))}


def fetched(runs: list[str]) -> dict[str, dict[str, dict]]:
    """Each run's durations files, by run, those whose artifacts are gone or refused passed
    over, the log saying which. The runs are fetched side by side: CI's parts wait for them
    (`timings`)."""
    files: dict[str, dict[str, dict]] = {}
    runs = list(dict.fromkeys(runs))

    def one(run: str, tmp: str) -> tuple[dict[str, dict], str | None]:
        try:
            return kept(run, Path(tmp) / run), None
        except subprocess.CalledProcessError as e:
            return {}, said(e)

    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(max(len(runs), 1)) as pool:
        for run, (got, refused) in zip(runs, pool.map(lambda r: one(r, tmp), runs), strict=True):
            if got:
                files[run] = got
            elif refused:
                print(f"run {run}'s durations were refused ({refused}): passed over")
            else:
                print(f"run {run} kept no durations (they go after 30 days): passed over")
    return files


def timings(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m moolakata.dev.citimes timings",
                                description="the timings a CI run's parts split by")  # fmt: skip
    p.add_argument("out", type=Path, help="where to write them")
    args = p.parse_args(argv)
    try:
        runs = last_runs(LAST)
        files = fetched(runs)
        new = gathered(list(files.values())) if files else None
        why = f"runs {' '.join(runs)} gave no durations" if runs else "main has no passing runs"
    # Whatever stops the runs' times being had (gh refusing or missing, an artifact not what
    # parts.py writes), the split goes on by the committed times rather than fail (S17.10.1).
    except Exception as e:
        new, why = None, f"main's runs could not be read: {type(e).__name__}: {str(e).strip()}"
        if isinstance(e, subprocess.CalledProcessError) and e.stderr:
            why += f" ({said(e)})"
    if new is not None:
        new["from"] = f"the mean of main's check runs {' '.join(files)}"
    else:
        new = json.loads(DURATIONS.read_text())
        new["from"] = f"the committed tests/durations.json, as {why}"
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(new, indent=1) + "\n")
    print(f"timings: {len(new['tests'])} tests named, from {new['from']}")
    return 0


def durations(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="web/dev.sh ci-durations", description="what each test took")
    p.add_argument("runs", nargs="*", help="run ids; by default main's last passing runs")
    p.add_argument("--pr", type=int, help="also the run on a pull request's head")
    p.add_argument("--last", type=int, help=f"also main's last K passing runs ({LAST} alone)")
    args = p.parse_args(argv)
    runs = [*args.runs, *([find_run(args.pr)] if args.pr is not None else [])]
    if args.last or not runs:
        runs += last_runs(args.last or LAST)
    files = fetched(runs)
    if not files:
        raise SystemExit(f"runs {' '.join(runs)} kept no durations")
    new = gathered(list(files.values()))
    DURATIONS.write_text(json.dumps(new, indent=1) + "\n")
    shown = DURATIONS.relative_to(paths.ROOT) if DURATIONS.is_relative_to(paths.ROOT) else DURATIONS
    print(f"{shown}: {len(new['tests'])} tests named, from runs {' '.join(files)}; a short "
          f"test {new['short']} s; beside the tests {new['ahead'] or 'nothing'}")  # fmt: skip
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="web/dev.sh ci-times", description=__doc__.split("\n\n")[0])
    p.add_argument("run", nargs="?", help="a run id; by default the current branch's last run")
    p.add_argument("--pr", type=int, help="the run on a pull request's head")
    args = p.parse_args(argv)
    run = args.run or find_run(args.pr)
    jobs = json.loads(gh("api", f"repos/{REPO}/actions/runs/{run}/jobs?per_page=100"))["jobs"]
    lines, todo = report(jobs)
    print(f"check run {run}")
    print("\n".join(lines))
    print("\n".join(["", "to split further:", *(f"  {t}" for t in todo)]) if todo else
          "\nwithin budget: nothing to split")  # fmt: skip
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["durations"]:
        sys.exit(durations(sys.argv[2:]))
    if sys.argv[1:2] == ["timings"]:
        sys.exit(timings(sys.argv[2:]))
    sys.exit(main())

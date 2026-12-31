"""A pull request's "Test coverage impact" table (requirements S17.5.8), made by agents' own
`agents/ci/coverage_impact.py` from the `totals.json` CI's coverage job keeps in its
`coverage-impact` artifact, in agents' shape with each area's group (server, browser, kit):

    web/dev.sh coverage-impact PR [--area NAME ...]

Before is main's last check.yml run on a push that passed, After the run that passed on the
pull request's head commit, or, where that one passed by the CI shortcut, the run that tested its
tree (agents' own following of it). agents' command line reads its base from `master`, which this
repository has none of, so its parts are called here with main as the base."""

import argparse
import importlib.util
import sys

from .. import paths

REPO = "MojoKata/MoolaKata"
WORKFLOW = "check.yml"
ARTIFACT = "coverage-impact"
BASE = "main"
SCRIPT = paths.ROOT / "agents" / "ci" / "coverage_impact.py"
# The groups of agents' table, by the start of an area's name; the ui-kit's one area is named
# apart from its group, since a row's name is its own.
GROUPS = (("server/", "server"), ("browser/", "browser"))
KIT = ("kit", "ui-kit")


def agents_totals(areas: dict) -> dict:
    """The areas as agents' coverage_report.py writes them: each area's lines and branches and
    how many were reached, and its group."""
    out = {}
    for name, t in areas.items():
        group = next((g for start, g in GROUPS if name.startswith(start)), None)
        if name == KIT[0]:
            name, group = KIT[1], "kit"
        row = {
            "lines": t["lineCount"],
            "reached": t["linesReached"],
            "branches": t["branchCount"],
            "taken": t["branchesReached"],
        }
        out[name] = row | ({"group": group} if group else {})
    return out


def _agents():
    spec = importlib.util.spec_from_file_location("coverage_impact", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # its dataclasses look their module up
    spec.loader.exec_module(mod)
    return mod


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="web/dev.sh coverage-impact")
    p.add_argument("pr", type=int, help="the pull request")
    p.add_argument("--area", action="append", default=[], metavar="NAME",
                   help="an area the pull request set out to change")  # fmt: skip
    a = p.parse_args(argv)
    ci = _agents()
    of = ci.Project(REPO, WORKFLOW, ARTIFACT)
    try:
        after = ci.pr_run(ci.gh, of, a.pr)
        read, areas = ci.run_areas(ci.gh, of, after["id"], follow=True)
        base = ci._passed(ci.gh, of, ["--branch", BASE, "--event", "push"])
        before = None
        if base:
            base_read, base_areas = ci.run_areas(ci.gh, of, base["id"])
            before = (ci._of_run(base, base_read), base_areas)
    except ci.GhFailed as e:
        raise SystemExit(f"coverage-impact: {e}") from None
    text = ci.report(before, (ci._of_run(after, read), areas), a.area, WORKFLOW)
    # agents' words name its own base branch; the table's rows are areas, never it
    lines = [ln if ln.startswith("|") else ln.replace("master", BASE) for ln in text.split("\n")]
    sys.stdout.write("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())

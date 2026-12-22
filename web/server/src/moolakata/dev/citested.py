"""Whether a pull request's run tests what a passing run tested already (S17.10.1): the tree
it checks out (the pull request merged into its base) is the tree a passing `check` run of
the head commit, or of one of its parents, recorded as its `tested-tree` artifact. So main
merged into a stacked pull request after the squash of the one below it, which carries the
same changes, passes at once rather than running every part again.

    python -m moolakata.dev.citested TREE HEAD OUT

is the `changes` job's step: it writes `tested=true` (and the run it matched) or
`tested=false` to OUT, `$GITHUB_OUTPUT`. It never fails the run: any doubt (no runs, an
artifact gone, the API refusing) is `tested=false`, and every part runs."""

import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

REPO = "MojoKata/MoolaKata"
WORKFLOW_PATH = ".github/workflows/check.yml"
ARTIFACT = "tested-tree"


def _run(*cmd: str) -> str:
    return subprocess.run(  # noqa: S603
        [shutil.which(cmd[0]) or cmd[0], *cmd[1:]],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout


def parents(head: str) -> list[str]:
    """The head commit's parents: a merge of main into a pull request has the tip before it."""
    return _run("git", "rev-parse", f"{head}^@").split()


def passing_runs(repo: str, sha: str) -> list[str]:
    """The passing `check` runs of a pull request's head commit, newest first. Filtered here by
    their conclusion: the API's own `status=success` leaves passing runs out."""
    out = _run(
        "gh", "api", f"repos/{repo}/actions/runs?head_sha={sha}&per_page=50",
        "--jq",
        f'.workflow_runs[] | select(.path == "{WORKFLOW_PATH}" and .conclusion == "success") | .id',
    )  # fmt: skip
    return out.split()


def tested_tree(repo: str, run: str) -> str | None:
    """The tree a run tested, from its artifact; none when it has none (older runs, gone)."""
    with tempfile.TemporaryDirectory() as tmp:
        try:
            _run("gh", "run", "download", run, "-R", repo, "-n", ARTIFACT, "-D", tmp)
        except subprocess.CalledProcessError:
            return None
        got = Path(tmp) / "tree"
        return got.read_text().strip() if got.exists() else None


def matched(
    tree: str,
    head: str,
    repo: str = REPO,
    *,
    parents_of: Callable[[str], list[str]] = parents,
    runs_of: Callable[[str, str], list[str]] = passing_runs,
    tree_of: Callable[[str, str], str | None] = tested_tree,
) -> str | None:
    """The passing run that tested `tree`, among the head's and its parents' runs; none."""
    for sha in [head, *parents_of(head)]:
        for run in runs_of(repo, sha):
            if tree_of(repo, run) == tree:
                return run
    return None


def main(argv: list[str]) -> int:
    tree, head, out = argv
    repo = os.environ.get("GITHUB_REPOSITORY", REPO)
    try:
        run = matched(tree, head, repo)
    except (subprocess.SubprocessError, OSError) as e:
        print(f"not looked up ({e}): every part runs")
        run = None
    lines = [f"tested={'true' if run else 'false'}", f"tested_run={run or ''}"]
    with open(out, "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(
        f"tree {tree}: "
        + (f"passed in run {run}; the parts are skipped" if run else "not tested yet")
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

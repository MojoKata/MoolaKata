"""The address of a page a pull request's CI run kept as its artifact (S12.9, S17.3.10.4):

    web/dev.sh mockup-link PR [hand]   the generated mockup, or with hand the hand-written one
    web/dev.sh kit-link PR             the ui-kit's pages, packed into one file

It reads the newest `check` run of the pull request's head. A run whose tree a passing run
tested already passes by the shortcut (S17.10.1), every part skipped, so it keeps no page of
its own: its `changes` job's log names the run it matched (the `pr-stack` skill's
`same_tree.py` says "passed in run N"), whose page is the one for this tree, and that run is
read instead, through any shortcut runs before it. It reads GitHub's API through the gh CLI."""

import json
import re
import shutil
import subprocess
import sys

REPO = "MojoKata/MoolaKata"
WORKFLOW = "check"
FILES = {
    ("mockup-link", ""): "MoolaKata-app.html",
    ("mockup-link", "hand"): "MoolaKata-mock.html",
    ("kit-link", ""): "kit.html",
}
# What same_tree.py writes in the `changes` job's log when this run's tree passed already.
MATCHED = re.compile(r"passed in run (\d+); the parts are skipped")
HOPS = 10  # shortcut runs followed back at most: a longer chain is no stack's


class Missing(Exception):
    """No page to link to, and why, for the person who asked."""


def gh(*args: str) -> str:
    cmd = [shutil.which("gh") or "gh", *args]
    return subprocess.run(cmd, capture_output=True, text=True, check=True).stdout  # noqa: S603


def head_run(pr: int) -> str:
    """The newest `check` run of the pull request's head commit."""
    sha = gh("pr", "view", str(pr), "-R", REPO, "--json", "headRefOid", "-q", ".headRefOid")
    sha = sha.strip()
    run = gh("run", "list", "-R", REPO, "--commit", sha, "--workflow", WORKFLOW, "--limit", "1",
             "--json", "databaseId", "-q", ".[0].databaseId").strip()  # fmt: skip
    if not run:
        raise Missing(f"no {WORKFLOW} run of {sha[:12]} (yet)")
    return run


def kept(run: str, name: str) -> str | None:
    """The id of the artifact `name` the run kept; none when it kept none. A run keeps more
    artifacts than one page lists (30), so every page is read."""
    each = f'.artifacts[] | select(.name == "{name}") | "\\(.id) \\(.expired)"'
    out = gh("api", "--paginate", f"repos/{REPO}/actions/runs/{run}/artifacts?per_page=100",
             "-q", each)  # fmt: skip
    found = [line.split() for line in out.splitlines() if line.strip()]
    live = [a for a, expired in found if expired != "true"]
    if live:
        return live[0]
    if found:
        raise Missing(f"run {run}'s {name} has expired (artifacts are kept 30 days)")
    return None


def matched(run: str) -> str | None:
    """The run whose tree this one's shortcut matched (S17.10.1); none when it ran its parts,
    or its `changes` job has not finished."""
    jobs = json.loads(gh("api", f"repos/{REPO}/actions/runs/{run}/jobs?per_page=100"))["jobs"]
    job = next((j for j in jobs if j["name"] == "changes"), None)
    if job is None or job.get("status") != "completed":
        return None
    found = MATCHED.search(gh("run", "view", "-R", REPO, "--job", str(job["id"]), "--log"))
    return found.group(1) if found else None


def link(run: str, name: str, say=lambda line: None) -> str:
    """The address of `name` as `run` kept it, or as the run its shortcut matched kept it."""
    seen: list[str] = []
    while True:
        artifact = kept(run, name)
        if artifact:
            return f"https://github.com/{REPO}/actions/runs/{run}/artifacts/{artifact}"
        seen.append(run)
        source = matched(run)
        if source is None:
            whose = f" (the run that run {seen[-2]} passed by)" if len(seen) > 1 else ""
            raise Missing(f"run {run}{whose} kept no {name} (yet)")
        if source in seen:
            raise Missing(f"run {run}'s shortcut loops back to run {source}")
        if len(seen) >= HOPS:
            raise Missing(f"run {seen[0]}'s shortcut leads back past {HOPS} runs, to run {source}")
        say(f"run {run} passed by the shortcut: its tree passed in run {source}")
        run = source


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    usage = "usage: web/dev.sh mockup-link PR [hand] | kit-link PR"
    if len(args) not in (2, 3) or not args[1].isdigit():
        print(usage, file=sys.stderr)
        return 2
    name = FILES.get((args[0], args[2] if len(args) == 3 else ""))
    if name is None:
        print(usage, file=sys.stderr)
        return 2
    try:
        print(link(head_run(int(args[1])), name, say=lambda line: print(line, file=sys.stderr)))
    except Missing as e:
        print(e, file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as e:
        print(f"gh {' '.join(e.cmd[1:3])} failed: {(e.stderr or '').strip()}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

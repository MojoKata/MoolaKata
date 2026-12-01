"""Mutation runs (requirements S17.5.12, docs/mutation-testing.md): the mutation skill's script,
agents/skills/mutation/mutate.py, with this project's config, web/server/mutation.toml.
`web/dev.sh mutate` runs the script itself; this module loads it, set up with the config, for
what reads the runs here (the hardening page, from the records) and for the config's tests.

It also says, as the mutate workflow's first job (`python -m moolakata.dev.mutate start`), what
a run of that workflow does: a push to main runs the tools' own trial only when the tooling
changed, and a full, `rest` or `jobs` run starts only on tooling whose latest trial on main
passed (docs/mutation-testing.md, *The tools' own trial*). That belongs in the skill's script,
from its config; it is here until the script takes it."""

import argparse
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from .. import paths

CONFIG = paths.WEB / "server" / "mutation.toml"
SCRIPT = paths.ROOT / "agents" / "skills" / "mutation" / "mutate.py"


def _load():
    spec = importlib.util.spec_from_file_location("mutation_skill", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.setup(CONFIG)
    return module


core = _load()
RECORDS = core.RECORDS  # each run's record, <name>.json, and survivors/<area>.json
COUNTED = core.COUNTED  # a record's outcomes, in order

# The tooling a trial checks, beside the skill's own folder in the pinned submodule: what a
# run's jobs do is these and nothing else (the server's code and tests are what they test).
TRIAL_PATHS = (
    ".github/workflows/mutate.yml",
    "web/server/mutation.toml",
    "web/server/src/moolakata/dev/mutate.py",
)
SKILL = ("agents", "skills/mutation")  # the submodule, and the skill's folder in it
ARTIFACT = "trial-tooling-"  # + the tooling's hash: the trial's artifact, which the gate finds
NO_COMMIT = "0" * 40  # a push's `before` when there was none (a new branch)


def _git(cwd: Path, *args: str) -> str:
    cmd = ["git", *args]
    out = subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, text=True)  # noqa: S603
    return out.stdout.strip()


def skill_tree(commit: str, root: Path = paths.ROOT) -> str:
    """The skill's folder as `commit` pins it, by its tree's id. The pinned commit is fetched
    into the submodule when it lacks it: a runner's may hold only the commit it checked out."""
    pin = _git(root, "rev-parse", f"{commit}:{SKILL[0]}")
    sub = root / SKILL[0]
    try:
        _git(sub, "cat-file", "-e", f"{pin}^{{commit}}")
    except subprocess.CalledProcessError:
        _git(sub, "fetch", "--quiet", "origin", pin)
    return _git(sub, "rev-parse", f"{pin}:{SKILL[1]}")


def tooling_parts(commit: str, root: Path = paths.ROOT) -> dict[str, str]:
    """Each part of the tooling at `commit`, by its git object's id."""
    parts = {"/".join(SKILL): skill_tree(commit, root)}
    for path in TRIAL_PATHS:
        parts[path] = _git(root, "rev-parse", f"{commit}:{path}")
    return parts


def hashed(parts: dict[str, str]) -> str:
    text = "".join(f"{path} {oid}\n" for path, oid in sorted(parts.items()))
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def tooling(commit: str = "HEAD", root: Path = paths.ROOT) -> str:
    """The tooling at `commit`, as one hash: equal for any two commits whose tooling is."""
    return hashed(tooling_parts(commit, root))


def trial_needed(before: str, after: str, root: Path = paths.ROOT) -> tuple[bool, str]:
    """Whether a push from `before` to `after` runs the trial, and why: when a part of the
    tooling differs between them (for `agents`, when the skill's folder differs between the two
    pins, not on any repin)."""
    if not before or before == NO_COMMIT:
        return True, "no commit before this push to compare with"
    try:
        old = tooling_parts(before, root)
    except subprocess.CalledProcessError as e:
        return True, f"the tooling before this push can't be read ({(e.stderr or '').strip()})"
    new = tooling_parts(after, root)
    changed = [path for path in new if old.get(path) != new[path]]
    if not changed:
        return False, "the mutation tooling is as before"
    return True, f"changed: {', '.join(changed)}"


Gh = Callable[..., str]


def gate(repo: str, tool: str, gh: Gh) -> str | None:
    """None when main's latest finished trial of this tooling passed; otherwise why not, and
    the trial to run. A trial keeps its tooling as an artifact named for it (ARTIFACT), so the
    trials of this tooling are the runs holding that artifact; one still running, or cancelled,
    says nothing yet."""
    listed = json.loads(gh("api", f"repos/{repo}/actions/artifacts?name={ARTIFACT}{tool}"
                                  "&per_page=100"))  # fmt: skip
    runs = sorted({a["workflow_run"]["id"] for a in listed["artifacts"]
                   if a["workflow_run"].get("head_branch") == "main"}, reverse=True)  # fmt: skip
    under_way = None
    for run in runs:
        got = json.loads(gh("run", "view", str(run), "-R", repo,
                            "--json", "status,conclusion,url"))  # fmt: skip
        if got["status"] != "completed":
            under_way = under_way or got["url"]
            continue
        if got["conclusion"] == "cancelled":
            continue
        if got["conclusion"] == "success":
            return None
        said = f"main's latest trial of this tooling ({tool}) failed: {got['url']}."
        break
    else:
        said = f"no trial of this tooling ({tool}) has passed on main"
        said += f"; one is under way: {under_way}." if under_way else "."
    return (f"{said} Run the trial, once this tooling is on main: gh workflow run "
            f"{core.WORKFLOW} -R {repo} --ref main -f trial=true (or Run workflow on main, "
            "trial ticked), then start this run again once it passes.")  # fmt: skip


def start(argv: list[str], root: Path = paths.ROOT, gh: Gh | None = None) -> int:
    """What a run of the mutate workflow does, as its first job's outputs: `run` (whether any
    job runs), `trial` and `tooling` (the hash). A push runs the trial when the tooling changed;
    a trial by hand runs alone; a `changed` run goes ahead; a full, `rest` or `jobs` run goes
    ahead only past the gate. A trial keeps its tooling's parts in <scratch>/trial/."""
    p = argparse.ArgumentParser(prog="python -m moolakata.dev.mutate start")
    p.add_argument("--event", required=True)
    p.add_argument("--before", default="")
    p.add_argument("--trial", action="store_true")
    p.add_argument("--rest", default="")
    p.add_argument("--jobs", default="")
    p.add_argument("--changed", default="")
    p.add_argument("--repo", default=core.REPO)
    args = p.parse_args(argv)
    parts = tooling_parts("HEAD", root)
    tool = hashed(parts)
    print(f"tooling {tool}: " + ", ".join(f"{k} {v[:12]}" for k, v in sorted(parts.items())),
          flush=True)  # fmt: skip
    if args.event == "push":
        trial, why = trial_needed(args.before, "HEAD", root)
        print(f"{'the trial runs' if trial else 'no trial'}: {why}")
    elif args.trial:
        if args.rest or args.jobs or args.changed:
            print("refused: a trial runs alone, without rest, jobs or changed", file=sys.stderr)
            return 2
        trial = True
    else:
        trial = False
        if not args.changed:
            refused = gate(args.repo, tool, gh or core.gh_read)
            if refused:
                print(f"refused: {refused}", file=sys.stderr)
                return 2
            print(f"main's latest trial of this tooling ({tool}) passed")
    if trial:
        kept = root / core.SCRATCH.relative_to(core.ROOT) / "trial" / "tooling.txt"
        kept.parent.mkdir(parents=True, exist_ok=True)
        lines = [f"tooling {tool}", *(f"{k} {v}" for k, v in sorted(parts.items()))]
        kept.write_text("\n".join(lines) + "\n")
    outputs = {"run": args.event != "push" or trial, "trial": trial, "tooling": tool}
    said = "".join(f"{k}={str(v).lower() if isinstance(v, bool) else v}\n"
                   for k, v in outputs.items())  # fmt: skip
    if out := os.environ.get("GITHUB_OUTPUT"):
        with open(out, "a") as f:
            f.write(said)
    else:
        print(said, end="")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["start"]:
        return start(argv[1:])
    return core.main(argv)


if __name__ == "__main__":
    sys.exit(main())

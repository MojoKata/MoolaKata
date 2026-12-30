"""CI's shortcut for a tree a passing run tested already (S17.10.1), as the workflow wires it: the
first job answers `tested` with the pr-stack skill's script (agents/, its own tests there); every
part but the first jobs waits on it and is skipped when it is true; the check then passes, and a
passing pull request's run keeps its tree for later runs. The release workflow's pull-request
builds take the same shortcut among its own runs (S17.10.2); a tag's run never does."""

import importlib.util
import re
import subprocess

import pytest
import yaml

from moolakata import paths


def test_a_tree_tested_already_skips_every_part_and_the_check_passes():
    workflow = yaml.safe_load((paths.ROOT / ".github" / "workflows" / "check.yml").read_text())
    jobs = workflow["jobs"]
    first = jobs["changes"]
    assert first["permissions"] == {"contents": "read", "actions": "read"}
    assert first["outputs"]["tested"] == "${{ steps.tested.outputs.tested }}"
    assert first["steps"][0]["with"]["submodules"] is True  # the script is in agents/
    step = next(s for s in first["steps"] if s.get("id") == "tested")
    assert "python3 agents/skills/pr-stack/same_tree.py " in step["run"]
    assert (paths.ROOT / "agents" / "skills" / "pr-stack" / "same_tree.py").exists()
    roots = {"tests", "reversed", "browser", "mockup-crawl", "mockups", "ui-kit", "ui-kit-engines",
             "mutation-preflight"}  # fmt: skip
    for name in roots:
        assert "needs.changes.outputs.tested != 'true'" in jobs[name]["if"], name
    # Every other part waits on one of those, or is the first jobs or the check.
    rest = set(jobs) - roots - {"changes", "timings", "check", "coverage-site"}
    assert rest == {"app-mockup", "coverage"}
    check = jobs["check"]
    script = next(s for s in check["steps"] if "run" in s)["run"]
    assert 'if [ "$CHANGES" = success ] && [ "$TESTED" = true ]; then' in script
    kept = next(s for s in check["steps"] if s.get("uses", "").startswith("actions/upload"))
    assert kept["with"]["name"] == "tested-tree"
    assert kept["if"] == "github.event_name == 'pull_request'"


@pytest.mark.parametrize(("tested", "run"), [("true", "52429423479\n"), ("false", None)])
def test_a_shortcut_run_keeps_beside_its_tree_the_run_it_matched(tmp_path, tested, run):
    """S17.10.1: a run passed by the shortcut builds nothing, so its `tested-tree` names the run
    whose tree it matched (`run`), where web/dev.sh mockup-link finds the pages; a run of its
    own parts keeps its tree alone."""
    workflow = yaml.safe_load((paths.ROOT / ".github" / "workflows" / "check.yml").read_text())
    first = workflow["jobs"]["changes"]
    assert first["outputs"]["tested_run"] == "${{ steps.tested.outputs.tested_run }}"
    check = workflow["jobs"]["check"]
    wrote = next(s for s in check["steps"] if s.get("name") == "the tree it passed")
    assert wrote["env"] == {
        "TREE": "${{ needs.changes.outputs.tree }}",
        "TESTED": "${{ needs.changes.outputs.tested }}",
        "TESTED_RUN": "${{ needs.changes.outputs.tested_run }}",
    }
    env = {"PATH": "/usr/bin:/bin", "RUNNER_TEMP": str(tmp_path), "TREE": "tree1",
           "TESTED": tested, "TESTED_RUN": "52429423479"}  # fmt: skip
    subprocess.run(["bash", "-e", "-c", wrote["run"]], env=env, check=True)
    assert (tmp_path / "tested" / "tree").read_text() == "tree1\n"
    got = tmp_path / "tested" / "run"
    assert (got.read_text() if got.exists() else None) == run
    kept = next(s for s in check["steps"] if s.get("uses", "").startswith("actions/upload"))
    assert kept["with"]["path"] == "${{ runner.temp }}/tested/"  # the folder: tree, and run


def test_the_reversed_reads_run_on_a_pull_request_only_where_the_server_changed():
    """S17.10.1: the first job says whether the server's code or what runs its tests changed (on
    main, always); the reversed run waits on it, and the check takes its skip as passing only
    where nothing of the server changed."""
    workflow = yaml.safe_load((paths.ROOT / ".github" / "workflows" / "check.yml").read_text())
    jobs = workflow["jobs"]
    first = jobs["changes"]
    assert first["outputs"]["server"] == "${{ steps.server.outputs.server }}"
    step = next(s for s in first["steps"] if s.get("id") == "server")["run"]
    assert 'if [ "$GITHUB_EVENT_NAME" != pull_request ]; then echo "server=true"' in step
    for path in ("web/server/", "web/check$", "web/dev\\.sh$", "web/pins$", "web/install/",
                 "\\.github/workflows/check\\.yml$"):  # fmt: skip
        assert path in step, path
    assert jobs["reversed"]["if"] == (
        "needs.changes.outputs.tested != 'true' && needs.changes.outputs.server == 'true'"
    )
    check = jobs["check"]
    script = next(s for s in check["steps"] if "run" in s)
    assert script["env"]["REVERSED"] == "${{ needs.reversed.result }}"
    assert script["env"]["SERVER_CHANGED"] == "${{ needs.changes.outputs.server }}"
    skip = 'if [ "$REVERSED" = skipped ] && [ "$SERVER_CHANGED" = false ]; then'
    assert f"{skip} skips=$((skips + 1)); fi" in script["run"]


def test_the_server_pattern_takes_the_servers_files_and_leaves_the_rest(tmp_path):
    """The first job's grep, run on lists of changed files as a pull request's diff gives them."""
    workflow = yaml.safe_load((paths.ROOT / ".github" / "workflows" / "check.yml").read_text())
    step = next(s for s in workflow["jobs"]["changes"]["steps"] if s.get("id") == "server")["run"]
    pattern = re.search(r"grep -qE '([^']+)'", step).group(1)

    def changes(*files: str) -> bool:
        listed = tmp_path / "changed"
        listed.write_text("".join(f + "\n" for f in files))
        return subprocess.run(["grep", "-qE", pattern, str(listed)]).returncode == 0

    assert changes("web/server/src/moolakata/ui/transactions.py")
    assert changes("docs/schema.md", "web/server/uv.lock")
    assert changes("web/check") and changes("web/dev.sh") and changes("web/pins")
    assert changes(".github/workflows/check.yml") and changes("web/install/x.txt")
    assert not changes("web/ui/components/txtable.js", "docs/requirements/S9-documents.md")
    assert not changes("docs/mockups/MoolaKata-mock.html", "agents", "web/checkers")
    assert not changes(".github/workflows/mutate.yml", "web/server-notes.md")


# --- release.yml: the same shortcut, among the release workflow's own runs ---------------------

RELEASE = yaml.safe_load((paths.ROOT / ".github" / "workflows" / "release.yml").read_text())


def _runs(job: str, event: str, results: dict[str, str], tested: str) -> bool:
    """Whether a release job runs, its `if` read as GitHub reads it: `&&` before `||`, and an
    `if` with no status function holding only when every job it needs succeeded."""
    cond = RELEASE["jobs"][job].get("if", "true")
    needs = RELEASE["jobs"][job].get("needs", [])
    needs = [needs] if isinstance(needs, str) else needs
    values = {
        "github.event_name": event,
        "needs.changes.outputs.tested": tested,
        **{f"needs.{n}.result": r for n, r in results.items()},
    }
    expr = re.sub(r"[a-z_]+(?:\.[a-z_-]+)+", lambda m: repr(values[m.group()]), cond)
    expr = expr.replace("&&", " and ").replace("||", " or ").replace("always()", "True")
    gated = "always()" in cond or all(results[n] == "success" for n in needs)
    return gated and eval(expr)  # the workflow's own `if`, its names replaced


def _same_tree():
    spec = importlib.util.spec_from_file_location(
        "same_tree", paths.ROOT / "agents" / "skills" / "pr-stack" / "same_tree.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_release_s_first_job_asks_the_script_among_release_runs(tmp_path, monkeypatch):
    """The step's own lines, run in bash with `git` and `python3` caught, then the script given
    what the step gave it: the passing runs it looks among are the release workflow's."""
    first = RELEASE["jobs"]["changes"]
    assert first["permissions"] == {"contents": "read", "actions": "read"}
    assert first["outputs"] == {
        "tree": "${{ steps.tested.outputs.tree }}",
        "tested": "${{ steps.tested.outputs.tested }}",
    }
    assert first["steps"][0]["with"]["submodules"] is True  # the script is in agents/
    assert first["steps"][0]["with"]["fetch-depth"] == 3  # the merge, the head, its parents
    step = next(s for s in first["steps"] if s.get("id") == "tested")
    assert step["env"]["HEAD_SHA"] == "${{ github.event.pull_request.head.sha }}"

    bin_ = tmp_path / "bin"
    bin_.mkdir()
    caught = tmp_path / "argv"
    (bin_ / "git").write_text("#!/bin/sh\necho tree1\n")
    (bin_ / "python3").write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > {caught}\n')
    for fake in bin_.iterdir():
        fake.chmod(0o755)

    def run(event: str) -> str:
        out = tmp_path / f"out-{event}"
        env = {"PATH": f"{bin_}:/usr/bin:/bin", "GITHUB_EVENT_NAME": event, "HEAD_SHA": "h",
               "GITHUB_OUTPUT": str(out)}  # fmt: skip
        subprocess.run(["bash", "-e", "-c", step["run"]], cwd=tmp_path, env=env, check=True)
        return out.read_text()

    # A tag's run never asks: it builds whatever its tree.
    assert run("push") == "tree=tree1\ntested=false\n"
    assert not caught.exists()
    assert run("pull_request") == "tree=tree1\n"
    script, *argv = caught.read_text().splitlines()
    assert script == "agents/skills/pr-stack/same_tree.py"
    assert argv[:3] == ["tree1", "h", str(tmp_path / "out-pull_request")]

    same_tree = _same_tree()
    asked = []

    def answer(*cmd):
        asked.append(cmd)
        return ""  # no parents, no passing runs

    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setattr(same_tree, "_run", answer)
    out = tmp_path / "out-script"
    assert same_tree.main([*argv[:2], str(out), *argv[3:]]) == 0
    assert out.read_text() == "tested=false\ntested_run=\n"
    (looked,) = [c for c in asked if c[:2] == ("gh", "api")]
    assert looked[2] == "repos/o/r/actions/runs?head_sha=h&per_page=50"
    assert 'select(.path == ".github/workflows/release.yml" and' in looked[-1]


@pytest.mark.parametrize(
    ("event", "tested", "build", "kept"),
    [
        # A tag's run builds whatever the first job answered, and keeps no tree.
        ("push", "false", True, False),
        ("push", "true", True, False),
        # A pull request's tree built already: both builds skipped, the tree kept again, so the
        # next head's run finds it among its parents' runs.
        ("pull_request", "true", False, True),
        ("pull_request", "false", True, True),
    ],
)
def test_the_release_builds_are_skipped_only_for_a_pull_request_s_tree_built_already(
    event, tested, build, kept
):
    """S17.10.2: the build-and-smoke jobs wait on the first job and are skipped when a passing
    release run built the tree already; never on a tag's run, which is the release itself."""
    assert RELEASE["jobs"]["build"]["needs"] == "changes"
    assert RELEASE["jobs"]["build"]["name"] == "build and smoke (${{ matrix.arch }})"
    built = _runs("build", event, {"changes": "success"}, tested)
    assert built is build
    after = {"changes": "success", "build": "success" if built else "skipped"}
    assert _runs("kept-tree", event, after, tested) is kept
    # What only a tag's run does follows the build, as before.
    for job in ("publish", "docker-hub", "draft"):
        assert RELEASE["jobs"][job]["if"] == "github.event_name == 'push'", job


@pytest.mark.parametrize(
    ("changes", "build"),
    [("success", "failure"), ("success", "cancelled"), ("success", "skipped"),
     ("failure", "skipped")],
)  # fmt: skip
def test_a_release_run_that_built_nothing_it_passed_keeps_no_tree(changes, build):
    """A failed run keeps none, so its rerun builds again (the pr-stack skill's CI shortcut); nor
    does a skip the first job didn't answer for."""
    assert not _runs("kept-tree", "pull_request", {"changes": changes, "build": build}, "false")


def test_a_passing_release_run_keeps_the_tree_its_first_job_read(tmp_path):
    job = RELEASE["jobs"]["kept-tree"]
    assert job["needs"] == ["changes", "build"]
    wrote = next(s for s in job["steps"] if "run" in s)
    assert wrote["env"]["TREE"] == "${{ needs.changes.outputs.tree }}"
    env = {"PATH": "/usr/bin:/bin", "TREE": "tree1", "RUNNER_TEMP": str(tmp_path)}
    subprocess.run(["bash", "-e", "-c", wrote["run"]], env=env, check=True)
    kept = next(s for s in job["steps"] if s.get("uses", "").startswith("actions/upload"))
    assert kept["with"]["path"] == "${{ runner.temp }}/tested/tree"
    assert (tmp_path / "tested" / "tree").read_text() == "tree1\n"
    # The name and the one file same_tree.py downloads and reads.
    assert kept["with"]["name"] == _same_tree().ARTIFACT

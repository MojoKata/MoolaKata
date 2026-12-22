"""A pull request's run that tests what a passing run tested already (S17.10.1): found among the
head's and its parents' passing runs by the tree each recorded, and never a reason to fail the
run: any doubt runs every part."""

import subprocess

from moolakata.dev import citested

RUNS = {"head": ["r3"], "tip": ["r2", "r1"], "main": []}
TREES = {"r1": "t-old", "r2": "t-same", "r3": None}


def found(tree: str, runs=RUNS, trees=TREES) -> str | None:
    return citested.matched(
        tree,
        "head",
        parents_of=lambda sha: ["tip", "main"] if sha == "head" else [],
        runs_of=lambda repo, sha: runs.get(sha, []),
        tree_of=lambda repo, run: trees.get(run),
    )


def test_a_parents_passing_run_that_tested_the_same_tree_is_found():
    """Main merged into a stacked pull request: the tip before it passed on the same tree."""
    assert found("t-same") == "r2"


def test_a_tree_no_passing_run_tested_is_not_found():
    """Another tree, an older one, or runs that recorded none: every part runs."""
    assert found("t-new") is None
    assert found("t-other", trees={"r1": None, "r2": None, "r3": None}) is None


def test_the_answer_is_written_for_the_jobs_and_a_doubt_runs_everything(tmp_path, monkeypatch):
    out = tmp_path / "out"
    monkeypatch.setattr(citested, "matched", lambda tree, head, repo: "r9")
    assert citested.main(["t", "h", str(out)]) == 0
    assert out.read_text() == "tested=true\ntested_run=r9\n"

    def refused(*a, **k):
        raise subprocess.CalledProcessError(1, ["gh"])

    monkeypatch.setattr(citested, "matched", refused)
    out.unlink()
    assert citested.main(["t", "h", str(out)]) == 0
    assert out.read_text() == "tested=false\ntested_run=\n"


def test_a_runs_tree_is_read_from_its_artifact_or_none(monkeypatch):
    def download(*cmd):
        if cmd[:3] == ("gh", "run", "download"):
            if cmd[3] == "gone":
                raise subprocess.CalledProcessError(1, list(cmd))
            from pathlib import Path

            (Path(cmd[-1]) / "tree").write_text("t-abc\n")
        return ""

    monkeypatch.setattr(citested, "_run", download)
    assert citested.tested_tree("o/r", "r1") == "t-abc"
    assert citested.tested_tree("o/r", "gone") is None


def test_the_runs_and_parents_are_asked_of_gh_and_git(monkeypatch):
    asked = []

    def answer(*cmd):
        asked.append(cmd)
        return "a b\n" if cmd[0] == "git" else "11\n12\n"

    monkeypatch.setattr(citested, "_run", answer)
    assert citested.parents("h") == ["a", "b"]
    assert citested.passing_runs("o/r", "s") == ["11", "12"]
    assert asked[0] == ("git", "rev-parse", "h^@")
    assert "repos/o/r/actions/runs?head_sha=s&per_page=50" in asked[1]
    assert '.conclusion == "success"' in asked[1][-1]


def test_a_tree_tested_already_skips_every_part_and_the_check_passes():
    """S17.10.1, in the workflow: the first job answers `tested`; every part but the first jobs
    waits on it and is skipped when it is true; the check then passes, and a passing pull
    request's run keeps its tree for later runs."""
    import yaml

    from moolakata import paths

    workflow = yaml.safe_load((paths.ROOT / ".github" / "workflows" / "check.yml").read_text())
    jobs = workflow["jobs"]
    first = jobs["changes"]
    assert first["permissions"] == {"contents": "read", "actions": "read"}
    assert first["outputs"]["tested"] == "${{ steps.tested.outputs.tested }}"
    step = next(s for s in first["steps"] if s.get("id") == "tested")
    assert "python3 -m moolakata.dev.citested" in step["run"]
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
    assert kept["with"]["name"] == citested.ARTIFACT
    assert kept["if"] == "github.event_name == 'pull_request'"

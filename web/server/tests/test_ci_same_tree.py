"""CI's shortcut for a tree a passing run tested already (S17.10.1), as the workflow wires it: the
first job answers `tested` with the pr-stack skill's script (agents/, its own tests there); every
part but the first jobs waits on it and is skipped when it is true; the check then passes, and a
passing pull request's run keeps its tree for later runs."""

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

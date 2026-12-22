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
    import re
    import subprocess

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
    assert not changes("web/ui/components/txtable.js", "docs/requirements/S9-receipts.md")
    assert not changes("docs/mockups/MoolaKata-mock.html", "agents", "web/checkers")
    assert not changes(".github/workflows/mutate.yml", "web/server-notes.md")

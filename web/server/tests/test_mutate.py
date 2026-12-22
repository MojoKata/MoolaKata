"""MoolaKata's mutation runs (requirements S17.5.12, docs/mutation-testing.md): the mutation
skill's script (agents/skills/mutation/mutate.py, tested beside it) with this project's config,
web/server/mutation.toml. These test the config, the records it names, the conftest a run's
sessions load, and the workflows that run it."""

import ast
import importlib.util
import json
import os
import re
import subprocess

import pytest

from moolakata import paths
from moolakata.dev import coverage, mutate

core = mutate.core


def test_the_config_names_the_servers_layout_and_the_records_the_hardening_page_reads():
    assert mutate.CONFIG == paths.WEB / "server" / "mutation.toml"
    assert core.ROOT == paths.ROOT and core.PROJECT == paths.WEB / "server"
    assert core.PACKAGE == "moolakata" and core.SCRATCH == paths.WEB / ".dev"
    assert mutate.RECORDS == core.RECORDS == paths.ROOT / "docs" / "hardening" / "mutation"
    assert core.REPO == "MojoKata/MoolaKata" and core.COMMAND == "web/dev.sh mutate"
    assert mutate.COUNTED == ("killed", "timeout", "survived", "no tests", "crashed", "not run")
    flow = (paths.ROOT / ".github" / "workflows" / "mutate.yml").read_text()
    assert "timeout 330m" in flow and core.JOB_MINUTES == 330
    assert "WORKERS: ${{ matrix.workers || 4 }}" in flow and core.REST_WORKERS == 4
    assert '--workers "$WORKERS" --limit 12' in flow and core.CI_LIMIT_GB == 12


def test_a_rest_jobs_changes_are_given_300_of_its_minutes_the_rest_for_its_setup():
    assert core.REST_MINUTES == 300 and core.JOB_MINUTES - core.REST_MINUTES == 30


def _unread():
    spec = importlib.util.spec_from_file_location(
        "mutation_unread", core.PLUGINS / "mutation_unread.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


LEVELS = {"debug", "info", "warning", "error", "exception"}


def test_the_text_nothing_reads_is_an_unscoped_reads_reason_and_every_log_call_of_the_server():
    """The rule names the reason keyword and every logging call the server makes, however its
    logger is reached (`log.info`, `self.log.info`), so none of their text is mutated."""
    unread = _unread()
    assert core.UNREAD["keywords"] == ["unscoped"]
    calls, reasons = 0, 0
    for path in sorted((core.PROJECT / "src" / "moolakata").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            if not isinstance(node, ast.Call):
                continue
            reasons += any(k.arg == "unscoped" for k in node.keywords)
            name = unread.called(node.func) or ""
            if name.rpartition(".")[2] in LEVELS and re.search(r"\blog(ger|ging)?\.\w+$", name):
                calls += 1
                assert unread.is_unread_call(node.func, core.UNREAD["calls"]), (path, name)
    assert calls > 50 and reasons > 100


def test_a_change_to_an_unscoped_reads_reason_is_text_nothing_reads_and_its_other_changes_are_not():
    """On the server's own code: the reasons in connector/manage.py, as mutmut changes them."""
    unread = _unread()
    source = (core.PROJECT / "src" / "moolakata" / "connector" / "manage.py").read_text()
    reasons = re.findall(r'unscoped="([^"]+)"', source)
    assert len(reasons) >= 5

    def told(old, new):
        assert source.count(old) >= 1
        return unread.text_only(ast.parse(source), ast.parse(source.replace(old, new, 1)),
                                core.UNREAD)  # fmt: skip

    for reason in reasons:
        assert told(f'unscoped="{reason}"', f'unscoped="XX{reason}XX"')
        assert told(f'unscoped="{reason}"', f'unscoped="{reason.upper()}"')
        assert not told(f'unscoped="{reason}"', "unscoped=None")
    assert not told("srv.db.tx(", "srv.db.tx(None, "), "a change to the read itself runs"


def test_a_change_anywhere_in_a_log_calls_arguments_is_text_nothing_reads_and_the_call_runs():
    """On the server's own code: alerts.py's log of a failed check, as mutmut changes it."""
    unread = _unread()
    source = (core.PROJECT / "src" / "moolakata" / "alerts.py").read_text()
    call = 'log.exception("the alert check %s failed", fn.__name__)'
    assert source.count(call) == 1

    def told(new):
        return unread.text_only(ast.parse(source), ast.parse(source.replace(call, new)),
                                core.UNREAD)  # fmt: skip

    changed = [
        'log.exception("XXthe alert check %s failedXX", fn.__name__)',
        'log.exception("the alert check %s failed", None)',
        "log.exception(fn.__name__)",
        'log.exception("the alert check %s failed", )',
        'log.exception("the alert check %s failed", fn.__name__, exc_info=False)',
    ]
    for new in changed:
        assert told(new), new
    assert not told('log.debug("the alert check %s failed", fn.__name__)'), "another call"
    assert not told("None"), "the call gone"


def test_the_backfilled_records_name_files_that_exist():
    """Each record names modules of the server as it is."""
    for path in sorted(core.RECORDS.glob("*.json")):
        record = json.loads(path.read_text())
        assert record["name"] == path.stem
        for module in record["modules"]:
            assert (core.PROJECT / "src" / module).exists(), (path.name, module)
        assert set(record.get("content", {})) <= set(record["modules"])


def test_no_settled_record_lists_a_dropped_test():
    """A settled record (one with its pull request) comes from runs that dropped no test
    (docs/mutation-testing.md, *Tests a run can't use*); a round's starting records keep the
    drops their runs made, so a lane knows a survivor there may be a dropped test's to catch."""
    settled = {r["name"] for r in core.records() if r.get("pr")}
    assert [n for n in core.records_with_drops() if n in settled] == []


def test_every_server_module_has_a_job_and_none_of_the_dev_tools_or_migrations():
    modules = core.project_modules()
    assert "moolakata/money.py" in modules and "moolakata/ui/items.py" in modules
    assert not [m for m in modules if m.startswith("moolakata/dev/") or "/versions/" in m]
    jobs = core.plan_jobs(modules, ["server/*"], 1000, set())
    planned = [m for j in jobs for m in j["modules"].split()]
    assert sorted(planned) == sorted(modules)
    assert all(j["lines"] <= 1000 or len(j["modules"].split()) == 1 for j in jobs)


def test_the_areas_are_the_coverage_sites_a_route_module_in_the_area_it_serves():
    assert core.area_of("moolakata/ledger/post.py") == "server/ledger"
    assert core.area_of("moolakata/money.py") == "server/core"
    route = "moolakata/ui/transactions.py"
    assert core.area_of(route) == coverage.area_of(f"web/server/src/{route}") == "server/ledger"
    jobs = core.plan_jobs({"moolakata/ledger/post.py": 600, route: 600,
                           "moolakata/money.py": 100}, ["server/ledger"], 1000, set())  # fmt: skip
    assert [(j["name"], j["area"]) for j in jobs] == [
        ("ledger-1", "server/ledger"), ("ledger-2", "server/ledger"),
    ]  # fmt: skip


def test_a_route_module_takes_the_tests_the_map_says_reach_it_and_never_a_slow_one():
    """No test file imports ui/tokens.py; the map names those that reach it through HTTP."""
    testmap = {"moolakata/ui/tokens.py": ["tests/test_tokens.py"]}
    assert "tests/test_tokens.py" not in core.tests_for(["moolakata/ui/tokens.py"], [])
    assert "tests/test_tokens.py" in core.tests_for(["moolakata/ui/tokens.py"], [], testmap)
    worlds = {"moolakata/ui/tokens.py": ["tests/test_account_world.py"]}
    assert "tests/test_account_world.py" not in core.tests_for(
        ["moolakata/ui/tokens.py"], [], worlds
    )
    names = {f.name for f in core.fast_tests()}
    assert "test_ids_money.py" in names and "test_mutate.py" in names
    assert not [n for n in names if n.startswith(("test_browser", "test_app", "test_mockup"))]


def test_the_unfit_list_names_tests_that_exist_each_with_its_reason():
    for name, why in core.UNFIT.items():
        file, _, test = name.partition("::")
        text = (core.PROJECT / file).read_text()
        assert why and (not test or f"def {test.split('[')[0]}(" in text), name


def test_the_plan_keeps_only_the_jobs_named_and_refuses_a_name_it_does_not_have(capsys):
    every = json.loads(_plan(capsys, []))
    names = [every[0]["name"], every[-1]["name"]]
    again = json.loads(_plan(capsys, ["--jobs", *names]))
    assert [j["name"] for j in again] == names
    assert again == [j for j in every if j["name"] in names]
    assert mutate.main(["plan", "--all", "--jobs", "nowhere-9"]) == 1


def _plan(capsys, extra):
    assert mutate.main(["plan", "--all", *extra]) == 0
    return capsys.readouterr().out


def test_conftest_imported_again_closes_the_clients_an_earlier_import_opened():
    """mutmut runs several pytest sessions in one process: each imports conftest again, while
    a test module keeps the sign_in it first imported. One list, opened.py's, for all of them."""
    import conftest
    import opened

    spec = importlib.util.spec_from_file_location("conftest_again", conftest.__file__)
    again = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(again)
    assert again.opened.clients is conftest.opened.clients is opened.clients
    assert not hasattr(conftest, "_signed_in")


def test_conftest_loads_while_the_mapping_raises_as_under_mutmuts_forced_failure(monkeypatch):
    """mutmut checks that a change can fail the tests by making every changed function raise:
    called as conftest loads, a raising map_all was pytest's usage error (exit 4), which mutmut
    takes for a broken command, so a job changing mapping.py never ran."""
    import conftest

    from moolakata.store import mapping

    def raising():
        raise RuntimeError("forced failure")

    monkeypatch.setattr(mapping, "map_all", raising)
    spec = importlib.util.spec_from_file_location("conftest_failing", conftest.__file__)
    spec.loader.exec_module(importlib.util.module_from_spec(spec))


def test_the_workflows_full_run_splits_its_jobs_by_its_parallel_and_the_trial_splits_too():
    """The plan of a full run is given the jobs the run may run at once, and the trial a share
    small enough that one of its two modules is split, so the whole chain is checked; the jobs'
    changes go up for whichever plan wrote them."""
    import yaml

    flow = yaml.safe_load((paths.ROOT / ".github" / "workflows" / "mutate.yml").read_text())
    plan = flow["jobs"]["plan"]
    (step,) = [s for s in plan["steps"] if s.get("id") == "plan"]
    full = [x for x in step["run"].splitlines() if "--areas" in x]
    assert len(full) == 1 and '--parallel "$PARALLEL"' in full[0] and "--rest-dir" in full[0]
    assert full[0].index("--parallel") < full[0].index("$TRIAL"), "the trial's own share wins"
    # A `changes` run's plan is MoolaKata's entry's, its names words (globs left to mutmut), and
    # comes first: its jobs are the changes named, whatever else is given.
    script = step["run"].replace("\\\n", " ")
    assert step["env"]["CHANGES"] == "${{ inputs.changes }}" and "set -f" in script
    (named,) = [x for x in script.splitlines() if "mutate changes" in x]
    assert "python -m moolakata.dev.mutate changes $CHANGES " in named and "--rest-dir" in named
    assert '--per-job "$PER_JOB" --workers "$WORKERS"' in named
    assert step["env"]["PER_JOB"] == "${{ inputs.per_job }}"
    assert step["env"]["WORKERS"] == "${{ inputs.workers }}"
    assert script.index('-n "$CHANGES"') < script.index('-n "$CHANGED"')
    flow_on = flow[True]["workflow_dispatch"]["inputs"]
    assert flow_on["changes"]["default"] == ""
    assert flow_on["per_job"]["default"] == flow_on["workers"]["default"] == ""
    assert step["env"]["PARALLEL"] == "${{ inputs.parallel || '14' }}"
    assert "--parallel 2 --least" in step["env"]["TRIAL"]
    (upload,) = [s for s in plan["steps"] if s.get("with", {}).get("name") == "rest"]
    assert "if" not in upload and upload["with"]["if-no-files-found"] == "ignore"


def test_the_workflows_collect_the_tests_in_mutants_before_any_mutation_job():
    """The mutate workflow's plan runs the preflight before it plans a job; the check runs it on
    a pull request that changes the tests or the mutation tooling, and passes on its being
    skipped only then."""
    import yaml

    flows = paths.ROOT / ".github" / "workflows"
    plan = yaml.safe_load((flows / "mutate.yml").read_text())["jobs"]["plan"]
    runs = [s.get("run") for s in plan["steps"]]
    assert runs.index("web/dev.sh mutate preflight") < runs.index(
        next(s["run"] for s in plan["steps"] if s.get("id") == "plan")
    )
    check = yaml.safe_load((flows / "check.yml").read_text())
    job = check["jobs"]["mutation-preflight"]
    assert job["needs"] == "changes" and job["if"] == (
        "needs.changes.outputs.mutation == 'true' && needs.changes.outputs.tested != 'true'"
    )
    assert job["steps"][-1]["run"] == "web/dev.sh mutate preflight"
    assert job["timeout-minutes"] <= 15
    (step,) = [s for s in check["jobs"]["changes"]["steps"] if s.get("id") == "mutation"]
    pattern = re.search(r"grep -qE '([^']+)'", step["run"]).group(1)
    for changed, runs_it in [
        ("web/server/tests/test_money.py", True),
        ("web/server/tests/conftest.py", True),
        ("web/server/src/moolakata/dev/mutate.py", True),
        ("web/server/mutation.toml", True),
        ("agents", True),  # the submodule's commit: the skill's script
        ("web/server/src/moolakata/paths.py", True),
        (".github/workflows/mutate.yml", True),
        ("web/server/uv.lock", True),
        ("web/server/src/moolakata/money.py", False),
        ("web/server/src/moolakata/dev/mutate/x.py", False),
        ("agents/skills/review/SKILL.md", False),
        ("web/ui/app.js", False),
        ("docs/mutation-testing.md", False),
    ]:
        assert bool(re.search(pattern, changed)) == runs_it, changed
    verdict = check["jobs"]["check"]
    assert "mutation-preflight" in verdict["needs"]

    def passes(results, kit="success", kit_changed="true", pre="success", changed="true"):
        env = {"PATH": os.environ["PATH"], "RESULTS": results, "KIT": kit,
               "KIT_CHANGED": kit_changed, "PREFLIGHT": pre,
               "MUTATION_CHANGED": changed}  # fmt: skip
        # As GitHub runs a step's script: bash -e -o pipefail.
        cmd = ["bash", "-e", "-o", "pipefail", "-c", verdict["steps"][0]["run"]]
        return subprocess.run(cmd, env=env, capture_output=True).returncode == 0

    assert passes("success success success")
    assert passes("success skipped success", pre="skipped", changed="false")
    assert passes("skipped skipped", kit="skipped", kit_changed="false", pre="skipped",
                  changed="false")  # fmt: skip
    assert not passes("success skipped skipped", pre="skipped", changed="false"), "one skip each"
    assert not passes("success skipped", pre="skipped", changed="true")
    assert not passes("success failure", pre="failure")


# ---- the tools' own trial, after merge, and the gate on it --------------------------------------


@pytest.fixture
def tools(tmp_path, monkeypatch):
    """A throwaway project laid out as this one, its `agents` a submodule cloned from a local
    origin that takes a want by commit, as GitHub does."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for who in ("AUTHOR", "COMMITTER"):  # a throwaway repository's own identity
        monkeypatch.setenv(f"GIT_{who}_NAME", "Tester")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "tester@example.invalid")
    (tmp_path / "gitconfig").write_text("[init]\n\tdefaultBranch = main\n")
    return Tools(tmp_path)


class Tools:
    def __init__(self, tmp):
        self.origin, self.root = tmp / "agents-origin", tmp / "proj"
        self.git(tmp, "init", "-q", str(self.origin))
        self.git(self.origin, "config", "uploadpack.allowAnySHA1InWant", "true")
        self.write(self.origin, "skills/mutation/mutate.py", "one\n")
        self.write(self.origin, "skills/review/SKILL.md", "one\n")
        self.commit(self.origin)
        self.git(tmp, "init", "-q", str(self.root))
        for path in (*mutate.TRIAL_PATHS, "README.md"):
            self.write(self.root, path, "one\n")
        self.write(self.root, ".gitignore", "web/.dev/\n")
        self.git(tmp, "clone", "-q", "--no-local", str(self.origin), str(self.root / "agents"))
        self.pin(self.git(self.origin, "rev-parse", "HEAD"))
        self.first = self.commit(self.root)

    @staticmethod
    def git(cwd, *args) -> str:
        cmd = ["git", *args]
        return subprocess.run(cmd, cwd=cwd, check=True, capture_output=True,
                              text=True).stdout.strip()  # fmt: skip

    @staticmethod
    def write(repo, path, text):
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text)

    def commit(self, repo) -> str:
        self.git(repo, "add", "-A", "--", ".", ":!agents")
        self.git(repo, "commit", "-q", "-m", "more")
        return self.git(repo, "rev-parse", "HEAD")

    def pin(self, sha):
        self.git(self.root / "agents", "fetch", "-q", "origin")
        self.git(self.root / "agents", "checkout", "-q", sha)
        self.git(self.root, "update-index", "--add", "--cacheinfo", f"160000,{sha},agents")

    def repin(self, path) -> str:
        """The agents' origin changes `path`, and the project pins it: the project's commit."""
        self.write(self.origin, path, f"{self.git(self.origin, 'rev-parse', 'HEAD')}\n")
        self.pin(self.commit(self.origin))
        return self.commit(self.root)

    def needed(self, after) -> tuple[bool, str]:
        return mutate.trial_needed(self.first, after, root=self.root)


def test_a_push_runs_the_trial_when_the_skills_mutation_tools_changed_between_its_pins(tools):
    """An `agents` repin runs the trial only when skills/mutation differs between the old pin and
    the new one; another skill's change leaves it."""
    other = tools.repin("skills/review/SKILL.md")
    assert tools.needed(other) == (False, "the mutation tooling is as before")
    assert mutate.tooling(other, root=tools.root) == mutate.tooling(tools.first, root=tools.root)
    skill = tools.repin("skills/mutation/mutate.py")
    assert tools.needed(skill) == (True, "changed: agents/skills/mutation")
    assert mutate.trial_needed(other, skill, root=tools.root)[0]


def test_a_push_runs_the_trial_when_its_config_workflow_or_entry_changed_and_not_otherwise(tools):
    tools.write(tools.root, "README.md", "two\n")
    assert tools.needed(tools.commit(tools.root)) == (False, "the mutation tooling is as before")
    for path in mutate.TRIAL_PATHS:
        before = tools.git(tools.root, "rev-parse", "HEAD")
        tools.write(tools.root, path, "three\n")
        after = tools.commit(tools.root)
        assert mutate.trial_needed(before, after, root=tools.root) == (True, f"changed: {path}")
    assert len({mutate.tooling(c, root=tools.root) for c in (tools.first, "HEAD")}) == 2


def test_a_push_fetches_an_old_pin_its_submodule_lacks_and_runs_the_trial_with_no_commit_before(
    tools,
):  # fmt: skip
    """The runner's submodule may hold only the new pin (a shallow clone): the old one is fetched
    by its commit. A push with no commit before it (a new branch) runs the trial."""
    after = tools.repin("skills/mutation/mutate.py")
    shallow = tools.root / "agents"
    subprocess.run(["rm", "-rf", str(shallow)], check=True)
    tools.git(tools.root, "clone", "-q", "--depth", "1", f"file://{tools.origin}", str(shallow))
    pinned = tools.git(tools.root, "rev-parse", "HEAD:agents")
    assert tools.git(shallow, "rev-parse", "HEAD") == pinned
    assert tools.needed(after) == (True, "changed: agents/skills/mutation")
    assert mutate.trial_needed("0" * 40, after, root=tools.root) == (
        True, "no commit before this push to compare with",
    )  # fmt: skip


class FakeGh:
    """gh as the gate reads it: the artifacts named for a tooling, and each run's state."""

    def __init__(self, artifacts=(), runs=None):
        self.artifacts, self.runs, self.calls = list(artifacts), runs or {}, []

    def __call__(self, *args: str) -> str:
        self.calls.append(args)
        if args[0] == "api":
            name = re.search(r"name=([^&]+)", args[1]).group(1)
            listed = [a for a in self.artifacts if a["name"] == name]
            return json.dumps({"total_count": len(listed), "artifacts": listed})
        assert args[:2] == ("run", "view")
        status, conclusion = self.runs[args[2]]
        url = f"https://github.com/MojoKata/MoolaKata/actions/runs/{args[2]}"
        return json.dumps({"status": status, "conclusion": conclusion, "url": url})


def trial(run: int, tool="abc", branch="main") -> dict:
    return {"name": f"{mutate.ARTIFACT}{tool}",
            "workflow_run": {"id": run, "head_branch": branch}}  # fmt: skip


def test_the_gate_goes_ahead_on_mains_latest_finished_trial_for_this_tooling_passed():
    """Main's newest trial that finished decides: one running or cancelled says nothing yet, a
    branch's never counts, nor another tooling's."""
    gh = FakeGh([trial(10), trial(12), trial(13), trial(14, branch="try"), trial(15, "other")],
                {"10": ("completed", "failure"), "12": ("completed", "success"),
                 "13": ("in_progress", None)})  # fmt: skip
    assert mutate.gate("MojoKata/MoolaKata", "abc", gh) is None
    assert gh.calls[0] == ("api", f"repos/MojoKata/MoolaKata/actions/artifacts?name="
                                  f"{mutate.ARTIFACT}abc&per_page=100")  # fmt: skip
    assert [c[2] for c in gh.calls[1:]] == ["13", "12"]
    gh.runs["13"] = ("completed", "cancelled")
    assert mutate.gate("MojoKata/MoolaKata", "abc", gh) is None


def test_the_gate_refuses_with_the_trial_to_run_when_mains_latest_failed_or_there_is_none():
    gh = FakeGh([trial(12), trial(13)], {"12": ("completed", "success"),
                                         "13": ("completed", "failure")})  # fmt: skip
    said = mutate.gate("MojoKata/MoolaKata", "abc", gh)
    assert "main's latest trial of this tooling (abc) failed" in said
    assert "https://github.com/MojoKata/MoolaKata/actions/runs/13" in said
    assert "gh workflow run mutate.yml -R MojoKata/MoolaKata --ref main -f trial=true" in said
    said = mutate.gate("MojoKata/MoolaKata", "abc", FakeGh([trial(14, branch="try")]))
    assert "no trial of this tooling (abc) has passed on main" in said
    assert "-f trial=true" in said
    gh = FakeGh([trial(13)], {"13": ("queued", None)})
    said = mutate.gate("MojoKata/MoolaKata", "abc", gh)
    assert "one is under way: https://github.com/MojoKata/MoolaKata/actions/runs/13" in said


def test_a_full_rest_or_jobs_run_is_gated_and_a_trial_changed_changes_or_push_run_is_not(
    tools, tmp_path, monkeypatch, capsys
):  # fmt: skip
    """`start` says what the workflow's run does, in its outputs; a gated run refused exits 2,
    saying why, and runs nothing."""
    out = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    tool = mutate.tooling("HEAD", root=tools.root)
    passed = FakeGh([trial(12, tool)], {"12": ("completed", "success")})
    none = FakeGh()

    def start(*args, gh=none) -> tuple[int, dict]:
        out.write_text("")
        code = mutate.start(list(args), root=tools.root, gh=gh)
        return code, dict(line.split("=", 1) for line in out.read_text().splitlines())

    run = {"run": "true", "trial": "false", "tooling": tool}
    assert start("--event", "workflow_dispatch") == (2, {})
    assert "refused: no trial of this tooling" in capsys.readouterr().err
    assert start("--event", "workflow_dispatch", "--rest", "41") == (2, {})
    assert start("--event", "workflow_dispatch", "--jobs", "core-1") == (2, {})
    assert start("--event", "workflow_dispatch", gh=passed) == (0, run)
    assert start("--event", "workflow_dispatch", "--rest", "41", gh=passed) == (0, run)
    calls = len(none.calls)
    assert start("--event", "workflow_dispatch", "--changed", "abc123") == (0, run)
    assert start("--event", "workflow_dispatch", "--changes", "pkg.m.x_f__mutmut_1") == (0, run)
    assert start("--event", "workflow_dispatch", "--trial") == (0, run | {"trial": "true"})
    kept = (tools.root / "web" / ".dev" / "trial" / "tooling.txt").read_text()
    assert f"tooling {tool}\n" in kept and "agents/skills/mutation " in kept
    capsys.readouterr()
    assert start("--event", "workflow_dispatch", "--trial", "--changed", "abc") == (2, {})
    assert "a trial runs alone" in capsys.readouterr().err
    assert start("--event", "workflow_dispatch", "--trial", "--changes", "a") == (2, {})
    assert "a trial runs alone" in capsys.readouterr().err
    for other in (["--rest", "41"], ["--jobs", "core-1"], ["--changed", "abc"]):
        assert start("--event", "workflow_dispatch", "--changes", "a", *other) == (2, {})
        assert "changes runs alone" in capsys.readouterr().err
    sized = ["--per-job", "1", "--workers", "2"]
    assert start("--event", "workflow_dispatch", "--changes", "a", *sized) == (0, run)
    for flag in (["--per-job", "1"], ["--workers", "2"]):
        assert start("--event", "workflow_dispatch", *flag, gh=passed) == (2, {})
        assert "per_job and workers are for a changes run only" in capsys.readouterr().err
        assert start("--event", "workflow_dispatch", "--trial", *flag) == (2, {})
        capsys.readouterr()
    blank = ["--per-job", "", "--workers", ""]
    assert start("--event", "workflow_dispatch", *blank, gh=passed) == (0, run)
    assert start("--event", "push", "--before", tools.first) == (
        0, {"run": "false", "trial": "false", "tooling": tool},
    )  # fmt: skip
    tools.write(tools.root, "web/server/mutation.toml", "two\n")
    tools.commit(tools.root)
    tool = mutate.tooling("HEAD", root=tools.root)
    assert start("--event", "push", "--before", tools.first) == (
        0, {"run": "true", "trial": "true", "tooling": tool},
    )  # fmt: skip
    assert len(none.calls) == calls, "only a full, rest or jobs run reads main's trials"


def test_a_changes_run_has_a_job_for_each_module_of_the_changes_it_names(tmp_path, capsys):
    """mutmut's names say their module (a method's, and a package's own, too); each module's
    changes are a job of their own, split past `changed_per_job` and dealt out, and written for
    `run --only-file`; a name of no module refuses the run, which writes nothing."""
    modules = {"moolakata/taxes/books.py": 9, "moolakata/auth/__init__.py": 9}
    assert mutate.module_of("moolakata.taxes.books.x_expected__mutmut_278", modules) == (
        "moolakata/taxes/books.py"
    )  # fmt: skip
    assert mutate.module_of("moolakata.taxes.books.xǁIssueǁ__init____mutmut_7", modules) == (
        "moolakata/taxes/books.py"
    )  # fmt: skip
    assert mutate.module_of("moolakata.taxes.books.x_expected__mutmut_*", modules) == (
        "moolakata/taxes/books.py"
    )  # fmt: skip
    assert mutate.module_of("moolakata.auth.x_logins__mutmut_1", modules) == (
        "moolakata/auth/__init__.py"
    )  # fmt: skip
    assert mutate.module_of("moolakata.taxes.panels.x_f__mutmut_1", modules) is None
    assert mutate.module_of("moolakata.taxes.books", modules) is None
    assert mutate.module_of("books", modules) is None

    books = [f"moolakata.taxes.books.x_expected__mutmut_{n}" for n in range(1, 151)]
    users = ["moolakata.auth.users.x_by_login__mutmut_2", "moolakata.auth.users.x_take__mutmut_8"]
    rest = tmp_path / "rest"
    argv = ["changes", " ".join(books[:75]), ",".join(books[75:]), *users, users[0],
            "--rest-dir", str(rest)]  # fmt: skip
    assert mutate.main(argv) == 0
    jobs = json.loads(capsys.readouterr().out)
    assert [(j["name"], j["area"], j["modules"], j["size"]) for j in jobs] == [
        ("auth.n-1", "server/auth", "moolakata/auth/users.py", "2 changes"),
        ("taxes.n-1", "server/taxes", "moolakata/taxes/books.py", "75 changes"),
        ("taxes.n-2", "server/taxes", "moolakata/taxes/books.py", "75 changes"),
    ]
    assert all(j["only"] == f"{j['name']}.txt" for j in jobs)
    assert (rest / "auth.n-1.txt").read_text().split() == sorted(users)
    one, two = ((rest / f"taxes.n-{k}.txt").read_text().split() for k in (1, 2))
    assert sorted(one + two) == sorted(books) and one == sorted(books)[0::2]
    assert core.source_of("taxes.n-2") == "taxes.n-2", "not taken for a rest round's job"

    again = tmp_path / "again"
    assert mutate.main(["changes", books[0], "moolakata.nowhere.x_f__mutmut_1", "--rest-dir",
                        str(again)]) == 2  # fmt: skip
    assert "no module of moolakata.nowhere.x_f__mutmut_1" in capsys.readouterr().err
    assert mutate.main(["changes", " , ", "--rest-dir", str(again)]) == 2
    assert not again.exists()


def test_a_changes_runs_per_job_puts_each_modules_names_in_jobs_of_at_most_that_many(
    tmp_path, capsys
):  # fmt: skip
    """`per_job` splits each module's names into jobs of at most that many, dealt out as the
    config's are: at 1 each name is a job of its own, which the skill runs alone, at one worker
    with the whole memory; blank is the config's `changed_per_job`; `workers` goes to every
    job; anything but a whole number of 1 or more is refused before a job is written."""
    import argparse

    books = [f"moolakata.taxes.books.x_expected__mutmut_{n}" for n in range(1, 6)]
    users = ["moolakata.auth.users.x_by_login__mutmut_2", "moolakata.auth.users.x_take__mutmut_8"]
    made = iter(range(100))

    def plan(*flags: str) -> tuple[list[tuple], dict[str, list[str]], list[dict]]:
        rest = tmp_path / str(next(made))
        assert mutate.main(["changes", *books, *users, *flags, "--rest-dir", str(rest)]) == 0
        jobs = json.loads(capsys.readouterr().out)
        named = {j["name"]: (rest / j["only"]).read_text().split() for j in jobs}
        return [(j["name"], j["modules"], j["size"]) for j in jobs], named, jobs

    shape, named, jobs = plan("--per-job", "1")
    assert shape == [
        ("auth.n-1", "moolakata/auth/users.py", "1 changes"),
        ("auth.n-2", "moolakata/auth/users.py", "1 changes"),
        *((f"taxes.n-{k}", "moolakata/taxes/books.py", "1 changes") for k in range(1, 6)),
    ]
    assert sorted(n for these in named.values() for n in these) == sorted(books + users)
    for job in jobs:
        args = argparse.Namespace(only=None, only_file=str(tmp_path / "0" / job["only"]),
                                  workers=4, worker_limit=None, limit=12)  # fmt: skip
        assert core.alone(args) and core.run_workers(args) == 1, job["name"]
        assert core.worker_cap(args) == 12 - core.HEADROOM_GB
        assert "workers" not in job, "the job's own, 4"

    shape, named, _ = plan("--per-job", "2")
    assert [size for *_, size in shape] == ["2 changes", "2 changes", "2 changes", "1 changes"]
    assert named["taxes.n-1"] == sorted(books)[0::3]

    many, named, _ = plan("--per-job", "10")
    assert many == [
        ("auth.n-1", "moolakata/auth/users.py", "2 changes"),
        ("taxes.n-1", "moolakata/taxes/books.py", "5 changes"),
    ]
    assert plan()[:2] == plan("--per-job", "")[:2] == (many, named), "the config's 100"
    assert mutate.changes_jobs(books) == mutate.changes_jobs(books, core.CHANGED_PER_JOB)
    *_, jobs = plan("--per-job", "1", "--workers", "2")
    assert len(jobs) == 7 and all(j["workers"] == 2 for j in jobs)

    for flag in ("--per-job", "--workers"):
        for bad in ("0", "-1", "x", "1.5", "²"):
            never = tmp_path / "never"
            with pytest.raises(SystemExit) as refused:
                mutate.main(["changes", *books, flag, bad, "--rest-dir", str(never)])
            assert refused.value.code == 2 and not never.exists(), (flag, bad)
            assert "is not a whole number of 1 or more" in capsys.readouterr().err
            with pytest.raises(SystemExit) as refused:
                mutate.start(["--event", "workflow_dispatch", "--changes", books[0], flag, bad])
            assert refused.value.code == 2, (flag, bad)
            capsys.readouterr()


def test_the_trial_runs_on_a_push_to_main_that_changes_the_tooling_and_by_hand_never_on_a_pr():
    """The trial's paths are the tooling `trial_needed` compares; the first job decides, gates,
    and keeps the trial's tooling by name for the gate; nothing else runs without it."""
    import yaml

    flow = yaml.safe_load((paths.ROOT / ".github" / "workflows" / "mutate.yml").read_text())
    on = flow[True]  # YAML reads the bare key `on` as true
    assert set(on) == {"workflow_dispatch", "push"}
    assert on["push"]["branches"] == ["main"]
    assert sorted(on["push"]["paths"]) == sorted([*mutate.TRIAL_PATHS, mutate.SKILL[0]])
    assert on["workflow_dispatch"]["inputs"]["trial"]["type"] == "boolean"
    tooling = flow["jobs"]["tooling"]
    # A fork's synced main runs no trial (the gate reads the config's repository alone), and
    # nothing after it runs once it is skipped; a trial by hand runs anywhere.
    assert tooling["if"] == (
        f"github.event_name != 'push' || github.repository == '{core.REPO}'"
    )  # fmt: skip
    assert not any("always()" in str(job.get("if", "")) for job in flow["jobs"].values())
    assert tooling["permissions"]["actions"] == "read"
    (checkout,) = [s for s in tooling["steps"] if "actions/checkout" in s.get("uses", "")]
    assert checkout["with"]["fetch-depth"] == 0 and checkout["with"]["submodules"] is True
    (step,) = [s for s in tooling["steps"] if s.get("id") == "start"]
    assert "python -m moolakata.dev.mutate start" in step["run"]
    for flag, given in [("--event", "github.event_name"), ("--before", "github.event.before"),
                        ("--trial", "inputs.trial"), ("--rest", "inputs.rest"),
                        ("--jobs", "inputs.jobs"), ("--changed", "inputs.changed"),
                        ("--changes", "inputs.changes"), ("--per-job", "inputs.per_job"),
                        ("--workers", "inputs.workers")]:  # fmt: skip
        (env,) = [k for k, v in step["env"].items() if given in v]
        given_as = f"'{flag}'" in step["env"][env] and f" ${env} " in step["run"]
        assert f'{flag} "${env}"' in step["run"] or given_as, flag
    (keep,) = [s for s in tooling["steps"] if "upload-artifact" in s.get("uses", "")]
    assert keep["if"] == "steps.start.outputs.trial == 'true'"
    assert keep["with"]["name"] == mutate.ARTIFACT + "${{ steps.start.outputs.tooling }}"
    assert keep["with"]["retention-days"] == 90
    assert set(tooling["outputs"]) == {"run", "trial", "tooling"}
    assert flow["jobs"]["map"]["needs"] == "tooling"
    assert flow["jobs"]["map"]["if"] == "needs.tooling.outputs.run == 'true'"
    assert flow["jobs"]["stats"]["needs"] == "tooling"
    assert flow["jobs"]["stats"]["if"] == "needs.tooling.outputs.run == 'true'"
    plan = flow["jobs"]["plan"]
    assert set(plan["needs"]) == {"tooling", "map", "stats"}
    (step,) = [s for s in plan["steps"] if s.get("id") == "plan"]
    assert step["env"]["TRIAL"].startswith("${{ needs.tooling.outputs.trial == 'true' && '--mod")
    # One push's run never cancels another's (its trial), nor a run started by hand.
    assert "github.event_name == 'push' && github.sha" in flow["concurrency"]["group"]


def test_the_stats_are_made_once_in_parts_merged_by_the_plan_and_laid_into_every_job():
    """mutmut's stats once per run (docs/mutation-testing.md, *Stats once per run*): every part
    of the split runs, the plan merges them all, and each job runs on them and the map's lines."""
    import yaml

    flow = yaml.safe_load((paths.ROOT / ".github" / "workflows" / "mutate.yml").read_text())
    stats = flow["jobs"]["stats"]
    parts = stats["strategy"]["matrix"]["part"]
    n = len(parts)
    assert parts == list(range(1, n + 1))
    assert stats["name"] == f"stats ${{{{ matrix.part }}}} of {n}"
    (make,) = [s for s in stats["steps"] if "mutate stats " in s.get("run", "")]
    assert f'--part "$PART/{n}"' in make["run"] and make["env"]["PART"] == "${{ matrix.part }}"
    # A part that fails or hangs leaves the jobs to make their own stats, never fails the run.
    assert make["continue-on-error"] is True and make["timeout-minutes"] < stats["timeout-minutes"]
    assert core.PART_ENV == "MK_TEST_PART", "split as CI's own parts are, by measured time"
    plan = flow["jobs"]["plan"]["steps"]
    (got,) = [s for s in plan if s.get("with", {}).get("pattern") == "stats-part-*"]
    assert got["with"]["merge-multiple"] is True
    (merge,) = [s for s in plan if "mutate stats-merge" in s.get("run", "")]
    assert merge["continue-on-error"] is True
    assert got["with"]["path"].rstrip("/") in merge["run"]
    uploads = [s for s in plan if "upload-artifact" in s.get("uses", "")]
    kept = {s["with"]["name"]: s["with"]["path"] for s in uploads}
    assert "web/.dev/testmap/lines/" in kept["testmap"].split(), "the map's lines, for the jobs"
    assert kept["stats"].rstrip("/") in merge["run"]
    job = flow["jobs"]["mutate"]["steps"]
    (laid,) = [s for s in job if s.get("with", {}).get("name") == "stats"]
    assert laid["continue-on-error"] is True
    (run,) = [s for s in job if "mutate run " in s.get("run", "")]
    assert f'--stats "$GITHUB_WORKSPACE/{laid["with"]["path"].rstrip("/")}"' in run["run"]


def test_the_launchers_mutmut_is_the_one_the_lock_installs():
    """The launcher skips mutmut's clean run and stops its stats-only run by patching mutmut's
    `_run`, pinned to one version: a new mutmut in the lock fails here until the launcher is
    checked against it and its pin moved."""
    import tomllib

    lock = tomllib.loads((paths.WEB / "server" / "uv.lock").read_text())
    (locked,) = [p["version"] for p in lock["package"] if p["name"] == "mutmut"]
    launcher = (core.LAUNCH).read_text()
    assert f'PINNED = "{locked}"' in launcher

"""MoolaKata's mutation runs (requirements S17.5.12, docs/mutation-testing.md): the mutation
skill's script (agents/skills/mutation/mutate.py, tested beside it) with this project's config,
web/server/mutation.toml. These test the config, the records it names, the conftest a run's
sessions load, and the workflows that run it."""

import importlib.util
import json
import os
import re
import subprocess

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
    assert "--workers 4" in flow and core.REST_WORKERS == 4


def test_the_backfilled_records_name_files_that_exist():
    """Each record names modules of the server as it is."""
    for path in sorted(core.RECORDS.glob("*.json")):
        record = json.loads(path.read_text())
        assert record["name"] == path.stem
        for module in record["modules"]:
            assert (core.PROJECT / "src" / module).exists(), (path.name, module)
        assert set(record.get("content", {})) <= set(record["modules"])


def test_no_committed_record_lists_a_dropped_test():
    """A test a run dropped is settled before its record is committed (docs/mutation-testing.md,
    *Tests a run can't use*): on the unfit list, or changed so it no longer depends on mutmut. A
    record from before drops were recorded lists none."""
    assert core.records_with_drops() == []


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
    small enough that one of its two modules is split, so the chain is checked before merging;
    the jobs' changes go up for whichever plan wrote them."""
    import yaml

    flow = yaml.safe_load((paths.ROOT / ".github" / "workflows" / "mutate.yml").read_text())
    plan = flow["jobs"]["plan"]
    (step,) = [s for s in plan["steps"] if s.get("id") == "plan"]
    full = [x for x in step["run"].splitlines() if "--areas" in x]
    assert len(full) == 1 and '--parallel "$PARALLEL"' in full[0] and "--rest-dir" in full[0]
    assert full[0].index("--parallel") < full[0].index("$TRIAL"), "the trial's own share wins"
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
    assert job["needs"] == "changes" and job["if"] == "needs.changes.outputs.mutation == 'true'"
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

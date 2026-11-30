"""A mutation run's record (requirements S17.5.12, docs/mutation-testing.md): the outcomes
mutmut leaves in its .meta files, counted by file, and kept for the hardening page with the
first run, the settling run and each file's content."""

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from moolakata.dev import mutate

HEAD_OF, BLOB_AT = mutate.head_of, mutate.blob_at  # the real ones, before _one_commit's stand-ins


@pytest.fixture(autouse=True)
def _one_commit(monkeypatch):
    """The runs gathered here all ran one commit, where each module reads the same."""
    monkeypatch.setattr(mutate, "head_of", lambda repo, run: f"commit-{run}")
    monkeypatch.setattr(mutate, "blob_at", lambda repo, commit, rel: f"blob-{rel}")
    monkeypatch.setattr(mutate, "remade", lambda missing, content: {})  # no copy made here


def meta(src, rel, codes):
    path = src / f"{rel}.meta"
    path.parent.mkdir(parents=True, exist_ok=True)
    keys = {f"{rel.replace('/', '.')}.x_f__mutmut_{i}": c for i, c in enumerate(codes, 1)}
    path.write_text(json.dumps({"exit_code_by_key": keys}))


def test_outcomes_are_counted_by_file_and_the_odd_ones_count_as_not_run(tmp_path):
    # killed (1), survived (0), no tests (33), timeout (36), not run (None), suspicious (99)
    meta(tmp_path, "moolakata/taxes/dates.py", [1, 1, 0, 33, 36, None, 99])
    meta(tmp_path, "moolakata/money.py", [3])
    by_file, _, survivors = mutate.outcomes(tmp_path)
    assert survivors == ["moolakata.taxes.dates.py.x_f__mutmut_3"]
    c = mutate.counts(by_file)
    assert {k: c[k] for k in mutate.COUNTED} == {
        "killed": 3, "timeout": 1, "survived": 1, "no tests": 1, "not run": 2,
    }  # fmt: skip
    assert c["files"]["moolakata/money.py"] == {
        "killed": 1, "timeout": 0, "survived": 0, "no tests": 0, "not run": 0,
    }  # fmt: skip


def args(**kw):
    return argparse.Namespace(**{"pr": None, "found": None, "equivalent": None, **kw})


def test_a_record_keeps_the_first_run_then_the_settling_one_with_each_files_content(tmp_path):
    meta(tmp_path, "moolakata/money.py", [1, 0, 0])
    first, _, _ = mutate.outcomes(tmp_path)
    record = mutate.recorded({"name": "money"}, first, True, args())
    assert record["modules"] == ["moolakata/money.py"]
    assert record["first"]["survived"] == 2 and "last" not in record
    meta(tmp_path, "moolakata/money.py", [1, 1, 1])
    last, _, _ = mutate.outcomes(tmp_path)
    done = mutate.recorded(
        record, last, False, args(pr=40, found=["#97", "CR3-460", "#212", "CR3-452"], equivalent=0)
    )
    assert done["first"]["survived"] == 2 and done["last"]["killed"] == 3
    # A review's ids first, then issues, each by number.
    assert (done["pr"], done["equivalent"]) == (40, 0)
    assert done["found"] == ["CR3-452", "CR3-460", "#97", "#212"]
    # The content as git names it: what the checkout's HEAD would show for the same file.
    file = mutate.SERVER / "src" / "moolakata" / "money.py"
    named = subprocess.run(["git", "hash-object", str(file)], capture_output=True, text=True)
    assert done["content"] == {"moolakata/money.py": named.stdout.strip()}


def test_a_settling_run_names_a_module_its_first_run_skipped(tmp_path):
    """A module the area's first run left out (current then, changed since) that its settling
    run mutates is one of the area's modules, with its content."""
    meta(tmp_path / "a", "moolakata/money.py", [1, 0])
    first, _, _ = mutate.outcomes(tmp_path / "a")
    record = mutate.recorded({"name": "money"}, first, True, args())
    meta(tmp_path / "b", "moolakata/money.py", [1, 1])
    meta(tmp_path / "b", "moolakata/valuation.py", [1])
    last, _, _ = mutate.outcomes(tmp_path / "b")
    done = mutate.recorded(record, last, False, args(pr=40))
    assert done["modules"] == ["moolakata/money.py", "moolakata/valuation.py"]
    assert sorted(done["content"]) == done["modules"]
    assert sorted(done["first"]["files"]) == ["moolakata/money.py"]


def test_the_backfilled_records_name_files_that_exist():
    """Each record under docs/hardening/mutation/ names modules of the server as it is."""
    for path in sorted(mutate.RECORDS.glob("*.json")):
        record = json.loads(path.read_text())
        assert record["name"] == path.stem
        for module in record["modules"]:
            assert (mutate.SERVER / "src" / module).exists(), (path.name, module)
        assert set(record.get("content", {})) <= set(record["modules"])


# The CI baseline (.github/workflows/mutate.yml): the jobs, the test map, and the runs gathered.


def test_modules_are_packed_by_size_the_largest_first_and_a_large_one_alone():
    jobs = mutate.pack({"a.py": 700, "b.py": 400, "c.py": 300, "d.py": 1200, "e.py": 50}, 1000)
    assert jobs == [["d.py"], ["a.py", "c.py"], ["b.py", "e.py"]]


def test_the_plan_groups_by_area_skips_current_modules_and_keeps_to_the_globs():
    modules = {
        "moolakata/ledger/post.py": 600,
        "moolakata/ui/transactions.py": 600,  # a route module counts in the area it serves
        "moolakata/ledger/lots.py": 300,
        "moolakata/money.py": 100,
        "moolakata/loans/__init__.py": 500,
    }
    jobs = mutate.plan_jobs(
        modules, ["server/ledger", "server/core"], 1000, {"moolakata/ledger/lots.py"}
    )
    assert [(j["name"], j["area"], j["lines"], j["modules"]) for j in jobs] == [
        ("core-1", "server/core", 100, "moolakata/money.py"),
        ("ledger-1", "server/ledger", 600, "moolakata/ledger/post.py"),
        ("ledger-2", "server/ledger", 600, "moolakata/ui/transactions.py"),
    ]


def test_every_server_module_has_a_job_and_none_of_the_dev_tools_or_migrations():
    modules = mutate.server_modules()
    assert "moolakata/money.py" in modules and "moolakata/ui/items.py" in modules
    assert not [m for m in modules if m.startswith("moolakata/dev/") or "/versions/" in m]
    jobs = mutate.plan_jobs(modules, ["server/*"], 1000, set())
    planned = [m for j in jobs for m in j["modules"].split()]
    assert sorted(planned) == sorted(modules)
    assert all(j["lines"] <= 1000 or len(j["modules"].split()) == 1 for j in jobs)


def test_a_route_module_takes_the_tests_the_map_says_reach_it():
    """No test file imports ui/tokens.py; the map names those that reach it through HTTP."""
    testmap = {
        "moolakata/ui/tokens.py": ["tests/test_tokens.py"],
        "moolakata/ui/x/y.py": ["tests/test_y.py"],
    }
    assert "tests/test_tokens.py" not in mutate.tests_for(["moolakata/ui/tokens.py"], [])
    found = mutate.tests_for(["moolakata/ui/tokens.py"], [], testmap)
    assert "tests/test_tokens.py" in found
    assert mutate.mapped(["moolakata/ui/x/"], testmap) == {"tests/test_y.py"}
    # The slow ones never, whatever the map says.
    assert "tests/test_account_world.py" not in mutate.tests_for(
        ["moolakata/ui/tokens.py"], [], {"moolakata/ui/tokens.py": ["tests/test_account_world.py"]}
    )


def test_the_map_names_each_modules_test_files_from_the_contexts(tmp_path, monkeypatch):
    import coverage

    monkeypatch.setattr(mutate, "TESTMAP", tmp_path)
    module = str(mutate.SERVER / "src" / "moolakata" / "money.py")
    for part, ctx in enumerate(["tests/test_ids_money.py", "tests/test_ledger.py"]):
        data = coverage.CoverageData(basename=str(tmp_path / ".coverage"), suffix=f"part{part}")
        data.set_context(ctx)
        data.add_lines({module: [1, 2]})
        data.set_context("")  # what ran outside a test: not a test file
        data.add_lines({module: [3]})
        data.write()
    assert mutate.testmap(None) == 0
    got = json.loads((tmp_path / "map.json").read_text())
    assert got == {"moolakata/money.py": ["tests/test_ids_money.py", "tests/test_ledger.py"]}


def test_gather_records_each_areas_first_run_from_its_jobs_and_keeps_its_survivors(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(mutate, "RECORDS", tmp_path / "records")
    monkeypatch.setattr(mutate, "BASELINE", tmp_path / "baseline")
    monkeypatch.setattr(mutate.paths, "WEB", tmp_path)
    run = tmp_path / ".dev" / "mutate-ci" / "123"
    for name, rel, codes in [("ledger-1", "moolakata/ledger/post.py", [1, 0]),
                             ("ledger-2", "moolakata/ui/transactions.py", [1, 1, 33]),
                             ("core-1", "moolakata/money.py", [0])]:  # fmt: skip
        d = run / f"mutation-{name}"
        meta(d / "src", rel, codes)
        area = "server/core" if name.startswith("core") else "server/ledger"
        (d / "job.json").write_text(json.dumps({"name": name, "area": area, "modules": rel}))
        (d / "survivors.txt").write_text(f"# {name}\n")
    assert mutate.gather(argparse.Namespace(run=["123"], no_record=False)) == 0
    ledger = json.loads((tmp_path / "records" / "baseline-ledger.json").read_text())
    assert ledger["modules"] == ["moolakata/ledger/post.py", "moolakata/ui/transactions.py"]
    assert (
        ledger["first"]["killed"],
        ledger["first"]["survived"],
        ledger["first"]["no tests"],
    ) == (3, 1, 1)
    assert "pr" not in ledger  # a first run, settled by the area's sweep
    assert json.loads((tmp_path / "records" / "survivors" / "ledger.json").read_text()) == [
        {"name": "moolakata.ledger.post.py.x_f__mutmut_2", "module": "moolakata/ledger/post.py",
         "function": "f", "line": None, "removed": [], "added": []},
    ]  # fmt: skip
    assert (tmp_path / "records" / "baseline-core.json").exists()


def test_record_reads_runs_export_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(mutate, "RECORDS", tmp_path / "records")
    monkeypatch.setattr(mutate.paths, "ROOT", tmp_path)
    for name, codes in [("a", [1, 0]), ("b", [1])]:
        meta(tmp_path / name / "src", f"moolakata/{name}.py", codes)
    a = args(name="x", first=True, from_=[str(tmp_path / "a"), str(tmp_path / "b")])
    assert mutate.record(a) == 0
    got = json.loads((tmp_path / "records" / "x.json").read_text())
    assert got["modules"] == ["moolakata/a.py", "moolakata/b.py"] and got["first"]["killed"] == 2


def test_the_copy_is_laid_out_as_the_repository_so_a_test_reads_by_either_path(
    tmp_path, monkeypatch
):  # fmt: skip
    """From mutants/, paths takes the copy for web/ and its parent for the root: a test that read
    root/web/install/Dockerfile found nothing while the copy was web/server, and a server path
    taken relative to the root read server/src/... (no area)."""
    assert mutate.COPY == mutate.WORK / "web"
    root, web = tmp_path / "repo", tmp_path / "repo" / "web"
    for name in mutate.BESIDE:
        (web / name).mkdir(parents=True)
    (web / "install" / "Dockerfile").write_text("FROM x\n")
    for name in mutate.ABOVE:
        (root / name).mkdir(parents=True)
    copy = web / ".dev" / "mutate" / "web"
    copy.mkdir(parents=True)
    monkeypatch.setattr(mutate.paths, "ROOT", root)
    monkeypatch.setattr(mutate.paths, "WEB", web)
    monkeypatch.setattr(mutate, "COPY", copy)
    (copy / "dropped-from-the-list").symlink_to(web)
    (copy.parent / "dropped-too").symlink_to(root)
    for _ in range(2):  # and again, as each run makes the copy
        mutate.link_copy()
        assert not (copy / "dropped-from-the-list").is_symlink(), "an earlier copy's link goes"
        assert not (copy.parent / "dropped-too").is_symlink()
        seen_web, seen_root = copy, copy.parent
        for name in mutate.BESIDE:
            assert (seen_root / "web" / name).resolve() == (web / name).resolve()
            assert (seen_web / name).resolve() == (web / name).resolve()
        for name in mutate.ABOVE:
            assert (seen_root / name).resolve() == (root / name).resolve()
        assert (seen_root / "web" / "server").resolve() == copy.resolve()
        assert (seen_root / "web" / "install" / "Dockerfile").read_text() == "FROM x\n"
        server = seen_web / "server" / "src"
        assert server.relative_to(seen_root).as_posix() == "web/server/src"


def test_every_path_the_code_or_tests_read_beside_the_server_is_in_the_copy():
    """A test reading a file of web/ or the root the copy doesn't lay out fails in the copy, and
    one read as pytest collects stops the stats of every job whose tests include it: web/pins,
    read by test_dev_sh.py, stopped 43 jobs of a run before any change ran."""
    read = re.compile(r'\b(?:paths\.)?(WEB|ROOT) / "([^"/]+)')
    made = {"WEB": {*mutate.BESIDE, "server", "VERSION", ".dev"}, "ROOT": {*mutate.ABOVE, "web"}}
    server = Path(mutate.__file__).parents[3]
    missing = sorted(
        f"{where} / {name} ({f.relative_to(server)})"
        for f in [*(server / "tests").glob("*.py"), *(server / "src").rglob("*.py")]
        for where, name in read.findall(f.read_text())
        if name not in made[where]
    )
    assert missing == []


def test_gather_takes_a_later_runs_job_over_the_earlier_and_records_no_area_that_ran_nothing(
    tmp_path, monkeypatch
):  # fmt: skip
    monkeypatch.setattr(mutate, "RECORDS", tmp_path / "records")
    monkeypatch.setattr(mutate, "BASELINE", tmp_path / "baseline")
    monkeypatch.setattr(mutate.paths, "WEB", tmp_path)

    def job(run, name, area, rel, codes):
        d = tmp_path / ".dev" / "mutate-ci" / run / f"mutation-{name}"
        meta(d / "src", rel, codes)
        (d / "job.json").write_text(json.dumps({"name": name, "area": area, "modules": rel}))

    # Run 1: auth-1 stopped before its first change, keys-1 too; ledger-1 ran.
    job("1", "auth-1", "server/auth", "moolakata/auth/users.py", [None, None])
    job("1", "keys-1", "server/keys", "moolakata/keys/files.py", [None])
    job("1", "ledger-1", "server/ledger", "moolakata/ledger/post.py", [1, 0])
    # Run 2: auth-1 again, run.
    job("2", "auth-1", "server/auth", "moolakata/auth/users.py", [1, 1])
    # Run 2 from a fork, by owner/repo:id; both already downloaded.
    given = ["1", "someone/MoolaKata:2"]
    assert mutate.gather(argparse.Namespace(run=given, no_record=False)) == 1  # keys-1
    records = tmp_path / "records"
    auth = json.loads((records / "baseline-auth.json").read_text())
    assert (auth["first"]["killed"], auth["first"]["not run"]) == (2, 0)
    assert (records / "baseline-ledger.json").exists()
    assert not (records / "baseline-keys.json").exists()


def _job(root, run, name, area, rel, codes, estimates=None):
    d = root / ".dev" / "mutate-ci" / run / f"mutation-{name}"
    meta(d / "src", rel, codes)
    if estimates is not None:
        path = d / "src" / f"{rel}.meta"
        data = json.loads(path.read_text())
        data["estimated_durations_by_key"] = estimates
        path.write_text(json.dumps(data))
    (d / "job.json").write_text(json.dumps({"name": name, "area": area, "modules": rel}))
    return d


def test_gather_takes_each_changes_outcome_from_whichever_job_finished_it(tmp_path, monkeypatch):
    monkeypatch.setattr(mutate, "RECORDS", tmp_path / "records")
    monkeypatch.setattr(mutate, "BASELINE", tmp_path / "baseline")
    monkeypatch.setattr(mutate.paths, "WEB", tmp_path)
    users = "moolakata/auth/users.py"
    _job(tmp_path, "1", "auth-1", "server/auth", users, [1, None, None, None])
    _job(tmp_path, "2", "auth-1.r1-1", "server/auth", users, [None, 0, 1, None])
    # keys-1 ran nothing, then a job finishing its changes ran one: its area is recorded.
    _job(tmp_path, "1", "keys-1", "server/keys", "moolakata/keys/files.py", [None, None])
    _job(tmp_path, "2", "keys-1.r1-1", "server/keys", "moolakata/keys/files.py", [None, 1])
    assert mutate.gather(argparse.Namespace(run=["1", "2"], no_record=False)) == 0
    first = json.loads((tmp_path / "records" / "baseline-auth.json").read_text())["first"]
    assert (first["killed"], first["survived"], first["not run"]) == (2, 1, 1)
    assert sum(first[k] for k in mutate.COUNTED) == 4  # each change once, not once a job
    assert (tmp_path / "records" / "baseline-keys.json").exists()


def test_the_changes_left_unrun_are_split_by_the_slowest_estimate_and_dealt_out(tmp_path):
    users = "moolakata/auth/users.py"
    # A job may take 2 * 240 min * 4 workers of worst cases: 3 of 38,400 s each.
    worst = 2 * mutate.REST_MINUTES * 60 * mutate.REST_WORKERS / 3
    estimates = {"moolakata.auth.users.py.x_f__mutmut_1": worst}
    # And no more than half what the first run finished in its 330 minutes, scaled to 240: of
    # 9 reached, 3 (at 8 reached, 2).
    codes = [1] * 9 + [None] * 7
    jobs = {
        "auth-1": _job(tmp_path, "1", "auth-1", "server/auth", users, codes, estimates),
        "core-1": _job(tmp_path, "1", "core-1", "server/core", "moolakata/money.py", [1, 0]),
        # Stopped before its first change: run again by name, not here.
        "keys-1": _job(tmp_path, "1", "keys-1", "server/keys", "moolakata/keys/files.py", [None]),
    }
    got, names = mutate.rest_jobs(jobs)
    assert [j["name"] for j in got] == ["auth-1.r1-1", "auth-1.r1-2", "auth-1.r1-3"]
    unrun = sorted(f"moolakata.auth.users.py.x_f__mutmut_{i}" for i in range(10, 17))
    assert names["auth-1.r1-1"] == unrun[0::3]
    assert sorted(n for these in names.values() for n in these) == unrun
    assert got[0] == {
        "name": "auth-1.r1-1",
        "area": "server/auth",
        "lines": 0,
        "size": "3 changes",
        "modules": users,
        "only": "auth-1.r1-1.txt",
    }
    # A round left changes unrun again: the next round's jobs are numbered after it.
    jobs["auth-1.r1-2"] = _job(
        tmp_path, "2", "auth-1.r1-2", "server/auth", users, [None] * 9 + [1, 1] + [None] * 5
    )
    again, names = mutate.rest_jobs(jobs)
    assert {j["name"].rsplit("-", 1)[0] for j in again} == {"auth-1.r2"}
    assert sorted(n for these in names.values() for n in these) == unrun[2:]
    # The first run reached fewer: the jobs are smaller than the estimates allow.
    fewer = _job(tmp_path, "3", "auth-1", "server/auth", users, [1] * 8 + [None] * 8, estimates)
    assert [len(x) for x in mutate.rest_jobs({"auth-1": fewer})[1].values()] == [2, 2, 2, 2]


def test_a_later_round_is_sized_by_the_slowest_job_of_the_round_that_left_its_changes(tmp_path):
    money = "moolakata/money.py"
    # The first run reached 30 of 50: jobs of 30 * 240 / 330 / 2, 10 each, for the 20 left.
    first = _job(tmp_path, "1", "core-1", "server/core", money, [1] * 30 + [None] * 20)
    assert [len(x) for x in mutate.rest_jobs({"core-1": first})[1].values()] == [10, 10]
    jobs = {"core-1": first}
    for name, codes in [
        ("core-1.r1-1", [None] * 30 + [1] * 10 + [None] * 10),
        # Out of time at 4 of its 10: the 6 left are slower still, a job of 4 * 240 / 330 / 2.
        ("core-1.r1-2", [None] * 40 + [0] * 4 + [None] * 6),
        # Stopped before its first change: it says nothing of the pace.
        ("core-1.r1-3", [None] * 50),
    ]:
        jobs[name] = _job(tmp_path, "2", name, "server/core", money, codes)
    got, names = mutate.rest_jobs(jobs)
    assert [j["name"] for j in got] == [f"core-1.r2-{k}" for k in range(1, 7)]
    assert [len(x) for x in names.values()] == [1] * 6


def test_the_plan_for_the_rest_writes_each_jobs_changes_for_run_to_read(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setattr(mutate.paths, "WEB", tmp_path)
    _job(tmp_path, "7", "auth-1", "server/auth", "moolakata/auth/users.py", [1, None], {})
    out = tmp_path / "rest"
    assert mutate.main(["plan", "--rest", "someone/MoolaKata:7", "--rest-dir", str(out)]) == 0
    jobs = json.loads(capsys.readouterr().out)
    assert [j["name"] for j in jobs] == ["auth-1.r1-1"]
    listed = out / jobs[0]["only"]
    assert listed.read_text().split() == ["moolakata.auth.users.py.x_f__mutmut_2"]
    # With --jobs, only those baseline jobs' unrun changes.
    _job(tmp_path, "7", "keys-1", "server/keys", "moolakata/keys/files.py", [1, None], {})
    named = ["plan", "--rest", "7", "--jobs", "keys-1", "--rest-dir", str(tmp_path / "r2")]
    assert mutate.main(named) == 0
    assert [j["name"] for j in json.loads(capsys.readouterr().out)] == ["keys-1.r1-1"]
    a = argparse.Namespace(only=["x.y__mutmut_1"], only_file=str(listed), workers=4)
    assert mutate.mutmut_command(a)[-2:] == [
        "x.y__mutmut_1",
        "moolakata.auth.users.py.x_f__mutmut_2",
    ]
    assert (
        mutate.mutmut_command(argparse.Namespace(only=None, only_file=None, workers=4))[-1] == "4"
    )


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


def test_modules_no_test_reaches_are_run_as_nothing_exported_as_unreached_and_named(
    tmp_path, monkeypatch, capsys
):  # fmt: skip
    """A module no test file imports or maps to (one run only as a subprocess, say): the test
    files are the test's own, none reaching it, so the rule holds whatever the suite reaches."""
    work = tmp_path / "work"
    monkeypatch.setattr(mutate, "WORK", work)
    monkeypatch.setattr(mutate, "COPY", work / "web" / "server")
    monkeypatch.setattr(mutate, "UNREACHED", work / "unreached.txt")
    monkeypatch.setattr(mutate, "DROPPED", work / "dropped.txt")
    monkeypatch.setattr(mutate, "RECORDS", tmp_path / "records")
    monkeypatch.setattr(mutate, "BASELINE", tmp_path / "baseline")
    monkeypatch.setattr(mutate.paths, "WEB", tmp_path)
    monkeypatch.setattr(mutate, "make_copy", lambda: pytest.fail("no copy without tests"))
    monkeypatch.setattr(mutate, "fast_tests", lambda: [])
    (tmp_path / "map.json").write_text("{}")
    worker = "moolakata/receipts/worker.py"
    assert mutate.main(["run", worker, "--map", str(tmp_path / "map.json")]) == 0
    run = tmp_path / ".dev" / "mutate-ci" / "7"
    out = run / "mutation-receipts-3"
    assert mutate.main(["export", str(out), "--name", "receipts-3", "--area",
                        "server/receipts", "--modules", worker]) == 0  # fmt: skip
    assert json.loads((out / "job.json").read_text())["unreached"] is True
    meta(run / "mutation-receipts-1" / "src", "moolakata/receipts/parser.py", [1])
    (run / "mutation-receipts-1" / "job.json").write_text(json.dumps(
        {"name": "receipts-1", "area": "server/receipts", "modules": "x"}))  # fmt: skip
    capsys.readouterr()
    assert mutate.main(["gather", "7"]) == 0  # recorded, the unreached named
    assert f"no test file reaches {worker}" in capsys.readouterr().out
    assert (tmp_path / "records" / "baseline-receipts.json").exists()


def test_mutmuts_tests_run_in_one_process_and_drop_a_passing_tests_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(mutate, "COPY", tmp_path)
    monkeypatch.setattr(mutate, "SERVER", tmp_path)
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "x"\n\n[tool.mutmut]\nold = 1\n')
    mutate.configure(["moolakata/money.py"], ["tests/test_money.py"])
    got = tomllib.loads((tmp_path / "pyproject.toml").read_text())
    assert "old" not in got["tool"]["mutmut"]
    assert got["tool"]["mutmut"]["only_mutate"] == ["src/moolakata/money.py"]
    assert got["tool"]["mutmut"]["pytest_add_cli_args"] == [
        "-p", "no:xdist", "-p", "no:cacheprovider", "-o", "tmp_path_retention_policy=failed",
        "-p", "moolakata.dev.mutant_name",
    ]  # fmt: skip
    assert got["tool"]["mutmut"]["process_isolation"] == "forkserver"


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


def test_a_worker_past_its_memory_is_named_and_its_change_counted_killed(tmp_path):
    workers = {
        11: ("m.x_f__mutmut_1", 0.8),
        12: ("m.x_f__mutmut_2", 3.1),
        13: ("m.x_g__mutmut_1", 3.0),
    }
    assert mutate.runaways(workers, 3.0) == [12]
    meta(tmp_path, "moolakata/money.py", [mutate.OUT_OF_MEMORY, 0])
    by_file, _, survivors = mutate.outcomes(tmp_path)
    assert by_file["moolakata/money.py"]["killed"] == 1 and len(survivors) == 1


def test_the_signal_that_stops_a_worker_ends_python_with_the_code_counted_killed():
    # The signal reaches Python once it is up and says so.
    child = subprocess.Popen(
        [sys.executable, "-c", "import time; print('up', flush=True); time.sleep(60)"],
        stdout=subprocess.PIPE,
        text=True,
    )
    assert child.stdout.readline() == "up\n"
    os.kill(child.pid, -mutate.OUT_OF_MEMORY)
    assert child.wait(timeout=10) == mutate.OUT_OF_MEMORY


def test_a_changes_worker_takes_the_name_the_watcher_finds(monkeypatch):
    from moolakata.dev import mutant_name

    named = []
    monkeypatch.setattr(mutant_name, "title", named.append)
    for under_test in ("stats", "fail", "", "moolakata.money.x_parse__mutmut_3"):
        monkeypatch.setenv("MUTANT_UNDER_TEST", under_test)
        mutant_name.pytest_configure(None)
    assert named == ["mutmut: moolakata.money.x_parse__mutmut_3"]


def test_gather_keeps_each_modules_content_as_its_runs_ran_it_and_refuses_code_that_differs(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setattr(mutate, "RECORDS", tmp_path / "records")
    monkeypatch.setattr(mutate, "BASELINE", tmp_path / "baseline")
    monkeypatch.setattr(mutate.paths, "WEB", tmp_path)
    users, roles = "moolakata/auth/users.py", "moolakata/auth/roles.py"
    d = _job(tmp_path, "1", "auth-1", "server/auth", users, [1, None])
    # roles.py has nothing mutmut changes: its content is kept all the same.
    (d / "job.json").write_text(json.dumps(
        {"name": "auth-1", "area": "server/auth", "modules": f"{users} {roles}"}))  # fmt: skip
    _job(tmp_path, "2", "auth-1.r1-1", "server/auth", users, [None, 0])
    assert mutate.gather(argparse.Namespace(run=["1", "2"], no_record=False)) == 0
    got = json.loads((tmp_path / "records" / "baseline-auth.json").read_text())
    assert got["first_content"] == {roles: f"blob-{roles}", users: f"blob-{users}"}
    assert json.loads((tmp_path / ".dev/mutate-ci/2/run.json").read_text())["commit"] == "commit-2"
    # Run 2 saw another users.py: the outcomes don't add up, so the area isn't recorded.
    (tmp_path / "records" / "baseline-auth.json").unlink()
    monkeypatch.setattr(mutate, "blob_at", lambda repo, commit, rel: f"{commit}-{rel}")
    assert mutate.gather(argparse.Namespace(run=["1", "2"], no_record=False)) == 1
    assert f"changed between the runs, so their areas are not recorded (run them again on one " \
           f"commit): {users}" in capsys.readouterr().out  # fmt: skip
    assert not (tmp_path / "records" / "baseline-auth.json").exists()


def test_stale_names_modules_changed_since_their_latest_run_and_those_in_none(
    tmp_path, monkeypatch, capsys
):
    from moolakata.dev import baseline, hardening

    a, b, c, d = (f"moolakata/{x}.py" for x in "abcd")
    recs = [
        {"name": "baseline-core", "modules": [a], "first_content": {a: "a1", b: "b1"}},
        # Settled, then changed, then run again by the baseline: the baseline's is the latest.
        {"name": "values", "pr": 32, "modules": [a, c], "content": {a: "a0", c: "c1"}},
    ]
    monkeypatch.setattr(hardening, "records", lambda: recs)
    monkeypatch.setattr(mutate, "server_modules", lambda: {a: 1, b: 1, c: 1, d: 1})
    monkeypatch.setattr(
        baseline, "current", lambda ms: [{b: "b2", c: "c2"}.get(m, "a1") for m in ms]
    )
    assert mutate.main(["stale"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        f"baseline-core: changed since its first run: {b}",
        f"values: changed since settled in #32: {c}",
        f"in no run: {d}",
    ]
    monkeypatch.setattr(
        baseline, "current", lambda ms: [{b: "b1", c: "c1"}.get(m, "a1") for m in ms]
    )
    monkeypatch.setattr(mutate, "server_modules", lambda: {a: 1, b: 1, c: 1})
    assert mutate.main(["stale"]) == 0
    assert capsys.readouterr().out == "every module is as its run mutated it\n"


def test_the_baseline_runs_rest_rounds_until_nothing_is_unrun_then_records(tmp_path, monkeypatch):
    from moolakata.dev import baseline

    monkeypatch.setattr(baseline, "STATE", tmp_path / "state.json")
    started, left = [], iter([([], 30), ([], 4), ([], 0)])

    def dispatch(repo, ref, inputs):
        started.append(inputs)
        return str(100 + len(started))

    monkeypatch.setattr(baseline, "dispatch", dispatch)
    monkeypatch.setattr(baseline, "wait", lambda repo, run: [])
    monkeypatch.setattr(baseline, "unrun_after", lambda runs: next(left))
    gathered = []
    monkeypatch.setattr(mutate, "gather", lambda a: gathered.append(a.run) or 0)
    assert mutate.main(["baseline", "--repo", "someone/MoolaKata", "--ref", "base"]) == 0
    runs = ["someone/MoolaKata:101", "someone/MoolaKata:102", "someone/MoolaKata:103"]
    assert started[0] == {"areas": "server/*", "jobs": "", "parallel": "20"}
    assert started[1] == {"rest": " ".join(runs[:1]), "parallel": "20"}
    assert started[2] == {"rest": " ".join(runs[:2]), "parallel": "20"}
    assert gathered == [runs]
    assert json.loads((tmp_path / "state.json").read_text())["runs"] == runs


def test_the_baseline_stops_on_a_job_that_ran_nothing_or_a_round_that_gains_nothing(
    tmp_path, monkeypatch, capsys
):
    from moolakata.dev import baseline

    monkeypatch.setattr(baseline, "STATE", tmp_path / "state.json")
    started = []
    monkeypatch.setattr(baseline, "dispatch", lambda repo, ref, i: started.append(i) or "7")
    monkeypatch.setattr(baseline, "wait", lambda repo, run: [])
    monkeypatch.setattr(mutate, "gather", lambda a: pytest.fail("nothing to record"))
    monkeypatch.setattr(baseline, "unrun_after", lambda runs: (["store-5"], 10))
    assert mutate.main(["baseline"]) == 1
    assert "then: web/dev.sh mutate baseline --jobs store-5" in capsys.readouterr().out
    # Fixed, it's run again by name, and the loop goes on where it stopped.
    left = iter([([], 12), ([], 12)])
    monkeypatch.setattr(baseline, "unrun_after", lambda runs: next(left))
    assert mutate.main(["baseline", "--jobs", "store-5"]) == 1
    assert started[1]["jobs"] == "store-5" and started[2]["rest"]
    assert "as many as the round before: stopped" in capsys.readouterr().out
    assert len(json.loads((tmp_path / "state.json").read_text())["runs"]) == 3


def test_a_dispatch_reads_its_runs_id_from_the_link_gh_prints(monkeypatch):
    from moolakata.dev import baseline

    calls = []
    link = "https://github.com/someone/MoolaKata/actions/runs/42998791763\n"
    monkeypatch.setattr(baseline, "gh", lambda *a: calls.append(a) or link)
    got = baseline.dispatch("someone/MoolaKata", "base", {"rest": "1 2", "jobs": ""})
    assert got == "42998791763"
    assert calls == [("workflow", "run", "mutate.yml", "-R", "someone/MoolaKata", "--ref", "base",
                      "-f", "rest=1 2")]  # fmt: skip


def test_the_changes_left_after_the_runs_leave_out_jobs_that_ran_nothing(tmp_path, monkeypatch):
    from moolakata.dev import baseline

    monkeypatch.setattr(mutate.paths, "WEB", tmp_path)
    _job(tmp_path, "1", "auth-1", "server/auth", "moolakata/auth/users.py", [1, None, None])
    _job(tmp_path, "2", "auth-1.r1-1", "server/auth", "moolakata/auth/users.py", [None, 1, None])
    _job(tmp_path, "1", "keys-1", "server/keys", "moolakata/keys/files.py", [None, None])
    assert baseline.unrun_after(["1", "someone/MoolaKata:2"]) == (["keys-1"], 1)


SHOWN = """# moolakata.money.x_f__mutmut_2: survived
--- src/moolakata/money.py
+++ src/moolakata/money.py
@@ -1,4 +1,4 @@
 def total(xs):
-    return sum(xs)
+    return None
"""

MONEY = """import functools


class Span:
    def holds(self, x):
        return x


@functools.cache
def total(xs):
    return sum(xs)


def again(xs):
    return sum(xs)
"""


def test_a_changes_diff_reads_without_its_headers_and_its_function_from_its_name():
    assert mutate.hunk(SHOWN) == [" def total(xs):", "-    return sum(xs)", "+    return None"]
    assert mutate.hunk("") == []
    assert mutate.function_of("moolakata.ui.profile.x__show__mutmut_8") == "_show"
    assert mutate.function_of("moolakata.budgets.xǁSpanǁholds__mutmut_7") == "Span.holds"


def test_a_changes_line_is_where_its_lines_are_found_once_in_its_function():
    # The unchanged line above tells the two `return sum(xs)` apart; a decorator counts in.
    assert mutate.line_of(MONEY, "total", [" def total(xs):", "-    return sum(xs)"]) == 11
    assert mutate.line_of(MONEY, "again", ["-    return sum(xs)", "+    return None"]) == 15
    # A method's code, as mutmut prints it, dedented.
    assert mutate.line_of(MONEY, "Span.holds", [" def holds(self, x):", "-    return x"]) == 6
    assert mutate.line_of(MONEY, "total", ["-    return max(xs)"]) is None  # not there
    assert mutate.line_of(MONEY, "gone", ["-    return sum(xs)"]) is None
    twice = MONEY + "\n\ndef both(xs):\n    return 1\n    return 1\n"
    assert mutate.line_of(twice, "both", ["-    return 1", "+    return 2"]) is None


def test_gather_keeps_each_survivor_with_its_line_and_diff_and_makes_the_missing_ones(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(mutate, "RECORDS", tmp_path / "records")
    monkeypatch.setattr(mutate, "BASELINE", tmp_path / "baseline")
    monkeypatch.setattr(mutate.paths, "WEB", tmp_path)
    monkeypatch.setattr(mutate, "source", lambda content: MONEY)
    money = "moolakata/money.py"
    d = _job(tmp_path, "1", "core-1", "server/core", money, [1, 0, 0])
    # The job's summary kept change 2's diff; change 3's job stopped before it.
    (d / "survivors.txt").write_text(
        "# moolakata.money.py.x_f__mutmut_2\n def total(xs):\n-    return sum(xs)\n"
        "+    return None\n# moolakata.money.py.x_f__mutmut_3\n"
    )
    asked = []

    def remade(missing, content):
        asked.append(missing)
        return {"moolakata.money.py.x_f__mutmut_3": ["-    return sum(xs)", "+    return 0"]}

    monkeypatch.setattr(mutate, "remade", remade)
    assert mutate.gather(argparse.Namespace(run=["1"], no_record=False)) == 0
    assert asked == [{"moolakata.money.py.x_f__mutmut_3": money}]
    got = json.loads((tmp_path / "records" / "survivors" / "core.json").read_text())
    # `f` isn't in MONEY: the line is found in a named function only.
    assert [(e["name"][-1], e["line"], e["removed"], e["added"]) for e in got] == [
        ("2", None, ["    return sum(xs)"], ["    return None"]),
        ("3", None, ["    return sum(xs)"], ["    return 0"]),
    ]


def test_the_missing_diffs_are_made_again_only_where_the_code_is_what_the_runs_mutated(
    monkeypatch,
):
    a, b = "moolakata/money.py", "moolakata/duration.py"
    monkeypatch.undo()  # the real `remade`, its copy's steps stubbed
    calls = []
    monkeypatch.setattr(mutate, "blob", lambda path: "same" if path.name == "money.py" else "x")
    monkeypatch.setattr(mutate, "make_copy", lambda: calls.append("copy"))
    monkeypatch.setattr(mutate, "configure", lambda ms, tests: calls.append(("only", ms)))
    monkeypatch.setattr(mutate, "shown", lambda names, generate: calls.append(
        (names, generate)) or {n: SHOWN for n in names})  # fmt: skip
    got = mutate.remade({"m.x_f__mutmut_2": a, "d.x_g__mutmut_1": b}, {a: "same", b: "old"})
    assert got == {"m.x_f__mutmut_2": mutate.hunk(SHOWN)}
    assert calls == ["copy", ("only", [a]), ({"m.x_f__mutmut_2": f"src/{a}"}, True)]
    assert mutate.remade({"d.x_g__mutmut_1": b}, {b: "old"}) == {}  # nothing the same: no copy


def test_export_keeps_each_survivors_diff_from_the_mutants_when_the_run_was_stopped(
    tmp_path, monkeypatch
):
    work = tmp_path / "work"
    monkeypatch.setattr(mutate, "WORK", work)
    monkeypatch.setattr(mutate, "COPY", work / "web")
    monkeypatch.setattr(mutate, "UNREACHED", work / "unreached.txt")
    monkeypatch.setattr(mutate, "DROPPED", work / "dropped.txt")
    monkeypatch.setattr(mutate, "_mutmut_pids", lambda: [])
    meta(work / "web" / "mutants" / "src", "moolakata/money.py", [1, 0])
    asked = []
    monkeypatch.setattr(mutate, "shown", lambda names: asked.append(names) or
                        {n: SHOWN for n in names})  # fmt: skip
    out = tmp_path / "out"
    args = ["export", str(out), "--name", "core-1", "--area", "server/core", "--modules", "x"]
    assert mutate.main(args) == 0
    assert asked == [{"moolakata.money.py.x_f__mutmut_2": "src/moolakata/money.py"}]
    assert (out / "survivors.txt").read_text() == (
        "# moolakata.money.py.x_f__mutmut_2\n def total(xs):\n-    return sum(xs)\n"
        "+    return None\n"
    )


def test_a_fixs_run_takes_only_the_changes_on_the_lines_it_wrote():
    """docs/mutation-testing.md: a fix's run covers the changes on the lines it added or
    changed, every line a change takes away being one of them; a change only adding a line,
    or touching an older line, is left to its area's sweep."""
    from moolakata.dev import mutate

    added = {"return a + b", "if a > 0:"}
    diff = (
        "--- f.py\n+++ f.py\n@@ -1,2 +1,2 @@\n def f(a, b):\n-    return a + b\n+    return a - b\n"
    )
    assert mutate.on_added(diff, added)
    older = diff.replace("return a + b", "return a * b")
    assert not mutate.on_added(older, added)
    both = "-    if a > 0:\n-    x = 1\n+    if a >= 0:\n"
    assert not mutate.on_added(both, added), "one of its lines is older"
    assert not mutate.on_added("+    pass\n", added), "takes nothing away"
    assert not mutate.on_added("-    \n+    x\n", added), "only a blank line"


def _names(module, n):
    return [
        f"{module.removesuffix('.py').replace('/', '.')}.x_f__mutmut_{i}" for i in range(1, n + 1)
    ]


def test_a_full_run_splits_a_job_of_more_changes_than_its_share_of_the_run_dealt_out():
    """docs/mutation-testing.md: a run's jobs are as many as it may run at once, a job of more
    changes than its share split into jobs that each run some (`.r0-<k>`, round 0, the first
    run, as `rest` names its rounds), so one large module doesn't set the run's length; a job
    is never cut below `least` changes, a job's own setup and test runs being its cost too."""
    loans, money = "moolakata/ui/loans.py", "moolakata/money.py"

    def job(name, area, lines, modules):
        return {"name": name, "area": area, "lines": lines, "size": f"{lines} lines",
                "modules": modules}  # fmt: skip

    jobs = [
        job("core-1", "server/core", 90, money),
        job("keys-1", "server/keys", 40, "moolakata/keys/files.py"),  # no test reaches it
        job("loans-1", "server/loans", 982, loans),
    ]
    changes = {"core-1": _names(money, 2), "loans-1": _names(loans, 9)}
    # 11 changes over 3 jobs at once: a share of 4, so loans-1's 9 go to 3 jobs of 3.
    got, names = mutate.split_jobs(jobs, changes, 3, 2)
    assert [j["name"] for j in got] == [
        "core-1", "keys-1", "loans-1.r0-1", "loans-1.r0-2", "loans-1.r0-3"
    ]  # fmt: skip
    assert got[:2] == jobs[:2], "a job within its share runs whole"
    assert names["loans-1.r0-1"] == _names(loans, 9)[0::3]
    assert sorted(n for these in names.values() for n in these) == sorted(_names(loans, 9))
    assert got[2] == {
        **job("loans-1.r0-1", "server/loans", 0, loans),
        "size": "3 changes",
        "only": "loans-1.r0-1.txt",
    }
    assert {mutate.source_of(j["name"]) for j in got[2:]} == {"loans-1"}
    assert {mutate.round_of(j["name"]) for j in got} == {0}
    # Never below `least`: a share of 5 here, so 2 jobs.
    assert [len(x) for x in mutate.split_jobs(jobs, changes, 3, 5)[1].values()] == [5, 4]
    assert mutate.split_jobs(jobs, changes, 3, 500) == (jobs, {})
    assert mutate.split_jobs(jobs, {}, 3, 2) == (jobs, {})


def test_a_split_jobs_changes_left_unrun_are_the_rest_of_the_job_it_was_split_from(tmp_path):
    loans = "moolakata/ui/loans.py"
    # loans-1 split in two, each running its half; the second ran out of time at 1 of its 3,
    # the pace its round sets: a job each for the 2 left, numbered as rounds after the first.
    first = _job(tmp_path, "1", "loans-1.r0-1", "server/loans", loans, [1, None, 1, None, 0, None])
    second = _job(tmp_path, "1", "loans-1.r0-2", "server/loans", loans, [None, 1] + [None] * 4)
    got, names = mutate.rest_jobs({"loans-1.r0-1": first, "loans-1.r0-2": second})
    assert [j["name"] for j in got] == ["loans-1.r1-1", "loans-1.r1-2"]
    assert [x for these in names.values() for x in these] == [
        f"moolakata.ui.loans.py.x_f__mutmut_{i}" for i in (4, 6)
    ]


def test_the_plan_of_a_full_run_splits_by_the_changes_mutmut_makes_and_writes_each_jobs(
    tmp_path, monkeypatch, capsys
):  # fmt: skip
    """`plan --parallel` makes the run's modules' changes in the copy (mutmut's own generation,
    no test run) for the jobs a test reaches, and writes each split job's for `run --only-file`;
    `--jobs` runs a job again whole, by its name or a part's."""
    duration, tokens = "moolakata/duration.py", "moolakata/ui/tokens.py"
    asked = []

    def changes_of(modules):
        asked.append(modules)
        return {m: _names(m, {duration: 6, tokens: 4}[m]) for m in modules}

    monkeypatch.setattr(mutate, "changes_of", changes_of)
    monkeypatch.setattr(mutate, "TESTMAP", tmp_path / "no-map")  # no test file reaches tokens.py
    out = tmp_path / "rest"
    plan = ["plan", "--all", "--modules", duration, tokens, "--rest-dir", str(out)]
    assert mutate.main([*plan, "--parallel", "2", "--least", "1"]) == 0
    jobs = json.loads(capsys.readouterr().out)
    assert asked == [[duration]]
    split = [j for j in jobs if j.get("only")]
    assert [j["name"] for j in split] == ["core-1.r0-1", "core-1.r0-2"]
    assert (out / "core-1.r0-2.txt").read_text().split() == _names(duration, 6)[1::2]
    assert [j["modules"] for j in jobs if not j.get("only")] == [tokens]
    for again in ("core-1", "core-1.r0-2"):
        assert mutate.main([*plan, "--parallel", "2", "--least", "1", "--jobs", again]) == 0
        assert [j["name"] for j in json.loads(capsys.readouterr().out)] == split_names(split)
    # Without --parallel, the jobs as packed.
    assert mutate.main(plan) == 0
    assert not any(j.get("only") for j in json.loads(capsys.readouterr().out))
    assert len(asked) == 3


def split_names(split):
    return [j["name"] for j in split]


def test_the_workflows_full_run_splits_its_jobs_by_its_parallel_and_the_trial_splits_too():
    """The plan of a full run is given the jobs the run may run at once, and the trial a share
    small enough that one of its two modules is split, so the chain is checked before merging;
    the jobs' changes go up for whichever plan wrote them."""
    import yaml

    flow = yaml.safe_load((mutate.paths.ROOT / ".github" / "workflows" / "mutate.yml").read_text())
    plan = flow["jobs"]["plan"]
    (step,) = [s for s in plan["steps"] if s.get("id") == "plan"]
    full = [x for x in step["run"].splitlines() if "--areas" in x]
    assert len(full) == 1 and '--parallel "$PARALLEL"' in full[0] and "--rest-dir" in full[0]
    assert full[0].index("--parallel") < full[0].index("$TRIAL"), "the trial's own share wins"
    assert step["env"]["PARALLEL"] == "${{ inputs.parallel || '14' }}"
    assert "--parallel 2 --least" in step["env"]["TRIAL"]
    (upload,) = [s for s in plan["steps"] if s.get("with", {}).get("name") == "rest"]
    assert "if" not in upload and upload["with"]["if-no-files-found"] == "ignore"


def test_the_workflows_collect_the_tests_in_the_copy_before_any_mutation_job():
    """The mutate workflow's plan runs the preflight before it plans a job; the check runs it on
    a pull request that changes the tests or the mutation tooling, and passes on its being
    skipped only then."""
    import yaml

    flows = mutate.paths.ROOT / ".github" / "workflows"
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
        ("web/server/src/moolakata/dev/mutate_collect.py", True),
        ("web/server/src/moolakata/dev/testmap.py", True),
        ("web/server/src/moolakata/dev/mutant_name.py", True),
        (".github/workflows/mutate.yml", True),
        ("web/server/uv.lock", True),
        ("web/server/src/moolakata/money.py", False),
        ("web/server/src/moolakata/dev/mutate/x.py", False),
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


# --- The commands, against stand-ins for mutmut, the copy's Python, uv, gh and git ------------

# The copy's Python: `mutant_diffs` answering from FAKE_DIFFS, and with "generate" writing the
# changes FAKE_CHANGES names as mutmut's .meta files; `pytest` (mutate check) exiting FAKE_EXIT.
FAKE_PYTHON = r"""
import json, os, sys
from pathlib import Path
log = os.environ.get("FAKE_LOG")
if log:
    open(log, "a").write(" ".join(sys.argv[1:]) + " PYTHONPATH=" + os.environ.get("PYTHONPATH", "")
                         + " MUTANT_UNDER_TEST=" + os.environ.get("MUTANT_UNDER_TEST", "") + "\n")
if sys.argv[1:3] == ["-m", "moolakata.dev.mutant_diffs"]:
    asked = json.load(sys.stdin)
    if asked["generate"]:
        for rel, names in json.loads(os.environ["FAKE_CHANGES"]).items():
            meta = Path("mutants") / f"{rel}.meta"
            meta.parent.mkdir(parents=True, exist_ok=True)
            meta.write_text(json.dumps({"exit_code_by_key": {n: None for n in names}}))
    diffs = json.loads(os.environ.get("FAKE_DIFFS", "{}"))
    sys.stdout.write("\n" + json.dumps({n: diffs.get(n, "") for n in asked["names"]}))
elif sys.argv[1:3] == ["-m", "pytest"]:
    sys.exit(int(os.environ["FAKE_EXIT"]))
"""

# mutmut: one change's worker, named as the watcher finds it, which waits to be stopped; then
# its outcome (the code it ended with) written as mutmut writes it, and a survivor.
FAKE_MUTMUT = r"""
import json, os, subprocess, sys
from pathlib import Path
name = "moolakata.money.x_total__mutmut_1"
if os.environ.get("FAKE_HOLD"):  # held until the run is stopped
    import signal
    signal.pause()
held = "import signal; signal.pause()"
named = f'exec -a "mutmut: {name}" "$0" -c "{held}"'
worker = subprocess.run(["bash", "-c", named, sys.executable])
meta = Path("mutants/src/moolakata/money.py.meta")
meta.parent.mkdir(parents=True, exist_ok=True)
meta.write_text(json.dumps({"exit_code_by_key": {name: worker.returncode,
                                                 "moolakata.money.x_total__mutmut_2": 0}}))
print("2/2  done")
"""


def tool(path, source):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!{sys.executable}\n{source}")
    path.chmod(0o755)


@pytest.fixture
def copy(tmp_path, monkeypatch):
    """The scratch copy in a throwaway folder, its Python and mutmut stand-ins."""
    work = tmp_path / "work"
    monkeypatch.setattr(mutate, "WORK", work)
    monkeypatch.setattr(mutate, "COPY", work / "web")
    monkeypatch.setattr(mutate, "UNREACHED", work / "unreached.txt")
    monkeypatch.setattr(mutate, "DROPPED", work / "dropped.txt")
    tool(work / "web" / ".venv" / "bin" / "python", FAKE_PYTHON)
    tool(work / "web" / ".venv" / "bin" / "mutmut", FAKE_MUTMUT)
    (work / "web" / "pyproject.toml").write_text('[project]\nname = "x"\n')
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "log"))
    return work / "web"


def test_a_run_stops_a_worker_past_its_memory_and_ends_with_the_outcomes_and_survivors(
    copy, monkeypatch, capsys
):  # fmt: skip
    """`mutate run`: the copy's mutmut over the module with the tests that reach it, its
    workers watched by name, one past `--worker-limit` stopped with the code counted killed, and
    at the end the outcomes by file and each survivor's change."""
    import threading

    monkeypatch.setattr(mutate, "make_copy", lambda: None)
    monkeypatch.setattr(mutate, "uncollected", lambda tests, modules: ({}, {}))
    pause = threading.Event()
    monkeypatch.setattr(mutate, "time", argparse.Namespace(sleep=lambda _s: pause.wait(0.02)))
    monkeypatch.setenv("FAKE_DIFFS", json.dumps({"moolakata.money.x_total__mutmut_2": SHOWN}))
    got = mutate.main(["run", "moolakata/money.py", "--workers", "2", "--worker-limit", "-1"])
    out = capsys.readouterr().out
    assert got == 0, out
    assert out.startswith("mutating moolakata/money.py\nwith ")
    assert "stopped moolakata.money.x_total__mutmut_1" in out
    assert "  moolakata/money.py " in out and "1 survivors" in out
    by_file, _, survivors = mutate.outcomes(copy / "mutants" / "src")
    assert by_file["moolakata/money.py"]["killed"] == 1
    assert (mutate.WORK / "survivors.txt").read_text().startswith(f"# {survivors[0]}\n def total")
    settings = tomllib.loads((copy / "pyproject.toml").read_text())["tool"]["mutmut"]
    assert settings["only_mutate"] == ["src/moolakata/money.py"]
    assert "tests/test_ids_money.py" in settings["pytest_add_cli_args_test_selection"]
    assert mutate.summary(None) == 0


def test_a_run_past_the_memory_limit_is_stopped_and_fails(copy, monkeypatch, capsys):
    import threading

    monkeypatch.setattr(mutate, "make_copy", lambda: None)
    monkeypatch.setattr(mutate, "uncollected", lambda tests, modules: ({}, {}))
    pause = threading.Event()
    monkeypatch.setattr(mutate, "time", argparse.Namespace(sleep=lambda _s: pause.wait(0.02)))
    monkeypatch.setenv("FAKE_HOLD", "1")
    got = mutate.main(["run", "moolakata/money.py", "--limit", "-1"])
    out = capsys.readouterr().out
    assert got == 1 and "stopping: " in out and "past the -1 GB limit" in out
    assert mutate._mutmut_pids() == [], "nothing of the run left"
    assert "no run yet" in out


def test_the_copy_is_made_afresh_with_the_locks_mutation_group(copy, tmp_path, monkeypatch):
    """`make_copy`: the server's code, tests and lock copied in, the links made, and uv's own
    environment synced there, never the checkout's."""
    uv = """import os, sys
said = " ".join(sys.argv[1:]) + " cwd=" + os.getcwd()
said += " venv=" + os.environ.get("VIRTUAL_ENV", "-")
open(os.environ["FAKE_LOG"], "a").write(said + "\\n")
"""
    tool(tmp_path / "bin" / "uv", uv)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    monkeypatch.setenv("VIRTUAL_ENV", "/somewhere/else")
    (copy / "src").mkdir()
    (copy / "src" / "stale.py").write_text("")
    (copy / "dev.sh").mkdir()  # a folder where a link goes is left as it is
    mutate.make_copy()
    mutate.make_copy()
    assert (copy / "src" / "moolakata" / "money.py").exists()
    assert not (copy / "src" / "stale.py").exists(), "the code is copied afresh"
    assert (copy / "tests" / "test_mutate.py").exists() and (copy / "uv.lock").exists()
    assert (copy / "VERSION").read_text() == (mutate.paths.WEB / "VERSION").read_text()
    assert (copy / "ui").resolve() == (mutate.paths.WEB / "ui").resolve()
    assert (copy / "dev.sh").is_dir() and not (copy / "dev.sh").is_symlink()
    synced = (tmp_path / "log").read_text().splitlines()
    assert synced == [f"sync --frozen --group mutation --quiet cwd={copy} venv=-"] * 2


def test_a_plan_makes_its_changes_in_the_copy_and_a_fix_keeps_those_on_its_lines(
    copy, tmp_path, monkeypatch, capsys
):  # fmt: skip
    """`changes_of` reads the changes mutmut makes in the copy; `plan --changed` keeps those
    whose removed lines a commit since the base wrote, in a throwaway repository."""
    monkeypatch.setattr(mutate, "make_copy", lambda: None)
    money = "moolakata/money.py"
    names = _names(money, 3)
    monkeypatch.setenv("FAKE_CHANGES", json.dumps({f"src/{money}": names}))
    assert mutate.changes_of([money]) == {money: names}
    repo = tmp_path / "repo"
    src = repo / "web" / "server" / "src" / money
    src.parent.mkdir(parents=True)
    src.write_text("def total(xs):\n    return sum(xs)\n\n\ndef count(xs):\n    return len(xs)\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "Tester")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "tester@example.invalid")

    def git(*a):
        return subprocess.run(["git", *a], cwd=repo, check=True, capture_output=True, text=True)

    git("init", "-q")
    git("add", "-A")
    git("commit", "-q", "-m", "base")
    base = git("rev-parse", "HEAD").stdout.strip()
    src.write_text(src.read_text().replace("sum(xs)", "sum(xs, 0)"))
    git("commit", "-q", "-am", "fix")
    monkeypatch.setattr(mutate.paths, "ROOT", repo)
    diffs = {
        names[0]: "@@ -1 +1 @@\n def total(xs):\n-    return sum(xs, 0)\n+    return None\n",
        names[1]: "@@ -1 +1 @@\n def count(xs):\n-    return len(xs)\n+    return None\n",
    }
    monkeypatch.setenv("FAKE_DIFFS", json.dumps(diffs))
    out = tmp_path / "rest"
    assert mutate.main(["plan", "--changed", base, "--rest-dir", str(out)]) == 0
    jobs = json.loads(capsys.readouterr().out)
    assert [(j["name"], j["modules"], j["size"]) for j in jobs] == [
        ("core.c-1", money, "1 changes")
    ]
    assert (out / "core.c-1.txt").read_text().split() == [names[0]]
    git("commit", "-q", "--allow-empty", "-m", "nothing")
    assert mutate.changed_jobs(git("rev-parse", "HEAD").stdout.strip()) == ([], {})


def test_check_runs_one_change_against_one_test_file_ahead_of_the_installed_code(
    copy, tmp_path, monkeypatch, capsys
):  # fmt: skip
    (copy / "mutants" / "tests").mkdir(parents=True)
    for code, said in (("1", "caught"), ("0", "not caught: every test passed with the change")):
        monkeypatch.setenv("FAKE_EXIT", code)
        assert mutate.main(["check", "moolakata.money.x_total__mutmut_1", "test_ids_money.py"]) == 0
        assert capsys.readouterr().out.strip() == said
    assert (copy / "mutants" / "tests" / "test_ids_money.py").exists(), "copied in first"
    ran = (tmp_path / "log").read_text().splitlines()[0]
    assert ran.startswith("-m pytest tests/test_ids_money.py -q -p no:randomly")
    assert ran.endswith(f"PYTHONPATH={copy / 'mutants' / 'src'} "
                        "MUTANT_UNDER_TEST=moolakata.money.x_total__mutmut_1")  # fmt: skip


def test_the_test_runs_part_runs_the_fast_tests_with_each_files_context(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setattr(mutate, "TESTMAP", tmp_path / "map")
    log = tmp_path / "log"
    tool(tmp_path / "python", "import os, sys\nopen(os.environ['FAKE_LOG'], 'a').write("
         "' '.join(sys.argv[1:]) + ' ' + os.environ['COVERAGE_FILE'])\nsys.exit(3)\n")  # fmt: skip
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.setattr(mutate.sys, "executable", str(tmp_path / "python"))
    assert mutate.main(["testrun"]) == 0
    assert "tests exited 3" in capsys.readouterr().out, "a failing test still maps"
    ran = log.read_text()
    assert ran.startswith("-m coverage run -m pytest -q -n auto -m not browser and not audit")
    assert "-p moolakata.dev.testmap tests/" in ran and "test_browser" not in ran
    assert ran.endswith(str(tmp_path / "map" / ".coverage"))


def test_record_refuses_no_run_a_settling_without_its_pull_request_or_first_run(
    copy, tmp_path, monkeypatch, capsys
):  # fmt: skip
    monkeypatch.setattr(mutate, "RECORDS", tmp_path / "records")
    assert mutate.main(["record", "core", "--first"]) == 1
    meta(copy / "mutants" / "src", "moolakata/money.py", [1, 0])
    assert mutate.main(["record", "core"]) == 1
    assert mutate.main(["record", "core", "--pr", "5"]) == 1
    out = capsys.readouterr().out
    assert "no run yet" in out and "--pr N" in out and "no first run" in out


def test_a_runs_commit_and_artifacts_come_from_gh_and_a_files_content_from_git(
    tmp_path, monkeypatch
):  # fmt: skip
    """`downloaded` fetches a run's artifacts once and keeps the commit it ran; `blob_at` fetches
    a commit the checkout lacks from the run's repository: from stand-ins for gh and git."""
    calls = tmp_path / "calls"
    tool(tmp_path / "bin" / "gh", f"""
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
open({str(calls)!r}, "a").write("gh " + " ".join(args) + "\\n")
if args[:2] == ["run", "view"]:
    print("c0ffee")
elif args[:2] == ["run", "download"]:
    d = Path(args[args.index("-D") + 1]) / "mutation-core-1"
    d.mkdir(parents=True)
    (d / "job.json").write_text(json.dumps({{"name": "core-1", "area": "server/core",
                                             "modules": "moolakata/money.py"}}))
""")  # fmt: skip
    tool(tmp_path / "bin" / "git", f"""
import os, sys
args = sys.argv[1:]
open({str(calls)!r}, "a").write("git " + " ".join(args) + "\\n")
fetched = os.path.exists({str(tmp_path / "fetched")!r})
if args[0] == "fetch":
    open({str(tmp_path / "fetched")!r}, "w").close()
elif args[0] == "rev-parse":
    sys.exit(0 if fetched and print("b10b") is None else 128)
""")  # fmt: skip
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    monkeypatch.setattr(mutate.paths, "WEB", tmp_path)
    monkeypatch.setattr(mutate, "head_of", HEAD_OF)
    for _ in range(2):
        jobs = mutate.downloaded(["someone/MoolaKata:9"])
    assert list(jobs) == ["core-1"]
    ran = json.loads((tmp_path / ".dev" / "mutate-ci" / "9" / "run.json").read_text())
    assert ran == {"repo": "someone/MoolaKata", "run": "9", "commit": "c0ffee"}
    assert BLOB_AT.__wrapped__("someone/MoolaKata", "c0ffee", "moolakata/money.py") == "b10b"
    said = calls.read_text().splitlines()
    assert (
        said[0]
        == f"gh run download 9 -R someone/MoolaKata -p mutation-* -D {tmp_path}/.dev/mutate-ci/9"
    )
    assert said[1] == "gh run view 9 -R someone/MoolaKata --json headSha -q .headSha"
    assert len([c for c in said if c.startswith("gh run download")]) == 1, "downloaded once"
    assert said[-3:] == [
        "git rev-parse c0ffee:web/server/src/moolakata/money.py",
        "git fetch --no-tags -q https://github.com/someone/MoolaKata c0ffee",
        "git rev-parse c0ffee:web/server/src/moolakata/money.py",
    ]


def test_the_baseline_starts_its_run_finds_it_and_waits_for_its_end_through_gh(
    tmp_path, monkeypatch, capsys
):  # fmt: skip
    """`dispatch` takes the run's id from the link gh prints, or, from an older gh printing
    none, the newest dispatch since; `wait` prints the jobs as their states change and returns
    those that failed: against a stand-in for gh that answers at once."""
    from moolakata.dev import baseline

    views = tmp_path / "views"
    views.write_text(json.dumps([
        {"status": "in_progress", "jobs": [{"name": "a", "conclusion": None, "status": "queued"}]},
        {"status": "completed", "jobs": [{"name": "a", "conclusion": "success", "status": "x"},
                                         {"name": "b", "conclusion": "failure", "status": "x"}]},
    ]))  # fmt: skip
    tool(tmp_path / "bin" / "gh", f"""
import json, sys
from pathlib import Path
args = sys.argv[1:]
views = Path({str(views)!r})
if args[:2] == ["workflow", "run"]:
    print("created a run")  # an older gh: no link
elif args[:2] == ["run", "list"]:
    print(json.dumps([{{"databaseId": 77, "createdAt": "2999-01-01T00:00:00Z"}}]))
elif args[:2] == ["run", "view"]:
    left = json.loads(views.read_text())
    print(json.dumps(left[0]))
    views.write_text(json.dumps(left[1:] or left))
""")  # fmt: skip
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    import time as real

    at_once = argparse.Namespace(
        sleep=lambda _s: None, strftime=real.strftime, gmtime=real.gmtime, time=real.time
    )
    monkeypatch.setattr(baseline, "time", at_once)
    assert baseline.dispatch("someone/MoolaKata", "main", {"areas": "server/*"}) == "77"
    assert baseline.wait("someone/MoolaKata", "77") == ["b"]
    out = capsys.readouterr().out.splitlines()
    assert [x.split(": ", 1)[1] for x in out] == ["1 queued", "1 failure, 1 success"]


def test_a_rest_round_passes_over_unreached_jobs_and_holds_what_the_matrix_cannot_take(
    tmp_path, monkeypatch, capsys
):  # fmt: skip
    users = "moolakata/auth/users.py"
    first = _job(tmp_path, "1", "auth-1", "server/auth", users, [1] * 4 + [None] * 6)
    unreached = _job(tmp_path, "1", "keys-1", "server/keys", "moolakata/keys/files.py", [None])
    job = json.loads((unreached / "job.json").read_text())
    (unreached / "job.json").write_text(json.dumps({**job, "unreached": True}))
    monkeypatch.setattr(mutate, "MATRIX", 2)
    got, names = mutate.rest_jobs({"auth-1": first, "keys-1": unreached})
    assert [j["name"] for j in got] == ["auth-1.r1-1", "auth-1.r1-2"]
    assert set(names) == {"auth-1.r1-1", "auth-1.r1-2"}
    assert "4 jobs wait for the next round" in capsys.readouterr().err
    # And the test files named are added to those importing the module.
    assert mutate.tests_for([users], ["tests/test_waits.py", "test_waits.py"])[-1] == (
        "tests/test_waits.py"
    )


# --- Test files that fail to collect in the copy --------------------------------------------

UNCOLLECTED = {
    # Collects anywhere.
    "test_fine.py": "def test_fine():\n    assert True\n",
    # Reads, as pytest collects it, a file beside the tests that the copy doesn't lay out.
    "test_beside.py": (
        "from pathlib import Path\n\n"
        "BESIDE = (Path(__file__).parents[1] / 'beside.txt').read_text()\n\n\n"
        "def test_beside():\n    assert BESIDE\n"
    ),
    # Fails to collect anywhere.
    "test_broken.py": "raise RuntimeError('broken everywhere')\n",
}


@pytest.fixture
def tree(copy, tmp_path, monkeypatch):
    """A server of the real code and three tiny test files (`UNCOLLECTED`), made into the copy
    as a run makes it (a stand-in uv), with the tests' own Python as the copy's (mutmut's diffs
    still the stand-in's)."""
    server = tmp_path / "server"
    (server / "tests").mkdir(parents=True)
    (server / "src").symlink_to(Path(mutate.__file__).parents[2])
    (server / "pyproject.toml").write_text('[project]\nname = "x"\n')
    (server / "beside.txt").write_text("here\n")
    for name, text in UNCOLLECTED.items():
        (server / "tests" / name).write_text(text)
    monkeypatch.setattr(mutate, "SERVER", server)
    tool(tmp_path / "bin" / "uv", "")
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    python = sys.executable
    real = f"if sys.argv[1:3] != ['-m', 'moolakata.dev.mutant_diffs']:\n" \
           f"    os.execv({python!r}, [{python!r}, *sys.argv[1:]])\n"  # fmt: skip
    tool(copy / ".venv" / "bin" / "python", f"import os, sys\n{real}{FAKE_PYTHON}")
    return server


def test_a_file_that_fails_to_collect_in_the_copy_alone_is_dropped_and_the_run_goes_on(
    tree, monkeypatch, capsys
):  # fmt: skip
    """A file that fails to collect in the copy is dropped as a failing test is, proven on the
    tree (where it collects), reported with its error and a guessed kind for the unfit list,
    and left as it is: mutmut's stats stop at a collection error, which stopped 43 jobs."""
    import threading

    pause = threading.Event()
    monkeypatch.setattr(mutate, "time", argparse.Namespace(sleep=lambda _s: pause.wait(0.02)))
    got = mutate.main(["run", "moolakata/money.py", "--worker-limit", "-1",
                       "--tests", "tests/test_fine.py", "tests/test_beside.py"])  # fmt: skip
    out = capsys.readouterr().out
    assert got == 0, out
    assert "dropped tests/test_beside.py: it fails to collect in the copy" in out
    assert "FileNotFoundError" in out and "beside.txt" in out
    assert '"tests/test_beside.py": "reads a path the copy doesn\'t lay out"' in out
    assert "laid out in the copy: mutate.BESIDE, ABOVE" in out
    settings = tomllib.loads((mutate.COPY / "pyproject.toml").read_text())["tool"]["mutmut"]
    assert settings["pytest_add_cli_args_test_selection"] == ["tests/test_fine.py"]
    assert "FileNotFoundError" in (mutate.WORK / "dropped.txt").read_text()
    assert (tree / "tests" / "test_beside.py").read_text() == UNCOLLECTED["test_beside.py"]
    by_file, _, _ = mutate.outcomes(mutate.COPY / "mutants" / "src")
    assert by_file["moolakata/money.py"]["killed"] == 1, "mutmut ran, after the drop"
    kept = tree.parent / "kept"
    assert mutate.main(["export", str(kept), "--name", "core-1", "--area", "server/core",
                        "--modules", "moolakata/money.py"]) == 0  # fmt: skip
    assert "dropped tests/test_beside.py" in (kept / "dropped.txt").read_text(), "in the artifact"


def test_a_file_that_fails_to_collect_on_the_tree_too_stops_the_run_before_mutmut(
    tree, capsys
):  # fmt: skip
    got = mutate.main(["run", "moolakata/money.py", "--worker-limit", "-1",
                       "--tests", "tests/test_fine.py", "tests/test_broken.py"])  # fmt: skip
    out = capsys.readouterr().out
    assert got == 1
    assert "tests/test_broken.py fails to collect on the tree too" in out
    assert "broken everywhere" in out
    assert not (mutate.COPY / "mutants" / "src" / "moolakata" / "money.py.meta").exists()
    assert not (mutate.WORK / "dropped.txt").exists()


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        ("FileNotFoundError: [Errno 2] No such file or directory: '/x/web/pins'",
         "reads a path the copy doesn't lay out"),
        ("subprocess.CalledProcessError: Command '['git', 'ls-files']' returned 128",
         "asks git about a path the copy links"),
        ('  File "inspect.py", in getsource\nOSError: could not get source code',
         "reads a module's source, which the copy holds as mutmut's rewrite"),
        ("ModuleNotFoundError: No module named 'moolakata.gone'",
         "imports what the copy doesn't hold"),
        ("RuntimeError: odd", "fails to collect in the copy alone (see its error)"),
    ],
)  # fmt: skip
def test_a_dropped_files_kind_is_guessed_from_its_error(error, kind):
    assert mutate.kind_of(error) == kind


def test_the_unfit_files_are_never_a_runs_tests(monkeypatch):
    monkeypatch.setattr(mutate, "UNFIT", {"tests/test_money.py": "reads its own source"})
    names = [f.name for f in mutate.fast_tests()]
    assert "test_money.py" not in names and "test_mutate.py" in names


# Collects only as mutmut's stats run: in its stats mode, the copy's code ahead of the installed.
IN_STATS_MODE = """import os

import moolakata

assert os.environ["MUTANT_UNDER_TEST"] == "stats"
assert "/mutants/src/moolakata" in moolakata.__file__
"""


def test_the_preflight_collects_every_fast_test_file_in_the_copy_as_the_stats_do(
    tree, capsys
):  # fmt: skip
    """`mutate preflight`: the copy made as a run makes it, and every test file a job may use
    collected in it in mutmut's stats mode, each that fails named with why: one a run drops
    (it collects on the tree), one that fails on the tree too."""
    (tree / "tests" / "test_stats_mode.py").write_text(IN_STATS_MODE)
    (tree / "tests" / "test_browser_slow.py").write_text("raise RuntimeError('never collected')\n")
    assert mutate.main(["preflight"]) == 1
    out = capsys.readouterr().out
    assert "a run drops tests/test_beside.py: it fails to collect in the copy" in out
    assert '"tests/test_beside.py": "reads a path the copy doesn\'t lay out"' in out
    assert "tests/test_broken.py fails to collect on the tree too" in out
    assert "2 of 4 test files fail to collect in the copy" in out
    assert "test_browser_slow" not in out, "a slow file is never a job's"
    assert "test_stats_mode" not in out and "test_fine" not in out
    for name in ("test_beside.py", "test_broken.py"):
        (tree / "tests" / name).unlink()
    assert mutate.main(["preflight"]) == 0
    assert "every one of 2 test files collects in the copy" in capsys.readouterr().out


def test_a_preflight_for_modules_collects_with_their_changes_made(tree, monkeypatch, capsys):
    """Named modules' changes are made in the copy first (mutmut's generation), so the tests
    collect against the code a run of them imports."""
    asked = []

    def made(names, generate=False):
        asked.append(generate)
        mutate.lay_out_mutants([])  # mutmut lays out mutants/ as the plain copy does
        return {}

    monkeypatch.setattr(mutate, "shown", made)
    (tree / "tests" / "test_beside.py").unlink()
    (tree / "tests" / "test_broken.py").unlink()
    assert mutate.main(["preflight", "moolakata/money.py"]) == 0, capsys.readouterr().out
    assert asked == [True]
    settings = tomllib.loads((mutate.COPY / "pyproject.toml").read_text())["tool"]["mutmut"]
    assert settings["only_mutate"] == ["src/moolakata/money.py"]

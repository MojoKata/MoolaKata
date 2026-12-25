"""A CI run's times (REVIEW.md §11.7, S17.10.1): `web/dev.sh ci-times`, a run's jobs against the
budget and its parts' spread, and `web/dev.sh ci-durations`, several runs' tests' times
gathered for the parts' split, with the checks a part runs beside its tests. Run against a fake
`gh` serving a run's jobs and artifacts and a throwaway repository: nothing here reaches GitHub
(R3.5)."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from moolakata import paths
from moolakata.dev import citimes

# gh answering from FAKE_GH: `run list` and `pr view` from files, `api` from a file named by its
# path, `run download` copying a run's artifacts (none kept: gh's words for that, or refused while
# a file `refuse-<run>` holds the reason); each call logged; every call refused while a file
# `refuse` holds the reason.
FAKE_GH = r"""
import os, shutil, sys
from pathlib import Path
state = Path(os.environ["FAKE_GH"])
args = sys.argv[1:]
with open(state / "log", "a") as log:
    log.write(" ".join(args) + "\n")
if (state / "refuse").exists():
    sys.exit((state / "refuse").read_text())
if args[:2] == ["run", "list"]:
    print((state / "runs").read_text(), end="")
elif args[:2] == ["pr", "view"]:
    print((state / f"pr-{args[2]}").read_text(), end="")
elif args[0] == "api":
    print((state / "api" / args[1].replace("/", "_")).read_text(), end="")
elif args[:2] == ["run", "download"]:
    kept = state / "artifacts" / args[2]
    if (state / f"refuse-{args[2]}").exists():
        sys.exit((state / f"refuse-{args[2]}").read_text())
    if not kept.exists():
        sys.exit("no valid artifacts found to download")
    shutil.copytree(kept, args[args.index("-D") + 1], dirs_exist_ok=True)
else:
    sys.exit(f"fake gh: {args}")
"""


class Gh:
    def __init__(self, tmp: Path, monkeypatch):
        self.state = tmp / "gh"
        (self.state / "api").mkdir(parents=True)
        (self.state / "log").write_text("")
        bin_ = tmp / "bin"
        bin_.mkdir()
        (bin_ / "gh").write_text(f"#!{sys.executable}\n{FAKE_GH}")
        (bin_ / "gh").chmod(0o755)
        monkeypatch.setenv("PATH", f"{bin_}:{os.environ['PATH']}")
        monkeypatch.setenv("FAKE_GH", str(self.state))

    def artifact(self, run: str, name: str, file: str, data: dict) -> None:
        at = self.state / "artifacts" / run / name / file
        at.parent.mkdir(parents=True, exist_ok=True)
        at.write_text(json.dumps(data))

    def api(self, path: str, data: dict) -> None:
        (self.state / "api" / path.replace("/", "_")).write_text(json.dumps(data))

    def calls(self) -> list[str]:
        return (self.state / "log").read_text().splitlines()


@pytest.fixture
def gh(tmp_path, monkeypatch) -> Gh:
    return Gh(tmp_path, monkeypatch)


def part(tests: dict, total: float = 0.0, count: int = 0) -> dict:
    return {"tests": tests, "shortTotal": total, "shortCount": count}


def test_ci_durations_averages_mains_last_runs_with_the_checks_beside_the_tests(
    gh, tmp_path, monkeypatch, capsys
):  # fmt: skip
    """By default the last five passing runs on main; a run whose artifacts are gone (30 days)
    is passed over."""
    monkeypatch.setattr(citimes, "DURATIONS", tmp_path / "durations.json")
    (gh.state / "runs").write_text("11\n12\n13\n")
    gh.artifact("11", "durations-tests-1", "tests-1.json", part({"t::a": 3.0}, 1.0, 4))
    gh.artifact("11", "durations-tests-1", "tests-1.checks.json", {"static": 50})
    gh.artifact("11", "durations-browser-1", "browser-1.json", part({"b::x": 9.0}))
    gh.artifact("12", "durations-tests-1", "tests-1.json", part({"t::a": 5.0}, 3.0, 4))
    gh.artifact("12", "durations-tests-9", "tests-9.checks.json", {"connector": 20})
    assert citimes.durations([]) == 0
    assert json.loads(citimes.DURATIONS.read_text()) == {
        "short": 0.5,
        "ahead": {"connector": 20.0, "static": 50.0},
        "tests": {"b::x": 9.0, "t::a": 4.0},
    }
    out = capsys.readouterr().out
    assert "run 13 kept no durations" in out
    assert "2 tests named, from runs 11 12" in out
    assert gh.calls()[0] == (
        f"run list -R {citimes.REPO} --workflow check.yml --branch main --event push "
        "--status success -L 5 --json databaseId -q .[].databaseId"
    )
    assert citimes.durations(["--last", "2"]) == 0
    assert "-L 2" in [c for c in gh.calls() if c.startswith("run list")][-1]


def test_ci_durations_takes_the_runs_named_and_a_pull_requests_and_refuses_none_kept(
    gh, tmp_path, monkeypatch, capsys
):  # fmt: skip
    monkeypatch.setattr(citimes, "DURATIONS", tmp_path / "durations.json")
    gh.artifact("21", "durations-tests-1", "tests-1.json", part({"t::a": 2.0}, 1.0, 2))
    gh.artifact("31", "durations-tests-1", "tests-1.json", part({"t::a": 4.0}, 1.0, 2))
    (gh.state / "pr-7").write_text("abc123\n")
    runs = [{"name": "other", "id": 30}, {"name": "check", "id": 31}]
    gh.api("repos/MojoKata/MoolaKata/actions/runs?head_sha=abc123", {"workflow_runs": runs})
    assert citimes.durations(["21", "--pr", "7"]) == 0
    assert json.loads(citimes.DURATIONS.read_text())["tests"] == {"t::a": 3.0}
    assert not any(c.startswith("run list") for c in gh.calls()), "runs named: not main's"
    with pytest.raises(SystemExit, match="kept no durations"):
        citimes.durations(["99"])


COMMITTED = {"short": 0.3, "ahead": {"static": 40.0}, "tests": {"t::old": 7.0}}


@pytest.fixture
def committed(tmp_path, monkeypatch) -> Path:
    """A committed durations.json of the test's own, the fallback."""
    monkeypatch.setattr(citimes, "DURATIONS", tmp_path / "durations.json")
    citimes.DURATIONS.write_text(json.dumps(COMMITTED))
    return tmp_path / "out" / "durations.json"


def test_ci_hands_its_parts_the_mean_of_mains_last_passing_runs(gh, committed, capsys):
    """S17.10.1: CI's first job, the same averaging as ci-durations over main's last five
    passing runs (a failed run's timed-out tests would skew the mean), a run whose artifacts
    are gone or refused passed over, the log saying which; the file and the log say from which
    runs."""
    (gh.state / "runs").write_text("11\n12\n13\n14\n")
    (gh.state / "refuse-14").write_text("HTTP 403: Resource not accessible by integration\n")
    gh.artifact("14", "durations-tests-1", "tests-1.json", part({"t::a": 90.0}))
    gh.artifact("11", "durations-tests-1", "tests-1.json", part({"t::a": 3.0}, 1.0, 4))
    gh.artifact("11", "durations-tests-1", "tests-1.checks.json", {"static": 50})
    gh.artifact("13", "durations-browser-2", "browser-2.json", part({"t::a": 5.0}, 3.0, 4))
    assert citimes.timings([str(committed)]) == 0
    assert json.loads(committed.read_text()) == {
        "short": 0.5,
        "ahead": {"static": 50.0},
        "tests": {"t::a": 4.0},
        "from": "the mean of main's check runs 11 13",
    }
    assert gh.calls()[0] == (
        f"run list -R {citimes.REPO} --workflow check.yml --branch main --event push "
        "--status success -L 5 --json databaseId -q .[].databaseId"
    )
    out = capsys.readouterr().out
    assert "run 12 kept no durations (they go after 30 days): passed over" in out
    assert ("run 14's durations were refused (HTTP 403: Resource not accessible by "
            "integration): passed over") in out  # fmt: skip
    assert "run 14 kept" not in out
    assert out.endswith("timings: 1 tests named, from the mean of main's check runs 11 13\n")
    assert json.loads(citimes.DURATIONS.read_text()) == COMMITTED, "the fallback left alone"


@pytest.mark.parametrize(
    ("given", "why"),
    [
        ("runs", "as runs 21 22 gave no durations"),
        ("downloads refused", "as runs 21 22 gave no durations"),
        ("no runs", "as main has no passing runs"),
        ("refused", "as main's runs could not be read: CalledProcessError: "),
        ("no gh", "as main's runs could not be read: FileNotFoundError: "),
        ("malformed", "as main's runs could not be read: KeyError: 'tests'"),
    ],
)
def test_ci_hands_its_parts_the_committed_times_when_mains_cant_be_had(
    gh, committed, capsys, monkeypatch, given, why
):  # fmt: skip
    """The split never fails for want of timings (S17.10.1): artifacts expired, no runs yet,
    the API refusing (a fork's token), gh missing, an artifact not what the parts write. The
    committed durations.json goes to every part instead, and the file and log say why."""
    listed = given in ("runs", "downloads refused", "malformed")
    (gh.state / "runs").write_text("21\n22\n" if listed else "")
    if given == "downloads refused":
        for run in ("21", "22"):
            (gh.state / f"refuse-{run}").write_text("HTTP 502: Bad Gateway")
    if given == "refused":
        (gh.state / "refuse").write_text("HTTP 403: Resource not accessible by integration")
    if given == "no gh":
        monkeypatch.setattr(citimes.shutil, "which", lambda _: None)
        monkeypatch.setenv("PATH", "/nonexistent")
    if given == "malformed":
        gh.artifact("21", "durations-tests-1", "tests-1.json", {"took": {}})
    assert citimes.timings([str(committed)]) == 0
    got = json.loads(committed.read_text())
    said = got.pop("from")
    assert got == COMMITTED
    assert said.startswith(f"the committed tests/durations.json, {why}")
    if given == "refused":
        assert said.endswith("(HTTP 403: Resource not accessible by integration)")
    out = capsys.readouterr().out
    assert out.endswith(f"timings: 1 tests named, from {said}\n")
    if given == "downloads refused":
        assert "run 22's durations were refused (HTTP 502: Bad Gateway): passed over" in out
        assert "30 days" not in out


def test_the_timings_command_runs_as_ci_runs_it(tmp_path):
    """As the workflow's first job runs it: the module by itself, with no environment but
    Python's and no gh (the fallback then), writing where it's told."""
    out = tmp_path / "timings" / "durations.json"
    done = subprocess.run(
        [sys.executable, "-m", "moolakata.dev.citimes", "timings", str(out)],
        env={"PATH": "/nonexistent", "PYTHONPATH": str(paths.PACKAGE.parent)},
        capture_output=True, text=True, timeout=60,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    assert "from the committed tests/durations.json, as" in done.stdout
    got = json.loads(out.read_text())
    assert got.pop("from").startswith("the committed tests/durations.json")
    assert got == json.loads(citimes.DURATIONS.read_text())


JOBS = [
    {"name": "server tests 1 of 3 (static server)", "conclusion": "success",
     "started_at": "2026-11-01T10:00:00Z", "completed_at": "2026-11-01T10:07:00Z"},
    {"name": "server tests 2 of 3 (server)", "conclusion": "success",
     "started_at": "2026-11-01T10:00:10Z", "completed_at": "2026-11-01T10:04:00Z"},
    {"name": "server tests 3 of 3 (server connector)", "conclusion": "failure",
     "started_at": "2026-11-01T10:00:05Z", "completed_at": "2026-11-01T10:05:00Z"},
    {"name": "kit", "conclusion": "skipped", "started_at": None, "completed_at": None},
    {"name": "check", "conclusion": None, "started_at": "2026-11-01T10:07:05Z"},
]  # fmt: skip


def test_a_run_past_the_budget_or_uneven_at_its_slowest_says_what_to_split():
    lines, todo = citimes.report(JOBS)
    assert lines[0] == "run: 7m00s from the first job's start to the last one's end"
    assert lines[1] == "     7m00s  server tests 1 of 3 (static server)  ⚠ over budget"
    assert [x.split()[-1] for x in lines[1:]] == ["budget", "connector)", "(server)"]
    assert todo == [
        "server tests 1 of 3 (static server): 7m00s, past the 6m00s budget",
        "server tests: parts from 3m50s to 7m00s, uneven",
    ]
    # Uneven, but its slowest is not the run's slowest: evening it out would save nothing.
    slower = [*JOBS, {"name": "browser tests 1 of 1", "conclusion": "success",
                      "started_at": "2026-11-01T10:00:00Z",
                      "completed_at": "2026-11-01T10:08:00Z"}]  # fmt: skip
    assert not any("uneven" in t for t in citimes.report(slower)[1])
    assert citimes.report([])[0] == ["run: — from the first job's start to the last one's end"]
    assert citimes.clock(None) == "—" and citimes.seconds(None, "x") is None


def test_ci_times_reads_the_run_on_the_branchs_pushed_commit(gh, tmp_path, monkeypatch, capsys):
    """With no run named, the one on the current branch's last pushed commit, found from git in
    a throwaway repository whose branch tracks a local remote."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for who in ("AUTHOR", "COMMITTER"):  # a throwaway repository's own identity
        monkeypatch.setenv(f"GIT_{who}_NAME", "Tester")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "tester@example.invalid")
    (tmp_path / "gitconfig").write_text("[init]\n\tdefaultBranch = main\n")
    remote, repo = tmp_path / "remote.git", tmp_path / "repo"

    def git(*args, cwd=repo):
        return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                              text=True).stdout.strip()  # fmt: skip

    git("init", "-q", "--bare", str(remote), cwd=tmp_path)
    git("init", "-q", str(repo), cwd=tmp_path)
    git("commit", "-q", "--allow-empty", "-m", "one")
    git("remote", "add", "origin", str(remote))
    git("push", "-q", "-u", "origin", "main")
    sha = git("rev-parse", "HEAD")
    monkeypatch.chdir(repo)
    gh.api(f"repos/MojoKata/MoolaKata/actions/runs?head_sha={sha}",
           {"workflow_runs": [{"name": "check", "id": 41}]})  # fmt: skip
    gh.api("repos/MojoKata/MoolaKata/actions/runs/41/jobs?per_page=100", {"jobs": JOBS[1:2]})
    assert citimes.main([]) == 0
    out = capsys.readouterr().out
    assert out.startswith("check run 41\nrun: 3m50s")
    assert out.endswith("within budget: nothing to split\n")
    gh.api("repos/MojoKata/MoolaKata/actions/runs/41/jobs?per_page=100", {"jobs": JOBS})
    assert citimes.main(["41"]) == 0
    assert "to split further:\n  server tests 1 of 3" in capsys.readouterr().out
    gh.api(f"repos/MojoKata/MoolaKata/actions/runs?head_sha={sha}", {"workflow_runs": []})
    with pytest.raises(SystemExit, match=f"no check run for {sha[:7]} yet"):
        citimes.main([])


def test_web_check_writes_the_time_of_the_parts_beside_the_tests(tmp_path):
    """web/check, with MK_DURATIONS naming the tests' times, writes beside them what its static
    checks and the connector's tests took: in a copy of web/check whose uv is a stand-in that
    passes, so no check runs."""
    web = tmp_path / "web"
    (web / "server").mkdir(parents=True)
    (web / "install").mkdir()
    for name in ("check", "uv-path"):
        (web / name).write_text((paths.WEB / name).read_text())
    (web / "install" / "build-requirements.txt").write_text("uv==0.0.0 --hash=sha256:00\n")
    uv = web / ".tools" / "uv-0.0.0" / "bin" / "uv"
    uv.parent.mkdir(parents=True)
    uv.write_text("#!/bin/sh\nexit 0\n")
    uv.chmod(0o755)
    out = tmp_path / "durations" / "tests-1.json"
    env = {**os.environ, "MK_DURATIONS": str(out)}

    def check(*parts_):
        return subprocess.run(["bash", str(web / "check"), *parts_], env=env, capture_output=True,
                              text=True, timeout=60)  # fmt: skip

    done = check("server", "connector")
    assert done.returncode == 0, done.stdout + done.stderr
    assert json.loads(out.with_suffix(".checks.json").read_text()) == {"connector": 0}
    check("static", "server")  # its checks' tools aren't in the copy: they fail, and are timed
    assert set(json.loads(out.with_suffix(".checks.json").read_text())) == {"static"}
    out.with_suffix(".checks.json").unlink()
    assert check("server").returncode == 0
    assert not out.with_suffix(".checks.json").exists(), "nothing beside the tests"
    del env["MK_DURATIONS"]
    assert check("connector").returncode == 0
    assert not out.parent.joinpath("tests-1.checks.json").exists()


def test_the_workflows_parts_say_which_checks_each_runs_beside_its_tests():
    """MK_TEST_AHEAD names, by part, what the server's parts run besides their tests, as the
    matrix runs them: every part makes the same split from it."""
    workflow = yaml.safe_load((paths.ROOT / ".github" / "workflows" / "check.yml").read_text())
    job = workflow["jobs"]["tests"]
    runs = job["strategy"]["matrix"]["include"]
    assert job["env"]["MK_TEST_PART"] == f"${{{{ matrix.part }}}}/{len(runs)}"
    beside = {f"{r['part']}:{p}" for r in runs for p in r["parts"].split() if p != "server"}
    assert set(job["env"]["MK_TEST_AHEAD"].split()) == beside
    assert beside == {"1:static", f"{len(runs)}:connector"}
    assert all("MK_TEST_AHEAD" not in j.get("env", {}) for n, j in workflow["jobs"].items()
               if n != "tests"), "the browser's parts run nothing beside their tests"  # fmt: skip


def test_every_part_of_a_run_splits_by_the_one_file_the_first_job_hands_them():
    """S17.10.1: the timings job writes the times and keeps them as the run's artifact; each of
    the server's parts, their reversed run's and the browser's waits for it, downloads it and
    splits by it (MK_TIMINGS), so all make the same split; the check fails if it does."""
    workflow = yaml.safe_load((paths.ROOT / ".github" / "workflows" / "check.yml").read_text())
    jobs = workflow["jobs"]
    first = jobs["timings"]
    assert first["permissions"] == {"contents": "read", "actions": "read"}
    assert first["timeout-minutes"] <= 5 and "needs" not in first
    run = next(s for s in first["steps"] if "run" in s)
    assert "python3 -m moolakata.dev.citimes timings " in run["run"]
    assert run["env"] == {"GH_TOKEN": "${{ github.token }}"}
    sparse = first["steps"][0]["with"]["sparse-checkout"].split()
    assert "/web/server/src/moolakata/" in sparse and "/web/server/tests/durations.json" in sparse
    kept = next(s for s in first["steps"] if s.get("uses", "").startswith("actions/upload"))
    assert kept["with"]["name"] == "timings" and kept["with"]["if-no-files-found"] == "error"
    for name in ("tests", "reversed", "browser"):
        job = jobs[name]
        # And on the first job's answer whether this tree passed already (S17.10.1).
        assert job["needs"] == ["changes", "timings"], name
        assert job["if"].startswith("needs.changes.outputs.tested != 'true'"), name
        steps = job["steps"]
        at = next(i for i, s in enumerate(steps) if s.get("name", "").startswith("web/check"))
        got = steps[at - 1]
        assert got["uses"].startswith("actions/download-artifact@"), name
        assert got["with"] == {"name": "timings", "path": "${{ runner.temp }}/timings"}
        assert steps[at]["env"]["MK_TIMINGS"] == "${{ runner.temp }}/timings/durations.json"
    assert [n for n, j in jobs.items() if "MK_TIMINGS" in str(j)] == [
        "tests",
        "reversed",
        "browser",
    ]
    assert {"timings", "reversed"} <= set(jobs["check"]["needs"])
    # The reversed run (docs/schema.md §9.7): each part splits as the first run's parts do.
    reversed_ = jobs["reversed"]
    parts = reversed_["strategy"]["matrix"]["part"]
    assert reversed_["env"]["MK_TEST_PART"] == f"${{{{ matrix.part }}}}/{len(parts)}"
    assert parts == list(range(1, len(parts) + 1))

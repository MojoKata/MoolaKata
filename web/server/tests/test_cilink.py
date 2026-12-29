"""The address of a page a pull request's CI run kept (S12.9, S17.3.10.4): `web/dev.sh
mockup-link PR [hand]` and `kit-link PR`, from the head's newest `check` run, or, for a run
passed by the shortcut (S17.10.1), from the run its `changes` job's log names. Run against a
fake `gh` answering from a table: nothing here reaches GitHub (R3.5)."""

import json
import re
import subprocess

import pytest

from moolakata.dev import cilink

SHA = "0123456789abcdef0123456789abcdef01234567"
LOG = "changes\tUNKNOWN STEP\t2026-12-29T02:33:43.8361182Z tree f25e163a: {said}\n"


class Gh:
    """gh answering from `runs`: each run's artifacts as (name, id, expired), and its `changes`
    job (None: none; a string: what its log says once it has finished; ...: still running)."""

    def __init__(self, monkeypatch, head_run="30", **runs):
        self.head_run = head_run
        self.runs = runs
        self.calls: list[tuple[str, ...]] = []
        monkeypatch.setattr(cilink, "gh", self)

    def __call__(self, *args: str) -> str:
        self.calls.append(args)
        if args[:2] == ("pr", "view"):
            return SHA + "\n"
        if args[:2] == ("run", "list"):
            assert args[args.index("--commit") + 1] == SHA
            return f"{self.head_run}\n"
        if args[:2] == ("run", "view"):
            run = args[args.index("--job") + 1].removeprefix("job-")
            return LOG.format(said=self.runs[run]["changes"])
        if args[0] == "api" and args[1] == "--paginate":
            run = args[2].split("/")[5]
            wanted = args[args.index("-q") + 1].split('"')[1]
            return "".join(
                f"{i} {str(expired).lower()}\n"
                for name, i, expired in self.runs[run].get("artifacts", [])
                if name == wanted
            )
        if args[0] == "api" and args[1].endswith("/jobs?per_page=100"):
            run = args[1].split("/")[5]
            changes = self.runs[run].get("changes")
            jobs = [{"name": "tests 1 of 9", "id": "other", "status": "completed"}]
            if changes is not None:
                status = "in_progress" if changes is ... else "completed"
                jobs.append({"name": "changes", "id": f"job-{run}", "status": status})
            return json.dumps({"jobs": jobs})
        raise AssertionError(f"fake gh: {args}")


def full(*names, expired=False):
    return {
        "artifacts": [(n, f"{100 + i}", expired) for i, n in enumerate(names)],
        "changes": "not tested yet",
    }


def test_a_run_that_kept_the_page_is_linked_to(monkeypatch):
    Gh(monkeypatch, **{"30": full("MoolaKata-app.html", "MoolaKata-mock.html", "kit.html")})
    base = "https://github.com/MojoKata/MoolaKata/actions/runs/30/artifacts"
    assert cilink.link("30", "MoolaKata-app.html") == f"{base}/100"
    assert cilink.link("30", "MoolaKata-mock.html") == f"{base}/101"
    assert cilink.link("30", "kit.html") == f"{base}/102"


def test_a_shortcut_run_is_followed_back_to_the_run_that_kept_its_tree(monkeypatch):
    """S17.10.1: a run passed by the shortcut keeps no page; the run whose tree it matched did,
    and a shortcut run before it is followed too."""
    gh = Gh(
        monkeypatch,
        **{
            "30": {"artifacts": [("tested-tree", "9", False)],
                   "changes": "passed in run 20; the parts are skipped"},
            "20": {"changes": "passed in run 10; the parts are skipped"},
            "10": full("MoolaKata-mock.html"),
        },
    )  # fmt: skip
    said = []
    url = cilink.link("30", "MoolaKata-mock.html", say=said.append)
    assert url == "https://github.com/MojoKata/MoolaKata/actions/runs/10/artifacts/100"
    assert said == [
        "run 30 passed by the shortcut: its tree passed in run 20",
        "run 20 passed by the shortcut: its tree passed in run 10",
    ]
    assert ("run", "view", "-R", cilink.REPO, "--job", "job-30", "--log") in gh.calls


@pytest.mark.parametrize(
    ("runs", "says"),
    [
        ({"30": {"changes": ...}}, "run 30 kept no kit.html (yet)"),  # its first job runs
        ({"30": {}}, "run 30 kept no kit.html (yet)"),  # no `changes` job at all
        ({"30": full("MoolaKata-app.html")}, "run 30 kept no kit.html (yet)"),  # kit unchanged
        (
            {"30": {"changes": "passed in run 20; the parts are skipped"}, "20": full()},
            "run 20 (the run that run 30 passed by) kept no kit.html (yet)",
        ),
        ({"30": full("kit.html", expired=True)}, "run 30's kit.html has expired"),
        (
            {"30": {"changes": "passed in run 30; the parts are skipped"}},
            "run 30's shortcut loops back to run 30",
        ),
    ],
)
def test_no_page_to_link_to_says_why(monkeypatch, runs, says):
    Gh(monkeypatch, **runs)
    with pytest.raises(cilink.Missing, match=f"^{re.escape(says)}"):
        cilink.link("30", "kit.html")


def test_a_chain_of_shortcuts_longer_than_any_stack_s_is_given_up(monkeypatch):
    said = "passed in run {}; the parts are skipped"
    Gh(monkeypatch, **{str(n): {"changes": said.format(n - 1)} for n in range(1, 31)})
    with pytest.raises(cilink.Missing, match=r"^run 30's shortcut leads back past 10 runs, to "):
        cilink.link("30", "kit.html")


def test_the_head_s_newest_check_run_is_read(monkeypatch):
    gh = Gh(monkeypatch, head_run="77")
    assert cilink.head_run(1041) == "77"
    assert gh.calls[0][:3] == ("pr", "view", "1041")
    assert gh.calls[1][6:8] == ("--workflow", "check")
    gh.head_run = ""
    with pytest.raises(cilink.Missing, match=r"^no check run of 0123456789ab \(yet\)$"):
        cilink.head_run(1041)


@pytest.mark.parametrize(
    ("argv", "file"),
    [
        (["mockup-link", "12"], "MoolaKata-app.html"),
        (["mockup-link", "12", "hand"], "MoolaKata-mock.html"),
        (["kit-link", "12"], "kit.html"),
    ],
)
def test_the_command_prints_the_address_and_what_it_followed(monkeypatch, capsys, argv, file):
    Gh(
        monkeypatch,
        **{"30": {"changes": "passed in run 10; the parts are skipped"}, "10": full(file)},
    )
    assert cilink.main(argv) == 0
    out, err = capsys.readouterr()
    assert out == "https://github.com/MojoKata/MoolaKata/actions/runs/10/artifacts/100\n"
    assert err == "run 30 passed by the shortcut: its tree passed in run 10\n"


@pytest.mark.parametrize(
    "argv", [[], ["mockup-link"], ["mockup-link", "x"], ["mockup-link", "1", "app"],
             ["kit-link", "1", "hand"], ["other", "1"], ["mockup-link", "1", "hand", "more"]],
)  # fmt: skip
def test_a_command_not_as_its_usage_says_is_refused(monkeypatch, capsys, argv):
    gh = Gh(monkeypatch)
    assert cilink.main(argv) == 2
    assert capsys.readouterr().err.startswith("usage: web/dev.sh mockup-link PR [hand]")
    assert gh.calls == []


def test_no_page_and_a_gh_refusal_fail_the_command_saying_why(monkeypatch, capsys):
    Gh(monkeypatch, **{"30": full()})
    assert cilink.main(["mockup-link", "12"]) == 1
    assert capsys.readouterr().err == "run 30 kept no MoolaKata-app.html (yet)\n"

    def refused(*args):
        raise subprocess.CalledProcessError(1, ["gh", *args], stderr="HTTP 404: Not Found\n")

    monkeypatch.setattr(cilink, "gh", refused)
    assert cilink.main(["mockup-link", "12"]) == 1
    assert capsys.readouterr().err == "gh pr view failed: HTTP 404: Not Found\n"


def test_gh_runs_the_command_it_is_given(monkeypatch, tmp_path):
    fake = tmp_path / "gh"
    fake.write_text('#!/bin/sh\necho "asked: $*"\n')
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}")
    assert cilink.gh("run", "list") == "asked: run list\n"

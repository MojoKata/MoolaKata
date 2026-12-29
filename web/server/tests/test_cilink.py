"""The address of a page a pull request's CI run kept (S12.9, S17.3.10.4): `web/dev.sh
mockup-link PR [hand]` and `kit-link PR`, from the head's newest `check` run, or, for a run
passed by the shortcut (S17.10.1), from the run its `tested-tree` names in its `run` file,
through a chain of them. Run against a fake `gh` answering from a table: nothing here reaches
GitHub (R3.5)."""

import re
import subprocess
from pathlib import Path

import pytest

from moolakata.dev import cilink

SHA = "0123456789abcdef0123456789abcdef01234567"


class Gh:
    """gh answering from `runs`: each run's artifacts as (name, id, expired), and its
    `tested-tree` as its files (absent or None: it kept none; a string: a download refused,
    with gh's words)."""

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
        if args[:2] == ("run", "download"):
            assert args[args.index("-n") + 1] == "tested-tree"
            files = self.runs[args[2]].get("tested")
            if not isinstance(files, dict):
                said = files or "no valid artifacts found to download"
                raise subprocess.CalledProcessError(1, ["gh", *args], stderr=said + "\n")
            into = Path(args[args.index("-D") + 1])
            for name, text in files.items():
                (into / name).write_text(text + "\n")
            return ""
        if args[0] == "api" and args[1] == "--paginate":
            run = args[2].split("/")[5]
            wanted = args[args.index("-q") + 1].split('"')[1]
            return "".join(
                f"{i} {str(expired).lower()}\n"
                for name, i, expired in self.runs[run].get("artifacts", [])
                if name == wanted
            )
        raise AssertionError(f"fake gh: {args}")


def full(*names, expired=False):
    """A run of its own parts: the pages it kept, and its tree alone."""
    return {
        "artifacts": [(n, f"{100 + i}", expired) for i, n in enumerate(names)],
        "tested": {"tree": "tree1"},
    }


def shortcut(source: str):
    """A run passed by the shortcut: no page, and the run whose tree it matched."""
    return {"artifacts": [("tested-tree", "9", False)], "tested": {"tree": "tree1", "run": source}}


def test_a_run_that_kept_the_page_is_linked_to(monkeypatch):
    gh = Gh(monkeypatch, **{"30": full("MoolaKata-app.html", "MoolaKata-mock.html", "kit.html")})
    base = "https://github.com/MojoKata/MoolaKata/actions/runs/30/artifacts"
    assert cilink.link("30", "MoolaKata-app.html") == f"{base}/100"
    assert cilink.link("30", "MoolaKata-mock.html") == f"{base}/101"
    assert cilink.link("30", "kit.html") == f"{base}/102"
    assert not [c for c in gh.calls if c[:2] == ("run", "download")]


def test_a_shortcut_run_is_followed_back_to_the_run_that_kept_its_tree(monkeypatch):
    """S17.10.1: a run passed by the shortcut keeps no page; the run whose tree it matched did,
    and a shortcut run before it is followed too."""
    gh = Gh(monkeypatch, **{"30": shortcut("20"), "20": shortcut("10"),
                            "10": full("MoolaKata-mock.html")})  # fmt: skip
    said = []
    url = cilink.link("30", "MoolaKata-mock.html", say=said.append)
    assert url == "https://github.com/MojoKata/MoolaKata/actions/runs/10/artifacts/100"
    assert said == [
        "run 30 passed by the shortcut: its tree passed in run 20",
        "run 20 passed by the shortcut: its tree passed in run 10",
    ]
    downloads = [c for c in gh.calls if c[:2] == ("run", "download")]
    assert [c[:6] for c in downloads] == [
        ("run", "download", r, "-R", cilink.REPO, "-n") for r in ("30", "20")
    ]


OLD = (
    "kept no kit.html, and its tested-tree names no run it passed by: it ran its own parts, or "
    "passed by the shortcut before such runs named theirs"
)


@pytest.mark.parametrize(
    ("runs", "says"),
    [
        ({"30": {}}, "run 30 kept no kit.html (yet)"),  # not passed yet, or failed
        ({"30": full("MoolaKata-app.html")}, f"run 30 {OLD}"),  # the kit unchanged
        ({"30": {"tested": {"tree": "tree1"}}}, f"run 30 {OLD}"),  # a shortcut run from before
        ({"30": {"tested": {"tree": "tree1", "run": ""}}}, f"run 30 {OLD}"),
        ({"30": shortcut("20"), "20": {}}, "run 20 (the run that run 30 passed by) kept no "),
        ({"30": shortcut("20"), "20": full()}, f"run 20 (the run that run 30 passed by) {OLD}"),
        ({"30": full("kit.html", expired=True)}, "run 30's kit.html has expired"),
        ({"30": shortcut("30")}, "run 30's shortcut loops back to run 30"),
        ({"30": shortcut("20"), "20": shortcut("30")}, "run 20's shortcut loops back to run 30"),
    ],
)
def test_no_page_to_link_to_says_why(monkeypatch, runs, says):
    Gh(monkeypatch, **runs)
    with pytest.raises(cilink.Missing, match=f"^{re.escape(says)}"):
        cilink.link("30", "kit.html")


def test_a_chain_of_shortcuts_longer_than_any_stack_s_is_given_up(monkeypatch):
    Gh(monkeypatch, **{str(n): shortcut(str(n - 1)) for n in range(1, 31)})
    with pytest.raises(cilink.Missing, match=r"^run 30's shortcut leads back past 10 runs, to "):
        cilink.link("30", "kit.html")


def test_a_refused_download_of_the_tree_is_no_missing_page(monkeypatch):
    """A token that cannot read the artifact is gh's failure, said as it is, never 'kept no'."""
    Gh(monkeypatch, **{"30": {"tested": "HTTP 403: Resource not accessible by integration"}})
    with pytest.raises(subprocess.CalledProcessError) as e:
        cilink.link("30", "kit.html")
    assert "HTTP 403" in e.value.stderr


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
    Gh(monkeypatch, **{"30": shortcut("10"), "10": full(file)})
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
    Gh(monkeypatch, **{"30": {}})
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

"""The base image's digest (requirements S17.8.5, moolakata.dev.base): `base-update` moves it
in every Dockerfile, records the move in web/audit.json and writes it into the register's row;
`check` fails when the row and the record disagree, and warns on an old move. Run on copies,
against a fake Docker Hub and a fake `docker`: nothing here reaches the network (R3.5)."""

import datetime as dt
import io
import json
import os
import stat
import sys

import pytest

from moolakata.dev import audit, base

IMAGE = "python:3.14-slim-bookworm"
OLD, NEW = "sha256:" + "a" * 64, "sha256:" + "b" * 64
ROW = (
    "| {image} | by digest in the Dockerfile | the image's base | security updates arrive only "
    "when the digest moves, by `web/dev.sh base-update` (S17.8.5). Last moved: {moved}, from "
    "3.12 to 3.14 (Docker Hub's build of 2026-10-06) |"
)
CONNECTOR = (
    "| {image} | by digest in `connector/Dockerfile` | the image's base | the same digest as "
    "the server's; moved with it (S17.8.5) | as the server's | with the server's |"
)
COURIER = CONNECTOR.replace("connector/", "courier/")
REGISTER = (
    "# Register\n\n| a | b |\n|---|---|\n" + ROW + "\n\n## The connector\n\n" + CONNECTOR + "\n"
    "\n## Courier\n\n" + COURIER + "\n"
)
# docker printing each image's packages as dpkg-query -W does, by the digest it was given.
# docker printing each image's packages as dpkg-query -W does, or its Python's version as
# python -c does, by the digest it was given.
FAKE_DOCKER = r"""
import os, sys
entry = sys.argv[sys.argv.index("--entrypoint") + 1]
ref = sys.argv[sys.argv.index(entry) + 1]
open(os.environ["FAKE_LOG"], "a").write(" ".join(sys.argv[1:]) + "\n")
age = "OLD" if ref.endswith(os.environ["OLD"]) else "NEW"
if entry == "python":
    assert sys.argv[-2:] == ["-c", "import platform; print(platform.python_version())"]
    print(os.environ["FAKE_PY_" + age])
else:
    print(os.environ["FAKE_" + age], end="")
"""
BEFORE = "bash 5.2.15\nlibssl3 3.0.15-1\nzlib1g 1:1.2.13\ntzdata 2024a\ngone 1\n"
AFTER = "bash 5.2.15\nlibssl3 3.0.17-1\nzlib1g 1:1.2.13\ntzdata 2025b\nnew 2\n"


class Hub:
    """Docker Hub's tag endpoint: the digest it answers, and the addresses asked."""

    def __init__(self, digest: str, built: str | None = "2026-11-20T08:00:00.0Z"):
        self.digest, self.built, self.asked = digest, built, []

    def __call__(self, url, timeout):
        self.asked.append((url, timeout))
        body = {"digest": self.digest}
        if self.built is not None:
            body["last_updated"] = self.built
        return io.BytesIO(json.dumps(body).encode())


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """The three Dockerfiles, web/audit.json and the register, copied to a throwaway tree."""
    files = [tmp_path / name / "Dockerfile" for name in ("install", "connector", "courier")]
    for f in files:
        f.parent.mkdir()
        f.write_text(f"FROM scratch\nARG PYTHON={IMAGE}@{OLD}\nRUN true\n")
    rec = {
        "auditedAt": "2026-11-13",
        "base": {"image": IMAGE, "digest": OLD, "movedAt": "2026-10-15"},
    }
    (tmp_path / "audit.json").write_text(json.dumps(rec))
    (tmp_path / "dependencies.md").write_text(REGISTER.format(image=IMAGE, moved="2026-10-15"))
    monkeypatch.setattr(base.paths, "ROOT", tmp_path)
    monkeypatch.setattr(base, "DOCKERFILES", tuple(files))
    monkeypatch.setattr(base, "REGISTER", tmp_path / "dependencies.md")
    monkeypatch.setattr(base, "AUDIT", tmp_path / "audit.json")
    monkeypatch.setattr(audit, "AUDIT", tmp_path / "audit.json")
    return tmp_path


@pytest.fixture
def docker(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    exe = bin_dir / "docker"
    exe.write_text(f"#!{sys.executable}\n{FAKE_DOCKER}")
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    log = tmp_path / "docker.log"
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    for k, v in {
        "FAKE_LOG": log,
        "FAKE_OLD": BEFORE,
        "FAKE_NEW": AFTER,
        "FAKE_PY_OLD": "3.14.0",
        "FAKE_PY_NEW": "3.14.2",
        "OLD": OLD,
    }.items():
        monkeypatch.setenv(k, str(v))
    return log


def _today() -> str:
    return dt.date.today().isoformat()


def _row(repo) -> str:
    return next(
        line for line in (repo / "dependencies.md").read_text().splitlines() if "Last moved" in line
    )


def test_a_move_writes_every_dockerfile_the_record_and_the_register(
    repo, docker, monkeypatch, capsys
):
    hub = Hub(NEW)
    monkeypatch.setattr(base.urllib.request, "urlopen", hub)
    assert base.main(["base", "update", "--packages"]) == 0
    assert hub.asked == [
        ("https://hub.docker.com/v2/repositories/library/python/tags/3.14-slim-bookworm", 30)
    ]
    for f in base.DOCKERFILES:
        assert f"ARG PYTHON={IMAGE}@{NEW}\n" in f.read_text()
    rec = json.loads((repo / "audit.json").read_text())
    assert rec["base"] == {"image": IMAGE, "digest": NEW, "movedAt": _today()}
    assert rec["auditedAt"] == "2026-11-13"  # the rest of the record is kept
    assert _row(repo).endswith(
        f"Last moved: {_today()}, Python 3.14.0 → 3.14.2, picked up 4 Debian packages, among "
        "them libssl3 3.0.15-1 → 3.0.17-1 (Docker Hub's build of 2026-11-20) |"
    )
    assert _row(repo).startswith(f"| {IMAGE} | by digest in the Dockerfile | the image's base |")
    out = capsys.readouterr().out
    assert "  Python: 3.14.0 → 3.14.2\n" in out
    assert "  libssl3: 3.0.15-1 → 3.0.17-1\n" in out
    assert "  gone: 1 → —\n" in out and "  new: — → 2\n" in out
    assert "bash" not in out and "zlib1g" not in out
    runs = [line.split()[3:5] for line in docker.read_text().splitlines()]
    assert runs == [
        ["python", f"{IMAGE}@{OLD}"],
        ["python", f"{IMAGE}@{NEW}"],
        ["dpkg-query", f"{IMAGE}@{OLD}"],
        ["dpkg-query", f"{IMAGE}@{NEW}"],
    ]
    # What it wrote is what check reads as agreeing.
    assert base.main(["base", "check"]) == 0


def test_a_move_without_packages_says_they_weren_t_compared(repo, monkeypatch):
    monkeypatch.setattr(base.urllib.request, "urlopen", Hub(NEW, built=None))
    assert base.main(["base", "update"]) == 0
    assert _row(repo).endswith(f"Last moved: {_today()}, the packages not compared |")


def test_a_digest_already_current_and_recorded_changes_nothing(repo, monkeypatch, capsys):
    before = {p: p.read_text() for p in repo.rglob("*") if p.is_file()}
    monkeypatch.setattr(base.urllib.request, "urlopen", Hub(OLD))
    assert base.main(["base", "update", "--packages"]) == 0
    assert {p: p.read_text() for p in repo.rglob("*") if p.is_file()} == before
    assert "at the current digest already" in capsys.readouterr().out


def test_a_current_digest_not_yet_recorded_is_recorded(repo, monkeypatch):
    (repo / "audit.json").write_text("{}")
    monkeypatch.setattr(base.urllib.request, "urlopen", Hub(OLD))
    assert base.main(["base", "update"]) == 0
    assert json.loads((repo / "audit.json").read_text())["base"]["movedAt"] == _today()
    assert _row(repo).endswith(
        f"Last moved: {_today()}, already the current digest (Docker Hub's build of 2026-11-20) |"
    )


def test_a_new_tag_is_named_in_every_row_with_where_it_came_from(repo, monkeypatch):
    (repo / "dependencies.md").write_text(
        REGISTER.format(image="python:3.12-slim-bookworm", moved="2026-10-15")
    )
    monkeypatch.setattr(base.urllib.request, "urlopen", Hub(NEW))
    assert base.main(["base", "update"]) == 0
    text = (repo / "dependencies.md").read_text()
    assert "| python:3.12" not in text
    assert f"| {IMAGE} | by digest in `connector/Dockerfile` |" in text
    assert f"| {IMAGE} | by digest in `courier/Dockerfile` |" in text
    assert f"Last moved: {_today()}, from 3.12-slim-bookworm to 3.14-slim-bookworm, the " in text


@pytest.mark.parametrize(
    ("hub", "code", "said"),
    [
        (Hub(OLD), 0, f"ok    {IMAGE} is at Docker Hub's current digest ({OLD[:19]}…)"),
        (Hub(NEW), 1, f"FAIL  {IMAGE} moved: pinned {OLD[:19]}…, current {NEW[:19]}…, Docker "
                      "Hub's build of 2026-11-20 (merge the weekly base image pull request, or "
                      "web/dev.sh base-update --packages)"),
    ],
    ids=["current", "moved"],
)  # fmt: skip
def test_current_says_whether_the_tag_moved_and_changes_nothing(repo, monkeypatch, capsys, hub,
                                                               code, said):  # fmt: skip
    """`web/dev.sh base-update check`: the weekly workflow's question (S17.8.5), and prepare's."""
    before = {p: p.read_text() for p in repo.rglob("*") if p.is_file()}
    monkeypatch.setattr(base.urllib.request, "urlopen", hub)
    assert base.main(["base", "current"]) == code
    assert capsys.readouterr().out.strip() == said
    assert {p: p.read_text() for p in repo.rglob("*") if p.is_file()} == before


def test_current_fails_apart_when_docker_hub_does_not_answer(repo, monkeypatch, capsys):
    def down(url, timeout):
        raise OSError("Temporary failure in name resolution")

    monkeypatch.setattr(base.urllib.request, "urlopen", down)
    assert base.main(["base", "current"]) == 2, "not a move: the workflow's run fails"
    out = capsys.readouterr().out
    assert out.startswith(f"FAIL  {IMAGE}: Docker Hub did not say its current digest (")


def test_the_dockerfiles_are_the_listed_images():
    """The base moves in every image's Dockerfile: the one list's (web/install/images.json)."""
    from moolakata.dev.release import images

    assert tuple(i.dockerfile_path for i in images.load().images) == base.DOCKERFILES


def test_a_register_without_the_row_stops_the_move(repo, monkeypatch):
    (repo / "dependencies.md").write_text("# Register\n")
    monkeypatch.setattr(base.urllib.request, "urlopen", Hub(NEW))
    with pytest.raises(SystemExit, match="no base image row"):
        base.main(["base", "update"])


@pytest.mark.parametrize(
    ("moved", "warns"), [(0, False), (base.WARN_DAYS, False), (base.WARN_DAYS + 1, True)]
)
def test_check_warns_without_failing_on_an_old_move(repo, moved, warns, capsys):
    day = (dt.date.today() - dt.timedelta(days=moved)).isoformat()
    rec = {"base": {"image": IMAGE, "digest": OLD, "movedAt": day}}
    (repo / "audit.json").write_text(json.dumps(rec))
    (repo / "dependencies.md").write_text(REGISTER.format(image=IMAGE, moved=day))
    assert base.main(["base"]) == 0
    out = capsys.readouterr().out
    assert ("warning:" in out) == warns
    assert f"{moved} days ago" in out


@pytest.mark.parametrize(
    "rec",
    [{}, {"base": {"digest": NEW, "movedAt": "2026-10-15"}}, {"base": {"digest": OLD}}],
)
def test_check_warns_when_the_pinned_digest_isn_t_recorded(repo, rec, capsys):
    (repo / "audit.json").write_text(json.dumps(rec))
    assert base.main(["base", "check"]) == 0
    assert "is not recorded in web/audit.json" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("register", "problems"),
    [
        (
            REGISTER.format(image=IMAGE, moved="2026-10-14"),
            ["the row says last moved 2026-10-14, web/audit.json 2026-10-15"],
        ),
        (
            ROW.format(image=IMAGE, moved="2026-10-15")
            + "\n"
            + CONNECTOR.format(image="python:3.12-slim-bookworm"),
            [f"a row names python:3.12-slim-bookworm, not {IMAGE}"],
        ),
        (
            REGISTER.format(image="python:3.12-slim-bookworm", moved="2026-10-14"),
            [
                f"a row names python:3.12-slim-bookworm, not {IMAGE}",
                f"a row names python:3.12-slim-bookworm, not {IMAGE}",
                f"a row names python:3.12-slim-bookworm, not {IMAGE}",
                "the row says last moved 2026-10-14, web/audit.json 2026-10-15",
            ],
        ),
        ("# Register\n", ["no base image row with `Last moved:`"]),
    ],
)
def test_check_fails_when_the_register_and_the_record_disagree(repo, register, problems, capsys):
    (repo / "dependencies.md").write_text(register)
    assert base.main(["base", "check"]) == 1
    err = capsys.readouterr().err
    assert err == "dependencies.md disagrees with web/audit.json:\n" + "".join(
        f"  {p}\n" for p in problems
    )


def test_the_repository_s_register_agrees_with_its_record():
    """What web/check runs, on the files as committed."""
    image, _ = base.pinned()
    moved = (audit.record().get("base") or {}).get("movedAt")
    assert base.register_problems(base.REGISTER.read_text(), image, moved) == []


def test_the_dockerfiles_pin_one_image_by_digest():
    pins = {base.ARG.search(f.read_text()).group(0) for f in base.DOCKERFILES}
    assert len(pins) == 1


def test_a_dockerfile_without_the_pin_stops(repo):
    base.DOCKERFILES[0].write_text("FROM scratch\n")
    with pytest.raises(SystemExit, match="no pinned base image"):
        base.main(["base", "check"])


@pytest.mark.parametrize(
    ("moves", "said"),
    [
        (None, "the packages not compared"),
        ({}, "no Debian package changed"),
        ({"bash": ("1", "2")}, "picked up 1 Debian package"),
        (
            {
                n: ("1", "2")
                for n in (
                    "openssl",
                    "libssl3",
                    "zlib1g",
                    "libjpeg62-turbo",
                    "libexpat1",
                    "libsqlite3-0",
                    "tzdata",
                )
            },
            "picked up 7 Debian packages, among them openssl 1 → 2, libssl3 1 → 2, zlib1g 1 → 2, "
            "libjpeg62-turbo 1 → 2, libexpat1 1 → 2, libsqlite3-0 1 → 2",
        ),
    ],
)
def test_what_a_move_picked_up_names_the_packages_s17_8_5_names(moves, said):
    assert base.picked_up(moves) == said


@pytest.mark.parametrize(
    ("python", "moves", "said"),
    [
        (("3.14.0", "3.14.2"), {}, "Python 3.14.0 → 3.14.2, no Debian package changed"),
        (("3.14.2", "3.14.2"), {"bash": ("1", "2")}, "Python 3.14.2, picked up 1 Debian package"),
        (("3.14.2", "3.14.2"), None, "the packages not compared"),
    ],
)
def test_what_a_move_picked_up_starts_with_python_s_version_to_the_patch(python, moves, said):
    assert base.picked_up(moves, python) == said

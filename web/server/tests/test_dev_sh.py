"""web/dev.sh's downloads (S17.6): Playwright's headless Chromium is fetched by dev.sh itself,
checked against web/pins' SHA-256 before anything unpacks it, and put where Playwright looks.
Each download setup makes is tried again after a refusal, a dropped connection or a body of
another hash, and fails naming its address and what went wrong after the last try. Run against
a fake `curl` serving a small archive: nothing here reaches the network (R3.5)."""

import hashlib
import json
import os
import stat
import subprocess
import sys
import zipfile
from pathlib import Path

import playwright
import pytest

from moolakata import paths

PINS = dict(
    line.split("=", 1)
    for line in (paths.WEB / "pins").read_text().splitlines()
    if line and not line.startswith("#")
)
SHELL = "chrome-headless-shell-linux64/chrome-headless-shell"
ABOUT = "chrome-headless-shell-linux64/ABOUT"

# curl writing the test's archive where -o says, and logging the address it was asked for. The
# plan's first line says what this call does instead, if anything: `exit N` (a refusal is 22),
# `drop` (part of the body, then exit 56) or `bad` (a whole body of another hash).
FAKE_CURL = r"""
import os, shutil, sys
from pathlib import Path
args = sys.argv[1:]
out = args[args.index("-o") + 1]
open(os.environ["FAKE_LOG"], "a").write("curl " + args[-1] + "\n")
plan = Path(os.environ["FAKE_PLAN"])
step, *rest = plan.read_text().splitlines() or ["ok"]
plan.write_text("".join(line + "\n" for line in rest))
body = Path(os.environ["FAKE_ZIP"]).read_bytes()
if step.startswith("exit "):
    sys.exit(int(step[5:]))
if step == "drop":
    Path(out).write_bytes(body[: len(body) // 2])
    sys.exit(56)
Path(out).write_bytes(b"not the archive" if step == "bad" else body)
"""
# sleep logging how long it was asked to pause, at once.
FAKE_SLEEP = r"""
import os, sys
open(os.environ["FAKE_LOG"], "a").write("sleep " + sys.argv[1] + "\n")
"""
BAD_SHA = hashlib.sha256(b"not the archive").hexdigest()


def test_the_pins_name_the_chromium_playwright_runs():
    """The revision and version in web/pins are the ones the playwright in uv.lock runs, so
    a playwright that moved without its pins fails here as well as at setup."""
    browsers = Path(playwright.__file__).parent / "driver" / "package" / "browsers.json"
    (shell,) = [
        b for b in json.loads(browsers.read_text())["browsers"]
        if b["name"] == "chromium-headless-shell"
    ]  # fmt: skip
    assert PINS["PLAYWRIGHT_CHROMIUM_REVISION"] == shell["revision"]
    assert PINS["PLAYWRIGHT_CHROMIUM_VERSION"] == shell["browserVersion"]
    assert len(PINS["PLAYWRIGHT_CHROMIUM_SHA256_x86_64"]) == 64


def test_the_pinned_image_is_the_playwright_uv_lock_runs_by_digest():
    """kit-engines' Firefox and WebKit come from Playwright's image for this playwright, named
    by its digest, so an image moved under its tag is never run."""
    from importlib.metadata import version

    name, _, digest = PINS["PLAYWRIGHT_IMAGE"].partition("@sha256:")
    assert name == f"mcr.microsoft.com/playwright:v{version('playwright')}-noble"
    assert len(digest) == 64 and int(digest, 16) >= 0


class Setup:
    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.bin = tmp / "bin"
        self.bin.mkdir()
        self.log = tmp / "log"
        self.log.write_text("")
        self.browsers = tmp / "browsers"
        self.zip = tmp / "headless-shell.zip"
        with zipfile.ZipFile(self.zip, "w") as z:
            for name, mode, text in ((SHELL, 0o755, "#!/bin/sh\n"), (ABOUT, 0o644, "x")):
                info = zipfile.ZipInfo(name)
                info.external_attr = (stat.S_IFREG | mode) << 16
                z.writestr(info, text)
        self.sha = hashlib.sha256(self.zip.read_bytes()).hexdigest()
        self.plan = tmp / "plan"
        self.plan.write_text("")
        self.tool("curl", FAKE_CURL)
        self.tool("sleep", FAKE_SLEEP)

    def tool(self, name: str, source: str):
        (self.bin / name).write_text(f"#!{sys.executable}\n{source}")
        (self.bin / name).chmod(0o755)

    @property
    def dir(self) -> Path:
        return self.browsers / f"chromium_headless_shell-{PINS['PLAYWRIGHT_CHROMIUM_REVISION']}"

    def run(self, sha: str | None = None, **pins: str) -> subprocess.CompletedProcess:
        pins = {"PLAYWRIGHT_CHROMIUM_SHA256_x86_64": sha or self.sha, **pins}
        return self.call("setup_playwright", **pins)

    def call(self, command: str, *plan: str, **variables: str) -> subprocess.CompletedProcess:
        """`command` in a shell that sourced dev.sh, the fakes first on its PATH, with
        `variables` set after the sourcing and the fake curl's calls following `plan`."""
        self.plan.write_text("".join(f"{step}\n" for step in plan))
        script = "".join(f"{k}={v}; " for k, v in variables.items()) + command
        return subprocess.run(
            ["bash", "-c", f'source "$1"; PATH="$2:$PATH"; {script}', "-",
             str(paths.WEB / "dev.sh"), str(self.bin)],
            capture_output=True, text=True, timeout=60,
            env={**os.environ, "PLAYWRIGHT_BROWSERS_PATH": str(self.browsers),
                 "FAKE_LOG": str(self.log), "FAKE_ZIP": str(self.zip),
                 "FAKE_PLAN": str(self.plan)},
        )  # fmt: skip

    def fetched(self) -> list[str]:
        return [line for line in self.log.read_text().splitlines() if line.startswith("curl ")]

    def paused(self) -> list[str]:
        return [line[6:] for line in self.log.read_text().splitlines() if line.startswith("sleep ")]


@pytest.fixture
def setup(tmp_path) -> Setup:
    return Setup(tmp_path)


def test_an_archive_of_the_pinned_hash_is_unpacked_where_playwright_looks(setup):
    done = setup.run()
    assert done.returncode == 0, done.stderr
    version = PINS["PLAYWRIGHT_CHROMIUM_VERSION"]
    assert setup.fetched() == [
        f"curl https://cdn.playwright.dev/builds/cft/{version}/linux64/chrome-headless-shell-linux64.zip"
    ]
    assert (setup.dir / SHELL).stat().st_mode & 0o777 == 0o755, "the browser can run"
    assert (setup.dir / ABOUT).stat().st_mode & 0o777 == 0o644
    assert (setup.dir / "SHA256").read_text() == f"{setup.sha}\n"
    assert (setup.dir / "INSTALLATION_COMPLETE").exists()
    assert sorted(p.name for p in setup.browsers.iterdir()) == [setup.dir.name]
    assert not list(setup.dir.glob("*.zip"))
    assert setup.run().returncode == 0
    assert len(setup.fetched()) == 1, "a checked copy isn't fetched again"


def test_an_archive_of_another_hash_is_refused_and_nothing_unpacked(setup):
    """A substituted build fails before it is unpacked; a copy already there stays."""
    setup.dir.mkdir(parents=True)
    (setup.dir / "SHA256").write_text("0" * 64 + "\n")
    done = setup.run(sha="1" * 64)
    assert done.returncode == 1
    assert f"its SHA-256 is {setup.sha}, not the pinned {'1' * 64} (deleted)" in done.stderr
    assert "the headless Chromium: nothing unpacked" in done.stderr
    assert len(setup.fetched()) == 4, "fetched again each try, never kept"
    assert sorted(p.name for p in setup.dir.iterdir()) == ["SHA256"]
    assert sorted(p.name for p in setup.browsers.iterdir()) == [setup.dir.name]


def test_a_copy_that_didn_t_come_from_here_is_replaced(setup):
    """An earlier `playwright install` left a folder with no checked hash: fetched and checked."""
    (setup.dir / "chrome-headless-shell-linux64").mkdir(parents=True)
    (setup.dir / "INSTALLATION_COMPLETE").touch()
    (setup.dir / "chrome-headless-shell-linux64" / "planted").write_text("x")
    assert setup.run().returncode == 0
    assert not (setup.dir / "chrome-headless-shell-linux64" / "planted").exists()
    assert (setup.dir / SHELL).exists() and len(setup.fetched()) == 1


def test_pins_that_aren_t_playwright_s_are_refused_before_fetching(setup):
    done = setup.run(PLAYWRIGHT_CHROMIUM_REVISION="1")
    assert done.returncode == 1
    assert "move its three PLAYWRIGHT_CHROMIUM_ pins together" in done.stderr
    assert setup.fetched() == []


def test_a_machine_of_another_architecture_has_no_pinned_chromium(setup):
    setup.tool("uname", "print('aarch64')")
    done = setup.run()
    assert done.returncode == 1
    assert "no pinned Chromium for aarch64" in done.stderr
    assert setup.fetched() == [] and not setup.browsers.exists()


def test_a_failed_download_leaves_nothing(setup):
    setup.tool("curl", "import sys; sys.exit(22)")
    assert setup.run().returncode == 1
    assert not setup.browsers.exists() or list(setup.browsers.iterdir()) == []


CHROMIUM = (
    "https://cdn.playwright.dev/builds/cft/"
    f"{PINS['PLAYWRIGHT_CHROMIUM_VERSION']}/linux64/chrome-headless-shell-linux64.zip"
)


@pytest.mark.parametrize(
    ("first", "why"),
    [("exit 22", "curl exit status 22"), ("drop", "curl exit status 56"),
     ("bad", f"its SHA-256 is {BAD_SHA}, not the pinned")],
    ids=["refused", "dropped", "corrupted"],
)  # fmt: skip
def test_a_download_that_fails_once_is_fetched_again(setup, first, why):
    """A refusal, a connection dropped mid-body or a body of another hash is tried again after a
    pause, and the good copy that follows is the one unpacked."""
    done = setup.call("setup_playwright", first, PLAYWRIGHT_CHROMIUM_SHA256_x86_64=setup.sha)
    assert done.returncode == 0, done.stderr
    assert setup.fetched() == [f"curl {CHROMIUM}"] * 2
    assert setup.paused() == ["5"]
    assert f"the download of {CHROMIUM} failed (try 1 of 4: {why}" in done.stderr
    assert (setup.dir / "SHA256").read_text() == f"{setup.sha}\n"
    assert (setup.dir / SHELL).exists()
    assert not list(setup.dir.glob("*.zip"))


@pytest.mark.parametrize(
    ("step", "why"),
    [("exit 22", "curl exit status 22"), ("drop", "curl exit status 56"),
     ("bad", f"its SHA-256 is {BAD_SHA}, not the pinned")],
    ids=["refused", "dropped", "corrupted"],
)  # fmt: skip
def test_a_download_that_always_fails_names_its_address_and_what_went_wrong(setup, step, why):
    """Four tries, the pause growing between them, then a message naming the address and the
    last failure; no part of any body is kept."""
    done = setup.call("setup_playwright", *[step] * 4, PLAYWRIGHT_CHROMIUM_SHA256_x86_64=setup.sha)
    assert done.returncode == 1
    assert setup.fetched() == [f"curl {CHROMIUM}"] * 4
    assert setup.paused() == ["5", "10", "15"]
    assert f"web/dev.sh: the download of {CHROMIUM} failed 4 times; the last: {why}" in done.stderr
    assert "the headless Chromium: nothing unpacked" in done.stderr
    assert not setup.browsers.exists() or list(setup.browsers.iterdir()) == []


def test_deno_is_fetched_again_after_a_corrupted_body(setup, tmp_path):
    """Deno takes the same tries: a body of another hash is deleted, never unpacked."""
    with zipfile.ZipFile(setup.zip, "w") as z:
        z.writestr("deno", "#!/bin/sh\n")
    sha = hashlib.sha256(setup.zip.read_bytes()).hexdigest()
    setup.tool("uname", "print('x86_64')")
    tools = tmp_path / "tools"
    done = setup.call("setup_deno", "bad", "exit 22", TOOLS=str(tools), DENO_SHA256_x86_64=sha)
    assert done.returncode == 0, done.stderr
    version = PINS["DENO_VERSION"]
    url = f"https://github.com/denoland/deno/releases/download/v{version}/deno-x86_64-unknown-linux-gnu.zip"
    assert setup.fetched() == [f"curl {url}"] * 3
    assert setup.paused() == ["5", "10"]
    assert sorted(p.name for p in (tools / f"deno-{version}").iterdir()) == ["deno"]
    assert (tools / f"deno-{version}" / "deno").stat().st_mode & 0o111


def test_deno_s_last_failure_fails_setup_with_nothing_kept(setup, tmp_path):
    setup.tool("uname", "print('x86_64')")
    tools = tmp_path / "tools"
    done = setup.call("setup_deno", *["bad"] * 4, TOOLS=str(tools), DENO_SHA256_x86_64="0" * 64)
    assert done.returncode == 1
    assert (
        f"failed 4 times; the last: its SHA-256 is {BAD_SHA}, not the pinned {'0' * 64}"
        in done.stderr
    )
    assert list((tools / f"deno-{PINS['DENO_VERSION']}").iterdir()) == []


# A tool logging its name, arguments and folder, exiting as the plan's first line says (`exit N`);
# pip, when it succeeds, leaves the uv it installs.
FAKE_TOOL = r"""
import os, sys
from pathlib import Path
me = Path(sys.argv[0])
open(os.environ["FAKE_LOG"], "a").write(f"{me.name} {' '.join(sys.argv[1:])} in {os.getcwd()}\n")
plan = Path(os.environ["FAKE_PLAN"])
step, *rest = plan.read_text().splitlines() or ["ok"]
plan.write_text("".join(line + "\n" for line in rest))
if step.startswith("exit "):
    sys.exit(int(step[5:]))
if me.name == "pip":
    (me.parent / "uv").write_text("")
    (me.parent / "uv").chmod(0o755)
"""


def calls(setup: Setup, name: str) -> list[str]:
    return [line for line in setup.log.read_text().splitlines() if line.startswith(f"{name} ")]


def test_uv_s_install_is_tried_again_by_its_hashes_with_no_cache(setup, tmp_path):
    """pip checks the wheel against build-requirements.txt; a mismatch is tried again, never
    from pip's cache, which would hand back the same body."""
    home = tmp_path / "uv"
    (home / "bin").mkdir(parents=True)
    (home / "bin" / "pip").write_text(f"#!{sys.executable}\n{FAKE_TOOL}")
    (home / "bin" / "pip").chmod(0o755)
    setup.tool("python3", "")  # the venv is there already
    done = setup.call("setup_uv", "exit 1", UV_HOME=str(home))
    assert done.returncode == 0, done.stderr
    pips = calls(setup, "pip")
    assert len(pips) == 2 and setup.paused() == ["5"]
    assert "--require-hashes" in pips[0] and "--no-cache-dir" in pips[0]
    assert f"-r {paths.WEB / 'install' / 'build-requirements.txt'} in" in pips[0]
    assert (
        "from PyPI (by the hashes in web/install/build-requirements.txt)"
        " failed (try 1 of 4: exit status 1)" in done.stderr
    )
    assert setup.call("setup_uv", "exit 1", UV_HOME=str(home)).returncode == 0
    assert len(calls(setup, "pip")) == 2, "an installed uv isn't installed again"


def test_the_python_environment_is_synced_again_after_a_failure(setup):
    """uv fetches Python and the locked wheels, checking each hash; a failed sync is run again."""
    setup.tool("uv", FAKE_TOOL)
    done = setup.call("setup_env", "exit 2", "exit 2")
    assert done.returncode == 0, done.stderr
    assert calls(setup, "uv") == [f"uv sync --frozen in {paths.WEB / 'server'}"] * 3
    assert setup.paused() == ["5", "10"]
    done = setup.call("setup_env", *["exit 2"] * 4)
    assert done.returncode == 1
    assert (
        "web/dev.sh: the Python environment (uv sync --frozen) failed 4 times;"
        " the last: exit status 2" in done.stderr
    )

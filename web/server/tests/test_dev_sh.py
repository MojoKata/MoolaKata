"""web/dev.sh's downloads (S17.6): Playwright's headless Chromium is fetched by dev.sh itself,
checked against web/pins' SHA-256 before anything unpacks it, and put where Playwright looks.
Run against a fake `curl` serving a small archive: nothing here reaches the network (R3.5)."""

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

# curl writing the test's archive where -o says, and logging the address it was asked for.
FAKE_CURL = r"""
import os, shutil, sys
args = sys.argv[1:]
open(os.environ["FAKE_LOG"], "a").write("curl " + args[-1] + "\n")
shutil.copy(os.environ["FAKE_ZIP"], args[args.index("-o") + 1])
"""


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
        self.tool("curl", FAKE_CURL)

    def tool(self, name: str, source: str):
        (self.bin / name).write_text(f"#!{sys.executable}\n{source}")
        (self.bin / name).chmod(0o755)

    @property
    def dir(self) -> Path:
        return self.browsers / f"chromium_headless_shell-{PINS['PLAYWRIGHT_CHROMIUM_REVISION']}"

    def run(self, sha: str | None = None, **pins: str) -> subprocess.CompletedProcess:
        pins = {"PLAYWRIGHT_CHROMIUM_SHA256_x86_64": sha or self.sha, **pins}
        script = "".join(f"{k}={v}; " for k, v in pins.items()) + "setup_playwright"
        return subprocess.run(
            ["bash", "-c", f'source "$1"; {script}', "-", str(paths.WEB / "dev.sh")],
            capture_output=True, text=True, timeout=60,
            env={**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}",
                 "PLAYWRIGHT_BROWSERS_PATH": str(self.browsers), "FAKE_LOG": str(self.log),
                 "FAKE_ZIP": str(self.zip)},
        )  # fmt: skip

    def fetched(self) -> list[str]:
        return self.log.read_text().splitlines()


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
    assert "the headless Chromium's archive isn't the one web/pins names" in done.stderr
    assert setup.sha in done.stderr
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

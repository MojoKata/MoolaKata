"""A run of browser tests in a network namespace of its own (S17.5.8, `moolakata.dev.ownnet`):
which sessions move, and that one which moved sees only its loopback."""

import os
import subprocess
from pathlib import Path

import pytest

from moolakata.dev import ownnet

HERE = Path(__file__).parent


@pytest.mark.parametrize(
    ("args", "markexpr", "moves"),
    [
        ([], "browser and not mockup", True),  # web/check's browser part
        ([], "not browser and not audit", False),  # its server part
        ([], "", False),
        ([str(HERE / "test_browser_cov_alerts.py")], "", True),
        ([str(HERE / "test_browser_cov_alerts.py") + "::test_dismiss"], "", True),
        ([str(HERE / "test_alerts.py")], "", False),
        ([str(HERE / "test_alerts.py"), str(HERE / "test_app_guides.py")], "", True),
        ([str(HERE)], "", False),  # a folder: by its marker expression alone
    ],
)
def test_a_session_moves_only_when_it_runs_browser_tests(args, markexpr, moves):
    assert ownnet.wanted(args, markexpr) is moves


@pytest.mark.browser  # run in the browser part, the session that moves
@pytest.mark.skipif(
    os.environ.get(ownnet.MARK) != "own", reason="this session was not moved to a namespace"
)
def test_a_session_moved_sees_only_its_loopback_as_its_own_user():
    links = subprocess.run(["ip", "-o", "link"], capture_output=True, text=True, check=True)
    assert [x.split(":")[1].strip() for x in links.stdout.splitlines()] == ["lo"]
    assert os.getuid() != 0, "the user again, not the namespace's root"

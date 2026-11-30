"""Loaded into `mutate`'s collection of the tests (`-p moolakata.dev.mutate_collect`): each test
file that fails to collect, with its error, written as JSON to $MK_COLLECT_FAILED. pytest goes on
past a collection error when not stopped at the first (`-x`, as mutmut's stats run), so one
session names every such file."""

import json
import os
from pathlib import Path

_failed: dict[str, str] = {}


def pytest_collectreport(report) -> None:
    if report.failed:
        _failed.setdefault(report.nodeid.split("::")[0], report.longreprtext)


def pytest_sessionfinish(session, exitstatus) -> None:
    out = os.environ.get("MK_COLLECT_FAILED")
    if out:
        Path(out).write_text(json.dumps(_failed))

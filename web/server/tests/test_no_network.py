"""The server with no network (requirements S17.2.1, S13.5): run by `web/dev.sh audit` inside
`unshare -U -n`, a network namespace with no interface, under strace, which follows every
process it starts. The server starts in-process, reads a receipt in its worker, refreshes prices
from the stubs, makes a backup and runs every task. A call out fails at once there and leaves
nothing to find afterwards, so the audit judges the trace (moolakata.dev.audit run): any connect
or send by Python or native code, in this process or the worker, to a destination that is
neither a Unix socket nor loopback fails the run. Deselected from an ordinary run (`-m audit`)."""

import socket
from pathlib import Path

import pytest

from moolakata.dev.audit import CANARY
from moolakata.ids import SYSTEM

pytestmark = pytest.mark.audit


def _tracer() -> int:
    status = Path("/proc/self/status").read_text()
    return int(status.split("TracerPid:", 1)[1].split()[0])


def _canary() -> None:
    """A connect the trace must hold, so a trace that saw nothing is known not to be this run's."""
    with socket.socket() as s:
        s.connect_ex(CANARY)


def test_nothing_leaves_the_server_with_no_network(server, admin_client):
    from moolakata import alerts, settings
    from moolakata.prices import refresh
    from moolakata.store import maintenance

    assert _tracer(), "run by `web/dev.sh audit`, which traces it"
    _canary()
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "readReceipts", True, SYSTEM)
    # A receipt read in the worker process (native OCR), a price refresh (the stub source
    # only), a backup, and every alert check.
    from test_reading import _png, draw

    from moolakata.receipts.reading import Worker

    w = Worker()
    try:
        status, lines, _, _, _ = w.read(
            _png(draw(["KROGER", "TOTAL 12.34"])), "image/png", user="User_a"
        )
    finally:
        w.stop()
    assert status == "ok" and lines
    from moolakata.dev import devmode

    devmode.enable_stub_prices(server)
    from moolakata.tasks import TaskContext

    refresh.refresh(server, TaskContext("prices", __import__("threading").Event(), None))
    maintenance.backup(server.config, server.store)
    alerts.evaluate(server)
    assert admin_client.get("/ui/api/dashboard").status_code == 200

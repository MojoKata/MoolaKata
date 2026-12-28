"""Courier's tests run under the server's environment (web/check), which has `cryptography`,
`sqlcipher3`, `httpx` and, for the end-to-end tests, MoolaKata itself. Courier's package is put on
the path here; it imports nothing from MoolaKata (S19.1.2). The server's own test fixtures (a
server, its clients, users) are loaded from its conftest under another name and registered
here, so the end-to-end tests stand up a real MoolaKata in-process beside a real Courier."""

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SERVER_TESTS = ROOT.parent / "web" / "server" / "tests"
if str(SERVER_TESTS) not in sys.path:
    sys.path.append(str(SERVER_TESTS))

# The connector's tests load the server's conftest under this name too: one module for both.
if "server_conftest" not in sys.modules:
    _spec = importlib.util.spec_from_file_location("server_conftest", SERVER_TESTS / "conftest.py")
    server_conftest = importlib.util.module_from_spec(_spec)
    sys.modules["server_conftest"] = server_conftest
    _spec.loader.exec_module(server_conftest)
else:
    server_conftest = sys.modules["server_conftest"]

for _name in (
    "config",
    "migrated",
    "master_key",
    "keyed_config",
    "store",
    "server",
    "client",
    "admin_client",
):
    globals()[_name] = getattr(server_conftest, _name)


@pytest.fixture
def courier(tmp_path):
    """A Courier in a data folder of its own, its guard knowing no addresses of its own."""
    from moolakata_courier import egress
    from moolakata_courier.core import Courier

    c = Courier(tmp_path / "courier", guard=egress.Guard(own=()))
    yield c
    c.store.lock()


@pytest.fixture
def listening(courier):
    """That Courier listening on a port of its own on the loopback, started and stopped as its
    certificate comes and goes, at once rather than on a thread of its own."""
    from moolakata_courier.listener import Listener

    lst = Listener(courier, "127.0.0.1", 0)
    courier.changed = lst._restart
    lst.ensure()
    yield lst
    lst.stop()

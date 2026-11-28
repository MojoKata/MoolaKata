"""Dev mode's seed (requirements S17.7): what it writes names no real host, so a dev server
seeded without `--stubs` reaches nothing it calls (the linked server's hourly exchange, the
connector's banks)."""

import re

import pytest
from sqlalchemy import text

from moolakata.app import Server

URL = re.compile(r"https?://([^/:\s\"'?#]+)", re.I)
# Names that never resolve to someone else's host (RFC 2606, RFC 6761): the seed's own
# address is this machine's.
RESERVED = re.compile(r"(^|\.)(example|test|invalid)$|^localhost$")


@pytest.fixture
def seeded(store, keyed_config, monkeypatch):
    from moolakata import certs
    from moolakata.dev import seed
    from moolakata.store.repos.ledger import ensure_categories

    monkeypatch.setattr(certs, "_probe", lambda guard, address: None)
    srv = Server(config=keyed_config, store=store, ready=True)
    with srv.db.tx(unscoped="test") as s:
        ensure_categories(s)
    seed.seed(srv)
    return srv


def _hosts(srv) -> dict[str, set[str]]:
    """Every host a URL in the database names, with the tables naming it."""
    found: dict[str, set[str]] = {}
    with srv.db.read(unscoped="test") as s:
        tables = s.execute(text("SELECT name FROM sqlite_master WHERE type = 'table'")).scalars()
        for table in list(tables):
            for row in s.execute(text(f'SELECT * FROM "{table}"')):
                for value in row:
                    if isinstance(value, str):
                        for host in URL.findall(value):
                            found.setdefault(host.lower(), set()).add(table)
    return found


def test_every_address_the_seed_writes_is_a_reserved_name(seeded):
    hosts = _hosts(seeded)
    assert {h: t for h, t in hosts.items() if not RESERVED.search(h)} == {}
    assert "money.parents.example" in hosts  # the linked household's


@pytest.mark.parametrize(
    ("host", "reserved"),
    [
        ("money.parents.example", True),
        ("ofx.umb.example", True),
        ("parents.test", True),
        ("x.invalid", True),
        ("localhost", True),
        ("money.parents.ts.net", False),
        ("example.com", False),
        ("notexample", False),
        ("localhost.ts.net", False),
        ("test.example.org", False),
    ],
)
def test_a_reserved_name_is_one_that_never_resolves(host, reserved):
    assert bool(RESERVED.search(host)) == reserved

"""Dev mode's seed (requirements S17.7): what it writes names no real host, so a dev server
seeded without `--stubs` reaches nothing it calls (the linked server's hourly exchange, the
connector's banks), and no real mailbox, so nothing mails a stranger."""

import re

import pytest
from sqlalchemy import text

from moolakata.app import Server

URL = re.compile(r"https?://([^/:\s\"'?#]+)", re.I)
EMAIL = re.compile(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)")
# Names that never resolve to someone else's host (RFC 2606, RFC 6761): the seed's own
# address is this machine's.
RESERVED = re.compile(r"(^|\.)(example|test|invalid)$|^localhost$")
# A mailbox's domain: reserved too, and never this machine's.
RESERVED_MAIL = re.compile(r"\.(example|test|invalid)$")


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


def _named(srv, pattern: re.Pattern) -> dict[str, set[str]]:
    """Every name `pattern` finds in the database's text, with the tables naming it."""
    found: dict[str, set[str]] = {}
    with srv.db.read(unscoped="test") as s:
        tables = s.execute(text("SELECT name FROM sqlite_master WHERE type = 'table'")).scalars()
        for table in list(tables):
            for row in s.execute(text(f'SELECT * FROM "{table}"')):
                for value in row:
                    if isinstance(value, str):
                        for name in pattern.findall(value):
                            found.setdefault(name.lower(), set()).add(table)
    return found


def test_every_address_the_seed_writes_is_a_reserved_name(seeded):
    hosts = _named(seeded, URL)
    assert {h: t for h, t in hosts.items() if not RESERVED.search(h)} == {}
    assert "money.parents.example" in hosts  # the linked household's


def test_every_email_the_seed_writes_is_at_a_reserved_domain(seeded):
    domains = _named(seeded, EMAIL)
    assert {d: t for d, t in domains.items() if not RESERVED_MAIL.search(d)} == {}
    assert {"doe.example", "parents.example"} <= set(domains)  # its users', the link's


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


@pytest.mark.parametrize(
    ("text", "domain"),
    [
        ("jane@doe.example", "doe.example"),
        ("Candace <candace@parents.example>", "parents.example"),
        ("a.b+c@mail.x.test", "mail.x.test"),
        ("jane@doe.home", "doe.home"),
        ("swagger-ui-dist@5", None),
        ("@doe.example", None),
    ],
)
def test_an_email_s_domain_is_read_from_its_text(text, domain):
    assert EMAIL.findall(text) == ([domain] if domain else [])


@pytest.mark.parametrize(
    ("domain", "reserved"),
    [
        ("doe.example", True),
        ("parents.test", True),
        ("x.invalid", True),
        ("doe.home", False),
        ("localhost", False),
        ("example.com", False),
    ],
)
def test_a_reserved_mail_domain_is_one_that_never_resolves(domain, reserved):
    assert bool(RESERVED_MAIL.search(domain)) == reserved

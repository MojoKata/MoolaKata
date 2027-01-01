"""Dev mode's seed (requirements S17.7): what it writes names no real host, so a dev server
seeded without `--stubs` reaches nothing it calls (the linked server's hourly exchange, the
connector's banks), and no real mailbox, so nothing mails a stranger; and last year's returns
are filed only once their filing day has come."""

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
    return _seed(store, keyed_config, monkeypatch)


def _seed(store, keyed_config, monkeypatch) -> Server:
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


@pytest.mark.parametrize(
    ("day", "filed"),
    [("2026-03-01T23:59:00+00:00", False), ("2026-03-02T00:00:00+00:00", True)],
    ids=["before-its-filing-day", "on-it"],
)
def test_last_years_returns_are_filed_only_once_their_filing_day_has_come(
    store, keyed_config, monkeypatch, day, filed
):
    """S8.15.3, S2.8.3: a return is never filed on a day not come, so a dev server seeded in
    January or February keeps last year open: its returns in progress, with no filing date,
    result or filed documents; from Mar 2 they are accepted, and the year closed."""
    import datetime as dt

    from sqlalchemy import select

    from moolakata import clock
    from moolakata.store.entities.taxes import Filing, TaxBook, TaxDocument
    from moolakata.taxes import closed

    clock.fix(dt.datetime.fromisoformat(day))
    try:
        srv = _seed(store, keyed_config, monkeypatch)
        with srv.db.read(unscoped="test") as s:
            last = s.scalars(select(TaxBook).where(TaxBook.year == 2025)).one()
            returns = s.scalars(select(Filing).where(Filing.bookId == last.id)).all()
            sent = s.scalars(
                select(TaxDocument).where(
                    TaxDocument.bookId == last.id, TaxDocument.direction == "filed"
                )
            ).all()
            got = [(f.jurisdiction, f.progress, f.filedOn, f.resultKind) for f in returns]
            assert sorted(got) == (
                [("federal", "accepted", dt.date(2026, 3, 2), "refund"),
                 ("state", "accepted", dt.date(2026, 3, 2), "owed")]
                if filed
                else [("federal", "in progress", None, None), ("state", "in progress", None, None)]
            )  # fmt: skip
            assert len(sent) == (2 if filed else 0)
            assert (closed.closing_filing(s, last) is not None) == filed
    finally:
        clock.fix(None)

import datetime as dt
import json
import os
import re
import shutil
from decimal import Decimal
from pathlib import Path

import background
import opened
import parts  # CI's parts, split by measured time (S17.10.1)
import pytest

# The browser tests' shared fixtures (S17.5.2), defined once for every module that uses them.
from browser import browser, household, served  # noqa: F401

# And the whole app's, on a seeded dev server (test_app.py, test_app_guides.py).
from devapp import dev_server, page  # noqa: F401
from fastapi.testclient import TestClient
from jscoverage import install as measure_the_browser_app
from playwright.sync_api import expect
from sqlalchemy import event
from sqlalchemy.pool import Pool

from moolakata import exactjson
from moolakata.app import Server, create_app
from moolakata.auth import passwords
from moolakata.auth import users as accounts
from moolakata.budgets import cache as month_cache
from moolakata.config import Config
from moolakata.dev.waits import TIMEOUT
from moolakata.ids import SYSTEM
from moolakata.keys import master
from moolakata.store import mapping
from moolakata.store.maintenance import open_store

measure_the_browser_app()
# Every `expect` waits the tests' generous time, not Playwright's 5 s (S17.5): a busy runner is
# slower, never wrong. (See GH #770)
expect.set_options(timeout=TIMEOUT * 1000)
# Every kept budget month is worked out again on a hit and compared (S7.3.10): each test that
# reads a month twice also proves the cache answers what the data says.
month_cache.CHECK = True


def pytest_configure(config):
    # A run of browser tests moves to a network namespace of its own, where the machine allows
    # one, so another session's container starting fails none of Chromium's requests with
    # net::ERR_NETWORK_CHANGED (S17.5.8, `moolakata.dev.ownnet`).
    from moolakata.dev import ownnet

    ownnet.enter(config)


# The live stream's nudges that a write touched transactions or made an Activity entry (S12.6):
# a test of other events leaves them out of what it hears.
NUDGES = ("transactions", "activity")

if os.environ.get("MK_REVERSED_READS"):
    # CI's second run of the tests (docs/schema.md §9.7): every read the code doesn't order
    # comes back the other way round, so an order resting on how rows came back fails. Set at
    # each checkout, as a test that turns it off for its own reads leaves it off.
    @event.listens_for(Pool, "checkout")
    def _reversed(dbapi_connection, record, proxy):
        dbapi_connection.execute("PRAGMA reverse_unordered_selects = ON")


@pytest.fixture(autouse=True, scope="session")
def _mapped():
    """The records are mapped before any test, as the server maps them when it starts: a test
    that builds a query on a fake session works alone as well as after one that opened a store.
    In a fixture, not as conftest loads: mutmut's check that a change can fail the tests makes
    every changed function raise, and one raising while conftest loads is pytest's usage error,
    which mutmut takes for a broken command, where here each test fails."""
    mapping.map_all()
    background.install()


@pytest.fixture(autouse=True)
def _background_writes_checked():
    """The server's background work writes no field a person's draft is saved against on a
    Locked table (docs/schema.md §2): background.py records what it writes."""
    background.WRONG.clear()
    yield
    wrong = sorted(set(background.WRONG))
    background.WRONG.clear()
    assert wrong == [], f"background writes of fields governed by `version`: {wrong}"


@pytest.fixture(autouse=True)
def _link_workers_stopped(monkeypatch):
    """Every linked copy's worker a test started ends with it, whichever server started it (a
    pair of linked servers' too), as at a server's stop (S11.10.1): an apply starts one. And
    the copies the test opened to look into are closed."""
    import copyview

    from moolakata.links import workers

    made = []
    real = workers.Workers.__init__

    def init(self) -> None:
        real(self)
        made.append(self)

    monkeypatch.setattr(workers.Workers, "__init__", init)
    yield
    copyview.dispose()
    for w in made:
        w.stop_all()


@pytest.fixture(autouse=True)
def _household_left_as_found(request):
    """A browser test on the shared household takes away the accounts it made, with what is
    in them: the household is shared by every test on a worker, in whatever order they come,
    and a test's leftovers changed another's figures (a 529 in an empty tax year, a coin
    account's 1099-DA among the expected documents). What a module's fixture made, before the
    test, stays."""
    if "household" not in request.fixturenames:
        yield
        return
    from browser import Household
    from edits import remove

    h = request.getfixturevalue("household")
    if not isinstance(h, Household):  # a module's own household, not the browser tests' one
        yield
        return

    def ids() -> set[str]:
        return {a["id"] for a in h.c.get("/ui/api/accounts").json()["items"]}

    before = ids()
    yield
    for gone in ids() - before:
        record = h.c.get(f"/ui/api/accounts/{gone}").json()
        r = remove(h.c, "Acct", record, confirm=True)
        assert r.status_code == 200, f"a test's account left in the household: {r.text}"


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """A test failing on a server's 5xx (a page's problems, a wait) carries the servers' logs,
    so a bug reached only in CI shows its traceback in the run that hit it (issue #34)."""
    outcome = yield
    rep = outcome.get_result()
    # "500 for <url>" from a page's problems, ": 500 {…}" from an API helper's assertion.
    if rep.failed and rep.when == "call" and re.search(r"\b5\d\d (for |\{)", str(rep.longrepr)):
        from browser import server_log_tail

        paths = sorted(
            set(re.findall(r"\b5\d\d for \w+://[^/\s]+(/[^\s'\"?]*)", str(rep.longrepr)))
        )
        rep.sections.append(("the servers' logs, their tracebacks", server_log_tail(paths=paths)))


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    """MK_TEST_PART=k/n keeps the k-th of n parts, once the marks have chosen the tests, split
    by measured time (`parts.py`): CI runs the server's tests and the browser tests in parts
    side by side (S17.10.1). Tests of one xdist_group, which run one after another, stay in
    one part. A part that runs a check beside its tests (MK_TEST_AHEAD) takes that much less
    of them, as its workers wait for it."""
    part = os.environ.get("MK_TEST_PART")
    if not part:
        return
    k, n = (int(x) for x in part.split("/"))
    assert 1 <= k <= n, f"MK_TEST_PART={part}"
    named = []
    for item in items:
        group = item.get_closest_marker("xdist_group")
        named.append((item.nodeid, group.args[0] if group else None))
    times, short, took = parts.load()
    workers = int(os.environ.get("PYTEST_XDIST_WORKER_COUNT", "1"))
    start = parts.ahead(os.environ.get("MK_TEST_AHEAD", ""), n, took, workers)
    keep = parts.choose(named, k, n, times, short, start)
    left = [item for item, ok in zip(items, keep, strict=True) if not ok]
    config.hook.pytest_deselected(items=left)
    items[:] = [item for item, ok in zip(items, keep, strict=True) if ok]


def pytest_report_header(config):
    """Which times a part's split uses, in its log (S17.10.1)."""
    if part := os.environ.get("MK_TEST_PART"):
        return f"MK_TEST_PART={part}, split by {parts.source()}"
    return None


_took = parts.Recorder()


def pytest_runtest_logreport(report):
    """What each test took, for MK_DURATIONS (`parts.py`)."""
    if os.environ.get("MK_DURATIONS"):
        _took.add(report.nodeid, report.duration)


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session):
    """The run's times written where MK_DURATIONS says, by the process that ran or gathered
    every test. An xdist worker measured by coverage (S17.5.8) saves what it measured once its
    fixtures are torn down and before it reports finished: once every worker has, xdist gives
    each 10 s to exit and then kills it, and a worker killed while saving at exit loses its
    tests' coverage."""
    if not hasattr(session.config, "workerinput"):
        if out := os.environ.get("MK_DURATIONS"):
            Path(out).parent.mkdir(parents=True, exist_ok=True)
            Path(out).write_text(json.dumps(_took.written(), indent=1) + "\n")
        return
    import coverage

    if cov := coverage.Coverage.current():
        cov.stop()
        cov.save()


def pytest_terminal_summary(terminalreporter):
    """Each generated world's time, added up over its tests (setup, call and teardown), so a
    world that grows shows in CI's log (S17.5.8)."""
    by: dict[str, float] = {}
    for reports in terminalreporter.stats.values():
        for r in reports:
            nodeid = getattr(r, "nodeid", "")
            module = nodeid.split("::")[0].rsplit("/", 1)[-1]
            if module.startswith("test_") and "world" in module:
                by[module] = by.get(module, 0.0) + getattr(r, "duration", 0.0)
    if by:
        terminalreporter.write_sep("-", "generated worlds")
        for module, secs in sorted(by.items(), key=lambda kv: -kv[1]):
            terminalreporter.write_line(f"{secs:8.1f} s  {module}")


@pytest.fixture(autouse=True)
def file_sandbox_shown():
    """What a test sees doesn't depend on the kernel it runs on: the reader's file sandbox is
    shown as there (S9.8.4.2), unless the test pins it otherwise."""
    from moolakata import parsing

    parsing.PINNED = True
    yield
    parsing.PINNED = None


@pytest.fixture
def config(tmp_path) -> Config:
    return Config(
        name="test",
        mode="proxy",
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        socket_path=tmp_path / "run" / "sock",
    )


@pytest.fixture(scope="session")
def migrated(tmp_path_factory) -> tuple[Path, bytes]:
    """A keyring and a database brought to head, made once per worker: each test's keyring and
    store start from copies of them, so the migrations run once per worker rather than once
    per test (they were most of a test's setup). open_store still opens each copy as the
    server does; the migration tests build their databases from nothing."""
    at = tmp_path_factory.mktemp("migrated")
    config = Config(name="test", mode="proxy", data_dir=at / "data", backup_dir=at / "backups",
                    socket_path=at / "run" / "sock")  # fmt: skip
    key = os.urandom(16)
    master.create_keyring(config, key)
    open_store(config, key).db.dispose()
    return config.data_dir, key


@pytest.fixture
def master_key(migrated) -> bytes:
    """The recovery phrase's key, which a test holds as the admin holds the phrase: it is
    never on disk (S15.4). The worker's own, which wraps the keyring each test copies."""
    return migrated[1]


@pytest.fixture
def bare_client(config):
    """The app with no database: static files, headers and middleware only."""
    server = Server(config=config, ready=True)
    with TestClient(create_app(server), base_url="http://mk.test", client=LOOPBACK) as c:
        yield c


@pytest.fixture
def keyed_config(config, migrated) -> Config:
    """A config whose keyring exists, wrapped under `master_key` (made without the phrase's
    three-word confirmation): the worker's keyring, copied."""
    config.data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    shutil.copy2(migrated[0] / config.keyring_path.name, config.keyring_path)
    return config


@pytest.fixture
def store(keyed_config, master_key, migrated):
    """The store, opened on a copy of the worker's database at head."""
    shutil.copy2(migrated[0] / keyed_config.db_path.name, keyed_config.db_path)
    st = open_store(keyed_config, master_key)
    yield st
    st.db.dispose()


@pytest.fixture(autouse=True)
def _own_certificate_read_afresh():
    """This server's own certificate is kept ten minutes by its address (certs.py): each test
    reads its own servers' afresh."""
    from moolakata import certs

    certs._cached.clear()


# The build every test server reports, as two images of one release do: a source on the same
# version is this server's own release, drawn by its own code (S11.10.2.4). A test of a
# server that reports none (dev mode, a checkout) sets `build` to None.
OWN_BUILD = "0123456789abcdef" * 4


@pytest.fixture(scope="session")
def _own_build_file(tmp_path_factory) -> Path:
    f = tmp_path_factory.mktemp("build") / "BUILD"
    f.write_text(OWN_BUILD + "\n")
    return f


@pytest.fixture(autouse=True)
def _servers_report_a_build(_own_build_file, monkeypatch):
    from moolakata import paths

    monkeypatch.setattr(paths, "BUILD_FILE", _own_build_file)


@pytest.fixture
def db(store):
    return store.db


passwords.use_fast_hashing_for_tests()
ORIGIN = "https://mk.test"
ADMIN_PW = "a long admin passphrase"
# Where a test client calls from: an address, as a real client has (Settings › Network, S16.14).
LOOPBACK = ("127.0.0.1", 50000)


@pytest.fixture
def server(store, keyed_config, monkeypatch):
    from moolakata import certs
    from moolakata.store.repos.ledger import ensure_categories

    # It runs no listener, so its own address is read as one with a public certificate, which
    # needs no pin (S11.1.3): an invitation or a pairing code is made as it is behind a proxy.
    monkeypatch.setattr(certs, "_probe", lambda guard, address: None)
    srv = Server(config=keyed_config, store=store, ready=True)
    chosen = accounts.new_password(srv.db, ADMIN_PW, setup=True)
    with srv.db.tx(unscoped="test") as s:
        # The first admin, as the welcome makes it (S10.1.2).
        accounts.make_first_admin(s, "Ada Admin", "male", "admin@home.lan", chosen)
        ensure_categories(s)
    yield srv
    from moolakata.links import workers

    # A linked copy's worker it started ends with it, as at a server's stop (S11.10.1).
    workers.workers(srv).stop_all()


@pytest.fixture
def unscoped(server):
    """A session on the test household, unscoped as the server's own work reads it, and the
    first admin's id to own what a test adds; nothing it adds is kept."""
    from sqlalchemy import select

    from moolakata.store.entities.users import User

    class Undone(Exception):
        """Leaves the write as a refused one does: rolled back, nothing it noted checked."""

    try:
        with server.db.tx(unscoped="test") as s:
            yield s, s.scalars(select(User.id).where(User.id != SYSTEM)).first()
            raise Undone
    except Undone:
        pass


class Exact(Decimal):
    """A number with a decimal point as a test reads it: a Decimal that also equals the exact
    text the server wrote, so `== "1234.50"` checks the digits and `== 7.5` the value."""

    def __new__(cls, text):
        d = super().__new__(cls, text)
        d.text = text
        return d

    def __eq__(self, other):
        if isinstance(other, str):
            return self.text == other
        if isinstance(other, float):  # a test's float literal, by its shortest digits
            return super().__eq__(Decimal(repr(other)))
        return super().__eq__(other)

    __hash__ = Decimal.__hash__

    def __repr__(self):
        return f"Exact({self.text})"


class ExactClient(TestClient):
    """The API's exact numbers (S13.8.2) as tests read them: `response.json()` gives a number
    with a decimal point as an `Exact`. A request's json may hold Decimals, sent as exact number
    literals."""

    def request(self, method, url, *args, **kw):
        if kw.get("json") is not None:
            kw["content"] = exactjson.dumps(kw.pop("json")).encode()
            kw["headers"] = {**(kw.get("headers") or {}), "Content-Type": "application/json"}
        headers = {k.lower() for k in (kw.get("headers") or {})}
        if method.upper() in ("PATCH", "PUT", "DELETE") and "if-match" not in headers:
            # A test that isn't about versions (S13.8.6) makes its change against whatever
            # version the record has: 0 first, which creates what doesn't exist yet, and if
            # that is stale, the version the 412 names. A test about versions sends its own.
            kw["headers"] = {**(kw.get("headers") or {}), "If-Match": '"0"'}
            r = self._send(method, url, *args, **kw)
            if r.status_code == 412 and "version" in (r.json() or {}):
                kw["headers"]["If-Match"] = f'"{r.json()["version"]}"'
                r = self._send(method, url, *args, **kw)
            return r
        return self._send(method, url, *args, **kw)

    def _send(self, method, url, *args, **kw):
        r = super().request(method, url, *args, **kw)
        r.json = lambda **_: json.loads(r.content, parse_float=Exact) if r.content else None
        return r


def new_client(srv) -> TestClient:
    return ExactClient(
        create_app(srv), base_url=ORIGIN, headers={"Origin": ORIGIN}, client=LOOPBACK
    )


@pytest.fixture
def client(server):
    with new_client(server) as c:
        yield c


@pytest.fixture
def admin_client(server):
    """Signed in as the first admin."""
    with new_client(server) as c:
        r = c.post("/ui/api/session", json={"login": "admin", "password": ADMIN_PW})
        assert r.status_code == 200, r.text
        yield c


def make_user(
    srv,
    username: str,
    password: str = "a long user passphrase",
    admin: bool = False,
    email: str | None = None,
    sex: str = "female",
    born: int | None = None,
):
    """A user who has joined, made straight in the database, with their person."""
    from moolakata import ids, people
    from moolakata.store.entities.users import User, UserGroup

    with srv.db.tx(unscoped="test") as s:
        u = User(
            id=ids.new_id("User"),
            personId=people.make(
                s, username.title(), sex, birth_date=born and dt.date(born, 1, 1), owner_id=SYSTEM
            ).id,
            username=username,
            displayName=username.title(),
            email=email or f"{username}@home.lan",
            passwordHash=passwords.hash_password(password),
        )
        s.add(u)
        s.flush()
        if admin:
            s.add(
                UserGroup(
                    userId=u.id, groupId=accounts.admins_group(s).id, createdAt=accounts.now()
                )
            )
        return u


# The clients sign_in opened, closed after their test: an open one keeps its event loop's
# thread, and with it the app, the server and the store, until the run ends. The list is
# opened.py's, the one every import of this file shares.
@pytest.fixture(autouse=True)
def _signed_in_closed():
    yield
    while opened.clients:
        opened.clients.pop().__exit__(None, None, None)


def sign_in(srv, username: str, password: str = "a long user passphrase") -> TestClient:
    c = new_client(srv)
    c.__enter__()
    opened.clients.append(c)
    r = c.post("/ui/api/session", json={"login": username, "password": password})
    assert r.status_code == 200, r.text
    return c


# A source's build id, for tests that stand a release's entry in (S11.10.2).
BUILD = "b" * 64


def put_release(
    srv,
    version: str,
    *,
    build: str = BUILD,
    published=None,
    by: str | None = None,
    link_id: str | None = None,
    record: str | None = None,
) -> str:
    """A release's entry stood in, as an upload or a download leaves it: its row, and its folder
    with its install record (`record`, its text, else the version's); attested when dated by
    `published`, an admin's upload when `by` names one, and chosen for `link_id`'s copy when it
    names a link (a source that reports no build, S11.10.2). Returns its folder's id."""
    from moolakata import clock
    from moolakata.releases import catalog, machine_arch
    from moolakata.store.entities.links import Link, Release

    with srv.db.tx(unscoped="test") as s:
        entry = Release(
            release=version,
            arch=machine_arch(),
            build=build,
            attested=published is not None,
            publishedAt=published,
            source="upload" if by is not None else "download",
            byId=by,
        )
        s.add(entry)
        entry_id = entry.id
        if link_id is not None:
            s.flush()
            link = s.get(Link, link_id)
            link.releasePickId, link.releasePickedAt = entry_id, clock.now()
            link.releasePickedById = by or SYSTEM
    d = catalog.folder(srv.config.data_dir, entry_id)
    d.mkdir(parents=True, exist_ok=True)
    (d / "installed.json").write_text(record or json.dumps({"version": version}))
    return entry_id


def stale(srv) -> None:
    """Every session's password last given 11 minutes ago, past re-authentication's 10."""
    from sqlalchemy import select

    from moolakata.store.entities.users import Session

    with srv.db.tx(unscoped="test") as s:
        for row in s.scalars(select(Session)):
            row.authAt -= dt.timedelta(minutes=11)


@pytest.fixture
def courier_ready(monkeypatch):
    """A Courier paired and confirmed, as far as reading wallets asks (S19.7.2): for tests that
    stand in for the source itself."""
    from moolakata.bitcoin import sync

    monkeypatch.setattr(sync, "courier_ready", lambda s: True)


@pytest.fixture
def courier_job(courier_ready, monkeypatch, tmp_path):
    """Courier's bitcoin job run in-process for each call the server makes, as Courier runs it
    (courier/moolakata_courier/jobs/bitcoin.py), with a guard that reaches nothing: dev mode's
    canned chain answers, and any other source is refused as unreachable. Its refusals reach
    the server as a refusal of Courier's does. Yields the calls made."""
    import sys

    root = str(Path(__file__).resolve().parents[3] / "courier")
    if root not in sys.path:
        sys.path.insert(0, root)
    from moolakata_courier import egress
    from moolakata_courier.jobs import bitcoin as job
    from moolakata_courier.signing import Refused

    from moolakata.bitcoin import sources
    from moolakata.courier.client import CourierError

    class Nowhere(egress.Guard):
        def check(self, host, hosts, typed=frozenset()):
            raise egress.Refused("host-not-the-jobs", host=host)

    class Stand:
        guard = Nowhere(own=())
        store = None

    calls: list[dict] = []

    def call(self, body: dict, read_seconds: float | None = None) -> dict:
        calls.append(body)
        try:
            out = job.run(Stand(), json.loads(json.dumps(body)))
        except Refused as e:
            raise sources._refused(CourierError.refused(e.answer(), 403)) from None
        return json.loads(json.dumps(out))

    monkeypatch.setattr(sources.CourierSource, "_call", call)
    yield calls

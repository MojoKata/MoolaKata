"""A linked window's pages, drawn by its source's release (requirements S11.10.1, S12.10.3,
S17.3.5): its page and its files come from that release's worker, under a path of that release
and a policy that loads nothing else of this server's; this server's own page draws signing in,
the request for the access key, what's missing, a household not shared with you, and every
window of a source on this server's own release. A fixture release stands in for one installed
from its bundle: its pages are marked, and its worker runs this server's own code."""

import datetime as dt
import json
import re
from pathlib import Path

import pytest
from conftest import BUILD, put_release
from test_copies import setup  # noqa: F401 - the fixture
from test_link_worker import _jane_id, _set, _shared, _unlocked

from moolakata import pages, paths
from moolakata.links import window, worker, workers
from moolakata.releases import catalog, this_arch
from moolakata.said import Said
from moolakata.static import YEAR, page_csp, release_csp
from moolakata.ui import linked

FIXTURE = "1.6.0"
MARK = "MoolaKata 1.6.0's own page"
PAGE = (
    '<meta name="mk-version" content="{{version}}"><meta name="mk-base" content="{{base}}">'
    '<meta name="mk-shots" content="{{shots}}"><title>' + MARK + "</title>"
    '<script type="importmap" nonce="{{nonce}}">{"imports": {}}</script>'
    '<script type="module" src="{{base}}/app/main.js"></script>'
)
NONCE = re.compile(r'nonce="([^"]+)"')

needs_arch = pytest.mark.skipif(this_arch() is None, reason="no release is built for this machine")


def _pages(ui: Path) -> Path:
    (ui / "app").mkdir(parents=True)
    (ui / "guides").mkdir()
    (ui / "kit" / "tests").mkdir(parents=True)
    (ui / "index.html").write_text(PAGE)
    (ui / "app" / "main.js").write_text("// MoolaKata 1.6.0's own main.js\n")
    (ui / "guides" / "linked.md").write_text("# Its own guide\n")
    (ui / "kit" / "tests" / "x.js").write_text("// not served\n")
    return ui


@pytest.fixture
def release(server, monkeypatch):
    """The fixture release, installed: its pages marked, its worker this server's own code
    (an installed release's packages aren't built here)."""
    at = dt.datetime(2026, 6, 1, tzinfo=dt.UTC)
    entry = put_release(server, FIXTURE, published=at)
    d = catalog.folder(server.config.data_dir, entry)
    _pages(d / "ui")
    own = workers.command(server, server.version)
    monkeypatch.setattr(
        workers, "command", lambda srv, v, e=None: own if e in (None, entry) else None
    )
    return d / "ui"


def _key(server) -> str:
    """The fixture release's worker's key: its entry's."""
    with server.db.read(unscoped="test") as s:
        return catalog.entry_of(s, FIXTURE).id


def _on(server, link_id, version=FIXTURE) -> None:
    _set(server, link_id, peerVersion=version, peerBuild=BUILD)


def _own(r) -> bool:
    """Whether this is this server's own page: its release, its files, its policy."""
    return (
        r.status_code == 200
        and f'name="mk-version" content="{paths.version()}"' in r.text
        and f"/ui/v/{paths.version()}/app/main.js" in r.text
        and r.headers["content-security-policy"].startswith("default-src 'self'")
    )


# --- drawn by the source's release ---------------------------------------------------------------


@needs_arch
def test_a_window_on_another_release_is_drawn_by_that_releases_pages(server, setup, release):  # noqa: F811
    link_id, _, jane, _ = _unlocked(server, setup)
    _on(server, link_id)
    base = f"/ui/linked/{link_id}/v/{FIXTURE}"
    for path in (f"/ui/linked/{link_id}/", f"/ui/linked/{link_id}/accounts/Acct_x"):
        r = jane.get(path)
        assert r.status_code == 200, r.text
        assert MARK in r.text, "its release's own page"
        assert f'name="mk-version" content="{FIXTURE}"' in r.text
        assert f'name="mk-base" content="{base}"' in r.text
        assert f'src="{base}/app/main.js"' in r.text, "its files under its release's path"
        assert 'name="mk-shots" content=""' in r.text, "no screenshots with these pages"
        assert r.headers["content-type"].startswith("text/html")
        assert r.headers["cache-control"] == "no-store"
        (nonce,) = NONCE.findall(r.text)
        assert r.headers["content-security-policy"] == release_csp(
            "https://mk.test", base, link_id, nonce
        ), "the nonce this server's policy allows is the page's"
    w = workers.workers(server).by_release[_key(server)]
    assert w.pages == {"ui": str(release), "version": FIXTURE}
    assert w.proc.poll() is None, "its worker, running"


@needs_arch
def test_its_files_come_from_its_release_kept_a_year(server, setup, release):  # noqa: F811
    link_id, _, jane, john = _unlocked(server, setup)
    _on(server, link_id)
    base = f"/ui/linked/{link_id}/v/{FIXTURE}"
    r = jane.get(f"{base}/app/main.js")
    assert r.status_code == 200, r.text
    assert r.text == "// MoolaKata 1.6.0's own main.js\n"
    assert r.headers["content-type"].startswith("text/javascript")
    assert r.headers["cache-control"] == YEAR
    assert jane.get(f"{base}/guides/linked.md").text == "# Its own guide\n"
    assert jane.get(f"{base}/kit/tests/x.js").status_code == 404, "by its own rules"
    assert jane.get(f"{base}/app/none.js").status_code == 404
    gone = jane.get(f"/ui/linked/{link_id}/v/1.5.0/app/main.js")
    assert (gone.status_code, gone.json()["code"]) == (404, "page-release-stale"), "reloaded"
    assert gone.headers["cache-control"] == "no-store"
    assert john.get(f"{base}/app/main.js").status_code == 404, "named people only"
    own = jane.get(f"/ui/v/{paths.version()}/app/main.js")
    assert own.status_code == 200 and "1.6.0" not in own.text, "this server's own, apart"


@needs_arch
def test_its_files_count_toward_no_limit_of_the_api(server, setup, release, monkeypatch):  # noqa: F811
    link_id, _, jane, _ = _unlocked(server, setup)
    _on(server, link_id)
    counted = []
    monkeypatch.setattr(server.api_limit, "check", lambda *a: counted.append(a))
    assert jane.get(f"/ui/linked/{link_id}/v/{FIXTURE}/app/main.js").status_code == 200
    assert counted == []
    jane.get(f"/ui/api/linked/{link_id}")
    assert len(counted) == 1, "the API's requests still count"


@needs_arch
def test_a_locked_copys_files_wait_for_its_unlock(server, setup, release):  # noqa: F811
    link_id, _, jane, _ = setup
    _on(server, link_id)
    r = jane.get(f"/ui/linked/{link_id}/v/{FIXTURE}/app/main.js")
    assert r.status_code == 423


# --- this server's own page draws the rest -------------------------------------------------------


@needs_arch
def test_this_servers_own_page_draws_the_rest(server, setup, release, client):  # noqa: F811
    link_id, admin, jane, john = setup
    _on(server, link_id)
    path = f"/ui/linked/{link_id}/"
    assert _own(jane.get(path)), "locked: its request for the access key"
    assert _own(client.get(path)), "not signed in"
    assert _own(john.get(path)), "nothing of it shared with you"
    assert _key(server) not in workers.workers(server).by_release, "no worker started for them"
    _unlocked(server, (link_id, admin, jane, john))
    assert not _own(jane.get(path))
    _on(server, link_id, "1.7.0")
    assert _own(jane.get(path)), "a release that cannot show yet"
    _on(server, link_id, server.version)
    assert _own(jane.get(path)), "this server's own release: its own code draws it"
    r = jane.get(f"/ui/linked/{link_id}/v/{server.version}/app/main.js")
    assert r.json()["code"] == "page-release-stale", "its files are this server's own, at /ui/v/"


@needs_arch
def test_a_page_its_worker_couldnt_give_is_this_servers_own(server, setup, release, monkeypatch):  # noqa: F811
    link_id, _, jane, _ = _unlocked(server, setup)
    _on(server, link_id)
    path = f"/ui/linked/{link_id}/"
    monkeypatch.setattr(workers, "forward", lambda *a, **k: (404, [], b"{}"))
    assert _own(jane.get(path))

    def broken(*a, **k):
        raise workers.WindowError(
            503, "window-answer-unread", Said("window-undrawn", {"error": "gone"})
        )

    monkeypatch.setattr(workers, "forward", broken)
    assert _own(jane.get(path))
    r = jane.get(f"/ui/linked/{link_id}/v/{FIXTURE}/app/main.js")
    assert (r.status_code, r.json()["code"]) == (503, "window-answer-unread")


def test_a_host_a_policy_can_name(server):
    ok = ("mk.test", "moolakata.loco:8443", "127.0.0.1:37375", "[::1]:443", "localhost")
    for host in ok:
        assert linked.HOST.fullmatch(host), host
    for host in ("", "a b", "mk.test; script-src *", "mk.test:", "mk..test", "[::1", "x/y"):
        assert not linked.HOST.fullmatch(host), host


@needs_arch
def test_a_page_on_a_host_no_policy_can_name_is_this_servers_own(server, setup, release):  # noqa: F811
    link_id, _, jane, _ = _unlocked(server, setup)
    _on(server, link_id)
    r = jane.get(f"/ui/linked/{link_id}/", headers={"host": "mk.test;x"})
    assert _own(r), "this server's own page"


def test_the_policy_loads_nothing_but_its_releases_files():
    csp = release_csp("https://mk.test", "/ui/linked/Link_1/v/1.6.0", "Link_1", "n0")
    files = "https://mk.test/ui/linked/Link_1/v/1.6.0/"
    assert f"script-src {files} 'nonce-n0';" in csp
    assert f"style-src {files};" in csp and f"font-src {files};" in csp
    assert "default-src 'none'" in csp and "'self'" not in csp.split("form-action")[0]
    assert f"img-src {files} https://mk.test/ui/api/linked/Link_1/ data: blob:;" in csp
    assert f"connect-src https://mk.test/ui/api/ {files};" in csp
    assert "frame-ancestors 'none'" in csp and "base-uri 'none'" in csp
    assert "object-src 'none'" in csp
    assert "nonce-n0" in page_csp("n0")


# --- the worker's side ---------------------------------------------------------------------------


def test_the_worker_serves_its_releases_page_and_files(tmp_path):
    from fastapi.testclient import TestClient

    ui = _pages(tmp_path / "ui")
    (ui / "guides" / "shots").mkdir()
    (ui / "guides" / "shots" / "a.png").write_bytes(b"\x89PNG")
    app = window.app({"ui": str(ui), "version": FIXTURE})
    assert app.state.ui == ui.resolve()
    c = TestClient(app)
    head = {"mk-base": "/ui/linked/L/v/1.6.0", "mk-nonce": "n0"}
    r = c.get("/ui/linked/L/budgets/B", headers=head)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert 'src="/ui/linked/L/v/1.6.0/app/main.js"' in r.text and 'nonce="n0"' in r.text
    assert 'content="1.6.0"' in r.text and 'name="mk-shots" content="1"' in r.text
    assert c.get("/ui/linked/L", headers=head).status_code == 200
    assert c.get("/ui/linked/L/").status_code == 422, "a page needs where its files are"
    f = c.get("/ui/linked/L/v/1.6.0/app/main.js")
    assert f.status_code == 200 and f.headers["cache-control"] == YEAR
    assert f.headers["content-type"].startswith("text/javascript")
    assert c.get("/ui/linked/L/v/1.6.0/kit/tests/x.js").status_code == 404
    assert c.get("/ui/linked/L/v/1.5.0/app/main.js").json()["code"] == "page-version-stale"
    dev = TestClient(window.app({"ui": str(ui), "version": "1.6.1-dev"}))
    assert dev.get("/ui/linked/L/v/1.6.1-dev/app/main.js").headers["cache-control"] == "no-cache"


def test_a_worker_with_no_pages_serves_none(tmp_path):
    from fastapi.testclient import TestClient

    c = TestClient(window.app())
    assert window.app().state.ui is None
    head = {"mk-base": "/b", "mk-nonce": "n"}
    assert c.get("/ui/linked/L/", headers=head).status_code == 404
    assert c.get("/ui/linked/L/v/1.6.0/app/main.js").json()["code"] == "page-version-stale"
    empty = TestClient(window.app({"ui": str(tmp_path), "version": FIXTURE}))
    assert empty.get("/ui/linked/L/", headers=head).status_code == 404, "no index.html"
    assert empty.get("/ui/linked/L/v/1.6.0/app/main.js").status_code == 404


def test_the_worker_is_told_its_pages_and_keeps_them_readable(monkeypatch, tmp_path):
    import io
    import sys
    from types import SimpleNamespace

    ui = _pages(tmp_path / "ui")
    start = json.dumps({"folders": {}, "pages": {"ui": str(ui), "version": FIXTURE}}).encode()
    job = json.dumps(
        {"id": 1, "op": "http", "method": "GET", "path": "/ui/linked/L/v/1.6.0/app/main.js"}
    ).encode()
    frames = b"".join(len(f).to_bytes(4, "big") + f for f in (start, job))
    out = io.BytesIO()
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(frames)))
    monkeypatch.setattr(sys, "stdout", SimpleNamespace(buffer=out))
    seen = []
    monkeypatch.setattr(worker, "_lock_down", lambda folders, at: seen.append(at) or {})
    assert worker.main() == 0
    assert seen == [ui.resolve()], "its pages, for the sandbox to leave readable"
    answers = io.BytesIO(out.getvalue())
    worker.read_frame(answers, 1 << 20)
    assert json.loads(worker.read_frame(answers, 1 << 20))["status"] == 200


def test_the_lock_down_leaves_its_pages_readable(monkeypatch, tmp_path):
    from moolakata import sandbox

    seen = {}
    monkeypatch.setattr(sandbox, "not_dumpable", lambda: True)
    monkeypatch.setattr(sandbox, "no_network", lambda: True)
    monkeypatch.setattr(
        sandbox, "read_only", lambda roots, w, owned: seen.update(roots=roots) or True
    )
    folders = {"L": {"worker": tmp_path / "copy" / "worker", "handoff": tmp_path / "copy" / "h"}}
    worker._lock_down(folders, tmp_path)
    assert tmp_path in seen["roots"]
    worker._lock_down(folders, tmp_path / "missing")
    assert tmp_path / "missing" not in seen["roots"]
    worker._lock_down(folders)
    assert tmp_path not in seen["roots"]


@needs_arch
def test_the_sandboxed_worker_reads_its_pages_and_nothing_beside_them(server, tmp_path):
    from moolakata.sandbox import landlock_abi

    ui = _pages(tmp_path / "ui")
    other = tmp_path / "other"
    other.mkdir()
    w = workers.Worker(
        workers.command(server, server.version), {}, {"ui": str(ui), "version": FIXTURE}
    )
    try:
        assert w.job("selftest", path=str(ui))["readable"] is True
        if landlock_abi() >= 1:
            assert w.job("selftest", path=str(other))["readable"] is False
    finally:
        w.stop()


def test_where_a_workers_pages_are(tmp_path):
    from types import SimpleNamespace

    srv = SimpleNamespace(version="1.7.0", config=SimpleNamespace(data_dir=tmp_path))
    assert workers.pages_of(srv, None) == {"ui": str(paths.UI), "version": "1.7.0"}
    assert workers.pages_of(srv, "1.7.0") == {"ui": str(paths.UI), "version": "1.7.0"}
    ui = catalog.folder(tmp_path, "Rels_x") / "ui"
    assert workers.pages_of(srv, FIXTURE, "Rels_x") == {"ui": str(ui), "version": FIXTURE}
    pool = workers.Workers()
    srv.copies = SimpleNamespace(released=[])
    assert pool.get(srv, "1.7.0", "L").pages["ui"] == str(paths.UI)


def test_a_page_is_filled_in_with_where_its_files_are():
    t = "{{base}}|{{version}}|{{nonce}}|{{dev}}|{{shots}}"
    assert pages.fill(t, version="1", base="/b", nonce="n", dev=True, shots=False) == "/b|1|n|1|"
    assert pages.fill(t, version="1", base="/b", nonce="n", dev=False, shots=True) == "/b|1|n||1"


@needs_arch
def test_the_window_still_reads_through_its_release_once_drawn(server, setup, release):  # noqa: F811
    """Its page and its reads go to the same worker (S11.10.1)."""
    link_id, _, jane, _ = _unlocked(server, setup)
    _on(server, link_id)
    _shared(server, link_id, _jane_id(jane))
    assert MARK in jane.get(f"/ui/linked/{link_id}/").text
    (item,) = jane.get(f"/ui/api/linked/{link_id}/items").json()["items"]
    assert item["name"] == "Joint checking"
    assert list(workers.workers(server).by_release) == [_key(server)]


@needs_arch
def test_the_first_window_get_that_draws_a_copy_records_it_and_a_restart_loses_nothing(
    server,
    setup,  # noqa: F811
    release,
    monkeypatch,
):
    """S11.7.5, S12.11.1, S14.1.4: an entry has drawn a copy once that copy opened in the
    entry's worker, the one place every draw passes through. The window's GET that first does
    so writes `drewAt` there, a listed write of a GET (`test_get_reads.WRITES`), once per entry
    per run: a second GET opens no write. A restart before the alerts next run loses nothing:
    one that starts and stops drawing between two runs is alerted at the second."""
    from moolakata import alerts

    def unused() -> list[str]:
        with server.db.read(unscoped="test") as s:
            return [c.title.code for c in alerts.releases_unused(s, server)]

    def drew_at():
        with server.db.read(unscoped="test") as s:
            return s.get(catalog._entity(), entry).drewAt

    tx, writes = server.db.tx, []

    def counted(*a, **kw):
        if kw.get("unscoped") == "releases.catalog: drew":
            writes.append(kw)
        return tx(*a, **kw)

    link_id, _, jane, _ = _unlocked(server, setup)
    alerts.evaluate(server)
    entry = _key(server)
    assert drew_at() is None, "never drawn yet"
    _on(server, link_id)
    with monkeypatch.context() as m:
        m.setattr(server.db, "tx", counted)
        assert jane.get(f"/ui/linked/{link_id}/").status_code == 200, "its worker opens the copy"
        assert len(writes) == 1 and drew_at() is not None, "written by the GET itself"
        first = drew_at()
        assert jane.get(f"/ui/linked/{link_id}/").status_code == 200
        assert len(writes) == 1 and drew_at() == first, "once per entry per run"
    _on(server, link_id, server.version)  # the source moves on, before the next run
    # A restart: what this run held in memory is gone, what the GET wrote is not.
    workers.workers(server).stop_all()
    catalog.drawn_of(server.config.data_dir).seen.clear()
    alerts.evaluate(server)
    assert unused() and unused()[0] == "alert.release-unused-title"

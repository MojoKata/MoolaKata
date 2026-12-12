"""The server object (moolakata/app.py): its parts wired when it is made, and what it reads
from Settings for the navigation, the uploads and the address ranges."""

import datetime as dt

from moolakata.app import Server
from moolakata.ids import SYSTEM


def test_a_job_that_ends_tells_its_user_alone_on_the_live_stream(config, monkeypatch):
    """S13.7.7, S12.6: long work's end, done or failed, is announced on the live stream of the
    user who started it, with the job's id and state; not its start. The stream is stood in
    for: what it is told is the rule."""
    server = Server(config=config)
    told = []
    monkeypatch.setattr(server.events, "publish", lambda *a, **kw: told.append((a, kw)))
    done = server.jobs.create("import", "User_ann")
    failed = server.jobs.create("export", "User_bob")
    server.jobs.update(done, state="running")
    server.jobs.update(done, state="done", progress=1.0)
    server.jobs.update(failed, state="failed", error={"code": "failed", "message": "OSError"})
    assert told == [
        (("job", {"id": done.id, "state": "done"}), {"users": ["User_ann"]}),
        (("job", {"id": failed.id, "state": "failed"}), {"users": ["User_bob"]}),
    ]


def test_a_locked_servers_mailer_has_no_queue_to_read(config):
    """S15.4.1: while the server is locked its database isn't open, so the mail queue reads
    as empty rather than failing."""
    server = Server(config=config)
    mailer = server.services.mailer
    assert server.store is None
    assert mailer.db() is None
    assert (mailer.waiting(), mailer.set_aside(), mailer.expire()) == ([], 0, 0)


MB = 1024 * 1024


def test_the_navigation_counts_sign_ups_for_admins_alone(server, admin_client):
    """S12.1, S12.2, S10.1.4.2: Users and Groups counts the sign-up requests waiting, for an
    admin alone; an entry with none has no badge. (Gifts' badge, a plan's occasions in their
    lead time: test_gift_edges.py.)"""
    from conftest import make_user, sign_in
    from test_auth_edges import _waiting

    make_user(server, "jane")
    jane = sign_in(server, "jane")
    assert jane.get("/ui/api/badges").json() == {}
    assert admin_client.get("/ui/api/badges").json() == {}
    _waiting(server, "gail", "gail@lee.family")
    _waiting(server, "hope", "hope@lee.family")
    assert admin_client.get("/ui/api/badges").json() == {"users and groups": 2}
    assert jane.get("/ui/api/badges").json() == {}


def test_a_request_may_carry_a_file_of_the_largest_size_settings_allow(server):
    """S13.7.6, S16.8, S16.10: an upload's cap holds a file of the larger of the import and
    receipt limits, and the connector's a file of the import limit, each with the form
    around it. How much room the form gets is the code's choice, so only the file's is
    asserted."""
    from moolakata import settings

    with server.db.tx(unscoped="test") as s:
        settings.put(s, "importMaxMb", 3, SYSTEM)
        settings.put(s, "receiptMaxMb", 5, SYSTEM)
    assert server.upload_cap() > 5 * MB
    assert server.import_cap() > 3 * MB
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "importMaxMb", 7, SYSTEM)
    assert server.upload_cap() > 7 * MB


def test_an_uploads_cap_counts_its_megabytes_of_1024_kilobytes(server):
    """S13.7.6, S16.8: a size Settings give in MB is 1,048,576 bytes to the MB, as the
    refusal's words count it ("larger than 4 MB"): each cap is the file's size and the form's
    room in whole megabytes, a byte more refused."""
    from moolakata import settings
    from moolakata.app import FORM_MB

    with server.db.tx(unscoped="test") as s:
        settings.put(s, "importMaxMb", 3, SYSTEM)
        settings.put(s, "receiptMaxMb", 5, SYSTEM)
    assert server.import_cap() == (3 + FORM_MB) * MB
    assert server.upload_cap() == (5 + FORM_MB) * MB


def test_an_uploads_session_is_its_users_while_it_lasts(server):
    """S13.7.6: an upload's session is read from its cookie before its body: the signed-in
    user's while the session lasts, nobody's once it has gone idle or for a token that is
    none."""
    from conftest import make_user, sign_in

    from moolakata import clock
    from moolakata.auth.sessions import COOKIE

    make_user(server, "jane")
    jane = sign_in(server, "jane")
    token = jane.cookies.get(COOKIE)
    me = jane.get("/ui/api/session").json()["user"]["id"]
    assert server.session_user(token) == me
    assert server.session_user("not a session") is None
    clock.fix(dt.datetime.now(dt.UTC) + dt.timedelta(hours=8, minutes=1))
    try:
        assert server.session_user(token) is None
    finally:
        clock.fix(None)


def test_the_apps_allowed_ranges_keep_every_other_address_from_ui_and_mcp(server, admin_client):
    """S16.14: Allowed to use the app guards `/ui` and `/mcp` with it; an address outside
    them is answered as for what doesn't exist, and `/healthz` answers any address. The test
    client calls from no address at all, which no range allows."""
    from conftest import new_client
    from edits import save_settings

    r = save_settings(admin_client, {"networkAppRanges": ["10.0.0.0/8"]})
    assert r.status_code == 200, r.text
    assert server.network_ranges()["app"] == ["10.0.0.0/8"]
    with new_client(server) as c:
        assert c.get("/ui/api/session").status_code == 404
        assert c.post("/mcp", json={}).status_code == 404
        assert c.get("/healthz").status_code == 200


def test_a_dev_servers_page_says_it_is_one(config):
    """S17.7: a dev server's page is marked as one (`mk-dev`), for the DEV pill every screen
    shows; an installed server's carries no mark."""
    import dataclasses

    from fastapi.testclient import TestClient

    from moolakata.app import create_app

    for dev, mark in ((True, "1"), (False, "")):
        server = Server(config=dataclasses.replace(config, dev=dev, port=37999), ready=True)
        with TestClient(create_app(server), base_url="http://mk.test") as c:
            page = c.get("/ui/").text
        assert f'<meta name="mk-dev" content="{mark}">' in page, dev


def test_the_app_serves_no_api_schema_or_docs_pages(bare_client):
    """S13.8, R3.9: the API's document is generated from the routes and shipped with the app,
    never served by the server: the app turns off the schema and each of its docs pages by
    name, so neither page comes back should the schema's be turned on."""
    app = bare_client.app
    assert (app.openapi_url, app.docs_url, app.redoc_url) == (None, None, None)
    served = {getattr(r, "path", None) for r in app.routes}
    assert not served & {"/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"}


def test_the_connectors_upload_is_held_to_the_import_limit_not_the_receipts(server):
    """S13.7.6, S16.8: a file the connector posts is held to Settings › Imports' size, with the
    form around it, even where the receipt limit is larger: past it, refused for its size
    before a byte is read."""
    from conftest import new_client

    from moolakata import settings

    with server.db.tx(unscoped="test") as s:
        settings.put(s, "importMaxMb", 3, SYSTEM)
        settings.put(s, "receiptMaxMb", 5, SYSTEM)
    cap = server.import_cap()
    headers = {"Content-Type": "multipart/form-data; boundary=x"}
    with new_client(server) as c:
        r = c.post("/connector/accounts/Acct_x/files", content=b"x" * (cap + 1), headers=headers)
        assert (r.status_code, r.json()["detail"]) == (413, "The request is larger than 4 MB.")
        r = c.post("/connector/accounts/Acct_x/files", content=b"x" * cap, headers=headers)
        assert r.status_code != 413


def test_behind_a_proxy_the_allowed_ranges_check_the_address_it_forwards(server, admin_client):
    """S16.14, S13.3: in proxy mode the address Allowed to use the app checks is the client's as
    a trusted proxy forwards it; a server serving TLS itself ignores what a request says it was
    forwarded for."""
    import dataclasses
    import ipaddress

    from conftest import new_client
    from edits import save_settings

    r = save_settings(admin_client, {"networkAppRanges": ["10.0.0.0/8"]})
    assert r.status_code == 200, r.text
    proxy = (ipaddress.ip_address("127.0.0.1"),)  # the test client's own address
    forwarded = {"X-Forwarded-For": "10.1.2.3"}
    server.config = dataclasses.replace(server.config, mode="proxy", trusted_proxies=proxy)

    def answer(c, **headers):
        r = c.get("/ui/api/session", headers=headers)
        return r.status_code, r.json()["code"]

    # Let through, the app asks for a sign-in; kept out, it answers as for nothing there.
    with new_client(server) as c:
        assert answer(c, **forwarded) == (401, "not-signed-in")
        assert answer(c) == (404, "not-found")
    server.config = dataclasses.replace(server.config, mode="tls")
    with new_client(server) as c:
        assert answer(c, **forwarded) == (404, "not-found")

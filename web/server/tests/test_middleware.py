import pytest
from fastapi.testclient import TestClient

from moolakata import words as msg
from moolakata.app import Server, create_app
from moolakata.config import Config


def test_every_response_carries_the_security_headers(bare_client):
    for path in ("/ui/", "/ui/api/none", "/healthz", "/demo"):
        h = bare_client.get(path).headers
        assert h["x-content-type-options"] == "nosniff"
        assert h["referrer-policy"] == "no-referrer"
        assert h["cross-origin-opener-policy"] == "same-origin"
        assert h["cross-origin-resource-policy"] == "same-origin"
        assert "camera=()" in h["permissions-policy"]
        assert "frame-ancestors 'none'" in h["content-security-policy"]
        assert "strict-transport-security" not in h


def test_tls_mode_adds_hsts(config):
    server = Server(config=Config(**{**config.__dict__, "mode": "tls"}), ready=True)
    with TestClient(create_app(server)) as c:
        assert c.get("/healthz").headers["strict-transport-security"] == "max-age=31536000"


def test_changes_need_the_apps_own_origin(bare_client):
    for headers in ({}, {"Origin": "https://evil.example"}, {"Origin": "http://mk.test.evil"}):
        r = bare_client.post("/ui/api/anything", json={}, headers=headers)
        assert r.status_code == 403, headers
        assert r.json()["code"] == "page-origin-refused"
        assert r.json()["detail"] == msg.text("page-origin-refused")
    r = bare_client.post("/ui/api/anything", json={}, headers={"Origin": "http://mk.test"})
    assert r.status_code == 404


def test_json_bodies_are_limited_to_1_mb(bare_client):
    big = b"[" + b"0," * 600_000 + b"0]"
    r = bare_client.post(
        "/ui/api/anything",
        content=big,
        headers={"Origin": "http://mk.test", "Content-Type": "application/json"},
    )
    assert r.status_code == 413


def test_healthz_says_starting_until_ready(config):
    server = Server(config=config)
    with TestClient(create_app(server)) as c:
        assert c.get("/healthz").status_code == 503
        server.ready = True
        assert c.get("/healthz").json()["status"] == "ok"


def test_forwarded_headers_only_from_trusted_proxies(config):
    import ipaddress

    from moolakata.middleware import ClientAddress

    seen = {}

    async def app(scope, receive, send):
        seen.update(client=scope["client"][0], scheme=scope["scheme"])

    import asyncio

    def call(peer, headers, trusted):
        mw = ClientAddress(app, "proxy", tuple(ipaddress.ip_address(t) for t in trusted))
        scope = {
            "type": "http",
            "client": (peer, 1),
            "scheme": "http",
            "headers": [(k.encode(), v.encode()) for k, v in headers.items()],
        }
        asyncio.run(mw(scope, None, None))
        return dict(seen)

    fwd = {"x-forwarded-for": "203.0.113.9, 10.0.0.2", "x-forwarded-proto": "https"}
    both = ["10.0.0.1", "10.0.0.2"]
    assert call("10.0.0.1", fwd, both) == {"client": "203.0.113.9", "scheme": "https"}
    # A proxy in the chain not named is the client: a range never stands in for it (S13.3).
    assert call("10.0.0.1", fwd, ["10.0.0.1"]) == {"client": "10.0.0.2", "scheme": "https"}
    assert call("10.0.0.3", fwd, ["10.0.0.1"]) == {"client": "10.0.0.3", "scheme": "http"}
    assert call("192.0.2.1", fwd, ["10.0.0.1"]) == {"client": "192.0.2.1", "scheme": "http"}


def test_an_outbound_client_always_verifies_tls():
    """TLS is never turned off (S11.1.3, S13.5): a server's own certificate is pinned instead."""
    import ssl

    import pytest

    from moolakata import net

    with pytest.raises(TypeError):
        net.Client(net.Guard(), verify=False)
    assert (
        net.Client(net.Guard())._transport._inner._pool._ssl_context.verify_mode
        == ssl.CERT_REQUIRED
    )
    pinned = net.Client(net.Guard(), pins=["ab" * 32])._transport._inner._pool._ssl_context
    assert pinned.verify_mode == ssl.CERT_NONE, "the key decides, checked after the handshake"


def test_uploads_in_flight_are_capped_per_caller(server, monkeypatch):
    # At most 100 MB arriving at once for one caller (S13.7.6), here a smaller cap.
    from conftest import make_user, sign_in

    from moolakata import middleware

    make_user(server, "jane")
    c = sign_in(server, "jane")
    monkeypatch.setattr(middleware, "IN_FLIGHT", 1000)
    r = c.post("/ui/api/documents", files={"file": ("big.png", b"x" * 5000)})
    assert r.status_code == 413 and r.json()["code"] == "too-large", "alone past it: its size"
    r = c.post("/ui/api/documents", files={"file": ("small.png", b"x" * 100)})
    assert r.status_code not in (413, 429), "the count is let go when a request ends"


def test_an_ipv6_address_counts_as_itself_never_with_its_neighbors():
    # S13.7.5.1: IPv6 is not supported (S13.5), so an IPv6 client counts as its own address,
    # however it is written, never grouped by its /64.
    from moolakata.ratelimit import address_key

    assert address_key("2001:db8:1:2::5") != address_key("2001:db8:1:2:ffff::1")
    assert address_key("2001:db8:1:2::5") == address_key("2001:0db8:1:2:0:0:0:5")
    assert address_key("2001:db8:1:2::5") != address_key("2001:db8:1:3::5")
    assert address_key("::ffff:192.0.2.7") == "192.0.2.7" == address_key("192.0.2.7")


def test_every_problem_is_logged_by_its_id_status_and_code(bare_client, caplog):
    # S13.7.8: a refusal's id is in the log with its status and code, never its detail.
    with caplog.at_level("INFO", logger="moolakata.errors"):
        r = bare_client.get("/ui/api/no-such-thing")
    assert r.status_code == 404
    line = f"problem {r.json()['errorId']} 404 resource-not-found"
    assert any(rec.getMessage() == line for rec in caplog.records), caplog.text


def test_a_refusal_before_the_app_is_logged_by_its_id_and_titled_as_a_routes(bare_client, caplog):
    # S13.7.8: the middleware's refusals are in the log by their id, as a route's are;
    # S13.8.3: one status, one title, whoever answers it.
    import asyncio
    import json

    from moolakata import errors, middleware

    with caplog.at_level("INFO", logger="moolakata.errors"):
        r = bare_client.post("/ui/api/x", json={}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403 and r.json()["title"] == errors.TITLES[403]
    line = f"problem {r.json()['errorId']} 403 page-origin-refused"
    assert any(rec.getMessage() == line for rec in caplog.records), caplog.text
    for status in (401, 404, 413, 429, 503):
        sent = []

        async def send(message, sent=sent):
            sent.append(message)

        asyncio.run(middleware._send_problem(status, "a-code", "Words.")(send))
        body = json.loads(sent[1]["body"])
        assert body["title"] == errors.TITLES[status], status
        assert sent[0]["headers"][0] == (b"content-type", b"application/problem+json")


def test_the_connectors_uploads_count_as_read_and_everyones_have_a_ceiling(monkeypatch):
    """S13.7.6: a call to /connector reserves nothing for what it says it carries, so a stranger's
    key header holds no budget (its route reads a body only once the paired connector's signature
    checks out); and all callers together have a ceiling."""
    import asyncio

    from moolakata import middleware

    monkeypatch.setattr(middleware, "IN_FLIGHT", 1000)
    monkeypatch.setattr(middleware, "IN_FLIGHT_ALL", 1500)
    answered = []

    async def app(scope, receive, send):  # an app that never reads the body
        await send({"type": "http.response.start", "status": 403, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    mw = middleware.BodyLimit(
        app, upload_limit=lambda: 10_000, session_user=lambda t: "u1" if t == "live" else None
    )

    async def sent(message):
        if message["type"] == "http.response.start":
            answered.append(message["status"])

    async def nothing():
        return {"type": "http.request", "body": b"", "more_body": False}

    def call(path, length, key="k", token="live"):
        scope = {
            "type": "http",
            "method": "POST",
            "path": path,
            "client": ("10.0.0.5", 1),
            "headers": [
                (b"content-type", b"multipart/form-data; boundary=x"),
                (b"content-length", str(length).encode()),
                (b"mk-conn-key", key.encode()),
                (b"cookie", f"mk_session={token}".encode()),
            ],
        }
        asyncio.run(mw(scope, nothing, sent))
        return answered[-1]

    # Declared lengths on /connector reserve nothing: each is answered by the route.
    for key in ("a", "b", "c"):
        assert call("/connector/v2/accounts/x/files", 900, key) == 403
    # Elsewhere, a declared length is held; past everyone's ceiling, refused at once.
    mw.in_flight = {"user:u2": 900}
    assert call("/ui/api/documents", 700) == 503  # everyone's ceiling
    mw.in_flight = {"user:u1": 900}
    assert call("/ui/api/documents", 200) == 429  # the user's own
    # An upload to /ui/api without a live session is refused on its headers.
    mw.in_flight = {}
    assert call("/ui/api/documents", 500, token="forged") == 401
    assert mw.in_flight == {}
    mw.in_flight = {}
    assert call("/ui/api/documents", 700) == 403


@pytest.mark.parametrize("mb", [1, 19, 20, 100])
def test_an_upload_is_counted_in_flight_whatever_its_size_limit(monkeypatch, mb):
    """S13.7.6: an upload is told by what it carries and where it goes, never by its limit's
    size: with Settings' larger limit at 19 MB (a limit of 20 MB, a linked server's JSON) or
    1 MB, a user's upload and the connector's statement still count against the 100 MB."""
    import asyncio

    from moolakata import middleware

    monkeypatch.setattr(middleware, "IN_FLIGHT", 1000)
    held = []

    async def app(scope, receive, send):  # reads the whole body, then answers
        while (await receive()).get("more_body"):
            pass
        held.append(dict(mw.in_flight))
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    limit = lambda: (mb + 1) * 1024 * 1024  # noqa: E731 - as app.upload_cap makes it
    mw = middleware.BodyLimit(app, limit, limit, session_user=lambda t: "u1")
    answered = []

    async def sent(message):
        if message["type"] == "http.response.start":
            answered.append(message["status"])

    def call(path, length, declare=True):
        body = [b"x" * (length // 2), b"x" * (length - length // 2)]

        async def receive():
            part = body.pop(0)
            return {"type": "http.request", "body": part, "more_body": bool(body)}

        headers = [(b"content-type", b"multipart/form-data; boundary=x")]
        if declare:
            headers.append((b"content-length", str(length).encode()))
        scope = {
            "type": "http",
            "method": "POST",
            "path": path,
            "client": ("10.0.0.5", 1),
            "headers": [*headers, (b"cookie", b"mk_session=live")],
        }
        asyncio.run(mw(scope, receive, sent))
        return answered[-1]

    assert call("/ui/api/documents", 600) == 200 and held[-1] == {"user:u1": 600}
    mw.in_flight = {"user:u1": 900}
    assert call("/ui/api/documents", 200) == 429, "the user's own 100 MB"
    mw.in_flight = {}
    assert call("/connector/v2/accounts/x/files", 600) == 200
    assert held[-1] == {"connector": 600}, "the connector's, counted as read"
    mw.in_flight = {"connector": 900}
    assert call("/connector/v2/accounts/x/files", 200) == 429
    # A linked server's JSON is no upload: never counted.
    mw.in_flight = {}
    assert mw.limit_for("/link/v1/exchange", "application/json") == (middleware.LINK_LIMIT, False)


def test_a_file_of_the_largest_size_fits_in_flight_and_one_past_it_is_refused_for_its_size():
    """S13.7.6, S16.8, S16.10: a statement or document may be up to 100 MB, and one of that size,
    with its form, fits in the 100 MB one user may have in flight; one past it is refused 413
    for its size, never 429 *wait*, which could never succeed: declared, or counted as it is
    read, as the connector's are."""
    import asyncio

    from moolakata import middleware, settings

    assert settings.DEFINITIONS["importMaxMb"].check(settings.FILE_MAX_MB) == 100
    assert settings.DEFINITIONS["documentMaxMb"].check(settings.FILE_MAX_MB) == 100
    for key in ("importMaxMb", "documentMaxMb"):
        with pytest.raises(settings.Invalid):
            settings.DEFINITIONS[key].check(settings.FILE_MAX_MB + 1)

    async def app(scope, receive, send):  # reads the whole body, then answers
        while (await receive()).get("more_body"):
            pass
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    cap = lambda: (settings.FILE_MAX_MB + 1) * 1024 * 1024  # noqa: E731 - as app.upload_cap
    mw = middleware.BodyLimit(app, cap, cap, session_user=lambda t: "u1")
    answered = []
    piece = b"x" * (1024 * 1024)

    async def sent(message):
        if message["type"] == "http.response.start":
            answered.append(message["status"])

    def call(path, size, declare=True):
        left = size

        async def receive():
            nonlocal left
            n = min(left, len(piece))
            left -= n
            return {"type": "http.request", "body": piece[:n], "more_body": left > 0}

        headers = [(b"content-type", b"multipart/form-data; boundary=x")]
        if declare:
            headers.append((b"content-length", str(size).encode()))
        scope = {
            "type": "http",
            "method": "POST",
            "path": path,
            "client": ("10.0.0.5", 1),
            "headers": [*headers, (b"cookie", b"mk_session=live")],
        }
        asyncio.run(mw(scope, receive, sent))
        return answered[-1]

    largest = settings.FILE_MAX_MB * 1024 * 1024 + 300  # the file and its form
    past = middleware.IN_FLIGHT + 1
    assert call("/ui/api/imports", largest) == 200
    assert call("/ui/api/imports", past) == 413
    assert call("/ui/api/imports", past, declare=False) == 413
    assert call("/connector/v2/accounts/x/files", largest) == 200
    assert call("/connector/v2/accounts/x/files", past) == 413
    assert mw.in_flight == {}


def test_an_upload_without_a_live_session_is_refused_before_its_body_is_read(server):
    """S13.7.6: through the whole app, a 5 MB upload with a forged session cookie is answered 401 on
    its headers; next to none of its body is read."""
    import asyncio

    from moolakata.app import create_app

    app = create_app(server)
    size, chunk = 5 * 1024 * 1024, 64 * 1024
    taken = 0
    statuses = []

    async def receive():
        nonlocal taken
        taken += chunk
        return {"type": "http.request", "body": b"x" * chunk, "more_body": taken < size}

    async def send(message):
        if message["type"] == "http.response.start":
            statuses.append(message["status"])

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/ui/api/documents",
        "raw_path": b"/ui/api/documents",
        "query_string": b"",
        "scheme": "http",
        "server": ("mk.test", 80),
        "client": ("127.0.0.1", 50000),
        "http_version": "1.1",
        "headers": [
            (b"host", b"mk.test"),
            (b"origin", b"http://mk.test"),
            (b"content-type", b"multipart/form-data; boundary=x"),
            (b"content-length", str(size).encode()),
            (b"cookie", b"mk_session=forged-not-a-session"),
        ],
    }
    asyncio.run(app(scope, receive, send))
    assert statuses == [401]
    assert taken <= chunk, "the body was not read"


def test_a_bodiless_post_without_a_length_needs_no_session():
    """A POST with neither a length nor a chunked body has no body (RFC 9112 §6.3), as curl sends
    the welcome's first step; a chunked one to /ui/api still needs a session."""
    import asyncio

    from moolakata import middleware

    answered = []

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    mw = middleware.BodyLimit(app, upload_limit=lambda: 10_000, session_user=lambda t: None)

    async def sent(message):
        if message["type"] == "http.response.start":
            answered.append(message["status"])

    async def nothing():
        return {"type": "http.request", "body": b"", "more_body": False}

    def call(headers):
        scope = {"type": "http", "method": "POST", "path": "/ui/api/welcome/phrase",
                 "client": ("127.0.0.1", 1), "headers": headers}  # fmt: skip
        asyncio.run(mw(scope, nothing, sent))
        return answered[-1]

    assert call([]) == 200
    assert call([(b"content-length", b"0")]) == 200
    assert call([(b"transfer-encoding", b"chunked")]) == 401


def _asgi(mw, path="/ui/api/documents", headers=(), body=(b"",), client=("10.0.0.5", 1)):
    """One request through a middleware, its body in the parts given: the response starts
    sent back, and the body sent after them."""
    import asyncio

    parts = list(body)
    out: list[dict] = []

    async def receive():
        part = parts.pop(0) if parts else b""
        return {"type": "http.request", "body": part, "more_body": bool(parts)}

    async def send(message):
        out.append(message)

    scope = {"type": "http", "method": "POST", "path": path, "client": client,
             "headers": [(k.encode(), v.encode()) for k, v in headers]}  # fmt: skip
    asyncio.run(mw(scope, receive, send))
    starts = [m for m in out if m["type"] == "http.response.start"]
    content = b"".join(m.get("body", b"") for m in out if m["type"] == "http.response.body")
    return starts, content


def _reading_app(answer_first=False):
    """An app that reads the whole body and answers 200; or answers first, then reads."""

    async def app(scope, receive, send):
        if answer_first:
            await send({"type": "http.response.start", "status": 200, "headers": []})
        while (await receive()).get("more_body"):
            pass
        if not answer_first:
            await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"" if answer_first else b"read"})

    return app


UPLOAD = ("content-type", "multipart/form-data; boundary=x")


def _refusal(starts, content):
    import json

    [start] = starts
    body = json.loads(content)
    return start["status"], body["code"], body["detail"], dict(start["headers"])


def test_each_refusal_of_a_body_says_its_status_code_and_words(monkeypatch):
    """S13.7.6: too large for its limit, an upload with no session, one user's uploads past
    theirs, and everyone's past the server's, each at its status, code and words."""
    from moolakata import middleware

    monkeypatch.setattr(middleware, "IN_FLIGHT", 3 * 1024 * 1024)
    monkeypatch.setattr(middleware, "IN_FLIGHT_ALL", 4 * 1024 * 1024)
    mw = middleware.BodyLimit(
        _reading_app(), lambda: 2 * 1024 * 1024, session_user=lambda t: "u1" if t == "s" else None
    )
    signed_in = ("cookie", "mk_session=s")
    status, code, detail, _ = _refusal(
        *_asgi(mw, headers=[("content-type", "application/json"), ("content-length", "1048577")])
    )
    assert (status, code, detail) == (
        413,
        "too-large",
        msg.text("too-large", {"what": "request", "megabytes": 1}),
    )
    status, code, detail, _ = _refusal(
        *_asgi(mw, headers=[UPLOAD, signed_in, ("content-length", str(2 * 1024 * 1024 + 1))])
    )
    assert (status, code, detail) == (
        413,
        "too-large",
        msg.text("too-large", {"what": "request", "megabytes": 2}),
    )
    status, code, detail, _ = _refusal(*_asgi(mw, headers=[UPLOAD, ("content-length", "10")]))
    assert (status, code, detail) == (
        401,
        "request-not-signed-in",
        msg.text("request-not-signed-in"),
    )
    mw.in_flight = {"user:u1": 2 * 1024 * 1024}
    status, code, detail, headers = _refusal(
        *_asgi(mw, headers=[UPLOAD, signed_in, ("content-length", str(1024 * 1024 + 1))])
    )
    assert (status, code) == (429, "uploads-in-flight")
    assert detail == msg.text("uploads-in-flight")
    assert headers[b"retry-after"] == b"10"
    mw.in_flight = {"user:u2": 3 * 1024 * 1024}
    status, code, detail, headers = _refusal(
        *_asgi(mw, headers=[UPLOAD, signed_in, ("content-length", str(1024 * 1024 + 1))])
    )
    assert (status, code) == (503, "uploads-busy")
    assert detail == msg.text("uploads-busy")
    assert headers[b"retry-after"] == b"30"


def test_uploads_counted_as_they_arrive_are_refused_past_everyones_ceiling(monkeypatch):
    """S13.7.6: a body with no length is counted as it is read: past every caller's ceiling it
    is refused 503 before the app answers; once the app has answered, nothing more is sent;
    either way its count is let go."""
    from moolakata import middleware

    monkeypatch.setattr(middleware, "IN_FLIGHT", 1000)
    monkeypatch.setattr(middleware, "IN_FLIGHT_ALL", 1500)
    chunked = ("transfer-encoding", "chunked")
    for answer_first, expected in ((False, 503), (True, 200)):
        mw = middleware.BodyLimit(_reading_app(answer_first), lambda: 10_000, session_user=str)
        mw.in_flight = {"user:u2": 1000}
        starts, content = _asgi(
            mw, headers=[UPLOAD, chunked, ("cookie", "mk_session=u1")], body=[b"x" * 300] * 3
        )
        assert [s["status"] for s in starts] == [expected]
        if answer_first:
            assert content == b"", "the answer was started: the refusal is not sent after it"
        assert mw.in_flight == {"user:u2": 1000}


def test_a_body_past_its_limit_or_its_callers_once_answered_sends_nothing_more(monkeypatch):
    from moolakata import middleware

    monkeypatch.setattr(middleware, "IN_FLIGHT", 1000)
    headers = [UPLOAD, ("transfer-encoding", "chunked"), ("cookie", "mk_session=u1")]
    mw = middleware.BodyLimit(_reading_app(answer_first=True), lambda: 600, session_user=str)
    starts, content = _asgi(mw, headers=headers, body=[b"x" * 400] * 2)
    assert [s["status"] for s in starts] == [200] and content == b""
    mw = middleware.BodyLimit(_reading_app(answer_first=True), lambda: 5000, session_user=str)
    mw.in_flight = {"user:u1": 900}
    starts, content = _asgi(mw, headers=headers, body=[b"x" * 400] * 2)
    assert [s["status"] for s in starts] == [200] and content == b""
    assert mw.in_flight == {"user:u1": 900}


def test_an_upload_to_a_link_counts_against_its_key_or_else_its_address():
    """S13.7.6: a sealed document to /link with no key header counts against the address it came
    from, or none named when there is none."""
    from moolakata import middleware

    held = []

    async def app(scope, receive, send):
        await receive()
        held.append(dict(mw.in_flight))
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    mw = middleware.BodyLimit(app, lambda: 10_000)
    sealed = [("content-type", "application/octet-stream"), ("content-length", "5")]
    _asgi(mw, "/link/v1/documents", sealed, [b"12345"])
    _asgi(mw, "/link/v1/documents", sealed, [b"12345"], client=None)
    _asgi(mw, "/link/v1/documents", [*sealed, ("mk-link-key", "k1")], [b"12345"])
    # Declared lengths are held for an address; a key's is counted as it is read.
    assert held == [{"address:10.0.0.5": 5}, {"address:-": 5}, {"key:k1": 5}]
    assert mw.in_flight == {}


def test_a_malformed_cookie_is_no_session():
    from moolakata import middleware

    assert middleware.BodyLimit._token({b"cookie": "mk_session=x; $Bad=1"}) is None
    assert middleware.BodyLimit._token({b"cookie": "mk_session=x"}) == "x"
    assert middleware.BodyLimit._token({}) is None


def test_the_forwarded_host_and_a_proxy_with_no_chain_are_taken_as_s13_3_says():
    """From a trusted proxy (S13.3): no X-Forwarded-For leaves the proxy the client, a proto
    other than http or https is left alone, and X-Forwarded-Host stands for Host."""
    import asyncio
    import ipaddress

    from moolakata.middleware import ClientAddress

    seen = {}

    async def app(scope, receive, send):
        seen.update(client=scope["client"][0], scheme=scope["scheme"], headers=scope["headers"])

    mw = ClientAddress(app, "proxy", (ipaddress.ip_address("10.0.0.1"),))
    headers = {"host": "proxy.lan", "x-forwarded-proto": "ws", "x-forwarded-host": "mk.example"}
    scope = {"type": "http", "client": ("10.0.0.1", 1), "scheme": "https",
             "headers": [(k.encode(), v.encode()) for k, v in headers.items()]}  # fmt: skip
    asyncio.run(mw(scope, None, None))
    assert seen["client"] == "10.0.0.1" and seen["scheme"] == "https"
    assert [v for k, v in seen["headers"] if k == b"host"] == [b"mk.example"]


def _forwarded(mode, kind="http", peer="10.0.0.1", scheme="http", **forwarded):
    """What the app sees of one connection through ClientAddress, 10.0.0.1 being the one
    trusted proxy: its client, scheme and Host. `x_forwarded_for=` and the like are headers."""
    import asyncio
    import ipaddress

    from moolakata.middleware import ClientAddress

    seen = {}

    async def app(scope, receive, send):
        host = [v.decode() for k, v in scope["headers"] if k == b"host"]
        seen.update(client=scope["client"][0], scheme=scope["scheme"], host=host)

    mw = ClientAddress(app, mode, (ipaddress.ip_address("10.0.0.1"),))
    headers = {"host": "proxy.lan", **{k.replace("_", "-"): v for k, v in forwarded.items()}}
    scope = {"type": kind, "client": (peer, 1), "scheme": scheme,
             "headers": [(k.encode(), v.encode()) for k, v in headers.items()]}  # fmt: skip
    asyncio.run(mw(scope, None, None))
    return seen


FORWARDED = {
    "x_forwarded_for": "203.0.113.9",
    "x_forwarded_proto": "https",
    "x_forwarded_host": "mk.example",
}


def test_tls_mode_believes_no_forwarded_header_even_from_a_listed_proxy():
    """S13.3: the forwarded headers are believed only in proxy mode; in tls mode the listener
    is the edge, so a proxy's list in the configuration changes nothing."""
    own = {"client": "10.0.0.1", "scheme": "http", "host": ["proxy.lan"]}
    assert _forwarded("tls", **FORWARDED) == own
    assert _forwarded("proxy", **FORWARDED) == {
        "client": "203.0.113.9",
        "scheme": "https",
        "host": ["mk.example"],
    }


def test_a_websockets_client_is_the_forwarded_one_as_a_requests_is():
    """S13.3 holds for every connection a proxy forwards, a websocket's as an HTTP request's."""
    assert _forwarded("proxy", "websocket", x_forwarded_for="203.0.113.9")["client"] == (
        "203.0.113.9"
    )


def test_the_first_forwarded_proto_and_host_are_taken_and_none_leaves_the_requests_own():
    """S13.3: of a list in X-Forwarded-Proto or -Host the first entry is taken; http is taken
    as https is; and a proxy that sends neither leaves the request's own scheme and Host."""
    several = _forwarded(
        "proxy", x_forwarded_proto="https, http", x_forwarded_host="mk.example, proxy2.lan"
    )
    assert (several["scheme"], several["host"]) == ("https", ["mk.example"])
    assert _forwarded("proxy", scheme="https", x_forwarded_proto="http")["scheme"] == "http"
    assert _forwarded("proxy", x_forwarded_for="203.0.113.9") == {
        "client": "203.0.113.9",
        "scheme": "http",
        "host": ["proxy.lan"],
    }


def test_a_hop_or_peer_that_isnt_an_address_is_never_a_trusted_proxy():
    """S13.3: the client is the right-most hop that isn't a trusted proxy, and only an address
    can be one: a hop the proxy couldn't name is the client, since anything left of it came
    from that client and could be forged; and a peer that isn't an address is believed in
    nothing it forwards."""
    assert _forwarded("proxy", x_forwarded_for="198.51.100.7, unknown")["client"] == "unknown"
    assert _forwarded("proxy", peer="testclient", **FORWARDED) == {
        "client": "testclient",
        "scheme": "http",
        "host": ["proxy.lan"],
    }


def test_a_refusal_before_the_app_carries_its_bodys_length():
    """A refusal answered before the app (S13.8.3) is framed as a route's is: its type and its
    body's length. Field names are read in any case, as every HTTP reader does (RFC 9110
    §5.1)."""
    from moolakata import middleware

    starts, content = _asgi(middleware.Locked(_reading_app(), lambda: "locked"), "/ui/api/x")
    [start] = starts
    headers = {k.lower(): v for k, v in start["headers"]}
    assert headers[b"content-type"] == middleware.PROBLEM.encode()
    assert headers[b"content-length"] == str(len(content)).encode()


def test_a_requests_confirmations_are_the_codes_its_header_lists():
    """S2.8.2: the header lists the questions a request confirms, comma-separated, blanks
    and spaces aside; a request without it confirms nothing."""
    import asyncio

    from moolakata.middleware import Confirmations
    from moolakata.store import commit_checks

    seen = []

    async def app(scope, receive, send):
        seen.append(commit_checks.confirmed.get())

    def confirmed(*headers):
        scope = {"type": "http", "headers": [(k.encode(), v.encode()) for k, v in headers]}
        asyncio.run(Confirmations(app)(scope, None, None))
        return seen[-1]

    listed = (commit_checks.HEADER, "question.filed-gains-changed, other-check,, ")
    assert confirmed(listed) == frozenset({"question.filed-gains-changed", "other-check"})
    assert confirmed(("x-other", "question.filed-gains-changed")) == frozenset()
    assert confirmed() == frozenset()


def test_an_address_that_isnt_one_is_outside_every_range():
    """S16.14: a client named by no address (a test client's) reaches only what is open to
    any address."""
    from moolakata.middleware import AddressRanges

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    mw = AddressRanges(app, lambda: {"app": ["10.0.0.0/8"]})
    status, code, detail, _ = _refusal(*_asgi(mw, "/ui/api/x", client=("testclient", 1)))
    assert (status, code, detail) == (404, "resource-not-found", msg.text("resource-not-found"))
    starts, _ = _asgi(mw, "/healthz", client=("testclient", 1))
    assert starts[0]["status"] == 200


def test_a_connection_with_no_client_address_is_outside_every_range():
    """S16.14: a connection the server can't place in the allowed ranges (ASGI's `client` is
    None, as on a Unix socket) is refused as one from outside them; what is open to any address
    still answers."""
    from moolakata.middleware import AddressRanges

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    mw = AddressRanges(app, lambda: {"app": ["10.0.0.0/8"]})
    starts, _ = _asgi(mw, "/healthz", client=None)
    assert starts[0]["status"] == 200
    status, code, detail, _ = _refusal(*_asgi(mw, "/ui/api/x", client=None))
    assert (status, code, detail) == (404, "resource-not-found", msg.text("resource-not-found"))


@pytest.mark.parametrize(
    ("state", "code", "detail", "retry"),
    [
        ("locked", "locked", msg.text("locked", {"at": "gate"}), b"30"),
        ("starting", "server-not-started", msg.text("server-not-started"), b"5"),
    ],
)
def test_a_locked_or_starting_server_answers_its_state_with_its_words(state, code, detail, retry):
    """S13.6: what isn't open while the server is locked or starting answers 503 with its
    state's code, its words, when to ask again and never kept; what is open passes."""
    from moolakata.middleware import Locked

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    mw = Locked(app, lambda: state)
    for path in ("/ui/api/accounts", "/link/v1/hello", "/connector/v2/hello", "/mcp"):
        status, got, words, headers = _refusal(*_asgi(mw, path))
        assert (status, got, words) == (503, code, detail), path
        assert headers[b"retry-after"] == retry and headers[b"cache-control"] == b"no-store"
    for path in ("/ui/api/unlock", "/ui/app.js", "/healthz", "/demo"):
        assert _asgi(mw, path)[0][0]["status"] == 200, path


def test_a_201_answered_in_parts_names_its_location_once_whole():
    """S13.8.4: the body of a 201 sent in parts is gathered before its Location is worked out."""
    import asyncio
    import re
    from types import SimpleNamespace

    from moolakata.middleware import Created

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 201, "headers": []})
        await send({"type": "http.response.body", "body": b'{"id": ', "more_body": True})
        await send({"type": "http.response.body", "body": b'"Prsn_1"}'})

    out = []

    async def send(message):
        out.append(message)

    readers = [re.compile("/ui/api/persons/[^/]+")]
    served = SimpleNamespace(state=SimpleNamespace(api_readers=readers))
    scope = {"type": "http", "method": "POST", "path": "/ui/api/persons", "app": served}
    asyncio.run(Created(app)(scope, None, send))
    assert out[0]["headers"] == [(b"location", b"/ui/api/persons/Prsn_1")]
    assert out[1] == {"type": "http.response.body", "body": b'{"id": "Prsn_1"}'}


def test_a_response_started_without_headers_still_carries_the_security_headers():
    """S13.7.7 on every response: an ASGI response start may leave out its headers (the ASGI
    spec's default is none), and it gets the same headers as one that lists them."""
    import asyncio

    from moolakata.middleware import APP_CSP, COMMON_HEADERS, SecurityHeaders

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200})
        await send({"type": "http.response.body", "body": b""})

    out = []

    async def send(message):
        out.append(message)

    asyncio.run(SecurityHeaders(app, tls=False)({"type": "http"}, None, send))
    headers = {k.lower(): v for k, v in out[0]["headers"]}
    assert headers == {b"content-security-policy": APP_CSP.encode(), **dict(COMMON_HEADERS)}


def test_a_websocket_from_outside_the_ranges_never_reaches_the_app():
    """S16.14 holds for every connection to a path it guards, a websocket's as an HTTP
    request's: from outside the ranges it never reaches the app; from inside it does."""
    import asyncio

    from moolakata.middleware import AddressRanges

    reached = []

    async def app(scope, receive, send):
        reached.append(scope["client"][0])

    async def send(message):
        pass

    mw = AddressRanges(app, lambda: {"app": ["10.0.0.0/8"]})
    for addr in ("192.0.2.1", "10.0.0.5"):
        scope = {"type": "websocket", "path": "/ui/api/events", "client": (addr, 1)}
        asyncio.run(mw(scope, None, send))
    assert reached == ["10.0.0.5"]


def test_a_change_whose_scope_names_no_scheme_is_checked_against_http():
    """S13.7.4: the app's own origin is the request's scheme and Host, and an ASGI scope that
    leaves out its scheme is http (the ASGI spec's default)."""
    import asyncio

    from moolakata.middleware import OriginCheck

    reached = []

    async def app(scope, receive, send):
        reached.append(True)

    async def send(message):
        pass

    for origin in ("http://mk.test", "https://mk.test"):
        headers = [(b"host", b"mk.test"), (b"origin", origin.encode())]
        scope = {"type": "http", "method": "POST", "path": "/ui/api/x", "headers": headers}
        asyncio.run(OriginCheck(app)(scope, None, send))
        assert reached == [True], origin


def test_a_statement_sent_by_the_connector_is_held_to_the_imports_size_and_others_to_uploads():
    """S13.7.6, S16.8: a multipart body to /connector is a statement, held to Settings ›
    Imports' size; one anywhere else is an upload, held to the upload size."""
    from moolakata.middleware import BodyLimit

    mw = BodyLimit(None, upload_limit=lambda: 10_000, import_limit=lambda: 30_000)
    multipart = "multipart/form-data; boundary=x"
    assert mw.limit_for("/connector/v2/accounts/x/files", multipart) == (30_000, True)
    assert mw.limit_for("/ui/api/documents", multipart) == (10_000, True)


def test_an_upload_without_a_session_cookie_is_no_ones_whatever_the_lookup_says():
    """S13.7.6: an upload to /ui/api counts against its signed-in user, and one carrying no
    session cookie has none: it is refused on its headers, the session lookup never asked."""
    from moolakata import middleware

    asked = []

    def anyone(token):
        asked.append(token)
        return "u1"

    mw = middleware.BodyLimit(_reading_app(), upload_limit=lambda: 10_000, session_user=anyone)
    status, code, _, _ = _refusal(*_asgi(mw, headers=(UPLOAD, ("content-length", "10"))))
    assert (status, code, asked) == (401, "request-not-signed-in", [])


def test_a_body_exactly_at_its_limit_is_taken_declared_or_counted():
    """S13.7.6: a body may be as large as its limit, whether it declares its length or is
    counted as it arrives; one byte past it is refused for its size."""
    from moolakata import middleware

    mw = middleware.BodyLimit(_reading_app(), lambda: 10_000, session_user=lambda t: "u1")
    signed_in = ("cookie", "mk_session=s")
    for size, expected in ((10_000, 200), (10_001, 413)):
        parts = [b"x" * 5_000, b"x" * (size - 5_000)]
        declared = [UPLOAD, signed_in, ("content-length", str(size))]
        chunked = [UPLOAD, signed_in, ("transfer-encoding", "chunked")]
        for headers in (declared, chunked):
            starts, _ = _asgi(mw, headers=headers, body=parts)
            assert [s["status"] for s in starts] == [expected], (size, headers[-1])
    assert mw.in_flight == {}


def test_a_body_past_64_kb_to_the_api_needs_a_session_and_one_of_64_kb_doesnt():
    """S13.7.6: any body past 64 KB to the app's API has its session checked on its headers,
    and so does one whose length isn't a number; one of 64 KB exactly doesn't."""
    from moolakata import middleware

    mw = middleware.BodyLimit(_reading_app(), lambda: 10_000, session_user=lambda t: None)
    json = ("content-type", "application/json")
    starts, _ = _asgi(mw, "/ui/api/x", [json, ("content-length", str(64 * 1024))])
    assert [s["status"] for s in starts] == [200]
    for length in (str(64 * 1024 + 1), "12x"):
        status, code, _, _ = _refusal(*_asgi(mw, "/ui/api/x", [json, ("content-length", length)]))
        assert (status, code) == (401, "request-not-signed-in"), length


def test_an_upload_holds_its_declared_length_at_once_unless_it_is_counted_as_it_arrives():
    """S13.7.6: a user's or an address's upload holds the length it declares before the app
    runs; the connector's and a linked server's key's, and a body of no declared length, hold
    nothing until their bytes arrive. Either way it holds what it carried once read."""
    from moolakata import middleware

    held = []

    async def app(scope, receive, send):
        held.append(dict(mw.in_flight))
        while (await receive()).get("more_body"):
            pass
        held.append(dict(mw.in_flight))
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    mw = middleware.BodyLimit(app, lambda: 10_000, session_user=lambda t: "u1")
    signed_in = ("cookie", "mk_session=s")
    sealed = ("content-type", "application/octet-stream")
    six = [b"x" * 300, b"x" * 300]
    cases = [
        ("/ui/api/documents", [UPLOAD, signed_in, ("content-length", "600")], "user:u1", 600),
        ("/ui/api/documents", [UPLOAD, signed_in, ("transfer-encoding", "chunked")], "user:u1", 0),
        ("/connector/v2/accounts/x/files", [UPLOAD, ("content-length", "600")], "connector", 0),
        ("/link/v1/documents", [sealed, ("content-length", "600"), ("mk-link-key", "k1")],
         "key:k1", 0),
        ("/link/v1/documents", [sealed, ("content-length", "600")], "address:10.0.0.5", 600),
    ]  # fmt: skip
    for path, headers, who, before in cases:
        held.clear()
        starts, _ = _asgi(mw, path, headers, six)
        assert [s["status"] for s in starts] == [200], who
        assert held == [{who: before}, {who: 600}], who
    assert mw.in_flight == {}


def test_a_body_longer_than_its_declared_length_holds_what_it_carried():
    """S13.7.6: an upload counts what has arrived: a body that carries more than it declared
    holds all it carried, no more."""
    from moolakata import middleware

    held = []

    async def app(scope, receive, send):
        while (await receive()).get("more_body"):
            pass
        held.append(dict(mw.in_flight))
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    mw = middleware.BodyLimit(app, lambda: 10_000, session_user=lambda t: "u1")
    headers = [UPLOAD, ("cookie", "mk_session=s"), ("content-length", "500")]
    _asgi(mw, headers=headers, body=[b"x" * 800])
    assert held == [{"user:u1": 800}]
    assert mw.in_flight == {}


def test_uploads_exactly_at_a_ceiling_are_taken_and_one_byte_past_refused(monkeypatch):
    """S13.7.6: a user's uploads in flight may reach their 100 MB and every caller's the
    server's 256 MB (here smaller), declared or counted as they arrive; one byte past is 429
    for the user's, 503 for everyone's."""
    from moolakata import middleware

    monkeypatch.setattr(middleware, "IN_FLIGHT", 1000)
    monkeypatch.setattr(middleware, "IN_FLIGHT_ALL", 1500)
    mw = middleware.BodyLimit(_reading_app(), lambda: 10_000, session_user=lambda t: "u1")
    signed_in = ("cookie", "mk_session=s")
    for others, past in (({"user:u2": 900}, 503), ({"user:u1": 400}, 429)):
        for size, expected in ((600, 200), (601, past)):
            parts = [b"x" * 300, b"x" * (size - 300)]
            declared = [UPLOAD, signed_in, ("content-length", str(size))]
            chunked = [UPLOAD, signed_in, ("transfer-encoding", "chunked")]
            for headers in (declared, chunked):
                mw.in_flight = dict(others)
                starts, _ = _asgi(mw, headers=headers, body=parts)
                assert [s["status"] for s in starts] == [expected], (others, size, headers[-1])
                assert mw.in_flight == others


def test_an_upload_past_its_users_share_as_it_arrives_is_told_to_wait():
    """S13.7.6: a body counted as it arrives that takes its user past their uploads in flight
    is refused before the app answers, as one declared past them is: 429, its code and words,
    and when to try again."""
    from moolakata import middleware

    mw = middleware.BodyLimit(_reading_app(), lambda: 10_000, session_user=lambda t: "u1")
    mw.in_flight = {"user:u1": middleware.IN_FLIGHT - 500}
    headers = [UPLOAD, ("cookie", "mk_session=s"), ("transfer-encoding", "chunked")]
    status, code, detail, sent = _refusal(*_asgi(mw, headers=headers, body=[b"x" * 501]))
    assert (status, code) == (429, "uploads-in-flight")
    assert detail == msg.text("uploads-in-flight")
    assert {k.lower(): v for k, v in sent.items()}[b"retry-after"] == b"10"
    assert mw.in_flight == {"user:u1": middleware.IN_FLIGHT - 500}


def test_an_upload_within_its_declared_length_is_never_refused_for_what_arrives_after_it(
    monkeypatch,
):
    """S13.7.6: what an upload declares is held for it before the app runs; while it reads no
    more than that, others' uploads arriving meanwhile never refuse it."""
    from moolakata import middleware

    monkeypatch.setattr(middleware, "IN_FLIGHT", 1000)
    monkeypatch.setattr(middleware, "IN_FLIGHT_ALL", 1500)

    async def app(scope, receive, send):
        mw.in_flight["user:u2"] = 1000  # another user's upload, counted as it arrives
        while (await receive()).get("more_body"):
            pass
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    mw = middleware.BodyLimit(app, lambda: 10_000, session_user=lambda t: "u1")
    headers = [UPLOAD, ("cookie", "mk_session=s"), ("content-length", "600")]
    starts, _ = _asgi(mw, headers=headers, body=[b"x" * 300, b"x" * 300])
    assert [s["status"] for s in starts] == [200]
    assert mw.in_flight == {"user:u2": 1000}


def test_two_uploads_of_one_user_at_once_each_let_go_only_what_it_held():
    """S13.7.6: one user's uploads in flight are counted together, and each that ends lets go
    of what it held alone, whichever ends first: the other's share stays held until it ends,
    and nothing is left once both have."""
    import asyncio

    from moolakata import middleware

    def scope(headers):
        encoded = [(k.encode(), v.encode()) for k, v in headers]
        return {"type": "http", "method": "POST", "path": "/ui/api/documents",
                "client": ("10.0.0.5", 1), "headers": encoded}  # fmt: skip

    def body(parts):
        parts = list(parts)

        async def receive():
            part = parts.pop(0) if parts else b""
            return {"type": "http.request", "body": part, "more_body": bool(parts)}

        return receive

    statuses = []

    async def send(message):
        if message["type"] == "http.response.start":
            statuses.append(message["status"])

    signed_in = ("cookie", "mk_session=s")
    chunked = [UPLOAD, signed_in, ("transfer-encoding", "chunked")]
    held = []

    def outer_app(inner_headers, inner_body):
        inner = []

        async def app(scope_, receive, send_):
            if not inner:
                # The other upload runs whole while this one is in flight, its body unread.
                inner.append(True)
                await mw(scope(inner_headers), body(inner_body), send)
                held.append(dict(mw.in_flight))
            while (await receive()).get("more_body"):
                pass
            await send_({"type": "http.response.start", "status": 200, "headers": []})
            await send_({"type": "http.response.body", "body": b""})

        return app

    cases = [
        # Neither held anything before its bytes arrived: the first to end lets go of all.
        (chunked, [b"x" * 300], chunked, [b"x" * 300], {}),
        (chunked, [b""], chunked, [b"x" * 300], {}),
        # The outer one's declared byte stays held after the inner one ends.
        ([UPLOAD, signed_in, ("content-length", "1")], [b"x"],
         [UPLOAD, signed_in, ("content-length", "600")], [b"x" * 600], {"user:u1": 1}),
    ]  # fmt: skip
    for outer, outer_body, inner, inner_body, between in cases:
        mw = middleware.BodyLimit(
            outer_app(inner, inner_body), lambda: 10_000, session_user=lambda t: "u1"
        )
        statuses.clear()
        held.clear()
        asyncio.run(mw(scope(outer), body(outer_body), send))
        assert statuses == [200, 200] and held == [between], (outer_body, inner_body)
        assert mw.in_flight == {}, (outer_body, inner_body)


def test_a_signed_in_requests_log_line_names_its_user(admin_client, server, caplog):
    """S13.7.9: a request's log line is its route, outcome and user id; a signed-in caller's
    request names the user it was made as."""
    from sqlalchemy import select

    from moolakata.store.entities.users import User

    with server.db.read(unscoped="test") as s:
        admin = s.scalar(select(User.id).where(User.username == "admin"))
    with caplog.at_level("INFO", logger="moolakata.access"):
        assert admin_client.get("/ui/api/session").status_code == 200
    [line] = [r.getMessage() for r in caplog.records if r.name == "moolakata.access"]
    assert line.split()[:4] == ["GET", "/ui/api/session", "200", admin]


def test_a_route_that_raises_is_logged_with_the_500_its_client_gets(caplog):
    """S13.7.9: a request's line carries the status its client got. A route that raises before
    answering gets errors.on_error's 500 (sent outside the access log), so its line says 500;
    one that raises after its answer began keeps that answer's status. The error goes on to
    the handler either way."""
    import asyncio

    from moolakata.middleware import AccessLog

    def app(started: bool):
        async def run(scope, receive, send):
            if started:
                await send({"type": "http.response.start", "status": 200, "headers": []})
            raise RuntimeError("boom")

        return run

    async def send(message):
        pass

    lines = []
    for started in (False, True):
        scope = {"type": "http", "method": "GET", "path": "/ui/api/x", "state": {}}
        caplog.clear()
        with caplog.at_level("INFO", logger="moolakata.access"), pytest.raises(RuntimeError):
            asyncio.run(AccessLog(app(started))(scope, None, send))
        [line] = [r.getMessage() for r in caplog.records if r.name == "moolakata.access"]
        lines.append(line.split()[:4])
    assert lines == [["GET", "/ui/api/x", "500", "-"], ["GET", "/ui/api/x", "200", "-"]]


def _cookie(token, app_headers=((b"content-type", b"application/json"),)):
    """One response through SessionCookie with the route having asked for `token` (None: no
    change): the response's headers, and its Set-Cookie split into the cookie's name and
    value and its attributes, whose names (and SameSite's value) a browser reads in any case
    (RFC 6265 §5.2)."""
    import asyncio

    from moolakata.middleware import SessionCookie

    async def app(scope, receive, send):
        if token is not None:
            scope["state"]["set_cookie"] = token
        await send({"type": "http.response.start", "status": 200, "headers": list(app_headers)})
        await send({"type": "http.response.body", "body": b""})

    out = []

    async def send(message):
        out.append(message)

    scope = {"type": "http", "path": "/ui/api/session", "state": {}}
    asyncio.run(SessionCookie(app, max_age=lambda: 2_592_000)(scope, None, send))
    headers = [(k.lower(), v) for k, v in out[0]["headers"]]
    cookies = [v.decode() for k, v in headers if k == b"set-cookie"]
    if not cookies:
        return headers, None, None
    [cookie] = cookies
    first, *rest = cookie.split("; ")
    attributes = {}
    for part in rest:
        name, _, value = part.partition("=")
        attributes[name.lower()] = value.lower() if name.lower() == "samesite" else value
    return headers, first, attributes


def test_a_session_cookie_is_http_only_secure_strict_and_kept_to_ui_for_its_lifetime():
    """S13.7.1: the cookie a sign-in sets is `mk_session`, HttpOnly, Secure, SameSite=Strict,
    Path=/ui, its Max-Age the absolute lifetime; set beside the response's own headers."""
    headers, first, attributes = _cookie("tok")
    assert first == "mk_session=tok"
    assert attributes == {
        "path": "/ui",
        "max-age": "2592000",
        "httponly": "",
        "secure": "",
        "samesite": "strict",
    }
    assert headers[0] == (b"content-type", b"application/json")
    assert _cookie(None) == ([(b"content-type", b"application/json")], None, None)


def test_signing_out_clears_the_session_cookie_where_it_was_set():
    """S13.7.1: signing out sends the same cookie, `mk_session` at Path=/ui, empty and gone at
    once, so the browser drops the one it holds (a cookie's name and path are matched
    exactly)."""
    headers, first, attributes = _cookie("")
    assert first == "mk_session="
    assert attributes == {
        "path": "/ui",
        "max-age": "0",
        "httponly": "",
        "secure": "",
        "samesite": "strict",
    }
    assert headers[0] == (b"content-type", b"application/json")


def test_a_websocket_to_a_locked_server_never_reaches_the_app():
    """S13.6 holds for every connection: while the server is locked, a websocket to what
    isn't open never reaches the app; once open, it does."""
    import asyncio

    from moolakata.middleware import Locked

    reached = []

    async def app(scope, receive, send):
        reached.append(scope["path"])

    async def send(message):
        pass

    for state in ("locked", "starting", None):
        scope = {"type": "websocket", "path": "/ui/api/events"}
        asyncio.run(Locked(app, lambda state=state: state)(scope, None, send))
    assert reached == ["/ui/api/events"]


def test_a_records_location_is_its_lists_path_and_id_with_or_without_a_trailing_slash():
    """S13.8.4: a 201's Location is worked out from the path it was posted to, the same
    whether that path ends in a slash or not."""
    from moolakata.middleware import location_of

    made = b'{"id": "Prsn_1"}'
    assert location_of("/ui/api/persons/", made) == "/ui/api/persons/Prsn_1"
    book = b'{"id": "TxBk_1", "filings": []}'
    assert location_of("/ui/api/tax-books/TxBk_1/filings/", book) == "/ui/api/tax-books/TxBk_1"
    assert location_of("/ui/api/rules/", b'{"items": []}') == "/ui/api/rules"


def test_an_answer_naming_no_record_by_its_id_gets_its_lists_location():
    """S13.8.4: a 201 whose answer names no record by an id (none, an empty one, one that
    isn't text, or an answer that isn't an object) is read at its list."""
    from moolakata.middleware import location_of

    for body in (b"", b"[]", b'{"id": ""}', b'{"id": 5}', b'{"id": true}', b"not json"):
        assert location_of("/ui/api/rules", body) == "/ui/api/rules", body


def _created(*messages, readers=("/ui/api/persons/[^/]+",)):
    """The messages a 201 of the given ones becomes through Created, for a POST to persons."""
    import asyncio
    import re
    from types import SimpleNamespace

    from moolakata.middleware import Created

    async def app(scope, receive, send):
        for m in messages:
            await send(m)

    out = []

    async def send(message):
        out.append(message)

    served = SimpleNamespace(state=SimpleNamespace(api_readers=[re.compile(r) for r in readers]))
    scope = {"type": "http", "method": "POST", "path": "/ui/api/persons", "app": served}
    asyncio.run(Created(app)(scope, None, send))
    return out


def test_a_201_started_without_headers_or_ended_without_a_body_part_still_names_its_location():
    """S13.8.4 on every 201: an ASGI response start may leave out its headers and a body part
    its bytes (the ASGI spec's defaults are none and empty); the Location is worked out from
    the body as sent."""
    out = _created(
        {"type": "http.response.start", "status": 201},
        {"type": "http.response.body", "body": b'{"id": "Prsn_1"}', "more_body": True},
        {"type": "http.response.body"},
    )
    assert out == [
        {
            "type": "http.response.start",
            "status": 201,
            "headers": [(b"location", b"/ui/api/persons/Prsn_1")],
        },
        {"type": "http.response.body", "body": b'{"id": "Prsn_1"}'},
    ]


def test_a_201_keeps_its_own_headers_beside_the_location_it_is_given():
    """S13.8.4: the Location is added to a 201's headers, never in place of them."""
    out = _created(
        {"type": "http.response.start", "status": 201,
         "headers": [(b"content-type", b"application/json")]},
        {"type": "http.response.body", "body": b'{"id": "Prsn_1"}'},
    )  # fmt: skip
    assert out[0]["headers"] == [
        (b"content-type", b"application/json"),
        (b"location", b"/ui/api/persons/Prsn_1"),
    ]


def test_a_session_cookie_rides_on_a_response_started_without_headers():
    """S13.7.1: an ASGI response start may leave out its headers (the ASGI spec's default is
    none); the cookie a route asked for is still set, the only header."""
    import asyncio

    from moolakata.middleware import SessionCookie

    async def app(scope, receive, send):
        scope["state"]["set_cookie"] = "tok"
        await send({"type": "http.response.start", "status": 200})
        await send({"type": "http.response.body", "body": b""})

    out = []

    async def send(message):
        out.append(message)

    scope = {"type": "http", "path": "/ui/api/session", "state": {}}
    asyncio.run(SessionCookie(app, max_age=lambda: 60)(scope, None, send))
    [(name, value)] = out[0]["headers"]
    assert name == b"set-cookie" and value.startswith(b"mk_session=tok; ")


def test_a_routes_own_security_header_is_kept_and_never_doubled():
    """S13.7.7: a header of the common set a route sets itself, whatever its case, is the
    one sent, once; the rest of the set is added beside it."""
    import asyncio

    from moolakata.middleware import COMMON_HEADERS, SecurityHeaders

    async def app(scope, receive, send):
        own = [(b"Referrer-Policy", b"same-origin")]
        await send({"type": "http.response.start", "status": 200, "headers": own})
        await send({"type": "http.response.body", "body": b""})

    out = []

    async def send(message):
        out.append(message)

    asyncio.run(SecurityHeaders(app, tls=False)({"type": "http"}, None, send))
    names = [k.lower() for k, _ in out[0]["headers"]]
    assert sorted(names) == sorted({b"content-security-policy", *(k for k, _ in COMMON_HEADERS)})
    assert out[0]["headers"][0] == (b"Referrer-Policy", b"same-origin")


def test_a_first_upload_of_all_a_caller_may_have_in_flight_is_taken():
    """S13.7.6: a caller with nothing in flight may send one upload of exactly the 100 MB (or
    largest document's) they may have in flight at once; it is held for them while it runs and
    let go after."""
    from moolakata import middleware

    mw = middleware.BodyLimit(_reading_app(), lambda: middleware.IN_FLIGHT)
    starts, _ = _asgi(
        mw, path="/link/documents", headers=[UPLOAD, ("content-length", str(middleware.IN_FLIGHT))]
    )
    assert [m["status"] for m in starts] == [200]
    assert mw.in_flight == {}


# A client that left before its answer was sent (S13.7.9): the listener says so only when the
# answer is written, by the write raising.


def _left_at(kind: str):
    """A listener's send that raises, as Hypercorn's does to a client gone, at the first
    message of `kind`; what it was sent before that."""
    from hypercorn.utils import ClientDisconnectedError

    sent: list[dict] = []

    async def send(message):
        if message["type"] == kind:
            raise ClientDisconnectedError()
        sent.append(message)

    return send, sent


async def _nothing():
    return {"type": "http.request", "body": b"", "more_body": False}


@pytest.mark.parametrize("kind", ["http.response.start", "http.response.body"])
@pytest.mark.parametrize("raised", ["the write's own", "a stream's"])
def test_a_request_whose_client_left_ends_quietly(kind, raised):
    """Whether the app lets the write's error out or a stream turns it into Starlette's
    ClientDisconnect, at the answer's start or in its body, the request just ends."""
    import asyncio

    from starlette.requests import ClientDisconnect

    from moolakata import middleware

    async def app(scope, receive, send):
        try:
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"x", "more_body": False})
        except OSError:
            if raised == "a stream's":
                raise ClientDisconnect() from None
            raise

    send, sent = _left_at(kind)
    asyncio.run(middleware.ClientGone(app)({"type": "http"}, _nothing, send))
    assert [m["type"] for m in sent] == (
        [] if kind == "http.response.start" else [kind[:-4] + "start"]
    )


@pytest.mark.parametrize("error", [RuntimeError("a route's bug"), OSError("a disk's error")])
def test_an_error_with_the_client_still_there_is_raised(error):
    """Any error but one after a write to a client gone still reaches the error handler, an
    OSError of the app's own among them."""
    import asyncio

    from moolakata import middleware

    async def app(scope, receive, send):
        raise error

    send, _ = _left_at("never")
    with pytest.raises(type(error)):
        asyncio.run(middleware.ClientGone(app)({"type": "http"}, _nothing, send))


def test_the_server_logs_no_error_for_a_client_that_left(config, caplog):
    """The whole app, as the listener runs it: an answer whose client left is its access line
    only, never an unhandled error (errors.on_error) or a refusal of 500."""
    import asyncio

    from moolakata.app import Server, create_app

    app = create_app(Server(config=config, ready=True))
    scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.5"},
             "http_version": "2", "method": "GET", "scheme": "https", "path": "/healthz",
             "raw_path": b"/healthz", "query_string": b"", "root_path": "",
             "headers": [(b"host", b"mk.test")], "client": ("127.0.0.1", 1),
             "server": ("127.0.0.1", 37373), "state": {}}  # fmt: skip
    send, _ = _left_at("http.response.start")
    with caplog.at_level("INFO"):
        asyncio.run(app(scope, _nothing, send))
    assert [r.getMessage() for r in caplog.records if r.levelname != "INFO"] == []
    assert any(r.getMessage().startswith("GET /healthz 200") for r in caplog.records)

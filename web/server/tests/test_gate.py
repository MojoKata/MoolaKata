"""The gate every signed call passes (links/gate.py; requirements S13.7.5.4, S13.7.6;
link-protocol.md §3, connector/protocol.md §3), on its axes: each way a call can fail its checks
× each protocol × each kind of body. A refused call is refused before a byte of its body is
read and leaves no trace: nothing counted against the key it names, no upload held, no file
written, no row added. A body that takes longer than the clocks allow is still taken: its time
is checked when it arrives. Then every signed route of both routers: each goes through the
gate, and a forged call naming a real key leaves no trace on any of them."""

import itertools
import time

import pytest
from conftest import LOOPBACK, ORIGIN, new_client
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from starlette.requests import Request
from starlette.routing import Route
from test_connector import FakeConnector, admin, pair_code, paired  # noqa: F401

from moolakata import exactjson, ids, middleware, tandem
from moolakata.connector import routes as connector_routes
from moolakata.ids import SYSTEM
from moolakata.links import keys, signing
from moolakata.links import routes as link_routes
from moolakata.store.entities.links import Link
from moolakata.store.tables._base import metadata

DOCUMENT = "Docmt_" + "0" * 26  # a delivered document's id, named in the signed path
ATTACKS = (
    "unsigned",
    "bad-signature",
    "unknown-key",
    "replayed",
    "stale",
    "too-large",
    "mismatch",
    "wrong-type",
)
KINDS = (("link", "json"), ("link", "file"), ("connector", "json"), ("connector", "multipart"))
EXPECTED = {
    "unsigned": "unsigned",
    "bad-signature": "bad-signature",
    "replayed": "replayed",
    "stale": "clock-skew",
    "too-large": "too-large",
    "mismatch": "bad-signature",
    "wrong-type": "type-unsupported",
}


class Side:
    """One protocol's caller, as the server knows it: a key it trusts, the paths a body kind
    goes to, and how its calls are counted."""

    def __init__(self, protocol, srv, client, key, counted):
        self.protocol, self.srv, self.client, self.key, self.counted = (
            protocol,
            srv,
            client,
            key,
            counted,
        )
        self.scheme = signing.LINK if protocol == "link" else signing.CONN
        self.kind = link_routes.KIND if protocol == "link" else connector_routes.KIND
        self.fp = keys.own_public(srv)[1]

    def path(self, body_kind: str) -> str:
        return {
            ("link", "json"): "/link/v1/ping",
            ("link", "file"): "/link/v1/deliver?file=" + DOCUMENT,
            ("connector", "json"): "/connector/report",
            ("connector", "multipart"): "/connector/accounts/Acct_x/files",
        }[(self.protocol, body_kind)]

    def content_type(self, body_kind: str) -> str:
        return {
            "json": "application/json",
            "file": "application/octet-stream",
            "multipart": "multipart/form-data; boundary=b",
        }[body_kind]

    def body(self, body_kind: str) -> bytes:
        if body_kind == "json":
            return b"{}"
        if body_kind == "file":
            return b"s" * 200_000  # sealed bytes, as a document crosses
        return b'--b\r\nContent-Disposition: form-data; name="meta"\r\n\r\n{}\r\n--b--\r\n'

    def headers(self, path, body, key=None, named=None, now=None, digest=None, body_kind="json"):
        key = key or self.key
        signed = signing.sign_request(key, "POST", path, body, self.fp, now=now, scheme=self.scheme)
        h = {
            **signed.headers,
            self.scheme.h("Body-SHA256"): digest or signed.body_hash,
            # The link's protocol, or the connector's release (connector/protocol.md §5).
            **(
                {self.scheme.h("Protocol"): str(self.kind.protocol)}
                if self.kind.protocol is not None
                else {tandem.HEADER: tandem.ours()}
            ),
            "Content-Type": self.content_type(body_kind),
        }
        if named is not None:
            h[self.scheme.h("Key")] = keys.b64(keys.raw_public(named.public_key()))
        return h

    def limit_count(self) -> int:
        return self.kind.limit(self.srv).count(self.counted)


@pytest.fixture
def link_side(server):
    key = Ed25519PrivateKey.generate()
    with server.db.tx(unscoped="test") as s:
        row = Link(
            createdById=SYSTEM,
            id=ids.new_id("Link"),
            state="active",
            role="inviter",
            address="https://peer.test",
            peerKey=keys.b64(keys.raw_public(key.public_key())),
        )
        s.add(row)
        link_id = row.id
    with new_client(server) as c:
        yield Side("link", server, c, key, link_id)


@pytest.fixture
def connector_side(server, paired, client):  # noqa: F811
    return Side(
        "connector", server, client, paired.key, keys.b64(keys.raw_public(paired.key.public_key()))
    )


@pytest.fixture
def side(request):
    return request.getfixturevalue(f"{request.param}_side")


@pytest.fixture
def reads(monkeypatch):
    """The paths whose body was read, by any route or the gate."""
    seen: list[str] = []
    stream, body = Request.stream, Request.body

    async def streamed(self):
        seen.append(self.url.path)
        async for chunk in stream(self):
            yield chunk

    async def bodied(self):
        seen.append(self.url.path)
        return await body(self)

    monkeypatch.setattr(Request, "stream", streamed)
    monkeypatch.setattr(Request, "body", bodied)
    return seen


def body_limit(client) -> middleware.BodyLimit:
    layer = client.app.middleware_stack
    while layer is not None and not isinstance(layer, middleware.BodyLimit):
        layer = getattr(layer, "app", None)
    assert layer is not None
    return layer


def trace(side: Side) -> dict:
    """What a call can leave behind: its count against the key, uploads held, files under the
    data folder (the databases' own files aside), and every table's rows."""
    files = sorted(
        str(p.relative_to(side.srv.config.data_dir))
        for p in side.srv.config.data_dir.rglob("*")
        if p.is_file() and ".db" not in p.name and "keyring" not in str(p)
    )
    with side.srv.db.read(unscoped="test") as s:
        rows = {
            t.name: s.execute(t.select().with_only_columns(t.c[0])).all().__len__()
            for t in metadata.sorted_tables
        }
    side.client.get("/healthz")  # the middleware is built at the first call
    return {
        "limit": side.limit_count(),
        "in flight": dict(body_limit(side.client).in_flight),
        "files": files,
        "rows": rows,
    }


def attack(side: Side, kind: str, how: str):
    path, body = side.path(kind), side.body(kind)
    stranger = Ed25519PrivateKey.generate()
    if how == "unsigned":
        h = {
            side.scheme.h("Key"): keys.b64(keys.raw_public(side.key.public_key())),
            "Content-Type": side.content_type(kind),
        }
        return side.client.post(path, content=body, headers=h)
    if how == "bad-signature":
        h = side.headers(path, body, key=stranger, named=side.key, body_kind=kind)
        return side.client.post(path, content=body, headers=h)
    if how == "unknown-key":
        return side.client.post(
            path, content=body, headers=side.headers(path, body, key=stranger, body_kind=kind)
        )
    if how == "stale":
        h = side.headers(path, body, now=time.time() - 61, body_kind=kind)
        return side.client.post(path, content=body, headers=h)
    if how == "too-large":
        h = side.headers(path, body, body_kind=kind)
        h["Content-Length"] = str(10 * 1024**3)  # says more than any path takes
        return side.client.post(path, content=body, headers=h)
    if how == "mismatch":
        h = side.headers(path, body, body_kind=kind)
        return side.client.post(path, content=body[:-1] + b"!", headers=h)
    if how == "wrong-type":
        h = side.headers(path, body, body_kind=kind)
        h["Content-Type"] = "text/plain"
        return side.client.post(path, content=body, headers=h)
    raise AssertionError(how)


@pytest.mark.parametrize(
    ("side", "kind", "how"),
    [(p, k, a) for (p, k), a in itertools.product(KINDS, ATTACKS)],
    indirect=["side"],
)
def test_a_call_that_fails_the_gate_leaves_no_trace(side, kind, how, reads):
    before = trace(side)
    if how == "replayed":
        path, body = side.path(kind), side.body(kind)
        h = side.headers(path, body, body_kind=kind)
        side.client.post(path, content=body, headers=h)  # the call itself, taken
        before, reads[:] = trace(side), []
        r = side.client.post(path, content=body, headers=h)
    else:
        r = attack(side, kind, how)
    after = trace(side)
    code = r.json()["code"]
    if how == "unknown-key":
        assert code == ("not-linked" if side.protocol == "link" else "not-paired")
    else:
        assert code == EXPECTED[how], r.text
    assert r.status_code in (403, 413, 415), r.text
    if how == "mismatch":
        # Signed by the real key over another body: counted against it, read, and refused.
        assert after["limit"] == before["limit"] + 1
        assert reads, "read, since its signature checked"
        after["limit"] = before["limit"]
    else:
        assert reads == [], "refused before a byte of the body was read"
    assert after == before, "no trace"
    signed = side.scheme.lower("signature") in {k.lower() for k in r.headers}
    if how in ("unsigned", "too-large"):
        assert not signed, "refused before it was a call: unsigned"
    else:
        assert signed, "a refusal is signed to the call, so it can be told from a forgery"


@pytest.mark.parametrize(("side", "kind"), KINDS, indirect=["side"])
def test_a_body_that_takes_longer_than_the_clocks_allow_is_taken(side, kind, monkeypatch):
    """The call's time is checked when its headers arrive; its body may then take as
    long as the line needs. Here each piece of it moves the server's clock 30 seconds."""
    if (side.protocol, kind) not in KINDS:
        pytest.skip("not a body this protocol sends")
    path, body = side.path(kind), side.body(kind)
    if kind == "json":
        body = b'{"note":"' + b"x" * 600 + b'"}'  # enough to come in three pieces
    h = side.headers(path, body, body_kind=kind)
    offset = [0.0]
    real = time.time

    class Clock:
        @staticmethod
        def time():
            return real() + offset[0]

    monkeypatch.setattr(signing, "time", Clock)

    def pieces():
        third = -(-len(body) // 3)
        for i in range(0, len(body), third):
            offset[0] += 30
            yield body[i : i + third]

    r = side.client.post(path, content=pieces(), headers=h)
    assert offset[0] >= 90
    assert r.json().get("code") not in ("clock-skew", "bad-signature", "unsigned"), r.text


def signed_routes():
    for router in (link_routes.router, connector_routes.router):
        for route in router.routes:
            if isinstance(route, Route) and route.methods & {"POST"}:
                yield route


def test_every_signed_route_goes_through_the_gate():
    """A route written without the gate would read its body before its signature."""
    named = [r.path for r in signed_routes()]
    assert len(named) == 14, named
    for route in signed_routes():
        assert getattr(route.endpoint, "gate", None) is not None, route.path
    for router in (link_routes.router, connector_routes.router):
        for route in router.routes:
            if isinstance(route, Route) and route.methods == {"GET"}:
                assert route.path.endswith("/hello"), "only the hello is unsigned"


@pytest.mark.parametrize("protocol", ["link", "connector"])
def test_a_forged_call_naming_a_real_key_leaves_no_trace_on_any_route(protocol, request, reads):
    side = request.getfixturevalue(f"{protocol}_side")
    reads.clear()  # the pairing and the admin's sign-in, setting up
    prefix = "/link/" if protocol == "link" else "/connector/"
    stranger = Ed25519PrivateKey.generate()
    for route in signed_routes():
        if not route.path.startswith(prefix):
            continue
        path = route.path.replace("{connection_id}", "Conn_x").replace("{account_id}", "Acct_x")
        body = exactjson.dumps({}).encode()
        before = trace(side)
        h = side.headers(path, body, key=stranger, named=side.key)
        r = side.client.post(path, content=body, headers=h)
        assert r.json()["code"] == "bad-signature", (path, r.text)
        assert reads == [], path
        after = trace(side)
        assert after == before, (
            path,
            {k: (before[k], after[k]) for k in before if before[k] != after[k]},
        )


@pytest.mark.parametrize("protocol", ["link", "connector"])
def test_a_routes_work_never_holds_the_event_loop(protocol, request, monkeypatch):
    """S13: while one call's work runs (here held until the test lets it go), the
    server answers others. Two calls in flight at once, in the process; the test waits on
    events, never on a clock."""
    import asyncio
    import threading

    import httpx

    from moolakata.connector import manage as connector_manage
    from moolakata.links import manage as link_manage

    side = request.getfixturevalue(f"{protocol}_side")
    started, release = threading.Event(), threading.Event()

    def held(*args, **kw):
        started.set()
        assert release.wait(30), "let go by the test"
        return {}

    if protocol == "link":
        monkeypatch.setattr(link_manage, "answer_exchange", held)
        path = "/link/v1/exchange"
    else:
        monkeypatch.setattr(connector_manage, "apply_report", held)
        path = "/connector/report"
    body = b"{}"
    h = side.headers(path, body)

    async def both():
        transport = httpx.ASGITransport(app=side.client.app, client=LOOPBACK)
        async with httpx.AsyncClient(transport=transport, base_url=ORIGIN) as c:
            call = asyncio.create_task(c.post(path, content=body, headers=h))
            assert await asyncio.to_thread(started.wait, 30), "the call's work began"
            health = await asyncio.wait_for(c.get("/healthz"), 30)
            release.set()
            return health, await asyncio.wait_for(call, 30)

    health, answered = asyncio.run(both())
    assert health.status_code == 200, "answered while the other call's work ran"
    assert answered.status_code == 200, answered.text


@pytest.mark.parametrize(
    "query", ["", "?file=not-a-file", f"?file={DOCUMENT}&file={DOCUMENT}", f"?id={DOCUMENT}"]
)
def test_a_file_delivered_without_its_id_is_refused_as_the_protocol_says(link_side, query):
    # link-protocol.md §7: `file-refused`, signed, when the path's `file` isn't one file id.
    path, body = "/link/v1/deliver" + query, link_side.body("file")
    h = link_side.headers(path, body, body_kind="file")
    r = link_side.client.post(path, content=body, headers=h)
    assert r.status_code == 403 and r.json()["code"] == "file-refused"


def test_a_delivered_files_name_is_inside_its_signature(link_side):
    # link-protocol.md §4.3: a document's id changed on the way (a proxy swapping two) fails
    # the signature, and nothing is kept.
    from moolakata.links.routes import DELIVERED

    body = link_side.body("file")
    h = link_side.headers(f"/link/v1/deliver?file={DOCUMENT}", body, body_kind="file")
    other = "Docmt_" + "1" * 26
    r = link_side.client.post(f"/link/v1/deliver?file={other}", content=body, headers=h)
    assert r.status_code == 403 and r.json()["code"] == "bad-signature"
    assert DELIVERED.names(link_side.counted) == set()


def _signed(r, side: Side) -> bool:
    return side.scheme.lower("signature") in {k.lower() for k in r.headers}


def test_an_address_past_its_limit_is_refused_unsigned_and_a_key_past_its_own_signed(link_side):
    # S13.7.5.4, link-protocol.md §7: `limit`, unsigned for an address, signed for a key.
    from moolakata import ratelimit

    # Each carries `Retry-After`: the whole minute its one call holds, on a clock that stands.
    srv, path, body = link_side.srv, "/link/v1/ping", b"{}"
    srv.link_limit = ratelimit.Window(1, 60, clock=lambda: 0.0)
    r = link_side.client.post(path, content=body, headers=link_side.headers(path, body))
    assert r.status_code == 200
    r = link_side.client.post(path, content=body, headers=link_side.headers(path, body))
    assert r.status_code == 429 and _signed(r, link_side)
    assert r.json()["code"] == "limit"
    assert (r.json()["reason"], r.json()["values"]) == ("calls-too-many", {"seconds": 60})
    assert r.headers["retry-after"] == "60"
    srv.link_unknown = ratelimit.Window(1, 60, clock=lambda: 0.0)
    srv.link_unknown.hit(ratelimit.address_key("127.0.0.1"))
    r = link_side.client.post(path, content=body, headers=link_side.headers(path, body))
    assert r.status_code == 429 and not _signed(r, link_side)
    assert r.json()["code"] == "limit"
    assert (r.json()["reason"], r.json()["values"]) == ("address-calls-too-many", {"seconds": 60})
    assert r.headers["retry-after"] == "60"


def _streamed(side: Side, path: str, pieces, headers, client=LOOPBACK):
    """A call through the whole app whose body arrives in these pieces, each its own message
    (the test client joins a streamed body into one), without a length; `client` None for a
    call from no address."""
    import asyncio

    import httpx

    async def body():
        for piece in pieces:
            yield piece

    async def post():
        transport = httpx.ASGITransport(app=side.client.app, client=client)
        async with httpx.AsyncClient(transport=transport, base_url=ORIGIN) as c:
            return await c.post(path, content=body(), headers=headers)

    return asyncio.run(post())


def test_a_body_past_a_routes_cap_is_refused_by_its_length_or_as_it_is_read(link_side, reads):
    # S13.7.5.4: a join's body is at most 16 KB, checked on its headers (before a byte of it is
    # read) and as it is read, so a body sent without its length is held to the same cap, its
    # pieces counted together.
    from moolakata.links.routes import JOIN_BODY

    path, body = "/link/v1/join", b'{"x":"' + b"x" * JOIN_BODY + b'"}'
    refused = signing.Refused("too-large", reason="call-body-too-large", most=JOIN_BODY).answer()
    stranger = Ed25519PrivateKey.generate()
    h = link_side.headers(path, body, key=stranger)
    r = link_side.client.post(path, content=body, headers=h)
    assert r.status_code == 413 and r.json() == refused
    assert reads == [], "refused on its length, before a byte was read"
    h = link_side.headers(path, body, key=stranger)
    r = _streamed(link_side, path, [body[:100], body[100:]], h)
    assert len(body[100:]) < JOIN_BODY, "each piece alone under the cap"
    assert r.status_code == 413 and r.json() == refused
    assert "content-length" not in {k.lower() for k in r.request.headers}


def test_a_body_of_exactly_a_routes_cap_is_taken_by_its_length_or_as_it_is_read(link_side):
    # S13.7.5.4: "at most 16 KB", so a join of exactly that many bytes reaches its route, which
    # refuses it only as a join (it names no live code).
    from moolakata.links.routes import JOIN_BODY

    path, body = "/link/v1/join", b'{"x":"' + b"x" * (JOIN_BODY - 8) + b'"}'
    assert len(body) == JOIN_BODY
    stranger = Ed25519PrivateKey.generate()
    r = link_side.client.post(path, content=body, headers=link_side.headers(path, body, stranger))
    assert r.json()["code"] == "code-used", r.text
    h = link_side.headers(path, body, key=stranger)
    r = _streamed(link_side, path, [body[:100], body[100:]], h)
    assert r.json()["code"] == "code-used", r.text


@pytest.mark.parametrize("path", ["/link/v1/ping", "/link/v1/join"])
def test_a_length_that_isnt_a_number_is_read_as_none_and_the_body_held_to_its_hash(link_side, path):
    # On a route with a cap (the join) too: the body is then held to it as it is read.
    body = b"{}"
    key = link_side.key if path.endswith("ping") else Ed25519PrivateKey.generate()
    h = {**link_side.headers(path, body, key=key), "Content-Length": "two"}
    r = link_side.client.post(path, content=body, headers=h)
    if path.endswith("ping"):
        assert r.status_code == 200, r.text
    else:
        assert r.json()["code"] == "code-used", r.text


def test_sealed_bytes_cut_off_as_they_arrive_leave_no_file(server):
    import asyncio
    import hashlib

    from moolakata.links import gate

    class Cut:
        async def stream(self):
            yield b"sealed"
            raise ConnectionResetError("the caller went away")

    with pytest.raises(ConnectionResetError):
        asyncio.run(gate._to_file(server, Cut(), hashlib.sha256()))
    assert list((server.config.data_dir / "links-in").iterdir()) == []


@pytest.mark.parametrize("body", [b"", b"[1]", b'"x"', b"null"])
def test_a_body_that_isnt_a_json_object_reads_as_one_with_no_fields(link_side, body):
    # link-protocol.md §4: a call's body is a JSON object. One sent empty, or as another JSON
    # value, reads as an object with no fields, so its route refuses what it lacks (here
    # `file` names no document: `not-shared`), never fails on it as a fault.
    path = "/link/v1/file"
    r = link_side.client.post(path, content=body, headers=link_side.headers(path, body))
    assert r.status_code == 403 and r.json()["code"] == "not-shared", r.text


def test_a_call_naming_no_body_hash_is_refused_signed_as_one_with_an_empty_body(link_side):
    # link-protocol.md §3.3, §7: a call that carried a nonce is answered signed, its refusal
    # too, naming the SHA-256 of the call's body. The gate reads no body of a call that names
    # no hash, so it names the empty body's: what a caller that sent none checks against.
    srv, path = link_side.srv, "/link/v1/ping"
    h = link_side.headers(path, b"")
    del h[link_side.scheme.h("Body-SHA256")]
    r = link_side.client.post(path, content=b"", headers=h)
    assert r.status_code == 403 and r.json()["code"] == "unsigned", r.text
    asked = signing.Asked(
        h[link_side.scheme.h("Nonce")],
        signing.fingerprint(keys.raw_public(link_side.key.public_key())),
        signing.body_hash(b""),
    )
    signing.verify_answer(keys.own_public(srv)[0], 403, r.content, asked, r.headers)


def test_a_gate_signs_an_answer_streamed_later_in_its_own_protocols_words(server):
    # link-protocol.md §3.3, connector/protocol.md §3.3: an answer is signed in the protocol
    # of the gate it passes, its headers and signed lines both: a gate made for the
    # connector's calls signs a body streamed after it as the connector checks it.
    from moolakata.links.gate import Gate

    gate = Gate(connector_routes.KIND)
    asked = signing.Asked("nonce", "caller", signing.body_hash(b"call"))
    digest = signing.body_hash(b"the bytes streamed after it")
    h = gate.signed_headers(server, asked, digest, 200)
    assert set(h) == {"MK-Conn-Time", "MK-Conn-Signature"}
    public = keys.own_public(server)[0]
    signing.verify_answer(public, 200, b"", asked, h, digest=digest, scheme=signing.CONN)


@pytest.mark.parametrize(
    ("wait", "retry"), [(0.2, "1"), (1.0, "1"), (3.0, "3"), (59.01, "60"), (None, None)]
)
def test_a_refusal_only_for_now_says_when_to_ask_again_in_whole_seconds(wait, retry):
    # link-protocol.md §7, connector/protocol.md §7: `limit` and `busy` carry `Retry-After`,
    # in whole seconds (RFC 9110 §10.2.3), rounded up so the caller never asks before the wait
    # is over, and never 0; a refusal that isn't only for now carries none.
    from moolakata.links.gate import Unsigned

    request = Request({"type": "http", "method": "POST", "path": "/link/v1/ping", "headers": []})
    r = link_routes.gate.refusal(
        request, Unsigned("limit", wait, reason="calls-too-many", seconds=1)
    )
    assert r.status_code == 429
    assert r.headers.get("retry-after") == retry


def test_a_call_that_fails_its_checks_or_is_a_strangers_counts_against_its_address(link_side):
    # S13.7.5.4, link-protocol.md §7: a call refused before its caller is known, and a stranger's
    # by design (a join), count against the address they came from, never the key named; a
    # call from no address at all (a local socket) is counted under one key of its own.
    from moolakata import ratelimit

    srv, path, body = link_side.srv, "/link/v1/ping", b"{}"
    srv.link_unknown = ratelimit.Window(10, 60, clock=lambda: 0.0)
    stranger = Ed25519PrivateKey.generate()
    h = link_side.headers(path, body, key=stranger, named=link_side.key)
    assert link_side.client.post(path, content=body, headers=h).json()["code"] == "bad-signature"
    assert srv.link_unknown.count("127.0.0.1") == 1
    join = "/link/v1/join"
    r = link_side.client.post(join, content=body, headers=link_side.headers(join, body, stranger))
    assert r.json()["code"] == "code-used", r.text
    assert srv.link_unknown.count("127.0.0.1") == 2
    assert link_side.limit_count() == 0, "nothing against the link's key"
    h = link_side.headers(path, body, key=stranger, named=link_side.key)
    r = _streamed(link_side, path, [body], h, client=None)
    assert r.json()["code"] == "bad-signature", r.text
    assert srv.link_unknown.count(ratelimit.address_key(None)) == 1


def test_a_connectors_calls_record_the_release_they_named(connector_side):
    # Each report keeps on the connector's row the release its call named in `MK-Version`, and
    # its answer names this server's (connector/protocol.md §5).
    from sqlalchemy import select

    from moolakata.store.entities.connector import Connector

    srv, path, body = connector_side.srv, "/connector/report", b"{}"
    with srv.db.tx(unscoped="test") as s:
        s.scalars(select(Connector)).one().connectorVersion = None
    r = connector_side.client.post(path, content=body, headers=connector_side.headers(path, body))
    assert (r.status_code, r.headers["MK-Version"]) == (200, tandem.ours()), r.text
    with srv.db.read(unscoped="test") as s:
        assert s.scalars(select(Connector.connectorVersion)).one() == tandem.ours()


def test_a_delivery_not_sent_as_sealed_bytes_is_read_as_a_change_never_kept_as_a_file(link_side):
    # link-protocol.md §4.3: only `application/octet-stream` is a document's sealed bytes,
    # written to a file as they come; a delivery sent as JSON is a change, read as the call's
    # body and answered as one (here, one with no change: the sequence this side has).
    path, body = f"/link/v1/deliver?file={DOCUMENT}", b"{}"
    r = link_side.client.post(path, content=body, headers=link_side.headers(path, body))
    assert r.status_code == 200 and r.json() == {"have": 0}, r.text
    assert not list((link_side.srv.config.data_dir / "links-in").glob("*"))


@pytest.mark.parametrize(("side", "kind"), KINDS, indirect=["side"])
def test_a_call_is_taken_only_as_a_type_its_route_takes_named_in_any_case(side, kind):
    # link-protocol.md §1.4, connector/protocol.md §1.4 (the owner's walk, #839): a call is
    # application/json, but a document's sealed bytes (deliver) and a file post (multipart);
    # one naming no type, or another, is refused `type-unsupported` (415), signed. A media
    # type is the same in any case and with its parameters (RFC 9110 §8.3.1).
    path, body = side.path(kind), side.body(kind)
    others = {"json": "multipart/form-data", "file": "text/plain", "multipart": "application/json"}
    for ctype in (None, "application/json-seq", others[kind]):
        h = side.headers(path, body, body_kind=kind)
        if ctype is None:
            del h["Content-Type"]
        else:
            h["Content-Type"] = ctype
        r = side.client.post(path, content=body, headers=h)
        assert (r.status_code, r.json()["code"]) == (415, "type-unsupported"), ctype
    h = side.headers(path, body, body_kind=kind)
    h["Content-Type"] = h["Content-Type"].upper().replace("BOUNDARY=B", "boundary=b")
    r = side.client.post(path, content=body, headers=h)
    assert r.json().get("code") != "type-unsupported", r.text


def test_a_documents_sealed_bytes_are_held_in_its_file_and_none_in_the_calls_body(link_side):
    # The gate's step 4: a document's sealed bytes are written to a file as they come, never
    # whole in memory, so the call it lets through holds them there and an empty body.
    import asyncio

    path, body = f"/link/v1/deliver?file={DOCUMENT}", link_side.body("file")
    h = link_side.headers(path, body, body_kind="file")
    sent = [body]

    async def receive():
        return {"type": "http.request", "body": sent.pop() if sent else b"", "more_body": False}

    bare, _, query = path.partition("?")
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "scheme": "https",
            "server": ("mk.test", 443),
            "path": bare,
            "query_string": query.encode(),
            "headers": [(k.lower().encode(), v.encode()) for k, v in h.items()],
            "client": LOOPBACK,
            "app": link_side.client.app,
        },
        receive,
    )
    find = link_routes.link_in("deliver")
    call = asyncio.run(link_routes.gate.admit(request, find, True, None))
    try:
        assert call.file is not None and call.file.read_bytes() == body
        assert call.body == b"" and call.json() == {}
        # In links-in/ under a temporary name, which the folder's sweep takes should a stopped
        # server leave it there (S11.9.6.6).
        assert (call.file.parent.name, call.file.suffix) == ("links-in", ".tmp")
    finally:
        call.file.unlink()


def _made_now(srv, routes: dict):
    """An app of its own whose routes are made through the link gate as the test runs: the
    routers' own are made as they are imported, so these state what making one does."""
    from fastapi import FastAPI
    from starlette.testclient import TestClient

    app = FastAPI()
    app.state.server = srv
    for path, run in routes.items():
        app.add_api_route(path, run, methods=["POST"])
    return TestClient(app, base_url=ORIGIN, client=LOOPBACK)


def _asked(side: Side, h: dict, body: bytes) -> signing.Asked:
    """The call an answer to these headers answers, as its caller checks it."""
    public = keys.raw_public(side.key.public_key())
    return signing.Asked(
        h[side.scheme.h("Nonce")], signing.fingerprint(public), signing.body_hash(body)
    )


def test_a_route_through_the_gate_takes_its_paths_parameters_and_answers_its_work_signed(
    link_side,
):
    # The gate's route is the function's own, as FastAPI reads it: the request, then the
    # function's parameters other than its call, each by name; the function is given the call
    # its finder found and its path's values, and what it gives is answered signed to the call
    # (link-protocol.md §3.3).
    import inspect

    from moolakata.links.gate import Call

    gate, seen = link_routes.gate, {}

    def probe(call, thing: str):
        """A probe's own words."""
        seen["call"] = call
        return {"thing": thing}

    run = gate.route(link_routes.link_in("ping"))(probe)
    assert run.gate is gate, "for the test that every signed route goes through one"
    assert (run.__name__, run.__qualname__, run.__doc__) == (
        probe.__name__,
        probe.__qualname__,
        probe.__doc__,
    )
    only = inspect.Parameter.KEYWORD_ONLY
    assert inspect.signature(run) == inspect.Signature(
        [
            inspect.Parameter("request", only, annotation=Request),
            inspect.Parameter("thing", only, annotation=str),
        ]
    )
    srv, path, body = link_side.srv, "/probe/x", b'{"a":1}'
    h = link_side.headers(path, body)
    with _made_now(srv, {"/probe/{thing}": run}) as c:
        r = c.post(path, content=body, headers=h)
    assert r.status_code == 200 and r.json() == {"thing": "x"}, r.text
    signing.verify_answer(
        keys.own_public(srv)[0], 200, r.content, _asked(link_side, h, body), r.headers
    )
    call = seen["call"]
    assert isinstance(call, Call) and call.srv is srv
    assert call.found.id == link_side.counted and call.body == body and call.file is None


def test_a_routes_sealed_bytes_go_to_a_file_only_where_it_takes_files_and_go_once_answered(
    link_side,
):
    # The gate's step 4: sealed bytes (`application/octet-stream`) are written to a file as they
    # come only on a route made to take files (a document's delivery); any other route refuses
    # them as a type it doesn't take (link-protocol.md §1.4). The file is the route's to read
    # while it works, and gone once answered.
    gate, seen = link_routes.gate, {}

    def held(call):
        kept = call.file.read_bytes() if call.file is not None else None
        seen[call.request.url.path] = (call.file, kept, call.body)
        return {}

    find = link_routes.link_in("ping")
    routes = {"/plain": gate.route(find)(held), "/files": gate.route(find, files=True)(held)}
    body = b"s" * 1000
    with _made_now(link_side.srv, routes) as c:
        for path, status in (("/plain", 415), ("/files", 200)):
            h = link_side.headers(path, body, body_kind="file")
            assert c.post(path, content=body, headers=h).status_code == status, path
    assert "/plain" not in seen
    file, kept, in_memory = seen["/files"]
    assert kept == body and in_memory == b""
    assert not file.exists()


def test_a_route_through_the_gate_answers_its_refusals_and_its_faults_signed(link_side):
    # link-protocol.md §7: a refusal the gate makes (here a body past the route's cap) or the
    # route's work makes is answered with its code and status, and a fault in the route's
    # work as `server-error`, 500; each signed to the call, as it carried a nonce.
    gate, find = link_routes.gate, link_routes.link_in("ping")

    def refuses(call):
        raise signing.Refused("file-refused", reason="link-file-unnamed")

    def fails(call):
        raise RuntimeError("a fault in the route's work")

    def small(call):
        return {}

    routes = {
        "/refuses": gate.route(find)(refuses),
        "/fails": gate.route(find)(fails),
        "/small": gate.route(find, max_body=4)(small),
    }
    expected = {"/refuses": (403, "file-refused"), "/fails": (500, "server-error")}
    expected["/small"] = (413, "too-large")
    srv, body = link_side.srv, b'{"a":1}'  # 7 bytes: past the small route's 4
    with _made_now(srv, routes) as c:
        for path, (status, code) in expected.items():
            h = link_side.headers(path, body)
            r = c.post(path, content=body, headers=h)
            assert (r.status_code, r.json()["code"]) == (status, code), (path, r.text)
            asked = _asked(link_side, h, body)
            signing.verify_answer(keys.own_public(srv)[0], status, r.content, asked, r.headers)


@pytest.mark.parametrize("side", ["link"], indirect=True)
def test_a_call_naming_no_protocol_is_refused_never_read_as_this_servers_own(side):
    # link-protocol.md §3.2, connector/protocol.md §3.2: a call without its headers is refused,
    # the protocol it speaks among them; one naming a protocol this server doesn't speak is
    # refused naming those it does.
    path, body = side.path("json"), side.body("json")
    h = side.headers(path, body)
    del h[side.scheme.h("Protocol")]
    r = side.client.post(path, content=body, headers=h)
    assert (r.status_code, r.json()["code"]) == (403, "unsigned")
    h = side.headers(path, body)
    h[side.scheme.h("Protocol")] = "9"
    r = side.client.post(path, content=body, headers=h)
    assert (r.status_code, r.json()["code"], r.json()["protocols"]) == (
        426,
        "protocol-unsupported",
        [side.kind.protocol],
    )
    assert side.client.post(path, content=body, headers=side.headers(path, body)).status_code == 200


@pytest.mark.parametrize("side", ["link", "connector"], indirect=True)
def test_a_call_naming_no_protocol_is_told_the_header_that_names_it(side):
    # link-protocol.md §3.2, connector/protocol.md §3.2: the refusal of a call without its
    # protocol, or for the connector its release, says which header names it.
    path, body = side.path("json"), side.body("json")
    h = side.headers(path, body)
    named = side.scheme.h("Protocol") if side.protocol == "link" else tandem.HEADER
    del h[named]
    r = side.client.post(path, content=body, headers=h)
    assert (r.json()["code"], r.json()["reason"], r.json()["values"]) == (
        "unsigned",
        "call-protocol-unnamed" if side.protocol == "link" else "call-version-unnamed",
        {"header": named},
    )


TAKES = {
    "json": "application/json",
    "file": "application/json or application/octet-stream",
    "multipart": "multipart/form-data",
}


@pytest.mark.parametrize(("side", "kind"), KINDS, indirect=["side"])
def test_a_call_of_a_type_its_route_doesnt_take_is_told_every_type_it_takes(side, kind):
    # link-protocol.md §1.4, connector/protocol.md §1.4: a refusal of the body's type names
    # each type the route takes: JSON, or JSON or a document's sealed bytes (deliver), or a
    # file post (multipart).
    path, body = side.path(kind), side.body(kind)
    h = side.headers(path, body, body_kind=kind)
    h["Content-Type"] = "text/csv"
    r = side.client.post(path, content=body, headers=h)
    assert (r.status_code, r.json()["code"], r.json()["values"]) == (
        415,
        "type-unsupported",
        {"types": TAKES[kind]},
    )


def test_a_routes_file_its_work_took_away_leaves_nothing_to_remove_once_answered(link_side):
    # The gate's step 4: the file holding a call's sealed bytes is the route's while it works
    # and gone once answered; one the route's work already took away is no fault.
    gate, find = link_routes.gate, link_routes.link_in("ping")

    def takes(call):
        call.file.unlink()
        return {"ok": True}

    body = b"s" * 1000
    with _made_now(link_side.srv, {"/files": gate.route(find, files=True)(takes)}) as c:
        h = link_side.headers("/files", body, body_kind="file")
        r = c.post("/files", content=body, headers=h)
    assert (r.status_code, r.json()) == (200, {"ok": True})


def test_a_route_made_to_take_a_type_takes_it_and_refuses_any_other_naming_it(link_side):
    """Link protocol §1.4, connector protocol §1.4: a route takes the body types it is made
    with (a file post, here), never JSON in their place, and its refusal names them."""
    gate, find = link_routes.gate, link_routes.link_in("ping")

    def took(call):
        return {"ok": True}

    route = gate.route(find, body=("multipart/form-data",))(took)
    body = b"--b--\r\n"
    with _made_now(link_side.srv, {"/form": route}) as c:
        h = link_side.headers("/form", body, body_kind="multipart")
        assert c.post("/form", content=body, headers=h).json() == {"ok": True}
        h = link_side.headers("/form", body)
        r = c.post("/form", content=body, headers=h)
    assert (r.status_code, r.json()["code"], r.json()["values"]) == (
        415,
        "type-unsupported",
        {"types": "multipart/form-data"},
    )

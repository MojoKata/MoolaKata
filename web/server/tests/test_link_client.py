"""Calling a linked server (requirements S11.1.3, S11.2, S13.5; link-protocol.md §1, §7): the
address a call goes to, the client it goes through, and a refusal in this server's own words.
The network is stood in for at `net.network`, where the sockets are, so the guard's check, the
ceiling on an answer and the pins are the real code's."""

import hashlib
import json

import httpx
import pytest

from moolakata import net
from moolakata.links import PROTOCOL, client, keys, signing

ADDRESS = "https://peer.test"
JSON = "application/json"
# The certificate key the stand-in peer presents.
PRESENTED = hashlib.sha256(b"peer.test").hexdigest()


@pytest.fixture
def wire(server, monkeypatch):
    """This server, and `answer(fn)`: every call it makes checked by the guard as the client
    that makes it asks (as the sockets' backend does), its pins held to the key the peer
    presents (as TLS holds them), then answered by `fn`, given the request."""

    def answer(fn):
        def network(guard: net.Using, pins):
            def handle(request: httpx.Request) -> httpx.Response:
                guard.check(request.url.host, request.url.port or 443)
                if pins is not None and PRESENTED not in pins:
                    raise net.CertificateRefused(PRESENTED)
                return fn(request)

            return httpx.MockTransport(handle)

        monkeypatch.setattr(net, "network", network)

    # peer.test resolves to this machine, as a second dev server's address does.
    server.guard = net.Guard(resolver=lambda host: ["127.0.0.1"])
    server.guard.allow(["peer.test"])
    return server, answer


HELLO = {"protocol": PROTOCOL, "fingerprint": "f" * 64, "key": "k"}


def test_a_links_calls_are_judged_as_the_link_clients_by_the_guard(wire):
    # S13.5: a host allowed by name is exempt for its own client alone; a link's is (between
    # two dev servers on one machine) only when it is named for links.
    srv, answer = wire
    answer(lambda r: httpx.Response(200, json=HELLO))
    for named in ({}, {"smtp": ["peer.test"]}, {"bitcoin": ["peer.test"]}):
        srv.guard.allow(["peer.test"], named)
        with pytest.raises(client.LinkError) as e:
            client.hello(srv, ADDRESS)
        assert (e.value.code, e.value.reason, e.value.values) == (
            "unreachable",
            "link-unreached",
            {"address": ADDRESS, "kind": "EgressRefused"},
        ), named
    srv.guard.allow(["peer.test"], {"link": ["peer.test"]})
    assert client.hello(srv, ADDRESS) == HELLO


def test_a_hello_over_a_certificate_other_than_the_pinned_one_names_the_key_it_presented(wire):
    # S11.1.3: a code's pinned certificate key holds the hello to that key; another is refused
    # in words an admin can act on, the key presented kept for the admin to accept.
    srv, answer = wire
    srv.guard.allow(["peer.test"], {"link": ["peer.test"]})
    answer(lambda r: httpx.Response(200, json=HELLO))
    assert client.hello(srv, ADDRESS, pins=[PRESENTED]) == HELLO
    with pytest.raises(client.LinkError) as e:
        client.hello(srv, ADDRESS + "/mk", pins=["a" * 64])
    assert (e.value.code, e.value.values, e.value.offered) == (
        "certificate-changed",
        {"address": "https://peer.test/mk", "key": keys.short(PRESENTED)},
        PRESENTED,
    )


def test_a_document_crosses_a_link_up_to_the_largest_sealed_one_not_a_json_answers_20_mb(wire):
    # link-protocol.md §1.4: a `file` answer is bounded by the largest document Settings allow,
    # sealed, not by the 20 MB ceiling on a JSON answer.
    from moolakata.links.sealed import max_document

    srv, answer = wire
    srv.guard.allow(["peer.test"], {"link": ["peer.test"]})
    k = signing.Ed25519PrivateKey.generate()
    public = keys.raw_public(k.public_key())
    sealed = b"s" * (net.MAX_RESPONSE + 1)
    digest = hashlib.sha256(sealed).hexdigest()

    def signed(request):
        h = {name.lower(): v for name, v in request.headers.items()}
        asked = signing.Asked(
            h["mk-link-nonce"],
            keys.fingerprint(keys.unb64(h["mk-link-key"])),
            h["mk-link-body-sha256"],
        )
        return httpx.Response(
            200, content=sealed, headers=signing.sign_answer(k, 200, b"", asked, digest=digest)
        )

    answer(signed)
    got: list[str] = []
    assert b"".join(client.iter_file(srv, ADDRESS, public, "Docmt_x", got)) == sealed
    assert got == [digest]
    # One past the largest is cut off on its stated length, before a byte is read.
    answer(
        lambda r: httpx.Response(
            200, headers={"content-length": str(max_document() + 1)}, content=iter([b""])
        )
    )
    with pytest.raises(client.LinkError) as e:
        list(client.iter_file(srv, ADDRESS, public, "Docmt_x", []))
    assert (e.value.code, e.value.reason, e.value.values) == (
        "unreachable",
        "link-unreached",
        {"address": ADDRESS, "kind": "ResponseTooLarge"},
    )


def test_a_link_address_keeps_its_path_without_the_slashes_that_end_it():
    # S11.2: only the trailing slashes go; a path's own last letters are kept.
    assert client.checked_address("https://peer.test/BOX//") == "https://peer.test/BOX"
    assert client.checked_address("https://peer.test/mkX") == "https://peer.test/mkX"


ALONE = (
    "peer-refused",
    {"peer": "protocol-unsupported", "sent": "protocol-unsupported", "status": 426},
)


def test_a_peer_that_doesnt_answer_this_protocol_says_which_it_speaks_and_which_needs_updating():
    # link-protocol.md §7: the list a `protocol-unsupported` answer gives is quoted, with what
    # to do; no list, or one that isn't a list, is said in this server's words alone.
    assert client.refusal("protocol-unsupported", 426, [2, 3]) == (
        "link-peer-protocol-other",
        {"spoken": "2, 3", "own": PROTOCOL},
    )
    assert client.refusal("protocol-unsupported", 426) == ALONE
    assert client.refusal("protocol-unsupported", 426, []) == ALONE
    assert client.refusal("protocol-unsupported", 426, "2") == ALONE


def test_only_a_protocol_refusal_quotes_the_protocols_a_peer_lists():
    # Any other refusal is said in its own code's words, whatever list the peer adds.
    assert client.refusal("busy", 409, [2]) == (
        "peer-refused",
        {"peer": "busy", "sent": "busy", "status": 409},
    )
    assert client.refusal("link-paused", 403, [2]) == (
        "link-peer-state-refused",
        {"state": "paused"},
    )


# A signed call and its answer (link-protocol.md §3.3, §7).

PEER = signing.Ed25519PrivateKey.generate()
PEER_PUBLIC = keys.raw_public(PEER.public_key())


@pytest.fixture
def linked(wire):
    """This server, with peer.test named for links, and
    `answer(status, body, now=None, then=None, heard=None, ctype=JSON)`: the peer's answer
    signed by its key to the call it answers, at `now`, of type `ctype`; `then` runs as its body
    is read, and `heard` gets the call."""
    srv, answer = wire
    srv.guard.allow(["peer.test"], {"link": ["peer.test"]})

    def signed(status: int, body: bytes, now=None, then=None, heard=None, ctype=JSON):
        def handle(request: httpx.Request) -> httpx.Response:
            if heard is not None:
                heard.append(request)
            h = request.headers
            asked = signing.Asked(
                h["mk-link-nonce"],
                keys.fingerprint(keys.unb64(h["mk-link-key"])),
                h["mk-link-body-sha256"],
            )

            def content():
                if then is not None:
                    then()
                yield body

            return httpx.Response(
                status,
                content=content(),
                headers={
                    **signing.sign_answer(PEER, status, body, asked, now=now),
                    "Content-Type": ctype,
                },
            )

        answer(handle)

    return srv, signed


def test_an_answers_time_is_held_to_when_it_arrived_not_to_when_its_body_was_read(
    linked, monkeypatch
):
    # link-protocol.md §3.3: a body that takes two minutes to read is no clock problem.
    import time

    srv, answer = linked
    clock = [1_800_000_000.0]
    monkeypatch.setattr(time, "time", lambda: clock[0])

    def slow():
        clock[0] += 120

    answer(200, b'{"state":"active"}', now=clock[0], then=slow)
    assert client.call(srv, ADDRESS, PEER_PUBLIC, "/link/v1/ping") == {"state": "active"}


def test_a_peer_that_cant_be_reached_is_named_by_its_address(wire):
    srv, answer = wire
    srv.guard.allow(["peer.test"], {"link": ["peer.test"]})

    def down(request):
        raise httpx.ConnectError("refused", request=request)

    answer(down)
    with pytest.raises(client.LinkError) as e:
        client.call(srv, ADDRESS + "/mk", PEER_PUBLIC, "/link/v1/ping")
    assert (e.value.code, e.value.reason, e.value.values) == (
        "unreachable",
        "link-unreached",
        {"address": "https://peer.test/mk", "kind": "ConnectError"},
    )


@pytest.mark.parametrize("status, code", [(429, "limit"), (503, "locked"), (413, "too-large")])
def test_a_refusal_made_before_the_call_could_be_signed_is_said_in_this_servers_words(
    wire, status, code
):
    # link-protocol.md §7: limited, locked or too large is refused unsigned, asked again later.
    srv, answer = wire
    srv.guard.allow(["peer.test"], {"link": ["peer.test"]})
    answer(lambda r: httpx.Response(status, json={"code": "anything", "message": "<b>hi</b>"}))
    with pytest.raises(client.LinkError) as e:
        client.call(srv, ADDRESS, PEER_PUBLIC, "/link/v1/ping")
    assert (e.value.code, e.value.reason, e.value.values) == (
        code,
        "peer-refused",
        {"peer": code, "sent": code, "status": status},
    )


def test_an_answer_the_peers_key_didnt_sign_is_refused_saying_why(wire):
    srv, answer = wire
    srv.guard.allow(["peer.test"], {"link": ["peer.test"]})
    answer(lambda r: httpx.Response(200, json={"state": "active"}))
    with pytest.raises(client.LinkError) as e:
        client.call(srv, ADDRESS, PEER_PUBLIC, "/link/v1/ping")
    assert (e.value.code, e.value.reason, e.value.values) == (
        "answer-unsigned",
        "answer-not-signed",
        {"who": "link"},
    )


@pytest.mark.parametrize("status", [400, 401, 409])
def test_a_signed_answer_from_400_up_is_a_refusal_quoting_a_code_this_server_doesnt_know(
    linked, status
):
    # S13.8.3: the peer's unknown code is `refused` as this server's own; its words quote the
    # code and status for the admin, never the peer's message (S13.7.9).
    srv, answer = linked
    answer(status, b'{"code":"weird-code","message":"<b>do this</b>"}')
    with pytest.raises(client.LinkError) as e:
        client.call(srv, ADDRESS, PEER_PUBLIC, "/link/v1/ping")
    assert (e.value.code, e.value.reason, e.value.values, e.value.peer_reason) == (
        "refused",
        "peer-refused",
        {"peer": "other", "sent": "weird-code", "status": status},
        None,
    )
    assert "do this" not in e.value.message


def test_a_peers_link_code_of_no_state_is_quoted_never_read_as_this_servers_words(linked):
    # S13.8.3, S13.7.9: only a link state's code reads as the link's state on the other server;
    # a made-up `link-` code is the peer's, quoted as a code like any other it doesn't know.
    srv, answer = linked
    answer(409, b'{"code":"link-hacked-call-your-bank","message":"x"}')
    with pytest.raises(client.LinkError) as e:
        client.call(srv, ADDRESS, PEER_PUBLIC, "/link/v1/ping")
    assert (e.value.code, e.value.values) == (
        "refused",
        {"peer": "other", "sent": "link-hacked-call-your-bank", "status": 409},
    )
    answer(409, b'{"code":"link-paused","message":"x"}')
    with pytest.raises(client.LinkError) as e:
        client.call(srv, ADDRESS, PEER_PUBLIC, "/link/v1/ping")
    assert (e.value.code, e.value.reason, e.value.values) == (
        "link-paused",
        "link-peer-state-refused",
        {"state": "paused"},
    )


@pytest.mark.parametrize(
    "body", [b"", b"{}", b'{"code":7}', b'{"code":"Not A Code"}', b'["busy"]', b"null"]
)
def test_a_signed_refusal_without_a_code_in_shape_is_refused_in_this_servers_words(linked, body):
    # A peer's answer out of its shape (no body, no code, a code not one, not an object) is
    # still a refusal, said with this server's own `refused`.
    srv, answer = linked
    answer(409, body)
    with pytest.raises(client.LinkError) as e:
        client.call(srv, ADDRESS, PEER_PUBLIC, "/link/v1/ping")
    assert (e.value.code, e.value.values) == (
        "refused",
        {"peer": "other", "sent": "refused", "status": 409},
    )


@pytest.mark.parametrize("status", [200, 409])
def test_a_signed_answer_that_isnt_json_is_a_refusal_in_this_servers_words(linked, status):
    # link-protocol.md §1.4: bodies are JSON; a signed one that isn't is the peer not answering
    # as a MoolaKata server does, a LinkError its link records, never a fault here.
    srv, answer = linked
    answer(status, b"oops")
    with pytest.raises(client.LinkError) as e:
        client.call(srv, ADDRESS, PEER_PUBLIC, "/link/v1/ping")
    assert (e.value.code, e.value.reason, e.value.values) == (
        "linked-server-not-moolakata",
        "link-not-json",
        {"address": ADDRESS},
    )


@pytest.mark.parametrize("ctype", ["text/plain", "", "application/jsonx"])
def test_a_signed_answer_of_a_type_other_than_json_is_refused(linked, ctype):
    # link-protocol.md §1.4 (the owner's walk, #839): answers are application/json; one of any
    # other type, its body JSON or not, is the peer not answering as a MoolaKata server does.
    srv, answer = linked
    answer(200, b"{}", ctype=ctype)
    with pytest.raises(client.LinkError) as e:
        client.call(srv, ADDRESS, PEER_PUBLIC, "/link/v1/ping")
    assert e.value.code == "linked-server-not-moolakata"
    answer(200, b'{"a":1}', ctype="Application/JSON; charset=utf-8")
    assert client.call(srv, ADDRESS, PEER_PUBLIC, "/link/v1/ping") == {"a": 1}


def test_a_signed_answer_with_no_body_is_one_with_no_fields(linked):
    srv, answer = linked
    answer(200, b"")
    assert client.call(srv, ADDRESS, PEER_PUBLIC, "/link/v1/ping") == {}


# A document fetched with `file` (link-protocol.md §1.4, §3; its row in §4's table of calls).

SEALED = b"sealed document"
SEALED_SHA256 = hashlib.sha256(SEALED).hexdigest()


@pytest.fixture
def filed(wire):
    """This server, with peer.test named for links, and `answer(now=None, then=None, heard=None)`:
    the peer's `file` answer, `SEALED`, signed by its key over the sealed bytes' SHA-256 at
    `now`; `then` runs as its bytes are read, and `heard` gets the call."""
    srv, answer = wire
    srv.guard.allow(["peer.test"], {"link": ["peer.test"]})

    def filing(now=None, then=None, heard=None):
        def handle(request: httpx.Request) -> httpx.Response:
            if heard is not None:
                heard.append(request)
            h = request.headers
            asked = signing.Asked(
                h["mk-link-nonce"],
                keys.fingerprint(keys.unb64(h["mk-link-key"])),
                h["mk-link-body-sha256"],
            )

            def content():
                if then is not None:
                    then()
                yield SEALED

            return httpx.Response(
                200,
                content=content(),
                headers=signing.sign_answer(PEER, 200, b"", asked, now=now, digest=SEALED_SHA256),
            )

        answer(handle)

    return srv, filing


def test_a_documents_call_carries_the_protocol_and_version_every_signed_call_names(filed):
    # link-protocol.md §3.1, §5.1: every call names the protocol it speaks and the caller's
    # MoolaKata version, for the peer's Settings to show; a `file` call asks for the id alone.
    srv, answer = filed
    heard: list[httpx.Request] = []
    answer(heard=heard)
    got: list[str] = []
    assert b"".join(client.iter_file(srv, ADDRESS, PEER_PUBLIC, "Docmt_x", got)) == SEALED
    assert got == [SEALED_SHA256]
    (call,) = heard
    assert (call.method, call.url.path, json.loads(call.content)) == (
        "POST",
        "/link/v1/file",
        {"id": "Docmt_x"},
    )
    assert (call.headers["mk-link-protocol"], call.headers["mk-link-version"]) == (
        str(PROTOCOL),
        srv.version,
    )


def test_a_documents_time_is_held_to_when_it_arrived_not_to_when_its_last_byte_was_read(
    filed, monkeypatch
):
    # link-protocol.md §3.3: a document takes as long as the line needs; two minutes reading
    # its bytes is no clock problem.
    import time

    srv, answer = filed
    clock = [1_800_000_000.0]
    monkeypatch.setattr(time, "time", lambda: clock[0])

    def slow():
        clock[0] += 120

    answer(now=clock[0], then=slow)
    got: list[str] = []
    assert b"".join(client.iter_file(srv, ADDRESS, PEER_PUBLIC, "Docmt_x", got)) == SEALED
    assert got == [SEALED_SHA256]


def test_a_documents_peer_that_cant_be_reached_is_named_by_its_address(wire):
    srv, answer = wire
    srv.guard.allow(["peer.test"], {"link": ["peer.test"]})

    def down(request):
        raise httpx.ConnectError("refused", request=request)

    answer(down)
    with pytest.raises(client.LinkError) as e:
        list(client.iter_file(srv, ADDRESS + "/mk", PEER_PUBLIC, "Docmt_x", []))
    assert (e.value.code, e.value.reason, e.value.values) == (
        "unreachable",
        "link-unreached",
        {"address": "https://peer.test/mk", "kind": "ConnectError"},
    )


def test_a_document_comes_only_over_the_certificate_key_the_link_was_made_with(filed):
    # S11.1.3: a link's pinned certificate key holds every call to it, a `file` call too.
    srv, answer = filed
    answer()
    got: list[str] = []
    assert b"".join(client.iter_file(srv, ADDRESS, PEER_PUBLIC, "R", got, pins=[PRESENTED]))
    with pytest.raises(client.LinkError) as e:
        list(client.iter_file(srv, ADDRESS, PEER_PUBLIC, "R", got, pins=["a" * 64]))
    assert (e.value.code, e.value.offered) == ("certificate-changed", PRESENTED)
    assert got == [SEALED_SHA256]


# A document delivered ahead of the change that names it (link-protocol.md §1.4, §4.3).

DOCUMENT_ID = "Docmt_" + "0" * 26


@pytest.fixture
def document(tmp_path):
    """A sealed document on disk as `deliver` sends it: its path, bytes and SHA-256."""
    data = bytes(range(256)) * 4096  # 1 MiB, many reads' worth
    path = tmp_path / "sealed.mkr"
    path.write_bytes(data)
    return path, data, hashlib.sha256(data).hexdigest()


def test_a_delivered_document_is_named_in_its_path_and_carries_the_protocol_and_version(
    linked, document
):
    # link-protocol.md §3.1, §4.3, §5.1: the sealed bytes as the body, the document named in the
    # path's `file`, signed over their SHA-256; like every call it names its protocol and the
    # caller's MoolaKata version.
    srv, answer = linked
    path, data, digest = document
    heard: list[httpx.Request] = []
    answer(200, b'{"ok":true}', heard=heard)
    assert client.send_file(srv, ADDRESS, PEER_PUBLIC, DOCUMENT_ID, path, digest) is None
    (call,) = heard
    h = call.headers
    assert (call.method, call.url.path, call.url.params["file"], call.content) == (
        "POST",
        "/link/v1/deliver",
        DOCUMENT_ID,
        data,
    )
    assert (
        h["content-type"],
        h["mk-link-body-sha256"],
        h["mk-link-protocol"],
        h["mk-link-version"],
    ) == ("application/octet-stream", digest, str(PROTOCOL), srv.version)


def test_a_delivered_document_is_sent_as_it_is_read_never_whole_in_memory(
    linked, document, monkeypatch
):
    # link-protocol.md §1.4: a document's sealed bytes go out in pieces as the file is read.
    srv, answer = linked
    path, data, digest = document
    answer(200, b'{"ok":true}')
    pieces: list[int] = []
    stand_in = net.network

    def network(guard, pins):
        transport = stand_in(guard, pins)

        class Tapped(httpx.BaseTransport):
            def handle_request(self, request: httpx.Request) -> httpx.Response:
                sent = request.stream

                def tapped():
                    for piece in sent:
                        pieces.append(len(piece))
                        yield piece

                request.stream = tapped()
                return transport.handle_request(request)

        return Tapped()

    monkeypatch.setattr(net, "network", network)
    client.send_file(srv, ADDRESS, PEER_PUBLIC, DOCUMENT_ID, path, digest)
    assert sum(pieces) == len(data) and max(pieces) < len(data), pieces


def test_a_delivered_document_goes_only_over_the_certificate_key_the_link_was_made_with(
    linked, document
):
    # S11.1.3: a link's pinned certificate key holds every call to it, a `deliver` too.
    srv, answer = linked
    path, _data, digest = document
    answer(200, b'{"ok":true}')
    client.send_file(srv, ADDRESS, PEER_PUBLIC, DOCUMENT_ID, path, digest, pins=[PRESENTED])
    with pytest.raises(client.LinkError) as e:
        client.send_file(srv, ADDRESS, PEER_PUBLIC, DOCUMENT_ID, path, digest, pins=["a" * 64])
    assert (e.value.code, e.value.offered) == ("certificate-changed", PRESENTED)


def test_a_signed_refusal_of_a_delivered_document_is_read_by_its_code_not_its_status(
    linked, document
):
    # link-protocol.md §7: only an unsigned answer is read by its status alone; a signed one,
    # whatever its status, says its own code.
    srv, answer = linked
    path, _data, digest = document
    answer(429, b'{"code":"busy"}')
    with pytest.raises(client.LinkError) as e:
        client.send_file(srv, ADDRESS, PEER_PUBLIC, DOCUMENT_ID, path, digest)
    assert (e.value.code, e.value.values["peer"]) == ("busy", "busy")


@pytest.mark.parametrize(
    "status, body, told",
    [(400, b'{"code":"weird-code"}', "weird-code"), (409, b"", "refused")],
)
def test_a_signed_answer_to_a_delivered_document_from_400_up_is_a_refusal(
    linked, document, status, body, told
):
    # S13.8.3: a code this server doesn't know is `refused`, its words quoting the code and
    # status; an answer with no body is refused all the same, in this server's words.
    srv, answer = linked
    path, _data, digest = document
    answer(status, body)
    with pytest.raises(client.LinkError) as e:
        client.send_file(srv, ADDRESS, PEER_PUBLIC, DOCUMENT_ID, path, digest)
    assert (e.value.code, e.value.values) == (
        "refused",
        {"peer": "other", "sent": told, "status": status},
    )


def test_a_signed_refusal_of_a_delivered_document_that_isnt_json_names_the_peers_address(
    linked, document
):
    # link-protocol.md §1.4: a refusal's body is JSON; one that isn't is the peer not answering
    # as a MoolaKata server does, said naming the peer by its address.
    srv, answer = linked
    path, _data, digest = document
    answer(409, b"oops")
    with pytest.raises(client.LinkError) as e:
        client.send_file(srv, ADDRESS, PEER_PUBLIC, DOCUMENT_ID, path, digest)
    assert (e.value.code, e.value.reason, e.value.values) == (
        "linked-server-not-moolakata",
        "link-not-json",
        {"address": ADDRESS},
    )

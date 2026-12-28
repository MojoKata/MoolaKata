"""The ceiling on an answer (requirements S13.5), as every caller reads it: counted in decoded
bytes, whatever coding the answer comes in and whatever length it announces. The answers come
from `httpx.MockTransport` standing where the sockets are (`net.network`), so everything
`net.Client` does above them is the real code."""

import datetime
import gzip
import itertools
import json
import tracemalloc
import zlib

import httpx
import pytest

from moolakata import net

CEILING = 10_000
CODINGS = ("none", "gzip", "deflate", "br")
LENGTHS = ("none", "true", "lie")
READS = ("json", "content", "stream", "get_bytes")
SIZES = ("under", "over")


def payload(size: str) -> bytes:
    """JSON that decodes to under the ceiling, or to five times it."""
    n = CEILING // 2 if size == "under" else CEILING * 5
    return json.dumps({"a": "x" * n}).encode()


def encoded(coding: str, raw: bytes) -> bytes:
    if coding == "gzip":
        return gzip.compress(raw)
    if coding == "deflate":
        return zlib.compress(raw)
    return raw  # `br` is sent as is: refused for its name before a byte is read


def answer(coding: str, length: str, size: str) -> httpx.Response:
    raw = payload(size)
    body = encoded(coding, raw)
    headers = {} if coding == "none" else {"Content-Encoding": coding}
    if length != "none":
        # Its length as sent, or less than it sends.
        headers["Content-Length"] = str(len(body)) if length == "true" else "100"
    return streamed(body, headers)


def streamed(body: bytes, headers: dict) -> httpx.Response:
    """An answer as the sockets give one: read as it arrives, in pieces. (Content in hand would
    be read, and decoded, by httpx as the answer is made, before `net` sees it.)"""
    pieces = [body[i : i + 1000] for i in range(0, len(body), 1000)]
    return httpx.Response(200, headers=headers, content=iter(pieces))


@pytest.fixture
def served(monkeypatch):
    """Whatever `answer` the test sets, from a host the guard allows."""
    box: dict = {}

    def network(guard, pins):
        return httpx.MockTransport(lambda request: box["answer"])

    monkeypatch.setattr(net, "network", network)
    guard = net.Guard(resolver=lambda host: ["192.0.2.10"])
    guard.allow(["peer.lan"])
    return box, net.Client(guard, max_bytes=CEILING)


def read(client: net.Client, how: str) -> bytes:
    url = "https://peer.lan/x"
    if how == "json":
        return json.dumps(client.get(url).json()).encode()
    if how == "content":
        return client.get(url).content
    if how == "get_bytes":
        return client.get_bytes(url)[1]
    with client.stream("GET", url) as r:
        return b"".join(r.iter_bytes())


@pytest.mark.parametrize(
    ("coding", "length", "how", "size"), list(itertools.product(CODINGS, LENGTHS, READS, SIZES))
)
def test_the_ceiling_counts_what_an_answer_decodes_to(served, coding, length, how, size):
    """Every coding × announced length × way of reading × size: an answer under the ceiling
    reads as it was sent; one that decodes past it is cut off at the ceiling, though gzip or
    deflate carries it in far fewer bytes; a coding MoolaKata doesn't decode is refused."""
    box, client = served
    box["answer"] = answer(coding, length, size)
    if coding == "br":
        with pytest.raises(net.EncodingRefused):
            read(client, how)
    elif size == "over":
        with pytest.raises(net.ResponseTooLarge):
            read(client, how)
    else:
        assert json.loads(read(client, how)) == json.loads(payload(size))


def test_a_raw_deflate_answer_is_read_and_a_damaged_one_refused(served):
    """Some servers send deflate without zlib's wrapper; an answer that isn't what it says it
    is fails as a decoding error, never as something read."""
    box, client = served
    raw = payload("under")
    squeeze = zlib.compressobj(wbits=-zlib.MAX_WBITS)
    box["answer"] = streamed(
        squeeze.compress(raw) + squeeze.flush(), {"Content-Encoding": "deflate"}
    )
    assert client.get("https://peer.lan/x").content == raw
    box["answer"] = streamed(b"not gzip", {"Content-Encoding": "gzip"})
    with pytest.raises(httpx.DecodingError):
        client.get("https://peer.lan/x")


def test_only_the_codings_decoded_are_asked_for(monkeypatch):
    asked = {}

    def network(guard, pins):
        def handler(request):
            asked["accept"] = request.headers.get("accept-encoding")
            return httpx.Response(200, content=b"{}")

        return httpx.MockTransport(handler)

    monkeypatch.setattr(net, "network", network)
    guard = net.Guard(resolver=lambda host: ["192.0.2.10"])
    guard.allow(["peer.lan"])
    net.Client(guard).get("https://peer.lan/")
    assert asked["accept"] == "gzip, deflate"


@pytest.mark.parametrize(
    ("address", "why"),
    [
        ("127.0.0.1", "a loopback address"),
        ("169.254.169.254", "a cloud metadata address"),
        ("100.100.100.200", "a cloud metadata address"),
        ("169.254.10.1", "a link-local address"),
        ("0.0.0.0", "not a host address"),
        ("224.0.0.1", "not a host address"),
        ("240.0.0.1", "not a host address"),
    ],
)
def test_an_address_that_is_no_host_to_reach_is_refused_saying_why(address, why):
    """S13.5: every IPv4 address a name resolves to is checked, a public one beside it or
    not; one that isn't a host on the network is refused, the words naming what it is."""
    for answers in ([address], ["192.0.2.10", address], ["2606:4700::1111", address]):
        guard = net.Guard(resolver=lambda host, answers=answers: answers)
        guard.allow(["peer.lan"])
        with pytest.raises(net.EgressRefused) as e:
            guard.check("peer.lan", 443)
        assert str(e.value) == f"peer.lan resolves to {why}; an admin can allow it by name"


@pytest.mark.parametrize(
    "answers",
    [
        ["2606:4700::1111"],
        ["::ffff:192.0.2.10"],  # an IPv4 address written as IPv6 is IPv6 too
        ["fe80::1%lo", "::1"],
        ["fd00:ec2::254"],
        ["not an address"],
    ],
)
@pytest.mark.parametrize("named", [False, True])
def test_a_name_with_no_ipv4_address_is_refused_as_is_an_ipv6_literal(answers, named):
    """S13.5: only IPv4 is reached. A name answering IPv6 alone is refused, saying so, even for
    the client an admin allowed it for by name; an IPv6 literal is refused without a lookup."""
    guard = net.Guard(resolver=lambda host: answers)
    guard.allow(["peer.lan", "[2606:4700::1111]"], {"courier": ["peer.lan"]} if named else {})
    use = "courier" if named else None
    with pytest.raises(net.EgressRefused) as e:
        guard.check("peer.lan", 443, use)
    assert str(e.value) == "peer.lan has no IPv4 address: only IPv4 addresses are reached"
    with pytest.raises(net.EgressRefused) as e:
        guard.check("[2606:4700::1111]", 443, use)
    assert str(e.value) == "[2606:4700::1111] is an IPv6 address: only IPv4 addresses are reached"


def test_a_name_answering_ipv6_first_is_reached_at_its_ipv4_addresses_in_their_order():
    """S13.5, as Docker's IPv6 networks answer a service's name: its IPv6 address first, then
    its IPv4 ones. The IPv6 answers are dropped, each IPv4 one kept once, in the order given."""
    answers = ["fdd0:0:0:1::3", "172.30.38.3", "fdd0:0:0:1::4", "172.30.38.4", "172.30.38.3"]
    guard = net.Guard(resolver=lambda host: answers)
    guard.allow(["courier"], {"courier": ["courier"]})
    assert guard.check("courier", 37376, "courier") == ["172.30.38.3", "172.30.38.4"]
    assert guard.check("courier", 37376) == ["172.30.38.3", "172.30.38.4"]  # private is a host


def test_a_name_that_resolves_to_nothing_is_not_reached():
    guard = net.Guard(resolver=lambda host: [])
    guard.allow(["peer.lan"])
    with pytest.raises(httpx.ConnectError, match=r"cannot resolve peer\.lan"):
        guard.check("peer.lan", 443)

    def failing(host):
        raise OSError("Name or service not known")

    guard = net.Guard(resolver=failing)
    guard.allow(["peer.lan"])
    with pytest.raises(httpx.ConnectError, match=r"cannot resolve peer\.lan: Name or service"):
        guard.check("peer.lan", 443)


def test_a_scheme_other_than_http_or_https_is_refused(served):
    with pytest.raises(net.EgressRefused, match="ftp is not allowed"):
        served[1].get("ftp://peer.lan/x")


class _Tls:
    """A TLS connection as httpcore hands one back, presenting no certificate (a test's)."""

    def get_extra_info(self, info):
        return {"socket": None, "alpn": "h2"}.get(info)

    def close(self):
        pass


class _Plain:
    def start_tls(self, ssl_context, server_hostname=None, timeout=None):
        return _Tls()


def test_a_public_connection_carries_no_pinned_key_and_a_pinned_one_names_its_own():
    """S11.1.3: over a public check no pinned key is named; with pins, one that presents none
    is refused before anything is sent."""
    public = net._Stream(_Plain(), None).start_tls(None, "peer.lan")
    assert public.get_extra_info(net.PRESENTED) is None
    assert public.get_extra_info("alpn") == "h2", "what it does not keep, the connection says"
    with pytest.raises(net.CertificateRefused) as e:
        net._Stream(_Plain(), frozenset({"ab" * 32})).start_tls(None, "peer.lan")
    assert e.value.fingerprint == ""
    assert net._Stream(_Plain(), None, presented="cd" * 32).get_extra_info(net.PRESENTED) == (
        "cd" * 32
    )


def test_a_gzip_answer_in_pieces_too_small_to_decode_alone_is_read_whole(served):
    """A piece that decodes to nothing yet (part of gzip's header) yields nothing, and the
    answer is read whole once the rest arrives."""
    box, client = served
    raw = payload("under")
    body = gzip.compress(raw)
    pieces = [body[i : i + 5] for i in range(0, len(body), 5)]
    box["answer"] = httpx.Response(200, headers={"Content-Encoding": "gzip"}, content=iter(pieces))
    assert client.get("https://peer.lan/x").content == raw


def test_a_host_is_the_same_in_capitals_or_written_with_its_root_dot():
    """S13.5: a host allowed, or allowed by name for one client, is that host however a URL or
    a setting spells it: `Peer.LAN.` is `peer.lan`."""
    guard = net.Guard(resolver=lambda host: ["127.0.0.1"] if "node" in host else ["192.0.2.10"])
    guard.allow(["Peer.LAN.", "node.lan"], {"bitcoin": ["Node.LAN."]})
    assert guard.snapshot() == ({"peer.lan", "node.lan"}, {"bitcoin": {"node.lan"}})
    assert guard.check("peer.lan.", 443) == ["192.0.2.10"]
    assert guard.check("PEER.lan", 443) == ["192.0.2.10"]
    # Allowed by name for the bitcoin client: its loopback node is reached by it alone.
    assert guard.check("Node.LAN.", 8332, "bitcoin") == ["127.0.0.1"]
    with pytest.raises(net.EgressRefused, match=r"node\.lan resolves to a loopback address"):
        guard.check("node.lan", 8332, "link")


def test_a_link_local_node_allowed_by_name_is_reached_and_others_refused():
    """S13.5: a node allowed by name for its client is reached at its link-local address; any
    other client asking for it is refused, as it is for the IPv4 addresses beside a scoped
    IPv6 answer that are not hosts."""
    guard = net.Guard(resolver=lambda host: {"node.lan": ["fe80::1%lo", "169.254.0.7"]}.get(
        host, ["fd00:ec2::254%eth0", "169.254.169.254"]))  # fmt: skip
    guard.allow(["node.lan", "peer.lan"], {"bitcoin": ["node.lan"]})
    assert guard.check("node.lan", 8332, "bitcoin") == ["169.254.0.7"]
    with pytest.raises(net.EgressRefused, match=r"node\.lan resolves to a link-local address"):
        guard.check("node.lan", 8332, "link")
    with pytest.raises(net.EgressRefused, match=r"peer\.lan resolves to a cloud metadata"):
        guard.check("peer.lan", 443)


def test_an_address_literal_is_checked_as_itself_never_looked_up():
    """An IPv4 literal is the address checked, and an IPv6 one, bracketed as a URL writes it,
    is refused (S13.5): a resolver that would answer otherwise is never asked."""
    asked = []
    guard = net.Guard(resolver=lambda host: asked.append(host) or ["192.0.2.10"])
    guard.allow(["203.0.113.7", "127.0.0.1", "[2606:4700::1111]", "[::1]", "fe80::1%lo"])
    assert guard.check("203.0.113.7", 443) == ["203.0.113.7"]
    with pytest.raises(net.EgressRefused, match=r"resolves to a loopback address"):
        guard.check("127.0.0.1", 443)
    for literal in ("[2606:4700::1111]", "[::1]", "fe80::1%lo"):
        with pytest.raises(net.EgressRefused, match=r"is an IPv6 address: only IPv4"):
            guard.check(literal, 443)
    assert asked == []


def test_an_answer_over_no_network_stream_names_no_pinned_key():
    assert net.presented(httpx.Response(200)) is None


class _Timed:
    """A connection that says what each read and write was given."""

    def __init__(self):
        self.given = []

    def read(self, max_bytes, timeout=None):
        self.given.append(("read", max_bytes, timeout))
        return b"x"

    def write(self, buffer, timeout=None):
        self.given.append(("write", buffer, timeout))


def test_each_read_and_write_keeps_its_time_limit():
    """S13.5: a checked connection passes every read's and write's timeout on, so a server
    that stops answering is given up on, never waited on forever."""
    inner = _Timed()
    stream = net._Stream(inner, None)
    assert stream.read(10, 2.5) == b"x"
    stream.write(b"hi", 1.5)
    assert inner.given == [("read", 10, 2.5), ("write", b"hi", 1.5)]


class _Shaken:
    """A TLS connection presenting a certificate, as httpcore hands one back."""

    def __init__(self, der):
        self.der = der

    def get_extra_info(self, info):
        if info == "socket":
            return self
        return None

    def getpeercert(self, binary_form=False):
        return self.der

    def close(self):
        pass


class _Opening:
    """A connection whose TLS handshake says what it was given."""

    def __init__(self, der):
        self.der, self.given = der, []

    def start_tls(self, ssl_context, server_hostname=None, timeout=None):
        self.given.append((ssl_context, server_hostname, timeout))
        return _Shaken(self.der)


def _self_signed() -> bytes:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.serialization import Encoding
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "peer.lan")])
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    return cert.public_bytes(Encoding.DER)


def test_a_handshake_keeps_its_time_limit_and_a_pinned_one_names_the_key_it_met():
    """S11.1.3, S13.5: the TLS handshake is given its timeout, pinned or not; a pinned
    connection whose certificate carries a pinned key names that key to whoever reads the
    answer."""
    der = _self_signed()
    fp = net.key_fingerprint(der)
    inner = _Opening(der)
    pinned = net._Stream(inner, frozenset({fp})).start_tls("ctx", "peer.lan", 3.5)
    assert pinned.get_extra_info(net.PRESENTED) == fp
    public = net._Stream(inner, None).start_tls("ctx", "peer.lan", 2.5)
    assert public.get_extra_info(net.PRESENTED) is None
    assert inner.given == [("ctx", "peer.lan", 3.5), ("ctx", "peer.lan", 2.5)]


def test_a_connection_is_opened_to_the_address_the_guard_checked_as_asked(monkeypatch):
    """S13.5: the socket goes to the address the guard checked, never the name again (which
    could resolve elsewhere by then), with the port, time limit, local address and socket
    options the connection was asked for. The socket opener is httpcore's, the outside
    boundary, standing in here."""
    opened = []

    def opener(self, host, port, timeout=None, local_address=None, socket_options=None):
        opened.append((host, port, timeout, local_address, socket_options))
        return "socket"

    monkeypatch.setattr(net.httpcore.SyncBackend, "connect_tcp", opener)
    guard = net.Guard(resolver=lambda host: ["192.0.2.10"])
    guard.allow(["peer.lan"])
    options = [(6, 1, 1)]
    backend = net._Backend(guard.using("link"), None)
    stream = backend.connect_tcp("peer.lan", 8443, 4.0, "192.0.2.1", options)
    assert isinstance(stream, net._Stream)
    assert opened == [("192.0.2.10", 8443, 4.0, "192.0.2.1", options)]


def test_each_address_checked_is_tried_in_turn_until_one_connects(monkeypatch):
    """S13.5: a name answering IPv6 first and two IPv4 addresses, the first refusing (Courier
    beside the server on Docker's IPv6 networks), is reached at the second IPv4 address, never
    an IPv6 one; each attempt has the whole connect time limit. When none connects, the last
    failure is the call's; a failure that is no connection's is the call's at once."""
    opened, refusing = [], {"172.30.38.3"}

    def opener(self, host, port, timeout=None, local_address=None, socket_options=None):
        opened.append((host, timeout))
        if host in refusing:
            raise net.httpcore.ConnectError(f"refused at {host}")
        if host == "172.30.38.9":
            raise net.httpcore.ConnectTimeout(f"no answer at {host}")
        if host == "172.30.38.5":
            raise RuntimeError("not a connection's failure")
        return "socket"

    monkeypatch.setattr(net.httpcore.SyncBackend, "connect_tcp", opener)
    answers = {
        "courier": ["fdd0:0:0:1::3", "172.30.38.3", "172.30.38.4"],
        "down": ["172.30.38.3", "172.30.38.9"],
        "odd": ["172.30.38.5", "172.30.38.4"],
    }
    guard = net.Guard(resolver=lambda host: answers[host])
    guard.allow(["courier", "down", "odd"])
    backend = net._Backend(guard.using("courier"), None)
    stream = backend.connect_tcp("courier", 37376, 10.0)
    assert isinstance(stream, net._Stream)
    assert opened == [("172.30.38.3", 10.0), ("172.30.38.4", 10.0)]
    opened.clear()
    with pytest.raises(net.httpcore.ConnectTimeout, match=r"no answer at 172\.30\.38\.9"):
        backend.connect_tcp("down", 37376, 10.0)
    assert opened == [("172.30.38.3", 10.0), ("172.30.38.9", 10.0)]
    opened.clear()
    with pytest.raises(RuntimeError):
        backend.connect_tcp("odd", 37376, 10.0)
    assert opened == [("172.30.38.5", 10.0)]


def _ends_apart(coding: str, raw: bytes) -> list[bytes]:
    """`raw` encoded in two pieces: the first decodes to all of it, the second only ends the
    stream (its last block and, for gzip, the check of what came before)."""
    if coding == "none":
        return [raw, b""]
    wbits = {"gzip": 31, "deflate": 15, "raw deflate": -15}[coding]
    squeeze = zlib.compressobj(wbits=wbits)
    return [squeeze.compress(raw) + squeeze.flush(zlib.Z_SYNC_FLUSH), squeeze.flush()]


@pytest.mark.parametrize("coding", ["none", "gzip", "deflate", "raw deflate"])
def test_an_answer_of_exactly_the_ceiling_is_read_whole_and_a_byte_more_refused(served, coding):
    """S13.5: the ceiling is the most an answer may decode to, so one of exactly that is read
    whole, however its last piece arrives, and one a byte longer is refused."""
    box, client = served
    raw = bytes(range(256)) * (CEILING // 256) + bytes(CEILING % 256)
    assert len(raw) == CEILING
    headers = {} if coding == "none" else {"Content-Encoding": coding.split()[-1]}
    box["answer"] = httpx.Response(200, headers=headers, content=iter(_ends_apart(coding, raw)))
    assert client.get("https://peer.lan/x").content == raw
    box["answer"] = httpx.Response(
        200, headers=headers, content=iter(_ends_apart(coding, raw + b"!"))
    )
    with pytest.raises(net.ResponseTooLarge):
        client.get("https://peer.lan/x")


def test_an_answer_that_is_not_the_coding_it_names_is_refused_wherever_it_breaks(served):
    """An answer that says gzip but is wrapped as zlib is damaged, as is a deflate answer that
    breaks after its first piece: only a first piece may show deflate sent raw."""
    box, client = served
    raw = payload("under")
    box["answer"] = streamed(zlib.compress(raw), {"Content-Encoding": "gzip"})
    with pytest.raises(httpx.DecodingError):
        client.get("https://peer.lan/x")
    first = _ends_apart("deflate", raw)[0]
    box["answer"] = httpx.Response(
        200, headers={"Content-Encoding": "deflate"}, content=iter([first, b"\xff\xff\xff\xff"])
    )
    with pytest.raises(httpx.DecodingError):
        client.get("https://peer.lan/x")


def _bomb(wbits: int, size: int) -> bytes:
    """`size` zero bytes, compressed to a few kilobytes."""
    squeeze, block = zlib.compressobj(wbits=wbits), bytes(1 << 20)
    body = b"".join(squeeze.compress(block) for _ in range(size >> 20))
    return body + squeeze.flush()


def _peak_reading(decoded) -> int:
    """The most memory taken at once, beyond what was held before, while `decoded` is read to
    its refusal."""
    started = not tracemalloc.is_tracing()
    if started:
        tracemalloc.start()
    tracemalloc.reset_peak()
    try:
        held = tracemalloc.get_traced_memory()[0]
        with pytest.raises(net.ResponseTooLarge):
            for _ in decoded:
                pass
        return tracemalloc.get_traced_memory()[1] - held
    finally:
        if started:
            tracemalloc.stop()


def test_an_answer_is_never_inflated_past_the_ceiling_and_a_byte():
    """S13.5: an answer that would inflate to far more than the ceiling is refused having
    decoded no more than the ceiling and a byte, whichever piece carries the bulk and whether
    deflate comes wrapped or raw: 32 MB of zeros arriving in a few kilobytes never takes 32 MB
    of memory. (Decoding a piece takes about twice what it decodes to while zlib joins its
    buffers, so the bound is three and a half times the ceiling; a piece decoded past the rest
    of the ceiling takes five times or more.)"""
    most = 1 << 20
    head = zlib.compressobj(wbits=31)
    # Every byte but one of the ceiling in a first piece, then the bulk.
    first = head.compress(bytes(most - 1)) + head.flush(zlib.Z_SYNC_FLUSH)
    bulk = b"".join(head.compress(bytes(1 << 20)) for _ in range(32)) + head.flush()
    late = net._Decoded(iter([first, bulk]), "gzip", most, "peer.lan")
    assert _peak_reading(late) < 3.5 * most
    # Raw deflate's bulk in its first piece, which is decoded a second time once it is
    # seen not to be zlib's wrapping.
    raw = net._Decoded(iter([_bomb(-15, 32 << 20)]), "deflate", most, "peer.lan")
    assert _peak_reading(raw) < 3.5 * most


def test_the_system_resolver_names_each_address_once_for_a_connection():
    """A name's addresses as a TCP connection reaches them, each once (not once per kind of
    socket): an address given as the name needs no lookup."""
    assert net.system_resolver("127.0.0.1") == ["127.0.0.1"]


class _Pulled(httpx.SyncByteStream):
    """An answer's body as the network gives it, counting the pieces taken from it."""

    def __init__(self, pieces: list[bytes]) -> None:
        self.pieces, self.taken, self.closed = pieces, 0, False

    def __iter__(self):
        for piece in self.pieces:
            self.taken += 1
            yield piece

    def close(self) -> None:
        self.closed = True


def test_an_answer_announcing_more_than_the_ceiling_is_refused_before_a_byte_is_read(served):
    """S13.5: an answer in no coding that announces more than the ceiling is refused as it
    arrives, none of its body taken from the network and its connection let go."""
    box, client = served
    body = _Pulled([b"x" * 1000] * (CEILING // 1000) + [b"x"])
    box["answer"] = httpx.Response(200, headers={"Content-Length": str(CEILING + 1)}, stream=body)
    with pytest.raises(net.ResponseTooLarge):
        client.get("https://peer.lan/x")
    assert (body.taken, body.closed) == (0, True)


@pytest.mark.parametrize("coding", ["none", "gzip"])
def test_an_answer_announcing_its_length_is_read_whole_when_it_decodes_to_the_ceiling(
    served, coding
):
    """S13.5: the ceiling counts the bytes an answer decodes to, so one announcing exactly the
    ceiling is read whole, and so is a gzip answer whose coded bytes announce more than the
    ceiling but decode to exactly it."""
    box, client = served
    raw = bytes(range(256)) * (CEILING // 256) + bytes(CEILING % 256)
    # Stored, not compressed: gzip's header and blocks make it longer than what it carries.
    body = raw if coding == "none" else gzip.compress(raw, compresslevel=0)
    assert len(body) == CEILING if coding == "none" else len(body) > CEILING
    headers = {"Content-Length": str(len(body))}
    if coding != "none":
        headers["Content-Encoding"] = coding
    box["answer"] = streamed(body, headers)
    assert client.get("https://peer.lan/x").content == raw


@pytest.mark.parametrize("named", ["", "  "])
def test_an_answer_naming_no_coding_is_read_as_sent(served, named):
    """An empty Content-Encoding names no coding, so the answer is read as it came, never
    refused as a coding MoolaKata doesn't read."""
    box, client = served
    raw = payload("under")
    box["answer"] = streamed(raw, {"Content-Encoding": named})
    assert client.get("https://peer.lan/x").content == raw


def test_a_decoded_answer_names_no_coding_and_no_length_of_its_coded_bytes(served):
    """Decoded here (S13.5), an answer's headers describe it as it now is: no coding, and no
    length counting the coded bytes that came over the network."""
    box, client = served
    raw = payload("under")
    body = gzip.compress(raw)
    box["answer"] = streamed(body, {"Content-Encoding": "gzip", "Content-Length": str(len(body))})
    r = client.get("https://peer.lan/x")
    assert r.content == raw
    assert ("content-encoding" in r.headers, "content-length" in r.headers) == (False, False)


@pytest.fixture
def asked(monkeypatch):
    """Every request a client sends, as it reaches the network, answered by `box["answer"]`
    (an empty 200 unless the test sets one), from a host the guard allows."""
    box: dict = {"requests": []}

    def network(guard, pins):
        def handler(request):
            box["requests"].append(request)
            return box.get("answer") or httpx.Response(200, content=b"{}")

        return httpx.MockTransport(handler)

    monkeypatch.setattr(net, "network", network)
    guard = net.Guard(resolver=lambda host: ["192.0.2.10"])
    guard.allow(["peer.lan"])
    return box, guard


def test_a_call_names_itself_and_asks_only_for_the_codings_decoded_whatever_httpx_would(
    asked, monkeypatch
):
    """An answer in a coding `net` doesn't decode is refused, so only gzip and deflate are asked
    for, though httpx asks for brotli and zstd too where their libraries are installed."""
    box, guard = asked
    monkeypatch.setattr("httpx._client.ACCEPT_ENCODING", "gzip, deflate, br, zstd")
    net.Client(guard).get("https://peer.lan/")
    (request,) = box["requests"]
    assert (request.headers["user-agent"], request.headers["accept-encoding"]) == (
        "MoolaKata",
        "gzip, deflate",
    )


def test_every_call_has_a_time_limit_on_each_of_its_steps(asked):
    """S13.5: outbound calls have timeouts: connecting, reading, writing and waiting for a
    connection each end, so no call waits on a server forever."""
    box, guard = asked
    net.Client(guard).get("https://peer.lan/")
    (request,) = box["requests"]
    limits = request.extensions["timeout"]
    assert sorted(limits) == ["connect", "pool", "read", "write"]
    assert all(isinstance(v, int | float) and v > 0 for v in limits.values()), limits


def test_a_redirect_is_handed_back_to_the_caller_never_followed(asked):
    box, guard = asked
    box["answer"] = httpx.Response(302, headers={"Location": "https://peer.lan/elsewhere"})
    r = net.Client(guard).get("https://peer.lan/x")
    assert (r.status_code, [str(q.url) for q in box["requests"]]) == (
        302,
        ["https://peer.lan/x"],
    )


def test_the_httpx_settings_a_caller_gives_are_kept(asked):
    box, guard = asked
    net.Client(guard, base_url="https://peer.lan/api/").get("quote")
    assert [str(q.url) for q in box["requests"]] == ["https://peer.lan/api/quote"]


def test_a_whole_read_sends_the_headers_its_caller_gives(asked):
    """A price source's key goes in a header of its own call (Tiingo's), read whole."""
    box, guard = asked
    _, body = net.Client(guard).get_bytes(
        "https://peer.lan/x", headers={"Authorization": "Token k"}
    )
    (request,) = box["requests"]
    assert (request.headers["authorization"], body) == ("Token k", b"{}")

"""Courier's egress guard (requirements S19.3.4, S13.5): only a job's hosts, one lookup, the
address checked the one connected to; loopback, link-local, metadata, the server's and Courier's
own addresses refused, private ones but for a host an admin typed; https only, no redirect, the
answer held to its ceiling in the bytes it decodes to, only gzip and deflate read."""

import gzip
import socket
import zlib

import httpx
import pytest
from moolakata_courier import egress

HOSTS = frozenset({"prices.example", "node.lan"})


def resolver(answers):
    asked = []

    def resolve(host):
        asked.append(host)
        if host not in answers:
            raise OSError("no such host")
        return answers[host]

    resolve.asked = asked
    return resolve


def test_only_a_jobs_hosts_and_each_address_they_resolve_to_is_checked():
    r = resolver({"prices.example": ["93.184.216.34"], "node.lan": ["192.168.1.20"]})
    g = egress.Guard(r, own=())
    assert g.check("Prices.Example.", HOSTS) == "93.184.216.34"
    with pytest.raises(egress.Refused, match="not a host this job reaches"):
        g.check("elsewhere.example", HOSTS)
    with pytest.raises(egress.Refused, match="private address"):
        g.check("node.lan", HOSTS)
    assert g.check("node.lan", HOSTS, frozenset({"node.lan"})) == "192.168.1.20"
    assert r.asked == ["prices.example", "node.lan", "node.lan"]  # one lookup each
    with pytest.raises(httpx.ConnectError, match="cannot resolve"):
        egress.Guard(resolver({}), own=()).check("prices.example", HOSTS)
    with pytest.raises(httpx.ConnectError, match="cannot resolve"):
        egress.Guard(resolver({"prices.example": []}), own=()).check("prices.example", HOSTS)


@pytest.mark.parametrize(
    "address, why",
    [
        ("127.0.0.1", "loopback"),
        ("::1", "loopback"),
        ("169.254.10.1", "link-local"),
        ("169.254.169.254", "metadata"),
        ("100.100.100.200", "metadata"),
        ("0.0.0.0", "not a host address"),  # noqa: S104 - an address refused
        ("224.0.0.1", "not a host address"),
        ("::ffff:127.0.0.1", "loopback"),
    ],
)
def test_addresses_no_job_reaches_even_typed(address, why):
    g = egress.Guard(resolver({"x.example": [address]}), own=())
    with pytest.raises(egress.Refused, match=why):
        g.check("x.example", frozenset({"x.example"}), frozenset({"x.example"}))


def test_the_servers_and_couriers_own_addresses_are_never_reached():
    g = egress.Guard(resolver({"mail.lan": ["172.30.37.2"], "me": ["172.30.37.3"]}), own=[
        egress._plain("172.30.37.3")
    ])  # fmt: skip
    typed = frozenset({"mail.lan", "me"})
    assert g.check("mail.lan", typed, typed) == "172.30.37.2"
    g.never("172.30.37.2")
    g.never("not an address")
    for host in ("mail.lan", "me"):
        with pytest.raises(egress.Refused, match="own address"):
            g.check(host, typed, typed)
    assert g.check("172.30.37.9", frozenset({"172.30.37.9"}), frozenset({"172.30.37.9"}))


def test_couriers_own_addresses_by_its_name(monkeypatch):
    monkeypatch.setattr(egress, "system_resolver", lambda host: ["10.1.2.3", "fe80::1%eth0"])
    assert egress.own_addresses() == {egress._plain("10.1.2.3"), egress._plain("fe80::1")}

    def fails(host):
        raise OSError

    monkeypatch.setattr(egress, "system_resolver", fails)
    assert egress.own_addresses() == set()


class Canned(httpx.BaseTransport):
    """The network: each request answered as the test says, the guard asked first."""

    def __init__(self, guard, hosts, typed, answer):
        self.guard, self.hosts, self.typed, self.answer = guard, hosts, typed, answer
        self.seen = []

    def handle_request(self, request):
        self.seen.append(self.guard.check(request.url.host, self.hosts, self.typed))
        return self.answer(request)


@pytest.fixture
def canned(monkeypatch):
    made = {}

    def network(answer):
        def make(guard, hosts, typed):
            made["t"] = Canned(guard, hosts, typed, answer)
            return made["t"]

        monkeypatch.setattr(egress, "network", make)
        return made

    return network


def guard():
    return egress.Guard(resolver({"prices.example": ["93.184.216.34"]}), own=())


class Chunks(httpx.SyncByteStream):
    """An answer's body as it arrives, never read ahead by httpx."""

    def __init__(self, body: bytes) -> None:
        self.body = body

    def __iter__(self):
        yield self.body[: len(self.body) // 2]
        yield self.body[len(self.body) // 2 :]


def answer(headers: dict, body: bytes):
    return lambda r: httpx.Response(200, headers=headers, stream=Chunks(body))


def test_a_client_reaches_its_hosts_over_https_and_follows_no_redirect(canned):
    made = canned(lambda r: httpx.Response(302, headers={"location": "https://elsewhere.example/"}))
    with egress.Client(guard(), ["prices.example"]) as c:
        r = c.get("https://prices.example/q")
        assert r.status_code == 302 and made["t"].seen == ["93.184.216.34"]
        assert r.request.headers["accept-encoding"] == "gzip, deflate"
        with pytest.raises(egress.Refused, match="https only"):
            c.get("http://prices.example/q")
        with pytest.raises(egress.Refused, match="not a host"):
            c.get("https://elsewhere.example/")
    with pytest.raises(TypeError, match="always verified"):
        egress.Client(guard(), [], verify=False)


def test_an_answer_past_the_ceiling_is_cut_off_in_the_bytes_it_decodes_to(canned):
    big = b"x" * 2000
    for coding, body in (
        ("identity", big),
        ("gzip", gzip.compress(big)),
        ("deflate", zlib.compress(big)),
        ("deflate", zlib.compress(big)[2:-4]),  # raw deflate, as some servers send it
    ):
        canned(answer({"content-encoding": coding}, body))
        with egress.Client(guard(), ["prices.example"], max_bytes=1000) as c:
            with pytest.raises(egress.TooLarge):
                c.get("https://prices.example/")
        with egress.Client(guard(), ["prices.example"], max_bytes=5000) as c:
            assert c.get("https://prices.example/").content == big, coding
    canned(answer({"content-length": "9000"}, b"x" * 9000))
    with egress.Client(guard(), ["prices.example"], max_bytes=1000) as c:
        with pytest.raises(egress.TooLarge):
            c.get("https://prices.example/")
    canned(answer({"content-encoding": "br"}, b"x"))
    with egress.Client(guard(), ["prices.example"]) as c:
        with pytest.raises(egress.EncodingRefused):
            c.get("https://prices.example/")
    canned(answer({"content-encoding": "gzip"}, b"nope"))
    with egress.Client(guard(), ["prices.example"]) as c:
        with pytest.raises(httpx.DecodingError):
            c.get("https://prices.example/")
    flushed = zlib.compressobj()
    tail = flushed.compress(big) + flushed.flush()
    canned(answer({"content-encoding": "deflate"}, tail))
    with egress.Client(guard(), ["prices.example"], max_bytes=1999) as c:
        with pytest.raises(egress.TooLarge):
            c.get("https://prices.example/")


def test_the_sockets_connect_to_the_address_the_guard_checked_and_verify_tls():
    """The real network beneath the client: the guard's address is the one connected to, and
    a certificate the system's roots do not verify ends the call before anything is sent."""
    from moolakata_courier import tlscert

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    port = listener.getsockname()[1]
    asked = []
    g = egress.Guard(resolver({}), own=())
    g.check = lambda host, hosts, typed=frozenset(): asked.append(host) or "127.0.0.1"
    import tempfile
    import threading
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        tlscert.make(Path(d))
        ctx = tlscert.context(Path(d))

        def serve():
            conn, _ = listener.accept()
            try:
                ctx.wrap_socket(conn, server_side=True).recv(10)
            except OSError:
                pass
            finally:
                conn.close()

        t = threading.Thread(target=serve, daemon=True)
        t.start()
        with egress.Client(g, ["prices.example"]) as c:
            with pytest.raises(httpx.ConnectError):
                c.get(f"https://prices.example:{port}/")
        t.join(5)
    listener.close()
    assert asked == ["prices.example"]


def test_a_plain_socket_goes_to_the_checked_address_with_its_timeouts():
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    port = listener.getsockname()[1]
    g = egress.Guard(resolver({}), own=())
    with pytest.raises(egress.Refused, match="loopback"):
        egress.connect(g, "127.0.0.1", port, frozenset({"127.0.0.1"}))
    # A loopback the guard lets through only when the test says so: its network stand-in.
    g2 = egress.Guard(resolver({}), own=())
    g2.check = lambda host, hosts, typed=frozenset(): "127.0.0.1"
    s = egress.connect(g2, "node.lan", port, frozenset({"node.lan"}))
    try:
        assert s.gettimeout() == egress.READ_SECONDS
    finally:
        s.close()
        listener.close()

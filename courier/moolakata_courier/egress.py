"""Courier's egress guard (requirements S19.3.4, S13.5's rules for its own client): each job
reaches only the hosts it names, and connects to the address the guard checked, never to a
second lookup. Loopback, link-local, cloud metadata and other non-host addresses are refused,
and so are the server's own addresses and Courier's, and any private address but for a host an
admin typed in Settings (the SMTP server, the explorer or node) for that job alone. A call
connects within 10 seconds, waits at most 20 seconds for each read, follows no redirect, and
reads at most 20 MB of an answer, counted in the bytes it decodes to, only gzip and deflate
asked for. TLS is verified against the system's roots; plain HTTP reaches only a host an admin
typed with TLS off (a node's RPC, an own Esplora on the household's network).

`Client` is the HTTP client a job uses; `connect` opens a plain socket the same way, for SMTP
and an Electrum server."""

import functools
import ipaddress
import socket
import ssl
import threading
import zlib
from collections.abc import Callable, Iterable

import httpcore
import httpx

CONNECT_SECONDS = 10.0
READ_SECONDS = 20.0
TIMEOUT = httpx.Timeout(READ_SECONDS, connect=CONNECT_SECONDS)
MAX_ANSWER = 20 * 1024 * 1024
METADATA = {
    ipaddress.ip_address("169.254.169.254"),
    ipaddress.ip_address("fd00:ec2::254"),
    ipaddress.ip_address("100.100.100.200"),
}
CODINGS = ("identity", "gzip", "deflate")

Address = ipaddress.IPv4Address | ipaddress.IPv6Address
Resolver = Callable[[str], list[str]]


class Refused(httpx.TransportError):
    """A host or an address the guard does not let a job reach."""


class TooLarge(httpx.TransportError):
    pass


class EncodingRefused(httpx.TransportError):
    pass


def system_resolver(host: str) -> list[str]:
    return [info[4][0] for info in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)]


def own_addresses() -> set[Address]:
    """Courier's own addresses, by its host name: in a container, one on each network it
    joins, the `courier` network's among them. Best effort: a name that does not resolve
    gives none."""
    try:
        found = system_resolver(socket.gethostname())
    except OSError:
        return set()
    return {_plain(a) for a in found}


def _plain(a: str) -> Address:
    addr = ipaddress.ip_address(a.split("%")[0])
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        return addr.ipv4_mapped
    return addr


def why_refused(addr: Address, private_ok: bool) -> str | None:
    if addr in METADATA:
        return "a cloud metadata address"
    if addr.is_loopback:
        return "a loopback address"
    if addr.is_link_local:
        return "a link-local address"
    if addr.is_unspecified or addr.is_multicast or addr.is_reserved:
        return "not a host address"
    if not addr.is_global and not private_ok:
        return "a private address, which only a host an admin typed may be"
    return None


class Guard:
    """The addresses no job reaches whatever its hosts: the server's (as its calls arrive) and
    Courier's own."""

    def __init__(self, resolver: Resolver = system_resolver, own: Iterable[Address] = ()):
        self._resolver = resolver
        self._lock = threading.Lock()
        self._never: set[Address] = set(own)

    def never(self, address: str) -> None:
        """An address of the server's, seen on a call: refused to every job from then on."""
        try:
            addr = _plain(address)
        except ValueError:
            return
        with self._lock:
            self._never.add(addr)

    def check(self, host: str, hosts: frozenset[str], typed: frozenset[str] = frozenset()) -> str:
        """The address to connect to: `host` must be one of the job's `hosts`, and every
        address it resolves to (once) is checked; `typed` are the hosts an admin typed, which
        may be private."""
        host = host.lower().rstrip(".")
        if host not in hosts:
            raise Refused(f"{host} is not a host this job reaches")
        try:
            answers = [str(ipaddress.ip_address(host.strip("[]")))]
        except ValueError:
            try:
                answers = self._resolver(host)
            except OSError as e:
                raise httpx.ConnectError(f"cannot resolve {host}: {e}") from None
        if not answers:
            raise httpx.ConnectError(f"cannot resolve {host}")
        with self._lock:
            never = set(self._never)
        for a in answers:
            addr = _plain(a)
            if addr in never:
                raise Refused(f"{host} resolves to the server's or Courier's own address")
            why = why_refused(addr, host in typed)
            if why:
                raise Refused(f"{host} resolves to {why}")
        return answers[0]


def connect(guard: Guard, host: str, port: int, hosts: frozenset[str],
            typed: frozenset[str] = frozenset()) -> socket.socket:  # fmt: skip
    """A plain TCP socket to the checked address, within 10 seconds, each read held to 20."""
    address = guard.check(host, hosts, typed)
    s = socket.create_connection((address, port), timeout=CONNECT_SECONDS)
    s.settimeout(READ_SECONDS)
    return s


class _Backend(httpcore.SyncBackend):
    def __init__(self, guard: Guard, hosts: frozenset[str], typed: frozenset[str]) -> None:
        self._guard, self._hosts, self._typed = guard, hosts, typed

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        address = self._guard.check(host, self._hosts, self._typed)
        return super().connect_tcp(address, port, timeout, local_address, socket_options)


class _Decoded(httpx.SyncByteStream):
    """An answer decoded here, never by httpx, read only up to the ceiling in decoded bytes."""

    def __init__(self, inner, coding: str, max_bytes: int, host: str) -> None:
        self._inner, self._max, self._host, self._coding = inner, max_bytes, host, coding
        self._d = {
            "gzip": lambda: zlib.decompressobj(16 + zlib.MAX_WBITS),
            "deflate": zlib.decompressobj,
        }.get(coding, lambda: None)()

    def _too_large(self) -> TooLarge:
        return TooLarge(f"the answer from {self._host} is larger than allowed")

    def __iter__(self):
        size, first = 0, True
        for chunk in self._inner:
            if self._d is None:
                out = chunk
            else:
                try:
                    out = self._d.decompress(chunk, self._max - size + 1)
                except zlib.error:
                    if not (first and self._coding == "deflate"):
                        raise httpx.DecodingError(f"{self._host} sent a damaged answer") from None
                    # deflate as some servers send it: raw, without zlib's wrapper.
                    self._d = zlib.decompressobj(-zlib.MAX_WBITS)
                    out = self._d.decompress(chunk, self._max - size + 1)
            first = False
            size += len(out)
            if size > self._max:
                raise self._too_large()
            if out:
                yield out
        if self._d is not None:
            out = self._d.flush()
            size += len(out)
            if size > self._max:
                raise self._too_large()
            if out:
                yield out

    def close(self) -> None:
        self._inner.close()


_POOL = functools.partial(
    httpcore.ConnectionPool, max_connections=4, max_keepalive_connections=2, keepalive_expiry=5.0
)


class _Network(httpx.HTTPTransport):
    def __init__(self, guard: Guard, hosts: frozenset[str], typed: frozenset[str]) -> None:
        super().__init__()
        self._pool = _POOL(
            ssl_context=ssl.create_default_context(), network_backend=_Backend(guard, hosts, typed)
        )


# What carries a call out of the process: the sockets, or in tests a stand-in beneath the rest.
network: Callable[[Guard, frozenset[str], frozenset[str]], httpx.BaseTransport] = _Network


class _Transport(httpx.BaseTransport):
    def __init__(self, inner: httpx.BaseTransport, max_bytes: int,
                 plain: frozenset[str] = frozenset()) -> None:  # fmt: skip
        self._inner, self._max, self._plain = inner, max_bytes, plain

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        # Plain HTTP only to a host an admin typed and chose it for: a node's RPC or an own
        # Esplora on the household's network (S19.3.4).
        plain_ok = url.scheme == "http" and url.host.lower().rstrip(".") in self._plain
        if url.scheme != "https" and not plain_ok:
            raise Refused(f"{url.scheme} is not allowed: Courier calls over https only")
        response = self._inner.handle_request(request)
        coding = response.headers.get("content-encoding", "identity").strip().lower() or "identity"
        if coding not in CODINGS:
            response.close()
            raise EncodingRefused(f"{url.host} answered in {coding}, which Courier does not read")
        length = response.headers.get("content-length")
        if coding == "identity" and length and length.isdigit() and int(length) > self._max:
            response.close()
            raise TooLarge(f"the answer from {url.host} is larger than allowed")
        response.stream = _Decoded(response.stream, coding, self._max, url.host)
        if coding != "identity":
            del response.headers["content-encoding"]
            response.headers.pop("content-length", None)
        return response

    def close(self) -> None:
        self._inner.close()


class Client(httpx.Client):
    """httpx.Client for one job's call: its hosts, the guard, the timeouts and the ceiling."""

    def __init__(self, guard: Guard, hosts: Iterable[str], typed: Iterable[str] = (),
                 max_bytes: int = MAX_ANSWER, plain: Iterable[str] = (),
                 **kw) -> None:  # fmt: skip
        """`plain`: the typed hosts the admin chose plain HTTP for, the only ones reached
        without TLS."""
        if "verify" in kw:
            raise TypeError("TLS is always verified against the system's roots")
        allowed = frozenset(x.lower().rstrip(".") for x in hosts)
        named = frozenset(x.lower().rstrip(".") for x in typed)
        plain_hosts = frozenset(x.lower().rstrip(".") for x in plain) & named
        headers = {
            "User-Agent": "MoolaKata Courier",
            "Accept-Encoding": "gzip, deflate",
            **(kw.pop("headers", None) or {}),
        }
        super().__init__(
            transport=_Transport(network(guard, allowed, named), max_bytes, plain_hosts),
            follow_redirects=False,
            headers=headers,
            **kw,
        )
        self.timeout = TIMEOUT

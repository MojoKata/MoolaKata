"""Outbound calls (requirements S13.5): one httpx client behind an egress guard. Only the hosts
of enabled price sources, the bitcoin explorer or node, and links are reached; never loopback,
link-local or cloud metadata addresses unless an admin allows that host by name; with
timeouts and a ceiling on the size of a response, whether or not it announces its length.

Only IPv4 is reached (S13.5): a name's IPv6 answers are dropped, and a name with no IPv4 address
is refused. Each connection goes to an address the guard checked, never to a second lookup, so a
name can't change its answer in between; a name with several is tried at each in turn until one
connects. TLS is verified before anything is sent: a public
certificate against the system's roots and the name, or, for a server whose certificate is its
own (S11.1.3, S18.4), its key against the fingerprints pinned for it."""

import functools
import hashlib
import ipaddress
import socket
import ssl
import threading
import zlib
from collections.abc import Callable, Iterable, Mapping

import httpcore
import httpx
from cryptography import x509
from cryptography.hazmat.primitives import serialization

from .said import Reason

TIMEOUT = httpx.Timeout(20.0, connect=10.0)
MAX_RESPONSE = 20 * 1024 * 1024
# Cloud metadata services' IPv4 addresses: an IPv6 one is never reached (S13.5).
METADATA = {
    ipaddress.ip_address("169.254.169.254"),
    ipaddress.ip_address("100.100.100.200"),
}


class EgressRefused(Reason, httpx.TransportError):
    """A host or an address the guard refuses (S13.5): a reason of the table's, by its code and
    values (S17.3.11)."""


class ResponseTooLarge(httpx.TransportError):
    pass


class CertificateRefused(httpx.ConnectError):
    """A pinned server presented a certificate whose key isn't one pinned for it."""

    def __init__(self, fingerprint: str):
        super().__init__(f"the server's certificate key {fingerprint} is not the one pinned")
        self.fingerprint = fingerprint


def key_fingerprint(der: bytes) -> str:
    """A certificate's key, as pinned: the SHA-256 of its SubjectPublicKeyInfo, in hex."""
    spki = (
        x509.load_der_x509_certificate(der)
        .public_key()
        .public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    )
    return hashlib.sha256(spki).hexdigest()


def _forbidden(addr: ipaddress.IPv4Address) -> str | None:
    """The kind of address the guard never reaches unless allowed by name, or None."""
    if addr in METADATA:
        return "metadata"
    if addr.is_loopback:
        return "loopback"
    if addr.is_link_local:
        return "link-local"
    if addr.is_unspecified or addr.is_multicast or addr.is_reserved:
        return "other"
    return None


# The addresses a host names for a TCP connection; a port changes none of them.
Resolver = Callable[[str], list[str]]


def system_resolver(host: str) -> list[str]:
    return [info[4][0] for info in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)]


class Guard:
    """Which hosts may be reached. The allowed set is rebuilt when Settings change."""

    def __init__(self, resolver: Resolver = system_resolver) -> None:
        self._lock = threading.Lock()
        self._hosts: set[str] = set()
        self._named: dict[str, set[str]] = {}
        self._resolver = resolver

    def allow(
        self, hosts: Iterable[str], allowed_by_name: Mapping[str, Iterable[str]] | None = None
    ) -> None:
        """Hosts in use, and, by the client that uses them (`bitcoin`, `link`, `courier`), those
        an admin allowed by name to be loopback or link-local (a node on this machine)."""
        with self._lock:
            self._hosts = {h.lower().rstrip(".") for h in hosts}
            self._named = {
                use: {h.lower().rstrip(".") for h in named}
                for use, named in (allowed_by_name or {}).items()
            }

    def snapshot(self) -> tuple[set[str], dict[str, set[str]]]:
        with self._lock:
            return set(self._hosts), {use: set(h) for use, h in self._named.items()}

    def check(self, host: str, port: int, use: str | None = None) -> list[str]:
        """The addresses to connect to for this host, in the order to try them, once it is
        allowed: its IPv4 addresses alone (S13.5), each checked. A host named for one client
        is exempt for that client alone: a link to Courier's host is judged as any link is
        (S11.2)."""
        host = host.lower().rstrip(".")
        with self._lock:
            allowed, named = host in self._hosts, host in self._named.get(use or "", ())
        if not allowed:
            raise EgressRefused("reason.egress-host-unset", host=host)
        try:
            literal = ipaddress.ip_address(host.strip("[]").split("%")[0])
        except ValueError:
            try:
                answers = self._resolver(host)
            except OSError as e:
                raise httpx.ConnectError(f"cannot resolve {host}: {e}") from None
        else:
            if literal.version != 4:
                raise EgressRefused("reason.egress-ipv6", host=host)
            answers = [str(literal)]
        if not answers:
            raise httpx.ConnectError(f"cannot resolve {host}")
        # An IPv6 answer is dropped, scoped (`fe80::1%eth0`) or not: an IPv4 address written
        # as IPv6 (`::ffff:…`) is none of ours to read as IPv4 either.
        addrs = []
        for a in dict.fromkeys(answers):
            try:
                addr = ipaddress.ip_address(a)
            except ValueError:
                continue
            if addr.version == 4:
                addrs.append(addr)
        if not addrs:
            raise EgressRefused("reason.egress-no-ipv4", host=host)
        for a in addrs if not named else ():
            why = _forbidden(a)
            if why:
                raise EgressRefused("reason.egress-forbidden", host=host, kind=why)
        return [str(a) for a in addrs]

    def using(self, use: str | None) -> Using:
        """This guard as one client asks it: each check made for that use."""
        return Using(self, use)


class Using:
    """A guard's checks, each made for one client's use."""

    def __init__(self, guard: Guard, use: str | None) -> None:
        self._guard, self._use = guard, use

    def check(self, host: str, port: int) -> list[str]:
        return self._guard.check(host, port, self._use)


PRESENTED = "moolakata-pinned-key"
# The pins of a call that pins nothing yet but keeps the key it was shown: a pairing's, whose
# answer names the key it must have been (Courier's, S19.5.2), checked by its caller.
ANY_KEY = frozenset({"*"})


def presented(response: httpx.Response) -> str | None:
    """The pinned certificate key a response came over, when the server was pinned."""
    stream = response.extensions.get("network_stream")
    return stream.get_extra_info(PRESENTED) if stream is not None else None


class _Stream(httpcore.NetworkStream):
    """A connection whose TLS, once made, is checked against the pins before it is used."""

    def __init__(
        self, inner: httpcore.NetworkStream, pins: frozenset[str] | None, presented=None
    ) -> None:
        self._inner = inner
        self._pins = pins
        self._presented = presented  # the pinned key this TLS connection came over

    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        return self._inner.read(max_bytes, timeout)

    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        self._inner.write(buffer, timeout)

    def close(self) -> None:
        self._inner.close()

    def start_tls(self, ssl_context, server_hostname=None, timeout=None):
        tls = self._inner.start_tls(ssl_context, server_hostname, timeout)
        if self._pins is not None:
            sock = tls.get_extra_info("socket")
            der = sock.getpeercert(binary_form=True) if sock is not None else None
            fp = key_fingerprint(der) if der else ""
            if fp not in self._pins and self._pins != ANY_KEY:
                tls.close()
                raise CertificateRefused(fp)
            return _Stream(tls, None, fp)
        return _Stream(tls, None)

    def get_extra_info(self, info: str):
        if info == PRESENTED:
            return self._presented
        return self._inner.get_extra_info(info)


class _Backend(httpcore.SyncBackend):
    def __init__(self, guard: Using, pins: frozenset[str] | None) -> None:
        self._guard = guard
        self._pins = pins

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        """Each address the guard checked, in turn, until one connects, each within the
        connect time limit (S13.5); the last one's failure when none does."""
        failed: Exception | None = None
        for address in self._guard.check(host, port):
            try:
                stream = super().connect_tcp(address, port, timeout, local_address, socket_options)
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as e:
                failed = e
                continue
            return _Stream(stream, self._pins)
        assert failed is not None  # the guard answers at least one address, or refuses
        raise failed


class EncodingRefused(httpx.TransportError):
    """An answer in a content coding MoolaKata doesn't decode, so can't hold to the ceiling."""


class _Decoded(httpx.SyncByteStream):
    """An answer decoded here, never by httpx, and read only up to the ceiling in decoded
    bytes, however it is sent (S13.5): 20 MB of gzip that would inflate to gigabytes stops at
    20 MB."""

    def __init__(self, inner, coding: str, max_bytes: int, host: str) -> None:
        self._inner, self._max, self._host = inner, max_bytes, host
        self._coding = coding
        # gzip by its header; deflate as zlib wraps it, or raw as some servers send it.
        self._d = {
            "gzip": lambda: zlib.decompressobj(16 + zlib.MAX_WBITS),
            "deflate": zlib.decompressobj,
        }.get(coding, lambda: None)()

    def _too_large(self):
        return ResponseTooLarge(f"the response from {self._host} is larger than allowed")

    def __iter__(self):
        size, first = 0, True
        for chunk in self._inner:
            if self._d is None:
                out = chunk
            else:
                try:
                    # Never asked for more than the rest of the ceiling and a byte.
                    out = self._d.decompress(chunk, self._max - size + 1)
                except zlib.error:
                    if not (first and self._coding == "deflate"):
                        raise httpx.DecodingError(f"{self._host} sent a damaged answer") from None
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


def tls_context(pins: frozenset[str] | None) -> ssl.SSLContext:
    """The system's roots and the name, or, pinned, no chain at all: the key decides."""
    ctx = ssl.create_default_context()
    if pins is not None:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    return ctx


class _Network(httpx.HTTPTransport):
    """The sockets: each connection made through the guard, to the address it checked, and its
    TLS checked against the pins, before anything is sent."""

    def __init__(self, guard: Using, pins: frozenset[str] | None) -> None:
        super().__init__()
        self._pool = _POOL(ssl_context=tls_context(pins), network_backend=_Backend(guard, pins))


# The pool's sizes and how long an idle connection is kept: tuning values no requirement
# names, set once at import.
# pragma: no mutate start
_POOL = functools.partial(
    httpcore.ConnectionPool, max_connections=10, max_keepalive_connections=5, keepalive_expiry=5.0
)
# pragma: no mutate end


# What carries a call out of the process: the sockets, or in tests another app in the same
# process, beneath everything else this module does to a call and its answer.
network: Callable[[Using, frozenset[str] | None], httpx.BaseTransport] = _Network

CODINGS = ("identity", "gzip", "deflate")


class _Transport(httpx.BaseTransport):
    def __init__(self, inner: httpx.BaseTransport, max_bytes: int) -> None:
        self._inner = inner
        self._max = max_bytes

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        if url.scheme not in ("https", "http"):
            raise EgressRefused("reason.egress-scheme", scheme=url.scheme)
        response = self._inner.handle_request(request)
        coding = response.headers.get("content-encoding", "identity").strip().lower() or "identity"
        if coding not in CODINGS:
            response.close()
            raise EncodingRefused(
                f"{url.host} answered in {coding}, which this server does not read"
            )
        length = response.headers.get("content-length")
        if coding == "identity" and length and length.isdigit() and int(length) > self._max:
            response.close()
            raise ResponseTooLarge(f"the response from {url.host} is larger than allowed")
        response.stream = _Decoded(response.stream, coding, self._max, url.host)
        # Decoded here: httpx sees the answer as it now is.
        if coding != "identity":
            del response.headers["content-encoding"]
            response.headers.pop("content-length", None)
        return response

    def close(self) -> None:
        self._inner.close()


class Client(httpx.Client):
    """httpx.Client with the guard, the timeouts and a ceiling on the bytes read. `pins`, the
    fingerprints of certificate keys accepted for a server whose certificate is its own, takes
    the place of the system's roots for that server. `use` is the client asking the guard
    (`link`, `bitcoin`), for the hosts an admin named for it."""

    def __init__(
        self,
        guard: Guard,
        max_bytes: int = MAX_RESPONSE,
        pins: Iterable[str] | None = None,
        use: str | None = None,
        **kw,
    ) -> None:
        if "verify" in kw:
            raise TypeError("TLS is always verified: pin a server's own certificate instead")
        # Only the codings `_Transport` decodes, counting what they decode to.
        headers = {
            "User-Agent": "MoolaKata",
            "Accept-Encoding": "gzip, deflate",
            **(kw.pop("headers", None) or {}),
        }
        pinned = frozenset(pins) if pins is not None else None
        super().__init__(
            transport=_Transport(network(guard.using(use), pinned), max_bytes),
            follow_redirects=False,
            headers=headers,
            **kw,
        )
        # Which limits is tuning (S13.5 says only "with timeouts"): httpx's own would be one on
        # each step too.
        self.timeout = TIMEOUT  # pragma: no mutate

    def get_bytes(self, url: str, **kw) -> tuple[httpx.Response, bytes]:
        """GET, its answer read whole: the transport holds it to the ceiling, decoded."""
        r = self.get(url, **kw)
        return r, r.content

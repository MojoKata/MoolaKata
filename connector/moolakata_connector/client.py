"""Calls out (requirements S18.2.2, S18.1.1): the connector only opens connections, to
MoolaKata and to each driver's declared hosts, through one egress allowlist that refuses any
other host. The standard library's HTTPS client, TLS always verified before anything is sent:
a public certificate against the system's roots, and MoolaKata's own against the key its
pairing code pinned (protocol §1.2). The signature on each answer proves who wrote it."""

import contextlib
import hashlib
import http.client
import ipaddress
import json
import os
import socket
import ssl
import threading
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from cryptography import x509
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from . import VERSION, signing, tandem, texts
from .keys import Pairing, fingerprint, unb64


class EgressRefused(texts.Coded):
    """A call the egress allowlist stops, by its code and values (S18.1.2)."""


class SlowAnswer(texts.Coded, TimeoutError):
    """An answer past the call's deadline, by its code and values."""


# Where every call goes: no version in the path, each call naming its release (protocol §5).
PATH = "/connector"
MAX_ANSWER = 25 * 1024 * 1024  # what one answer may hold (S18.1.2)
DEADLINE = 60  # seconds a whole call may take, an answer that trickles in included (S18.2.2)
LOOPBACK_OK = os.environ.get("MOOLAKATA_CONNECTOR_DEV") == "1"  # a dev MoolaKata on localhost


# Cloud metadata services' IPv4 addresses, as MoolaKata's guard names them (S13.5): an IPv6
# address is never reached.
METADATA = {
    ipaddress.ip_address("169.254.169.254"),
    ipaddress.ip_address("100.100.100.200"),
}


def vetted(host: str, port: int) -> list[str]:
    """The addresses to connect to, in the order to try them, resolved once: IPv4 alone, as
    MoolaKata's guard reaches (S13.5), a host with none refused; cloud metadata, loopback,
    link-local, multicast, reserved and unspecified addresses are refused, and the connection
    goes to an address checked, never a second lookup's."""
    answers = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    if not answers:
        raise EgressRefused("connection.host-unresolved", host=host)
    addrs: list[str] = []
    for *_, sa in answers:
        ip = ipaddress.ip_address(sa[0].split("%")[0])
        if ip.version != 4 or sa[0] in addrs:
            continue
        if ip in METADATA or (ip.is_loopback and not LOOPBACK_OK) or ip.is_link_local:
            raise EgressRefused("connection.host-refused", host=host, ip=str(ip), kind="never")
        if ip.is_unspecified or ip.is_multicast or ip.is_reserved:
            raise EgressRefused("connection.host-refused", host=host, ip=str(ip), kind="not-host")
        addrs.append(sa[0])
    if not addrs:
        raise EgressRefused("connection.host-no-ipv4", host=host)
    return addrs


def connect(host: str, port: int, timeout: float) -> socket.socket:
    """A TCP socket to the first of the addresses vetted that connects, each tried in turn
    (S13.5); the last one's failure when none does."""
    failed: OSError | None = None
    for address in vetted(host, port):
        try:
            return socket.create_connection((address, port), timeout=timeout)
        except OSError as e:
            failed = e
    assert failed is not None  # vetted answers at least one address, or refuses
    raise failed


@dataclass
class Egress:
    """The hosts that may be reached: MoolaKata's for the connector's own calls, and for each
    driver's run only the hosts that driver declared (S18.1.2)."""

    allowed: set[str] = field(default_factory=set)

    def allow(self, *hosts: str) -> None:
        self.allowed |= {h.lower() for h in hosts if h}

    def check(self, host: str) -> None:
        if host.lower() not in self.allowed:
            raise EgressRefused("connection.host-not-reached", host=host)


@dataclass
class Answer:
    status: int
    headers: dict
    body: bytes
    cert: str | None = None  # the pinned certificate key it came over

    def json(self) -> dict:
        return json.loads(self.body) if self.body else {}

    def typed_json(self) -> bool:
        """Whether it was sent as `application/json`, as every answer of MoolaKata's is
        (protocol §1.4): its type without its parameters, in any case."""
        ctype = next((v for k, v in self.headers.items() if k.lower() == "content-type"), "")
        return ctype.partition(";")[0].strip().lower() == "application/json"


class CertificateRefused(Exception):
    def __init__(self, fingerprint: str):
        super().__init__(texts.text("certificate-other", {"key": fingerprint[:16]}))
        self.fingerprint = fingerprint


def key_fingerprint(der: bytes) -> str:
    """A certificate's key, as pinned: the SHA-256 of its SubjectPublicKeyInfo, in hex."""
    key = x509.load_der_x509_certificate(der).public_key()
    return hashlib.sha256(
        key.public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    ).hexdigest()


class Transport:
    """One HTTPS request, its TLS verified before anything is sent: against the system's roots
    and the name, or, with `pins`, against the certificate keys pinned for that server."""

    def __init__(self, egress: Egress):
        self.egress = egress

    def with_egress(self, egress: Egress) -> Transport:
        """The same transport held to another allowlist: one driver run's."""
        import copy

        other = copy.copy(self)
        other.egress = egress
        return other

    def request(self, method: str, url: str, headers: dict, body: bytes, pins=None) -> Answer:
        u = urlsplit(url)
        host = u.hostname or ""
        self.egress.check(host)
        if u.scheme != "https":
            raise EgressRefused("connection.address-not-https", address=url)
        ctx = ssl.create_default_context()
        if pins is not None:
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        port = u.port or 443
        conn = http.client.HTTPSConnection(host, port, timeout=DEADLINE, context=ctx)
        # The socket's timeout bounds each read; the whole call is bounded by closing the
        # socket at its deadline, so an answer of a byte a minute ends too.
        ended = threading.Event()
        live: list[socket.socket] = []  # the socket now in use: the TCP one, then the TLS one

        def end() -> None:
            ended.set()
            for s in live[-1:]:
                with contextlib.suppress(OSError):
                    s.shutdown(socket.SHUT_RDWR)

        def hold(s: socket.socket) -> socket.socket:
            """The socket now in use, shut at once when the deadline passed while it opened."""
            live.append(s)
            if ended.is_set():
                end()
            return s

        timer = threading.Timer(DEADLINE, end)
        timer.daemon = True
        timer.start()
        try:
            hold(connect(host, port, DEADLINE))
            conn.sock = hold(ctx.wrap_socket(live[0], server_hostname=host))
            cert = None
            if pins is not None:
                cert = key_fingerprint(conn.sock.getpeercert(binary_form=True) or b"")
                if cert not in pins:
                    raise CertificateRefused(cert)
            path = u.path + (f"?{u.query}" if u.query else "")
            conn.request(method, path, body=body, headers=headers)
            r = conn.getresponse()
            body = r.read(MAX_ANSWER + 1)
            if ended.is_set():
                raise SlowAnswer("connection.answer-too-slow", host=host, limit=DEADLINE)
            if len(body) > MAX_ANSWER:
                raise EgressRefused("connection.answer-too-large", host=host, most=MAX_ANSWER >> 20)
            return Answer(r.status, {k: v for k, v in r.getheaders()}, body, cert)
        except OSError, http.client.HTTPException:
            if ended.is_set():
                raise SlowAnswer("connection.answer-too-slow", host=host, limit=DEADLINE) from None
            raise
        finally:
            timer.cancel()
            conn.close()


class ServerError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        status: int = 0,
        retry_after: int = 0,
        signed: bool = True,
    ):
        super().__init__(message)
        self.code, self.message, self.status, self.retry_after = code, message, status, retry_after
        self.signed = signed


# The refusals MoolaKata makes before it checks a call, so unsigned (protocol §7): the connector
# acts on these, by their status and code, and on no other unsigned answer.
UNSIGNED = {(503, "locked"), (429, "uploads-in-flight"), (429, "limit"), (413, "too-large")}


class Server:
    """MoolaKata, as the connector calls it: signed calls, signed answers. Each call names the
    key that signs it: the action key from the vault, or, for a locked report and `unpaired`,
    the status key (S18.4.2)."""

    def __init__(self, pairing: Pairing, transport: Transport, server_public: bytes, on_cert=None):
        self.pairing = pairing
        self.transport = transport
        self.server_public = server_public
        # Called with (pinned, next) when the server announces its next certificate key, or
        # starts using the one it announced, so the pairing keeps them (protocol §1.2).
        self.on_cert = on_cert

    def call(
        self,
        path: str,
        data: dict | None = None,
        body: bytes | None = None,
        ctype=None,
        *,
        key: Ed25519PrivateKey,
    ):
        payload = body if body is not None else json.dumps(data or {}).encode()
        headers, nonce = signing.sign(key, "POST", path, payload, self.pairing.server_fp)
        me = fingerprint(key.public_key().public_bytes_raw())  # the caller the answer names
        call = signing.body_hash(payload)
        headers |= {
            "Content-Type": ctype or "application/json",
            tandem.HEADER: VERSION,
            # The hash the signature covers, so MoolaKata checks the signature before it reads
            # the body (protocol §3.1).
            "MK-Conn-Body-SHA256": call,
        }
        p, url = self.pairing, self.pairing.address.rstrip("/") + path
        try:
            r = self.transport.request("POST", url, headers, payload, pins=p.pins())
        except CertificateRefused as e:
            raise ServerError("certificate-changed", str(e)) from None
        if not _signed(r.headers):
            raise _unsigned(r)
        signing.verify_answer(self.server_public, r.status, r.body, nonce, r.headers, me, call)
        # MoolaKata of another release is answered no further, its refusal of this connector's
        # calls too: they speak only to their own (protocol §5).
        _release(r)
        if r.cert is not None and r.cert == p.cert_next and self.on_cert:
            self.on_cert(r.cert, None)  # the announced key is in use now
        if r.body and not r.typed_json():
            said = texts.text("server-not-json", {"address": p.address})
            raise ServerError("server-not-moolakata", said, r.status)
        out = r.json()
        new = out.get("certificate") if isinstance(out, dict) else None
        if p.cert and isinstance(new, str) and new not in (p.cert, p.cert_next) and self.on_cert:
            self.on_cert(p.cert, new)
        if r.status >= 400:
            retry = r.headers.get("Retry-After") or r.headers.get("retry-after") or "0"
            # The server's own words, as they came (S17.3.11).
            raise ServerError(
                out.get("code", "refused"),
                out.get("message") or texts.text("server-refused", {"status": r.status}),
                r.status,
                int(retry) if retry.isdigit() else 0,
            )
        return out


def _release(r: Answer) -> None:
    theirs = next((v for k, v in r.headers.items() if k.lower() == "mk-version"), None)
    if tandem.same(theirs, VERSION):
        return
    theirs = (theirs or "none")[:40]
    newer = "server" if tandem.newer(theirs, VERSION) else "connector"
    said = texts.text(
        "server-version-other", {"server": theirs, "connector": VERSION, "newer": newer}
    )
    raise ServerError("version-other", said, r.status)


def _signed(headers) -> bool:
    return any(k.lower() == "mk-conn-signature" for k in headers)


def _unsigned(r: Answer) -> ServerError:
    """An answer without a signature: one of MoolaKata's refusals before it reads a call, by
    its status and code; anything else, whoever sent it, is `answer-unsigned`."""
    try:
        out = r.json()
    except ValueError:
        out = {}
    code = out.get("code") if isinstance(out, dict) else None
    if (r.status, code) in UNSIGNED:
        retry = r.headers.get("Retry-After") or r.headers.get("retry-after") or "0"
        return ServerError(
            code,
            str(out.get("detail") or code),
            r.status,
            int(retry) if retry.isdigit() else 0,
            signed=False,
        )
    said = texts.text("answer-unsigned", {"status": r.status})
    return ServerError("answer-unsigned", said, r.status, 0, False)


def hello(transport: Transport, address: str, pins=None) -> dict:
    try:
        r = transport.request(
            "GET", address.rstrip("/") + f"{PATH}/hello", {tandem.HEADER: VERSION}, b"", pins=pins
        )
    except CertificateRefused as e:
        raise ServerError("certificate-changed", str(e)) from None
    try:
        out = r.json() if r.status == 200 and r.typed_json() else None
    except ValueError:
        out = None
    # MoolaKata's hello is a JSON object naming its key, sent as `application/json` (protocol
    # §1.4, §4); anything else, at any status, is some other server.
    if not isinstance(out, dict) or not isinstance(out.get("key"), str):
        raise ServerError(
            "server-not-moolakata", texts.text("server-not-ours", {"address": address})
        )
    return out


def server_key(hello_answer: dict) -> bytes:
    return unb64(hello_answer["key"])

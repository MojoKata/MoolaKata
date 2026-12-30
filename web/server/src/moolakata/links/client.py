"""Calling a linked server (requirements S11.1.3, S11.2): signed requests over HTTPS through
the egress guard, TLS verified (a public certificate against the system's roots, a server's own
against the key pinned for it), and their signed answers checked against the call they answer."""

import json
import logging
import re
import time
from urllib.parse import quote, urlsplit, urlunsplit

from .. import exactjson, net
from ..releases import own_build
from . import PROTOCOL, keys, sealed, signing

log = logging.getLogger("moolakata.links")


def _build_header(srv) -> dict:
    """The caller's build beside its version, when it has one (link-protocol.md §3.1)."""
    build = own_build(srv).get("build")
    return {"MK-Link-Build": build} if build else {}


_CODE = re.compile(r"^[a-z][a-z0-9-]{0,39}$")
# The refusals made before a call's signature could be checked, so unsigned (§7), by status.
UNSIGNED = {429: "limit", 503: "locked", 413: "too-large"}
# A peer's refusal in this server's own words, by its code (link-protocol.md §7).
REFUSALS = {
    "unsigned": "The other server says the call was not signed.",
    "clock-skew": "The other server says this server's time is more than a minute off.",
    "bad-signature": "The other server did not accept this server's signature.",
    "replayed": "The other server says it has seen this call already.",
    "not-linked": "The other server has no link with this one.",
    "limit": "The other server is limiting calls; it is asked again later.",
    "busy": "The other server is pulling from this one; it is asked again at the next exchange.",
    "locked": "The other server is locked; it is asked again at the next exchange.",
    "not-shared": "The other server shares no such file with this one.",
    "protocol-unsupported": "The other server does not answer this protocol.",
    "code-used": "The link code was used, has expired, or was withdrawn.",
    "already-linked": "The two servers are already linked.",
    "change-refused": "The other server refused a change this one sent.",
    "too-large": "The other server says the call is larger than it takes.",
    "server-error": "The other server failed on the call; its admin can read its log.",
}


def refusal(code: str, status: int, protocols=None) -> str:
    if code == "protocol-unsupported" and isinstance(protocols, list) and protocols:
        # The peer's list, quoted as `shown` keeps it, else this server's words alone.
        spoken = shown(", ".join(str(int(p)) for p in protocols if isinstance(p, int)), "")
        if spoken:
            return (
                f"The other server speaks link protocol {spoken}; this one speaks {PROTOCOL}. "
                "The older server needs updating."
            )
    from .lifecycle import STATES

    # A state of a link's alone: any other `link-` code a peer sends is quoted as a code, never
    # read into this server's own words (S13.7.9).
    if code.startswith("link-") and code.removeprefix("link-") in STATES:
        return f"The link is {code.removeprefix('link-')} on the other server."
    return REFUSALS.get(code, f"The other server refused the call ({code}, HTTP {status}).")


def peer_code(code) -> str:
    """A peer's refusal code as this server's own (S13.8.3): one in link-protocol.md §7's table,
    a `link-<state>` among them, is kept; any other is `refused`, so a peer never decides
    this server's codes."""
    from .lifecycle import STATES

    if not isinstance(code, str):
        return "refused"
    if code in REFUSALS or (code.startswith("link-") and code.removeprefix("link-") in STATES):
        return code
    return "refused"


class LinkError(Exception):
    """The linked server couldn't be reached, or refused: the message says which."""

    # Every code it carries: its own, a signed answer's checks', and a peer's as `peer_code`
    # keeps them. The routes answer them, so the OpenAPI document lists them (S13.8.3).
    CODES = (
        "address-invalid",
        "already-linked",
        "answer-unsigned",
        "bad-signature",
        "busy",
        "certificate-changed",
        "certificate-unread",
        "change-failed",
        "change-refused",
        "clock-skew",
        "code-invalid",
        "code-used",
        "file-refused",
        "fingerprint-mismatch",
        "limit",
        "link-active",
        "link-ended",
        "link-invited",
        "link-paused",
        "link-pending",
        "link-requested",
        "locked",
        "no-address",
        "no-certificate",
        "not-found",
        "not-linked",
        "not-moolakata",
        "not-requested",
        "not-shared",
        "protocol-unsupported",
        "refused",
        "replayed",
        "server-error",
        "state-invalid",
        "too-large",
        "unreachable",
        "unsigned",
    )

    def __init__(
        self, code: str, message: str, offered: str | None = None, reason: str | None = None
    ):
        super().__init__(message)
        self.code = code
        self.message = message
        # A certificate key the peer presented that isn't the one pinned for it.
        self.offered = offered
        # The peer's own reason for refusing a change this server sent, as `shown` keeps it
        # (S11.7).
        self.reason = reason


SHOWN_MAX = 200  # the longest text a peer chose that this server's alerts carry (S13.7.9)
# What a peer's refusal of a change shows when its reason isn't one `shown` keeps.
NO_REASON = "it gave no reason this server shows"
# What this server's own reason quotes of a value the peer sent that `shown` doesn't keep.
NOT_SHOWN = "(not shown)"
# An HTML tag: `<` then a letter, `/`, `!` or `?`, up to the next `>`. A `<` that opens none
# (`1 < 2`) is kept as text.
_TAG = re.compile(r"<[A-Za-z/!?][^<>]*>")


def shown(text, otherwise: str = NO_REASON) -> str:
    """A text a peer chose, as this server's alerts and emails may carry it (S13.7.9): its
    HTML tags stripped, then one printable line of up to `SHOWN_MAX` characters. Any other,
    and one whose stripping leaves a tag (`<<b>b>`), is `otherwise`, since a peer never puts
    more than that into this server's alerts and emails."""
    if not isinstance(text, str):
        return otherwise
    text = _TAG.sub("", text)
    if _TAG.search(text):
        return otherwise
    text = text.strip()
    if not text or len(text) > SHOWN_MAX or not text.isprintable():
        return otherwise
    return text


def checked_address(address: str) -> str:
    """A link address as S11.2 has it: `https`, a host, no query or fragment."""
    try:
        u = urlsplit((address or "").strip())
    except ValueError:
        u = None
    if u is None or u.scheme != "https" or not u.hostname or u.query or u.fragment:
        raise LinkError(
            "address-invalid", "A link address is https://, with a host and nothing after its path."
        )
    return urlunsplit((u.scheme, u.netloc, u.path.rstrip("/"), "", ""))


def _url(address: str, path: str) -> str:
    """The base's own path with the call's appended, never the two strings run together."""
    u = urlsplit(checked_address(address))
    path, _, query = path.partition("?")
    return urlunsplit((u.scheme, u.netloc, u.path + path, query, ""))


def _client(srv, pins, max_bytes: int = net.MAX_RESPONSE) -> net.Client:
    return net.Client(srv.guard, max_bytes=max_bytes, pins=pins, use="link")


def _unreachable(address: str, e: Exception) -> LinkError:
    if isinstance(e, net.CertificateRefused):
        return LinkError(
            "certificate-changed",
            f"{address} presented a certificate key ({keys.short(e.fingerprint)}) other than "
            "the one this link was made with: its admin can read out the new one.",
            offered=e.fingerprint,
        )
    return LinkError("unreachable", f"{address} did not answer ({type(e).__name__}).")


def _own(srv):
    return keys.signing_key(srv), keys.own_public(srv)[1]


def hello(srv, address: str, pins=None) -> dict:
    """The unsigned hello: the peer's protocol, fingerprint and key."""
    try:
        r = _client(srv, pins).get(_url(address, "/link/v1/hello"))
    except net.httpx.HTTPError as e:
        raise _unreachable(address, e) from None
    if r.status_code != 200:
        raise LinkError(
            "not-moolakata",
            f"{address} does not answer as a linked server would: check the address.",
        )
    return r.json()


def call(
    srv,
    address: str,
    peer_key: bytes,
    path: str,
    data: dict | None = None,
    pins=None,
    seen: list | None = None,
) -> dict:
    """A signed POST to the peer, its answer checked against the peer's key and this call.
    `seen` gets the pinned certificate key the answer came over."""
    own, own_fp = _own(srv)
    body = exactjson.dumps(data or {}, separators=(",", ":")).encode()
    signed = signing.sign_request(own, "POST", path, body, keys.fingerprint(peer_key))
    headers = {
        **signed.headers,
        "MK-Link-Body-SHA256": signed.body_hash,
        "Content-Type": "application/json",
        "MK-Link-Protocol": str(PROTOCOL),
        "MK-Link-Version": srv.version,
        # Its build beside it, when it has one (link-protocol.md §3.1, S11.10.2).
        **_build_header(srv),
    }
    try:
        with _client(srv, pins).stream(
            "POST", _url(address, path), content=body, headers=headers
        ) as r:
            # The answer's time is held to when it arrived, not to when its body was read
            # (link-protocol.md §3.3): a large change over a slow line is no clock problem.
            arrived = time.time()
            content = r.read()
    except net.httpx.HTTPError as e:
        raise _unreachable(address, e) from None
    if r.status_code in UNSIGNED and "mk-link-signature" not in r.headers:
        # Refused before the answering server could sign to the call: it limits calls, it is
        # locked, or the call is past its size; asked again later (link-protocol.md §7).
        code = UNSIGNED[r.status_code]
        raise LinkError(code, refusal(code, r.status_code))
    asked = signing.Asked(signed.nonce, own_fp, signed.body_hash)
    try:
        signing.verify_answer(peer_key, r.status_code, content, asked, r.headers, now=arrived)
    except signing.Refused as e:
        raise LinkError(e.code, e.message) from None
    if seen is not None and (key := net.presented(r)):
        seen.append(key)
    out = _json(address, r.headers, content)
    if r.status_code >= 400:
        raise _refused(address, path, r.status_code, out)
    return out


def _json(address: str, headers, content: bytes):
    """A signed answer's body: JSON, sent as `application/json`, else the peer doesn't answer
    as a MoolaKata server does, a refusal like any other, recorded on its link (link-protocol.md
    §1.4)."""
    from .gate import JSON, media

    try:
        if not content:
            return {}
        if media(headers) != JSON:
            raise ValueError("not sent as JSON")
        return exactjson.loads(content)
    except ValueError:
        raise LinkError(
            "not-moolakata", f"{address} answered with a body that is not JSON."
        ) from None


def _refused(address: str, path: str, status: int, out) -> LinkError:
    """A peer's signed refusal as this server's own: its code as `peer_code` keeps it, and the
    peer's own words in the log only, never in an alert or email (S13.7.9), but for its reason
    for refusing a change, as `shown` keeps it (S11.7)."""
    out = out if isinstance(out, dict) else {}
    sent = out.get("code")
    log.info("%s refused %s: %r %r", address, path, str(sent)[:40], str(out.get("message"))[:200])
    code = peer_code(sent)
    told = sent if code == "refused" and isinstance(sent, str) and _CODE.match(sent) else code
    reason = shown(out.get("message")) if code == "change-refused" else None
    return LinkError(code, refusal(told, status, out.get("protocols")), reason=reason)


def iter_file(srv, address: str, peer_key: bytes, file_id: str, digest_out: list, pins=None):
    """One document's sealed bytes from the peer, piece by piece as they arrive. When the stream
    ends, the peer's signature over their SHA-256 is checked, and the digest appended to
    `digest_out`; a bad one raises before the last piece is taken as good. The answer is read
    up to the longest a document crosses as, not the 20 MB of a JSON answer (link-protocol.md
    §1.4)."""
    import hashlib

    from .sealed import max_document

    own, own_fp = _own(srv)
    path = "/link/v1/file"
    body = json.dumps({"id": file_id}, separators=(",", ":")).encode()
    signed = signing.sign_request(own, "POST", path, body, keys.fingerprint(peer_key))
    headers = {
        **signed.headers,
        "MK-Link-Body-SHA256": signed.body_hash,
        "Content-Type": "application/json",
        "MK-Link-Protocol": str(PROTOCOL),
        "MK-Link-Version": srv.version,
        # Its build beside it, when it has one (link-protocol.md §3.1, S11.10.2).
        **_build_header(srv),
    }
    h = hashlib.sha256()
    try:
        c = _client(srv, pins, max_document())
        with c.stream("POST", _url(address, path), content=body, headers=headers) as r:
            # Its time is held to when it arrived: a document takes as long as the line needs.
            arrived = time.time()
            if r.status_code != 200:
                r.read()
                raise LinkError("file-refused", f"The file was refused ({r.status_code}).")
            for piece in r.iter_bytes():
                h.update(piece)
                yield piece
            answer_headers = r.headers
    except net.httpx.HTTPError as e:
        raise _unreachable(address, e) from None
    digest = h.hexdigest()
    asked = signing.Asked(signed.nonce, own_fp, signed.body_hash)
    try:
        signing.verify_answer(peer_key, 200, b"", asked, answer_headers, now=arrived, digest=digest)
    except signing.Refused as e:
        raise LinkError(e.code, e.message) from None
    digest_out.append(digest)


def send_file(srv, address: str, peer_key: bytes, file_id: str, path, digest: str, pins=None):
    """One document, sealed to the peer's copy key, sent ahead of the change that names it: its
    sealed bytes as the body, read from the file as they go (link-protocol.md §4.3). The
    document is named in the path's query, which the signature covers, so nothing between the
    servers can deliver it under another document's name."""
    own, own_fp = _own(srv)
    call_path = f"/link/v1/deliver?file={quote(file_id, safe='')}"
    # Signed over the sealed bytes' hash in place of a body in hand.
    signed = signing.sign_request_digest(own, "POST", call_path, digest, keys.fingerprint(peer_key))
    headers = {
        **signed.headers,
        "MK-Link-Body-SHA256": digest,
        "Content-Type": "application/octet-stream",
        "MK-Link-Protocol": str(PROTOCOL),
        "MK-Link-Version": srv.version,
        # Its build beside it, when it has one (link-protocol.md §3.1, S11.10.2).
        **_build_header(srv),
    }

    def body():
        with open(path, "rb") as f:
            while chunk := f.read(sealed.READ):
                yield chunk

    try:
        r = _client(srv, pins).post(_url(address, call_path), content=body(), headers=headers)
    except net.httpx.HTTPError as e:
        raise _unreachable(address, e) from None
    if r.status_code in UNSIGNED and "mk-link-signature" not in r.headers:
        code = UNSIGNED[r.status_code]
        raise LinkError(code, refusal(code, r.status_code))
    asked = signing.Asked(signed.nonce, own_fp, digest)
    try:
        signing.verify_answer(peer_key, r.status_code, r.content, asked, r.headers)
    except signing.Refused as e:
        raise LinkError(e.code, e.message) from None
    if r.status_code >= 400:
        raise _refused(address, call_path, r.status_code, _json(address, r.headers, r.content))

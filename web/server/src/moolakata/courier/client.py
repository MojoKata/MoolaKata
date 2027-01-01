"""Calls to Courier (docs/courier/protocol.md §3): each one a POST to `/courier/<name>` at the
address Settings › Courier names, signed by this server's link key, over TLS pinned to the
certificate Courier gave at pairing, through the egress guard, which allows Courier's host by
name for this client alone (S13.5). Every answer is checked against the Courier key before
anything in it is read, a refusal's too (S19.5.4); every call and answer names its release,
and one of another release is refused (S19.5.4, protocol §6)."""

import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

from .. import net, settings, tandem, words
from ..links import keys, signing
from . import DEFAULT_ADDRESS

COUR = signing.Scheme("Courier", "MK-COURIER-1")


class CourierError(Exception):
    """A call that did not get Courier's answer, or got its refusal: the code, Courier's own
    for a refusal (courier/protocol.md §7), and its words: the server's, made from its table by
    their own code (`reason`, the code itself unless that names several problems) and values
    (S17.3.11), or Courier's, said as they came (`said`) with the values and pieces Courier made
    them from, when it sent them (`refused`)."""

    # Every code the server makes itself: the routes answer them, so the OpenAPI document
    # lists them (S13.8.3).
    CODES = ("unreachable", "answer-unsigned", "answer-invalid", "certificate-mismatch",
             "not-moolakata-courier", "not-confirmed", "host-changed", "box-invalid",
             "version-other")  # fmt: skip

    def __init__(self, code: str, status: int | None = None, detail: dict | None = None, *,
                 reason: str | None = None, said: str | None = None, parts: list | None = None,
                 **values) -> None:  # fmt: skip
        self.code = code
        self.reason = reason or code
        self.values = values
        self.said = said
        self.parts = parts
        self.status = status
        # A refusal's other fields, as Courier signed them (an Electrum server's certificate,
        # S19.7.2): read by the job that asked, each checked there.
        self.detail = detail or {}
        super().__init__(self.message)

    @property
    def message(self) -> str:
        if self.said is not None:
            return self.said
        return words.text(self.reason, self.values) if words.known(self.reason) else ""

    @classmethod
    def refused(cls, out: dict, status: int | None) -> CourierError:
        """Courier's refusal as it came (protocol §7): its code, its words, and the values and
        pieces it made them from; an answer without them is said by its words alone."""
        values, parts = out.get("values"), out.get("parts")
        shaped = isinstance(values, dict) and isinstance(parts, list)
        e = cls(
            str(out.get("code") or "refused"),
            status,
            out,
            said=str(out.get("message") or ""),
            parts=parts if shaped else None,
        )
        e.values = values if shaped else {}
        return e


def _release(theirs: str | None) -> None:
    """Courier of this server's own release, as its answer names it, else refused in this
    server's words naming both and which to update (S19.5.4, protocol §6)."""
    if not tandem.same(theirs):
        values = tandem.values("courier", theirs or "none")
        raise CourierError("version-other", reason="courier-version-other", **values)


def address(s) -> str:
    """Where the server reaches Courier (S19.5.1): Settings › Courier's address, else the
    compose files' name."""
    return (settings.get(s, "courierAddress") or DEFAULT_ADDRESS).rstrip("/")


def host_of(addr: str) -> str:
    return (httpx.URL(addr).host or "").lower()


@dataclass(frozen=True)
class Peer:
    """The Courier a call is for: its address, its key (None before its `hello`), and the
    certificate key pinned for it (`net.ANY_KEY` at pairing, whose answer names it)."""

    address: str
    public: bytes | None
    certificate: str | frozenset


def _client(srv, peer: Peer) -> net.Client:
    pins = peer.certificate if isinstance(peer.certificate, frozenset) else {peer.certificate}
    return net.Client(srv.guard, pins=pins, use="courier")


def _unreachable(peer: Peer, e: Exception) -> CourierError:
    if isinstance(e, net.CertificateRefused):
        return CourierError("certificate-mismatch", reason="courier-certificate-mismatch")
    return CourierError(
        "unreachable", reason="courier-unreached", address=peer.address, kind=type(e).__name__
    )


def hello(srv, peer: Peer) -> tuple[dict, str | None]:
    """The unsigned `hello` (courier/protocol.md §4.1), and the certificate key it came over."""
    try:
        with _client(srv, peer) as c:
            r, raw = c.get_bytes(
                f"{peer.address}/courier/hello", headers={tandem.HEADER: tandem.ours()}
            )
            shown = net.presented(r)
    except httpx.HTTPError as e:
        raise _unreachable(peer, e) from None
    try:
        out = json.loads(raw)
    except ValueError:
        out = None
    # Courier's hello names its state and its release (protocol §4.1); anything else is not it.
    if (
        r.status_code != 200
        or not isinstance(out, dict)
        or "state" not in out
        or not isinstance(out.get("version"), str)
    ):
        raise CourierError(
            "not-moolakata-courier", reason="courier-not-courier", address=peer.address
        )
    _release(out["version"])
    return out, shown


def mac(code_key: bytes, text: bytes) -> str:
    return hmac.new(code_key, text, hashlib.sha256).hexdigest()


def _request(srv, peer: Peer, name: str, body: dict):
    """A call's path, body and headers, signed by this server's link key for that Courier."""
    assert peer.public is not None
    raw = json.dumps(body, separators=(",", ":"), sort_keys=True).encode()
    path = f"/courier/{name}"
    courier_fp = keys.fingerprint(peer.public)
    server_fp = keys.own_public(srv)[1]
    signed = signing.sign_request(keys.signing_key(srv), "POST", path, raw, courier_fp, scheme=COUR)
    headers = {
        **signed.headers,
        tandem.HEADER: tandem.ours(),
        "Content-Type": "application/json",
    }
    return path, raw, headers, signed, server_fp


def _refusal(peer: Peer, status: int, answer: bytes, asked, headers) -> CourierError:
    """An answer other than a job's files: Courier's refusal, its signature checked first."""
    try:
        signing.verify_answer(peer.public, status, answer, asked, headers, scheme=COUR)
    except signing.Refused as e:
        return CourierError("answer-unsigned", status, reason=e.reason, **e.values)
    # Signed, so whose release it names is known; another's refusal is said in this server's
    # words (protocol §6).
    try:
        _release(headers.get(tandem.HEADER))
    except CourierError as e:
        return e
    try:
        out = json.loads(answer)
    except ValueError:
        out = None
    if not isinstance(out, dict) or status == 200:
        return CourierError("answer-invalid", reason="courier-answer-other")
    return CourierError.refused(out, status)


# A job's files as Courier passes them on (courier/protocol.md §4.7.4): their type, the length
# before each frame, and the most a head or the signature's frame may hold.
STREAM_TYPE = "application/vnd.moolakata.courier-files"
FRAME = 8
MAX_FRAME = 64 * 1024


def files(
    srv, peer: Peer, name: str, body: dict, folder, limits: dict[str, int]
) -> tuple[dict, dict[str, str]]:
    """A job whose answer is files (S19.7.4): each one written to `folder` under its name as
    it arrives, and held to its limit in `limits`, which names every file the answer may carry;
    then the Courier key's signature over every byte checked, so nothing of an answer that was
    cut off or changed is taken. Returns the answer's head and each file's SHA-256; raises
    CourierError, a refusal's checked as `call`'s is."""

    path, raw, headers, signed, server_fp = _request(srv, peer, name, body)
    asked = signing.Asked(signed.nonce, server_fp, signed.body_hash)
    ceiling = sum(limits.values()) + 2 * (FRAME + MAX_FRAME)
    pins = peer.certificate if isinstance(peer.certificate, frozenset) else {peer.certificate}
    invalid = CourierError("answer-invalid", reason="courier-files-other")
    c = net.Client(srv.guard, max_bytes=ceiling, pins=pins, use="courier")
    try:
        req = c.build_request("POST", f"{peer.address}{path}", content=raw, headers=headers)
        r = c.send(req, stream=True)
    except httpx.HTTPError as e:
        c.close()
        raise _unreachable(peer, e) from None
    try:
        if r.status_code != 200 or r.headers.get("content-type") != STREAM_TYPE:
            raise _refusal(peer, r.status_code, r.read(), asked, r.headers)
        release = r.headers.get(tandem.HEADER)
        t = r.headers.get(COUR.h("Time"), "")
        if not t.isdigit() or abs(time.time() - int(t)) > signing.SKEW:
            raise CourierError("answer-unsigned", reason="courier-answer-unsigned")
        got = _Reader(r.iter_bytes())
        whole = hashlib.sha256()
        head_raw = got.frame(MAX_FRAME, whole)
        try:
            head = json.loads(head_raw)
            listed = [(f["name"], f["length"]) for f in head["files"]]
            names = sorted(str(n) for n, _ in listed)
            ok = names == sorted(limits) and all(
                type(n) is int and 0 <= n <= limits[k] for k, n in listed
            )
        except ValueError, TypeError, KeyError:
            raise invalid from None
        if not ok:
            raise invalid
        sums = {k: got.into(Path(folder) / k, n, whole) for k, n in listed}
        trailer_raw = got.frame(MAX_FRAME, None)
        if not got.done():
            raise invalid
    except httpx.HTTPError:
        raise CourierError("unreachable", reason="courier-answer-cut") from None
    finally:
        r.close()
        c.close()
    try:
        sig = json.loads(trailer_raw)["signature"]
        signing.verify_answer(
            peer.public,
            200,
            b"",
            asked,
            {COUR.h("Time"): t, COUR.h("Signature"): sig},
            now=int(t),
            digest=whole.hexdigest(),
            scheme=COUR,
        )
    except ValueError, TypeError, KeyError, signing.Refused:
        raise CourierError("answer-unsigned", reason="courier-files-unsigned") from None
    # Its release read once the signature over every byte checks, as a whole answer's is.
    _release(release)
    return head, sums


class _Reader:
    """An answer's bytes read in exact pieces as they arrive: a frame and its length, or a file
    of a given length written as it comes (courier/protocol.md §4.7.4)."""

    def __init__(self, chunks) -> None:
        self._chunks, self._buf = iter(chunks), b""

    def _more(self) -> bool:
        for chunk in self._chunks:
            if chunk:
                self._buf += chunk
                return True
        return False

    def _take(self, n: int, cut: CourierError) -> bytes:
        while len(self._buf) < n:
            if not self._more():
                raise cut
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def frame(self, most: int, whole) -> bytes:
        cut = CourierError("unreachable", reason="courier-answer-cut")
        size = self._take(FRAME, cut)
        n = int.from_bytes(size, "big")
        if n > most:
            raise CourierError("answer-invalid", reason="courier-answer-other")
        data = self._take(n, cut)
        if whole is not None:
            whole.update(size + data)
        return data

    def into(self, path, n: int, whole) -> str:
        cut = CourierError("unreachable", reason="courier-answer-cut")
        h = hashlib.sha256()
        with open(path, "wb") as f:
            left = n
            while left:
                if not self._buf and not self._more():
                    raise cut
                piece, self._buf = self._buf[:left], self._buf[left:]
                left -= len(piece)
                h.update(piece)
                whole.update(piece)
                f.write(piece)
        return h.hexdigest()

    def done(self) -> bool:
        return not self._buf and not self._more()


def call(
    srv,
    peer: Peer,
    name: str,
    body: dict,
    code_key: bytes | None = None,
    read_seconds: float | None = None,
) -> tuple[dict, str | None]:
    """One signed call and Courier's checked answer, with the certificate key it came over.
    `code_key`, at pairing: the HMAC both ways under the code's secret (S19.5.2).
    `read_seconds`: a longer wait for the answer than the client's 20 seconds, for a job whose
    source Courier waits on longer (a node's rescan, S19.7.2)."""
    path, raw, headers, signed, server_fp = _request(srv, peer, name, body)
    courier_fp = keys.fingerprint(peer.public)
    t = signed.headers[COUR.h("Time")]
    if code_key is not None:
        text = signing._lines(
            COUR.label, "POST", path, signed.body_hash, t, signed.nonce, courier_fp
        )
        headers["MK-Courier-Code"] = mac(code_key, text)
    try:
        with _client(srv, peer) as c:
            wait = (
                net.TIMEOUT
                if read_seconds is None
                else httpx.Timeout(read_seconds, connect=net.TIMEOUT.connect)
            )
            r = c.post(f"{peer.address}{path}", content=raw, headers=headers, timeout=wait)
            answer, shown = r.content, net.presented(r)
    except httpx.HTTPError as e:
        raise _unreachable(peer, e) from None
    asked = signing.Asked(signed.nonce, server_fp, signed.body_hash)
    try:
        signing.verify_answer(peer.public, r.status_code, answer, asked, r.headers, scheme=COUR)
    except signing.Refused as e:
        raise CourierError("answer-unsigned", r.status_code, reason=e.reason, **e.values) from None
    # A Courier of another release is refused here, its refusal of this server's too, in
    # this server's words.
    _release(r.headers.get(tandem.HEADER))
    try:
        out = json.loads(answer)
    except ValueError:
        out = None
    if not isinstance(out, dict):
        raise CourierError("answer-invalid", reason="courier-answer-not-object")
    if r.status_code != 200:
        raise CourierError.refused(out, r.status_code)
    if code_key is not None:
        text = signing._lines(
            COUR.label + "-ANSWER",
            200,
            signing.body_hash(answer),
            r.headers.get(COUR.h("Time"), ""),
            signed.nonce,
            server_fp,
            signed.body_hash,
        )
        if not hmac.compare_digest(r.headers.get("MK-Courier-Code", ""), mac(code_key, text)):
            raise CourierError("answer-unsigned", reason="courier-answer-secret-other")
    return out, shown

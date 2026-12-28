"""Calls to Courier (docs/courier-protocol.md §3): each one a POST to `/courier/v1/<name>` at the
address Settings › Courier names, signed by this server's link key, over TLS pinned to the
certificate Courier gave at pairing, through the egress guard, which allows Courier's host by
name for this client alone (S13.5). Every answer is checked against the Courier key before
anything in it is read, a refusal's too (S19.5.4)."""

import hashlib
import hmac
import json
from dataclasses import dataclass

import httpx

from .. import net, settings
from ..links import keys, signing
from . import DEFAULT_ADDRESS, PROTOCOL

COUR = signing.Scheme("Courier", "MK-COURIER-1")


class CourierError(Exception):
    """A call that did not get Courier's answer, or got its refusal: the code, Courier's own
    for a refusal (courier-protocol.md §7), and its words."""

    # Every code the server makes itself: the routes answer them, so the OpenAPI document
    # lists them (S13.8.3).
    CODES = ("unreachable", "answer-unsigned", "answer-invalid", "certificate-mismatch",
             "not-moolakata-courier", "not-confirmed", "host-changed", "box-invalid",
             "courier-refused")  # fmt: skip

    def __init__(self, code: str, message: str, status: int | None = None,
                 detail: dict | None = None) -> None:  # fmt: skip
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        # A refusal's other fields, as Courier signed them (an Electrum server's certificate,
        # S19.7.2): read by the job that asked, each checked there.
        self.detail = detail or {}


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
        return CourierError(
            "certificate-mismatch",
            "The service at Courier's address shows another certificate than the one paired: "
            "unpair it, and pair the Courier there again.",
        )
    return CourierError(
        "unreachable", f"Courier cannot be reached at {peer.address}: {type(e).__name__}."
    )


def hello(srv, peer: Peer) -> tuple[dict, str | None]:
    """The unsigned `hello` (courier-protocol.md §4.1), and the certificate key it came over."""
    try:
        with _client(srv, peer) as c:
            r, raw = c.get_bytes(f"{peer.address}/courier/v{PROTOCOL}/hello")
            shown = net.presented(r)
    except httpx.HTTPError as e:
        raise _unreachable(peer, e) from None
    try:
        out = json.loads(raw)
    except ValueError:
        out = None
    if r.status_code != 200 or not isinstance(out, dict) or "protocols" not in out:
        raise CourierError(
            "not-moolakata-courier", f"The service at {peer.address} does not answer as Courier."
        )
    return out, shown


def mac(code_key: bytes, text: bytes) -> str:
    return hmac.new(code_key, text, hashlib.sha256).hexdigest()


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
    assert peer.public is not None
    raw = json.dumps(body, separators=(",", ":"), sort_keys=True).encode()
    path = f"/courier/v{PROTOCOL}/{name}"
    courier_fp = keys.fingerprint(peer.public)
    server_fp = keys.own_public(srv)[1]
    signed = signing.sign_request(keys.signing_key(srv), "POST", path, raw, courier_fp, scheme=COUR)
    headers = {
        **signed.headers,
        "MK-Courier-Protocol": str(PROTOCOL),
        "Content-Type": "application/json",
    }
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
        raise CourierError("answer-unsigned", e.message, r.status_code) from None
    try:
        out = json.loads(answer)
    except ValueError:
        out = None
    if not isinstance(out, dict):
        raise CourierError("answer-invalid", "Courier's answer is not a JSON object.")
    if r.status_code != 200:
        raise CourierError(
            str(out.get("code") or "refused"), str(out.get("message") or ""), r.status_code, out
        )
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
            raise CourierError(
                "answer-unsigned", "Courier's answer is not made with the pairing code's secret."
            )
    return out, shown

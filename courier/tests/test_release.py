"""Courier's release job (requirements S19.7.4, courier/protocol.md §4.7.4): a release's bundle
and attestation downloaded from GitHub, which these tests stand in for, and passed on as they
arrive, the attestation first, each with its length, signed at the end; refused plainly when
GitHub has no such release or file, or a file is larger than one can be; cut off when what GitHub
sends is not what it listed; and reaching GitHub's own hosts alone."""

import gzip
import json
import re
from pathlib import Path
from typing import ClassVar

import httpx
import pytest
from calling import Server
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from moolakata_courier import egress, keys, signing
from moolakata_courier.core import FRAME, STREAM_TYPE
from moolakata_courier.jobs import release

VERSION, ARCH = "1.6.0", "amd64"
NAME = release.bundle_name(VERSION, ARCH)
PROOF = NAME + ".sigstore.json"
BUNDLE = b"a bundle " * 1000
ATTESTATION = b'{"mediaType": "application/vnd.dev.sigstore.bundle.v0.3+json"}'


class GitHub(httpx.BaseTransport):
    """GitHub's answers for one release, each download sent on to the file's own host as GitHub
    does; the guard is asked for every host first, as the sockets would."""

    def __init__(self, guard, hosts, typed):
        self.guard, self.hosts, self.typed = guard, hosts, typed
        self.seen: list[str] = []

    release: ClassVar[dict | None] = {"draft": False, "published_at": "2026-11-02T10:00:00Z"}
    files: ClassVar[dict] = {NAME: BUNDLE, PROOF: ATTESTATION}
    listed: ClassVar[dict] = {}
    answer: ClassVar = None

    def handle_request(self, request):
        self.guard.check(request.url.host, self.hosts, self.typed)
        url = str(request.url)
        self.seen.append(request.url.host)
        if GitHub.answer is not None:
            got = GitHub.answer(request)
            if got is not None:
                return got
        if url.startswith("https://api.github.com/"):
            if GitHub.release is None:
                return httpx.Response(404, json={"message": "Not Found"})
            sizes = {n: len(b) for n, b in GitHub.files.items()} | GitHub.listed
            assets = [{"name": n, "size": s} for n, s in sizes.items()]
            return httpx.Response(200, json={**GitHub.release, "assets": assets})
        name = url.rsplit("/", 1)[1]
        if request.url.host == "github.com":
            to = f"https://release-assets.githubusercontent.com/{name}"
            return httpx.Response(302, headers={"location": to})
        body = GitHub.files.get(name)
        if body is None:
            return httpx.Response(404)
        return httpx.Response(200, content=body)


@pytest.fixture
def github(monkeypatch, courier):
    GitHub.release = {"draft": False, "published_at": "2026-11-02T10:00:00Z"}
    GitHub.files = {NAME: BUNDLE, PROOF: ATTESTATION}
    GitHub.listed, GitHub.answer = {}, None
    made = []

    def network(guard, hosts, typed):
        made.append(GitHub(guard, hosts, typed))
        return made[-1]

    monkeypatch.setattr(egress, "network", network)
    answers = {h: ["140.82.112.3"] for h in release.HOSTS}
    courier.guard = egress.Guard(lambda host: answers.get(host, ["10.0.0.9"]), own=())
    server = Server()
    server.paired(courier)
    return server, made


def ask(courier, server, body: dict):
    """The release call as the server makes it: its status, headers and the answer's bytes,
    whole, read as the listener passes them on."""
    path = "/courier/v1/release"
    raw = json.dumps(body).encode()
    headers = server.headers(courier, path, raw)
    status, out_headers, out = courier.handle("POST", path, headers, raw, "10.0.0.2")
    if isinstance(out, bytes):
        return status, out_headers, json.loads(out), headers, raw
    return status, out_headers, out, headers, raw


def frames(courier, headers, out_headers, call_headers, call_body, data: bytes):
    """A streamed answer read as the server reads it: the head, each file, the signature over
    every byte before it, checked by the Courier key."""
    n = int.from_bytes(data[:FRAME], "big")
    head = json.loads(data[FRAME : FRAME + n])
    at = FRAME + n
    files = {}
    for f in head["files"]:
        files[f["name"]] = data[at : at + f["length"]]
        at += f["length"]
    m = int.from_bytes(data[at : at + FRAME], "big")
    trailer = json.loads(data[at + FRAME : at + FRAME + m])
    assert at + FRAME + m == len(data), "nothing after the signature"
    text = signing.answer_text(
        200,
        signing.body_hash(data[:at]),
        out_headers["MK-Courier-Time"],
        call_headers["mk-courier-nonce"],
        keys.fingerprint(keys.unb64(call_headers["mk-courier-key"])),
        signing.body_hash(call_body),
    )
    Ed25519PublicKey.from_public_bytes(courier.pairing.public).verify(
        keys.unb64(trailer["signature"]), text
    )
    return head, files


def test_a_releases_files_are_passed_on_as_they_arrive_and_signed_at_the_end(courier, github):
    server, made = github
    status, out_headers, out, headers, raw = ask(
        courier, server, {"version": VERSION, "arch": ARCH}
    )
    assert status == 200 and out_headers["Content-Type"] == STREAM_TYPE
    assert "MK-Courier-Signature" not in out_headers, "signed in the last frame"
    assert "release" not in courier.last, "kept once the files have gone"
    data = b"".join(out)
    head, files = frames(courier, None, out_headers, headers, raw, data)
    assert head["files"] == [
        {"name": "attestation", "length": len(ATTESTATION)},
        {"name": "bundle", "length": len(BUNDLE)},
    ]
    assert files == {"attestation": ATTESTATION, "bundle": BUNDLE}
    assert courier.last["release"]["outcome"] == "ok"
    seen = [h for t in made for h in t.seen]
    assert seen == [
        "api.github.com",
        "github.com",
        "release-assets.githubusercontent.com",
        "github.com",
        "release-assets.githubusercontent.com",
    ]


@pytest.mark.parametrize(
    "setup,code",
    [
        (lambda: setattr(GitHub, "release", None), "release-not-published"),
        (
            lambda: setattr(GitHub, "release", {"draft": True, "published_at": None}),
            "release-not-published",
        ),
        (lambda: GitHub.files.pop(NAME), "release-bundle-not-built"),
        (lambda: GitHub.files.pop(PROOF), "release-attestation-missing"),
        (lambda: GitHub.listed.update({NAME: release.MAX_BUNDLE + 1}), "release-too-large"),
        (lambda: GitHub.listed.update({PROOF: release.MAX_ATTESTATION + 1}), "release-too-large"),
    ],
)
def test_a_release_github_does_not_have_whole_is_refused_plainly(courier, github, setup, code):
    server, _ = github
    setup()
    status, out_headers, out, *_ = ask(courier, server, {"version": VERSION, "arch": ARCH})
    assert (status, out["code"]) == (403, code)
    assert "MK-Courier-Signature" in out_headers, "a refusal is signed as any answer is"
    assert courier.last["release"]["outcome"] == code


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"version": "1.6.0-dev", "arch": ARCH},
        {"version": "v1.6.0", "arch": ARCH},
        {"version": VERSION, "arch": "riscv64"},
        {"version": VERSION},
    ],
)
def test_a_release_is_asked_for_by_a_published_version_and_an_architecture(courier, github, body):
    server, made = github
    status, _, out, *_ = ask(courier, server, body)
    assert (status, out["code"]) == (403, "release-invalid")
    assert made == [], "nothing reached"


def _hostile(answer):
    GitHub.answer = answer


@pytest.mark.parametrize(
    "answer,why",
    [
        (lambda r: httpx.Response(500), "github-release-http-refused"),
        (lambda r: httpx.Response(200, content=b"not json"), "github-release-unread"),
        (lambda r: httpx.Response(200, json={"draft": False}), "github-release-shape-invalid"),
        (lambda r: httpx.Response(200, json=[1, 2]), "github-release-shape-invalid"),
        (
            lambda r: (
                httpx.Response(302, headers={"location": "https://evil.example/x"})
                if r.url.host == "github.com"
                else None
            ),
            "github-elsewhere",
        ),
        (
            lambda r: (
                httpx.Response(302, headers={"location": str(r.url)})
                if r.url.host == "github.com"
                else None
            ),
            "github-redirects-too-many",
        ),
        (
            lambda r: (
                httpx.Response(302, headers={"location": "http://github.com/x"})
                if r.url.host == "github.com"
                else None
            ),
            "github-elsewhere",
        ),
        (
            lambda r: httpx.Response(503) if r.url.host.startswith("release-assets") else None,
            "github-download-http-refused",
        ),
        (
            lambda r: (
                httpx.Response(200, headers={"content-length": "3"}, content=b"abc")
                if r.url.host.startswith("release-assets")
                else None
            ),
            "github-download-size-mismatch",
        ),
        (
            lambda r: (_ for _ in ()).throw(httpx.ConnectTimeout("down")),
            "github-unreached",
        ),
        # The attestation, sent without its length, ends before the length GitHub listed.
        (
            lambda r: (
                httpx.Response(200, stream=httpx.ByteStream(ATTESTATION[:-1]))
                if r.url.host.startswith("release-assets") and r.url.path.endswith(".json")
                else None
            ),
            "github-download-too-short",
        ),
    ],
)
def test_a_hostile_or_failing_github_is_refused_before_anything_is_passed_on(
    courier, github, answer, why
):
    server, _ = github
    _hostile(answer)
    status, _, out, *_ = ask(courier, server, {"version": VERSION, "arch": ARCH})
    assert (status, out["code"]) == (502, why)


# One past the ceiling every answer is held to (S19.3.4), and a listing that decodes to that
# many bytes from a few.
PAST = egress.MAX_ANSWER + 1
BOMB = gzip.compress(b"0" * PAST, compresslevel=1)


def _listing(**kw):
    """The release's listing answered as `kw` says, its files as GitHub has them."""
    return lambda r: httpx.Response(200, **kw) if r.url.host == "api.github.com" else None


@pytest.mark.parametrize(
    ("answer", "code", "values"),
    [
        # Past the ceiling by the length it declares, before a byte of it is read,
        (_listing(headers={"content-length": str(PAST)}, content=b"{}"), "answer-too-large",
         {"host": "api.github.com", "most": egress.MAX_ANSWER}),
        # or by what it decodes to, its length unknown until then (sent as it comes, which
        # httpx reads only when asked);
        (_listing(headers={"content-encoding": "gzip"}, content=iter([BOMB])), "answer-too-large",
         {"host": "api.github.com", "most": egress.MAX_ANSWER}),
        # an encoding Courier does not read.
        (_listing(headers={"content-encoding": "br"}, content=b"{}"), "encoding-refused",
         {"host": "api.github.com", "coding": "br"}),
    ],
)  # fmt: skip
def test_a_listing_courier_does_not_read_is_refused_by_its_own_code(
    courier, github, answer, code, values
):
    """S19.7.4, S17.3.11: GitHub was reached, and its answer is refused for what it is, never
    said as GitHub not reached."""
    server, _ = github
    _hostile(answer)
    status, _, out, *_ = ask(courier, server, {"version": VERSION, "arch": ARCH})
    assert (status, out["code"], out["values"]) == (502, code, values)


def test_an_attestation_past_its_ceiling_as_it_arrives_is_refused_by_its_own_code(
    courier, github, monkeypatch
):
    """S19.7.4: GitHub lists the attestation under its ceiling and sends more, with no length;
    the bytes past the ceiling refuse it, nothing passed on."""
    server, _ = github
    monkeypatch.setattr(release, "MAX_ATTESTATION", 100)
    GitHub.listed = {PROOF: 50}

    def unsized(r):
        if not r.url.host.startswith("release-assets") or not r.url.path.endswith(".json"):
            return None
        return httpx.Response(200, content=iter([b"x" * 101]))

    _hostile(unsized)
    status, _, out, *_ = ask(courier, server, {"version": VERSION, "arch": ARCH})
    host = "release-assets.githubusercontent.com"
    assert (status, out["code"], out["values"]) == (
        502,
        "answer-too-large",
        {"host": host, "most": 100},
    )


def test_an_address_github_does_not_answer_from_is_never_reached(courier, github, monkeypatch):
    server, _ = github
    courier.guard = egress.Guard(lambda host: ["127.0.0.1"], own=())
    status, _, out, *_ = ask(courier, server, {"version": VERSION, "arch": ARCH})
    assert status == 502
    assert (out["code"], out["values"]["kind"]) == ("host-refused", "loopback")


@pytest.mark.parametrize("more", [b"x", b""])
def test_a_bundle_not_the_length_github_listed_cuts_the_answer_off(courier, github, more):
    server, _ = github
    long = BUNDLE + more if more else BUNDLE[:-1]

    def chunked(r):
        if not r.url.host.startswith("release-assets") or not r.url.path.endswith(".tar"):
            return None
        return httpx.Response(200, content=iter([long]))  # no length: read as it comes

    _hostile(chunked)
    status, _, out, *_ = ask(courier, server, {"version": VERSION, "arch": ARCH})
    assert status == 200
    with pytest.raises(ValueError, match=r"^github-download-(size-mismatch|too-short)$"):
        b"".join(out)
    assert courier.last["release"]["outcome"] == "failed"


def test_a_bundle_past_its_ceiling_is_cut_off_whatever_github_says(courier, github, monkeypatch):
    server, _ = github
    monkeypatch.setattr(release, "MAX_BUNDLE", 100)
    GitHub.listed = {NAME: 50}  # what GitHub lists, under the ceiling; what it sends is not

    def unsized(r):
        if not r.url.host.startswith("release-assets") or not r.url.path.endswith(".tar"):
            return None
        return httpx.Response(200, content=iter([BUNDLE]))

    _hostile(unsized)
    status, _, out, *_ = ask(courier, server, {"version": VERSION, "arch": ARCH})
    assert status == 200
    with pytest.raises((egress.TooLarge, ValueError)):
        b"".join(out)


def test_the_job_reaches_githubs_hosts_alone():
    """S19.1.2: a job's module names the hosts it reaches, and reaches no other."""
    text = Path(release.__file__).read_text()
    named = set(re.findall(r"https://([a-z0-9.-]+)", text))
    assert named and named <= release.HOSTS
    from moolakata_courier.calls import CALLS

    assert CALLS["release"].hosts({}) == release.HOSTS and CALLS["release"].job


class _Broken(httpx.SyncByteStream):
    """An answer that breaks off after its first bytes."""

    def __iter__(self):
        yield ATTESTATION[:5]
        raise httpx.ReadError("cut")


def test_an_attestation_cut_off_as_it_arrives_is_refused_by_its_own_code(courier, github):
    """S19.7.4: an attestation that breaks off as it arrives is refused as one that could not
    be downloaded, nothing passed on."""
    server, _ = github
    _hostile(
        lambda r: (
            httpx.Response(200, stream=_Broken())
            if r.url.host.startswith("release-assets") and r.url.path.endswith(".json")
            else None
        )
    )
    status, _, out, *_ = ask(courier, server, {"version": VERSION, "arch": ARCH})
    assert (status, out["code"], out["values"]) == (
        502,
        "attestation-unread",
        {"kind": "ReadError"},
    )

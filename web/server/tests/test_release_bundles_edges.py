"""What else a release bundle's attestation, the bundle itself or GitHub's answers can get wrong
(requirements S11.10.1, S11.10.4): each refused, with nothing installed."""

import base64
import json
import threading
import zipfile

import httpx
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from test_release_bundles import (  # noqa: F401 - the fixtures
    ARCH,
    DIGEST,
    NAME,
    VERSION,
    Signer,
    _srv,
    github,
    made,
    signer,
)

from moolakata.releases import attest, bundle, catalog


def test_an_attestation_naming_its_certificate_in_a_chain_checks(signer):  # noqa: F811
    b = signer.attest(NAME, DIGEST)
    material = b["verificationMaterial"]
    material["x509CertificateChain"] = {"certificates": [material.pop("certificate")]}
    assert attest.verify(b, DIGEST, NAME, VERSION, signer.trust)


@pytest.mark.parametrize(
    "spoil,why",
    [
        (lambda b: b.pop("verificationMaterial"), "shape"),
        (lambda b: b["dsseEnvelope"].update(payloadType="text/plain"), "shape"),
        (lambda b: b["dsseEnvelope"].update(payload="not base64!"), "shape"),
        (lambda b: b.update(mediaType="application/json"), "shape"),
        (lambda b: b["dsseEnvelope"].update(payload=7), "shape"),
        (lambda b: b["dsseEnvelope"].update(payload=base64.b64encode(b"[]").decode()), "shape"),
        (lambda b: b["dsseEnvelope"].update(payload=base64.b64encode(b"{x").decode()), "shape"),
        (
            lambda b: b["verificationMaterial"]["tlogEntries"][0].pop("inclusionPromise"),
            "is not in a transparency log",
        ),
    ],
)
def test_an_attestation_out_of_shape_is_refused(signer, spoil, why):  # noqa: F811
    b = signer.attest(NAME, DIGEST)
    spoil(b)
    with pytest.raises(attest.AttestError, match=why):
        attest.verify(b, DIGEST, NAME, VERSION, signer.trust)


def test_a_certificate_that_doesnt_name_its_runner_is_refused():
    """S17.10.2: the certificate must say every part of who made the bundle; one that leaves
    out the runner it ran on wasn't made by the release workflow as it must be."""
    s = Signer()
    s.identity = {k: v for k, v in s.identity.items() if k != attest.OID_RUNNER.dotted_string}
    with pytest.raises(attest.AttestError, match="release workflow"):
        attest.verify(s.attest(NAME, DIGEST), DIGEST, NAME, VERSION, s.trust)


def test_an_attestation_whose_certificate_holds_another_kind_of_key_is_refused(signer):  # noqa: F811
    """S17.10.2: Sigstore issues certificates for elliptic-curve keys alone; a certificate
    for another kind of key, even one its authority signed, checks nothing."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519

    b = signer.attest(NAME, DIGEST)
    other = signer.leaf(ed25519.Ed25519PrivateKey.generate())
    der = other.public_bytes(serialization.Encoding.DER)
    b["verificationMaterial"]["certificate"]["rawBytes"] = base64.b64encode(der).decode()
    with pytest.raises(attest.AttestError, match="is not signed by a key Sigstore issues"):
        attest.verify(b, DIGEST, NAME, VERSION, signer.trust)


def _resigned(signer, b: dict, body: dict) -> dict:  # noqa: F811
    """The bundle with its log entry's body replaced, the promise signed again over it."""
    entry = b["verificationMaterial"]["tlogEntries"][0]
    entry["canonicalizedBody"] = base64.b64encode(json.dumps(body).encode()).decode()
    promise = signer.log_key.sign(
        attest._canonical(
            {
                "body": entry["canonicalizedBody"],
                "integratedTime": int(entry["integratedTime"]),
                "logID": signer.log_id.hex(),
                "logIndex": int(entry["logIndex"]),
            }
        ),
        ec.ECDSA(hashes.SHA256()),
    )
    entry["inclusionPromise"]["signedEntryTimestamp"] = base64.b64encode(promise).decode()
    return b


def _body(b: dict) -> dict:
    raw = b["verificationMaterial"]["tlogEntries"][0]["canonicalizedBody"]
    return json.loads(base64.b64decode(raw))


@pytest.mark.parametrize(
    "change,why",
    [
        (lambda body: {**body, "kind": "hashedrekord"}, "is not for a signed statement"),
        (lambda body: {"kind": "dsse"}, "is not for a signed statement"),
        (
            lambda body: {
                **body,
                "spec": {**body["spec"], "payloadHash": {"value": "0" * 64}},
            },
            "another signature",
        ),
    ],
)
def test_a_log_entry_for_another_kind_or_signature_is_refused(signer, change, why):  # noqa: F811
    b = signer.attest(NAME, DIGEST)
    spoilt = _resigned(signer, b, change(_body(b)))
    with pytest.raises(attest.AttestError, match=why):
        attest.verify(spoilt, DIGEST, NAME, VERSION, signer.trust)


def test_an_attestation_in_rekor_v2_is_refused_until_it_can_be_checked(signer):  # noqa: F811
    # Rekor v2 gives an inclusion proof and a timestamp authority's time in place of a signed
    # promise; until this server checks those, such an attestation installs nothing.
    b = signer.attest(NAME, DIGEST)
    entry = b["verificationMaterial"]["tlogEntries"][0]
    entry.pop("inclusionPromise")
    entry["integratedTime"] = "0"
    entry["kindVersion"] = {"kind": "dsse", "version": "0.0.2"}
    entry["inclusionProof"] = {"logIndex": "7", "treeSize": "8", "hashes": [], "checkpoint": {}}
    with pytest.raises(attest.AttestError, match="of a kind this server cannot check yet"):
        attest.verify(b, DIGEST, NAME, VERSION, signer.trust)


def test_a_statement_that_isnt_provenance_is_refused(signer, monkeypatch):  # noqa: F811
    b = signer.attest(NAME, DIGEST)
    monkeypatch.setattr(attest, "SLSA", "https://example/other")
    with pytest.raises(attest.AttestError, match="provenance"):
        attest.verify(b, DIGEST, NAME, VERSION, signer.trust)


def test_an_authority_is_trusted_only_within_its_time(signer):  # noqa: F811
    doc = json.loads(json.dumps(signer.trust_doc))
    doc["certificateAuthorities"][0]["validFor"]["end"] = "2022-01-01T00:00:00Z"
    trust = attest.Trust.from_json(doc)
    with pytest.raises(attest.AttestError, match="issued by Sigstore"):
        attest.verify(signer.attest(NAME, DIGEST), DIGEST, NAME, VERSION, trust)


@pytest.mark.parametrize(
    "raw,text",
    [(bytes([0x0C, 3]) + b"abc", "abc"), (bytes([0x0C, 0x81, 130]) + b"a" * 130, "a" * 130)],
)
def test_a_certificates_names_are_read_short_or_long(raw, text):
    assert attest._utf8(raw) == text


@pytest.mark.parametrize("raw", [b"", bytes([0x04, 1, 0]), bytes([0x0C, 5]) + b"ab"])
def test_a_name_that_isnt_one_names_no_workflow(raw):
    with pytest.raises(attest.AttestError, match="names no workflow"):
        attest._utf8(raw)


def test_a_wheels_programs_keep_their_mode_and_its_other_data_stays_out(tmp_path):
    w = tmp_path / "x.whl"
    with zipfile.ZipFile(w, "w") as z:
        info = zipfile.ZipInfo("tool/run.sh")
        info.external_attr = 0o755 << 16
        z.writestr(info, b"#!/bin/sh\n")
        z.writestr("tool-1.data/headers", b"")
        z.writestr("tool-1.data/data/share/x", b"")
        z.writestr("tool/", b"")
    bundle._wheel_into(w.read_bytes(), tmp_path / "site")
    assert (tmp_path / "site" / "tool" / "run.sh").stat().st_mode & 0o111
    assert not (tmp_path / "site" / "share").exists()
    bad = tmp_path / "bad.whl"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("../escape.py", b"")
    with pytest.raises(bundle.BundleError, match="outside its folder"):
        bundle._wheel_into(bad.read_bytes(), tmp_path / "site")


@pytest.mark.parametrize(
    "answer,why",
    [
        (lambda r: httpx.Response(500), "answered 500 for the release"),
        (lambda r: httpx.Response(200, content=b"not json"), "is not one it gives"),
    ],
)
def test_githubs_answer_for_a_release_that_isnt_one_is_refused(tmp_path, github, answer, why):  # noqa: F811
    github.handler = answer
    with pytest.raises(catalog.FetchError, match=why):
        catalog.published(_srv(tmp_path), VERSION)


def test_a_draft_release_is_no_published_one(tmp_path, github):  # noqa: F811
    github.handler = lambda r: httpx.Response(200, json={"published_at": None, "draft": True})
    assert catalog.published(_srv(tmp_path), VERSION) is None


@pytest.mark.parametrize(
    "answer,why",
    [
        (lambda r: httpx.Response(404), "no bundle for this architecture"),
        (lambda r: httpx.Response(503), "answered 503 for the download"),
        (lambda r: httpx.Response(302, headers={"location": str(r.url)}), "too many times"),
    ],
)
def test_a_download_that_fails_installs_nothing(tmp_path, github, signer, answer, why):  # noqa: F811
    real = github.handler

    def handler(r):
        return real(r) if "api.github.com" in str(r.url) else answer(r)

    github.handler = handler
    with pytest.raises(catalog.FetchError, match=why):
        catalog.fetch(_srv(tmp_path), VERSION, signer.trust)
    assert not catalog.installed(_srv(tmp_path).config.data_dir, VERSION)


def test_a_download_larger_than_a_bundle_can_be_is_cut_off(tmp_path, github, signer, monkeypatch):  # noqa: F811
    monkeypatch.setattr(catalog, "MAX_BUNDLE", 10)
    with pytest.raises(catalog.FetchError, match="larger than"):
        catalog.fetch(_srv(tmp_path), VERSION, signer.trust)


def test_no_release_is_fetched_for_an_architecture_none_is_built_for(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog, "this_arch", lambda: None)
    with pytest.raises(catalog.FetchError, match="architecture"):
        catalog.fetch(_srv(tmp_path), VERSION)


def test_a_background_fetch_says_an_unexpected_failure_by_its_kind(tmp_path, monkeypatch):
    def broken(srv, version):
        raise OSError("disk full")

    monkeypatch.setattr(catalog, "fetch", broken)
    srv = _srv(tmp_path)
    done = threading.Event()
    assert catalog.fetch_soon(srv, "1.7.0", done.set)
    assert done.wait(30)
    failed = catalog.fetches(srv.config.data_dir).failed["1.7.0"]
    assert failed == "it could not be downloaded (OSError)"
    d = catalog.folder(srv.config.data_dir, "1.7.0", ARCH)
    d.mkdir(parents=True)
    (d / "installed.json").write_text("{}")
    assert catalog.fetch_soon(srv, "1.7.0") is False, "installed already"


def test_a_release_is_fetched_behind_the_servers_egress_guard():
    """S11.10.2, S13.5: releases are fetched by a client behind the server's own egress guard,
    so GitHub's hosts are reached only while the guard allows them, refused before any
    connection otherwise."""
    from types import SimpleNamespace

    from moolakata import net

    refused = pytest.raises(net.EgressRefused, match=r"^api\.github\.com is not a host")
    with catalog.http(SimpleNamespace(guard=net.Guard())) as client, refused:
        client.get("https://api.github.com/repos/MojoKata/MoolaKata/releases/tags/v1.6.0")

"""What else a release bundle's attestation, the bundle itself or Courier's answers can get wrong
(requirements S11.10.1, S11.10.4): each refused, with nothing installed."""

import base64
import json
import threading
import zipfile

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


def _courier(server, confirmed: bool) -> None:
    """A Courier row as a pairing leaves it, confirmed or not."""
    import base64

    from moolakata import clock, ids
    from moolakata.store.entities.courier import Courier

    with server.db.tx(unscoped="test") as s:
        s.add(
            Courier(
                id=ids.new_id("Cour"),
                state="paired",
                courierKey=base64.urlsafe_b64encode(b"k" * 32).decode().rstrip("="),
                certificate="pin",
                pairedById=ids.SYSTEM,
                confirmedAt=clock.now() if confirmed else None,
                confirmedById=ids.SYSTEM if confirmed else None,
            )
        )


def test_a_release_is_asked_of_a_paired_and_confirmed_courier_only(server, tmp_path):
    with pytest.raises(catalog.FetchError, match=r"^Courier is not paired$"):
        catalog.ask_courier(server, VERSION, ARCH, tmp_path)
    _courier(server, confirmed=False)
    with pytest.raises(catalog.FetchError, match=r"^Courier is not confirmed$"):
        catalog.ask_courier(server, VERSION, ARCH, tmp_path)


@pytest.mark.parametrize(
    "code,message,why",
    [
        ("not-built", "", "the release has no bundle for this architecture"),
        ("no-attestation", "", "its attestation is missing"),
        ("release-too-large", "", "the release lists a file larger than one can be"),
        ("locked", "Courier is locked: the server unlocks it.", "Courier is locked"),
        ("unreachable", "Courier's answer was cut off: try again.", "Courier's answer was cut off"),
        (
            "github-failed",
            "GitHub answered 500 for the release.",
            "Courier could not fetch it: GitHub answered 500",
        ),
    ],
)
def test_courier_refusing_a_release_is_said_in_this_servers_words(
    server, tmp_path, monkeypatch, code, message, why
):
    from moolakata.courier import client

    def refused(*a, **kw):
        raise client.CourierError(code, message)

    _courier(server, confirmed=True)
    monkeypatch.setattr(client, "files", refused)
    with pytest.raises(catalog.FetchError) as e:
        catalog.ask_courier(server, VERSION, ARCH, tmp_path)
    assert str(e.value).startswith(why)


def test_courier_saying_a_release_is_not_published_is_kept_a_day(server, tmp_path, monkeypatch):
    from moolakata.courier import client

    def refused(*a, **kw):
        raise client.CourierError("not-published", "MoolaKata 1.6.0 is not a published release.")

    _courier(server, confirmed=True)
    monkeypatch.setattr(client, "files", refused)
    with pytest.raises(catalog.FetchError, match="not a published release"):
        catalog.ask_courier(server, VERSION, ARCH, tmp_path)
    assert catalog.known_date(server.config.data_dir, VERSION) == (None, True)


def test_not_published_stands_a_day_and_a_published_date_never_reads_as_not_published(
    server, monkeypatch
):
    """S11.10.4: Courier's "not published" is asked again after a day; a release whose date
    is known is published."""
    import datetime as dt

    from moolakata import clock

    data_dir = server.config.data_dir
    catalog._keep_date(data_dir, VERSION, None)
    assert catalog._not_published(data_dir, VERSION) is True
    later = clock.now() + catalog.CHECK_AGAIN + dt.timedelta(seconds=1)
    monkeypatch.setattr(clock, "now", lambda: later)
    assert catalog._not_published(data_dir, VERSION) is False
    catalog._keep_date(data_dir, VERSION, dt.datetime(2026, 11, 2, 10, tzinfo=dt.UTC))
    assert catalog._not_published(data_dir, VERSION) is False
    assert catalog._not_published(data_dir, "9.9.9") is False, "never asked"


def test_a_links_dev_builds_go_all_but_the_one_its_source_runs(tmp_path, monkeypatch):
    """S11.10.2.3: a dev build is the link's copy's alone, and goes once its source runs
    another release, or with the link."""
    monkeypatch.setattr(catalog, "this_arch", lambda: "amd64")
    for version in ("1.6.0-dev", "1.7.0-dev"):
        d = catalog.dev_folder(tmp_path, "Link_1", version, "amd64")
        d.mkdir(parents=True)
        (d / "installed.json").write_text(json.dumps({"devBuild": True, "uploadedBy": "User_x"}))
    assert catalog.forget_dev(tmp_path, "Link_1", keep="1.7.0-dev") == ["1.6.0-dev"]
    assert catalog.dev_build(tmp_path, "Link_1", "1.7.0-dev")["uploadedBy"] == "User_x"
    assert catalog.dev_build(tmp_path, "Link_1", "1.6.0-dev") is None
    assert catalog.dev_build(tmp_path, "Link_1", None) is None, "a source of no known release"
    monkeypatch.setattr(catalog, "this_arch", lambda: None)
    assert catalog.dev_build(tmp_path, "Link_1", "1.7.0-dev") is None, "no build for this machine"
    assert catalog.forget_dev(tmp_path, "Link_1") == ["1.7.0-dev"]
    assert catalog.forget_dev(tmp_path, "Link_2") == []


def test_an_attestation_courier_carried_that_is_no_json_is_missing(server, tmp_path, monkeypatch):
    from moolakata.courier import client

    def wrote(srv, peer, name, body, folder, limits):
        assert (name, body, limits) == (
            "release",
            {"version": VERSION, "arch": ARCH},
            {"attestation": catalog.MAX_ATTESTATION, "bundle": catalog.MAX_BUNDLE},
        )
        (folder / "attestation").write_bytes(b"not json")
        (folder / "bundle").write_bytes(b"tar")
        return {}, {}

    _courier(server, confirmed=True)
    monkeypatch.setattr(client, "files", wrote)
    path, proof = catalog.ask_courier(server, VERSION, ARCH, tmp_path)
    assert (path, proof) == (tmp_path / "bundle", None)


def test_the_server_reaches_none_of_githubs_hosts(server):
    """S13.5: the server's guard allows linked servers and Courier alone; GitHub is Courier's,
    whether or not a link allows downloads."""
    from moolakata.links import workers
    from moolakata.ui.prices import apply_egress

    apply_egress(server)
    allowed, _ = server.guard.snapshot()
    assert not set(workers.GITHUB_HOSTS) & allowed

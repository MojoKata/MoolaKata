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
    made,
    signer,
)

from moolakata import words
from moolakata.releases import attest, bundle, catalog


def test_an_attestation_naming_its_certificate_in_a_chain_checks(signer):  # noqa: F811
    b = signer.attest(NAME, DIGEST)
    material = b["verificationMaterial"]
    material["x509CertificateChain"] = {"certificates": [material.pop("certificate")]}
    assert attest.verify(b, DIGEST, NAME, VERSION, signer.trust)


@pytest.mark.parametrize(
    "spoil,why",
    [
        (lambda b: b.pop("verificationMaterial"), "reason.attest-shape"),
        (lambda b: b["dsseEnvelope"].update(payloadType="text/plain"), "reason.attest-shape"),
        (lambda b: b["dsseEnvelope"].update(payload="not base64!"), "reason.attest-shape"),
        (lambda b: b.update(mediaType="application/json"), "reason.attest-shape"),
        (lambda b: b["dsseEnvelope"].update(payload=7), "reason.attest-shape"),
        (
            lambda b: b["dsseEnvelope"].update(payload=base64.b64encode(b"[]").decode()),
            "reason.attest-shape",
        ),
        (
            lambda b: b["dsseEnvelope"].update(payload=base64.b64encode(b"{x").decode()),
            "reason.attest-shape",
        ),
        (
            lambda b: b["verificationMaterial"]["tlogEntries"][0].pop("inclusionPromise"),
            "reason.attest-unlogged",
        ),
    ],
)
def test_an_attestation_out_of_shape_is_refused(signer, spoil, why):  # noqa: F811
    b = signer.attest(NAME, DIGEST)
    spoil(b)
    with pytest.raises(attest.AttestError) as e:
        attest.verify(b, DIGEST, NAME, VERSION, signer.trust)
    assert e.value.code == why


def test_a_certificate_that_doesnt_name_its_runner_is_refused():
    """S17.10.2: the certificate must say every part of who made the bundle; one that leaves
    out the runner it ran on wasn't made by the release workflow as it must be."""
    s = Signer()
    s.identity = {k: v for k, v in s.identity.items() if k != attest.OID_RUNNER.dotted_string}
    with pytest.raises(attest.AttestError) as e:
        attest.verify(s.attest(NAME, DIGEST), DIGEST, NAME, VERSION, s.trust)
    assert e.value.code == "reason.attest-workflow"


def test_an_attestation_whose_certificate_holds_another_kind_of_key_is_refused(signer):  # noqa: F811
    """S17.10.2: Sigstore issues certificates for elliptic-curve keys alone; a certificate
    for another kind of key, even one its authority signed, checks nothing."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519

    b = signer.attest(NAME, DIGEST)
    other = signer.leaf(ed25519.Ed25519PrivateKey.generate())
    der = other.public_bytes(serialization.Encoding.DER)
    b["verificationMaterial"]["certificate"]["rawBytes"] = base64.b64encode(der).decode()
    with pytest.raises(attest.AttestError) as e:
        attest.verify(b, DIGEST, NAME, VERSION, signer.trust)
    assert e.value.code == "reason.attest-key"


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
        (lambda body: {**body, "kind": "hashedrekord"}, "reason.attest-entry-unsigned"),
        (lambda body: {"kind": "dsse"}, "reason.attest-entry-unsigned"),
        (
            lambda body: {
                **body,
                "spec": {**body["spec"], "payloadHash": {"value": "0" * 64}},
            },
            "reason.attest-entry-other",
        ),
    ],
)
def test_a_log_entry_for_another_kind_or_signature_is_refused(signer, change, why):  # noqa: F811
    b = signer.attest(NAME, DIGEST)
    spoilt = _resigned(signer, b, change(_body(b)))
    with pytest.raises(attest.AttestError) as e:
        attest.verify(spoilt, DIGEST, NAME, VERSION, signer.trust)
    assert e.value.code == why


def test_an_attestation_in_rekor_v2_is_refused_until_it_can_be_checked(signer):  # noqa: F811
    # Rekor v2 gives an inclusion proof and a timestamp authority's time in place of a signed
    # promise; until this server checks those, such an attestation installs nothing.
    b = signer.attest(NAME, DIGEST)
    entry = b["verificationMaterial"]["tlogEntries"][0]
    entry.pop("inclusionPromise")
    entry["integratedTime"] = "0"
    entry["kindVersion"] = {"kind": "dsse", "version": "0.0.2"}
    entry["inclusionProof"] = {"logIndex": "7", "treeSize": "8", "hashes": [], "checkpoint": {}}
    with pytest.raises(attest.AttestError) as e:
        attest.verify(b, DIGEST, NAME, VERSION, signer.trust)
    assert e.value.code == "reason.attest-log-kind"


def test_a_statement_that_isnt_provenance_is_refused(signer, monkeypatch):  # noqa: F811
    b = signer.attest(NAME, DIGEST)
    monkeypatch.setattr(attest, "SLSA", "https://example/other")
    with pytest.raises(attest.AttestError) as e:
        attest.verify(b, DIGEST, NAME, VERSION, signer.trust)
    assert e.value.code == "reason.attest-not-provenance"


def test_an_authority_is_trusted_only_within_its_time(signer):  # noqa: F811
    doc = json.loads(json.dumps(signer.trust_doc))
    doc["certificateAuthorities"][0]["validFor"]["end"] = "2022-01-01T00:00:00Z"
    trust = attest.Trust.from_json(doc)
    with pytest.raises(attest.AttestError) as e:
        attest.verify(signer.attest(NAME, DIGEST), DIGEST, NAME, VERSION, trust)
    assert e.value.code == "reason.attest-issuer"


@pytest.mark.parametrize(
    "raw,text",
    [(bytes([0x0C, 3]) + b"abc", "abc"), (bytes([0x0C, 0x81, 130]) + b"a" * 130, "a" * 130)],
)
def test_a_certificates_names_are_read_short_or_long(raw, text):
    assert attest._utf8(raw) == text


@pytest.mark.parametrize("raw", [b"", bytes([0x04, 1, 0]), bytes([0x0C, 5]) + b"ab"])
def test_a_name_that_isnt_one_names_no_workflow(raw):
    with pytest.raises(attest.AttestError) as e:
        attest._utf8(raw)
    assert e.value.code == "reason.attest-no-workflow"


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
    with pytest.raises(bundle.BundleError) as e:
        bundle._wheel_into(bad.read_bytes(), tmp_path / "site")
    assert e.value.code == "reason.bundle-wheel-outside"


def test_no_release_is_fetched_for_an_architecture_none_is_built_for(server, monkeypatch):
    monkeypatch.setattr(catalog, "this_arch", lambda: None)
    with pytest.raises(catalog.FetchError) as e:
        catalog.fetch(server, VERSION)
    assert e.value.code == "reason.fetch-no-arch"


@pytest.mark.parametrize(
    ("error", "said"),
    [
        (OSError("disk full"), {"code": "reason.fetch-download-failed", "values": {}}),
        (catalog.Refused("release-attested-already", version="1.7.0"),
         {"code": "release-attested-already", "values": {"version": "1.7.0"}}),
    ],
)  # fmt: skip
def test_a_background_fetch_keeps_an_unexpected_failure_by_its_code_its_kind_logged_alone(
    server, monkeypatch, error, said
):
    def broken(srv, version, trust=None, build=None):
        raise error

    monkeypatch.setattr(catalog, "fetch", broken)
    done = threading.Event()
    assert catalog.fetch_soon(server, "1.7.0", done.set)
    assert done.wait(30)
    assert catalog.fetches(server.config.data_dir).failed["1.7.0"] == said
    monkeypatch.setattr(catalog, "has_attested", lambda srv, version, build=None: True)
    assert catalog.fetch_soon(server, "1.7.0") is False, "an attested entry is here already"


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
    with pytest.raises(catalog.FetchError) as e:
        catalog.ask_courier(server, VERSION, ARCH, tmp_path)
    assert e.value.code == "state.courier-unpaired"
    _courier(server, confirmed=False)
    with pytest.raises(catalog.FetchError) as e:
        catalog.ask_courier(server, VERSION, ARCH, tmp_path)
    assert e.value.code == "state.courier-unconfirmed"


@pytest.mark.parametrize(
    "code,message,why",
    [
        ("release-bundle-not-built", "", ("reason.fetch-unbuilt", {})),
        ("release-attestation-missing", "", ("reason.attest-missing", {})),
        ("release-too-large", "", ("reason.fetch-too-large", {})),
        ("locked", "Courier is locked: the server unlocks it.", ("state.courier-locked", {})),
        # Cut off part-way, or another failure of Courier's: its own words, as one value.
        (
            "unreachable",
            "Courier's answer was cut off: try again.",
            ("entry.words", {"words": "Courier's answer was cut off: try again"}),
        ),
        (
            "github-failed",
            "GitHub answered 500 for the release.",
            (
                "state.fetch-courier-refused",
                {"why": [words.entry("entry.words", words="GitHub answered 500 for the release.")]},
            ),
        ),
    ],
)
def test_courier_refusing_a_release_is_said_in_this_servers_words(
    server, tmp_path, monkeypatch, code, message, why
):
    from moolakata.courier import client

    def refused(*a, **kw):
        raise client.CourierError(code, said=message)

    _courier(server, confirmed=True)
    monkeypatch.setattr(client, "files", refused)
    with pytest.raises(catalog.FetchError) as e:
        catalog.ask_courier(server, VERSION, ARCH, tmp_path)
    assert (e.value.code, e.value.values) == why


def test_courier_saying_a_release_is_not_published_is_kept_a_day(server, tmp_path, monkeypatch):
    from moolakata.courier import client

    def refused(*a, **kw):
        raise client.CourierError(
            "release-not-published", said="Version 1.6.0 is not a published release."
        )

    _courier(server, confirmed=True)
    monkeypatch.setattr(client, "files", refused)
    with pytest.raises(catalog.FetchError) as e:
        catalog.ask_courier(server, VERSION, ARCH, tmp_path)
    assert e.value.code == "reason.fetch-unpublished"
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

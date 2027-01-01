"""A release bundle checked against its attestation before it is installed (requirements
S11.10.1, S17.10.2): the build-provenance statement the release workflow signed through
Sigstore, as `gh attestation verify` checks an image's, here with `cryptography` alone.

What holds a bundle to its release:
1. **The statement** names the bundle's file and its SHA-256 as its subject, so another file,
   or the same release's bundle for another architecture, fails.
2. **Its signature** (a DSSE envelope) checks against the certificate it carries.
3. **The certificate** was issued by Sigstore's certificate authority (Fulcio), within the
   validity of one of the authorities this server trusts, to the release workflow of MoolaKata's
   repository, for that release's tag, on GitHub's own runners: the identity Fulcio wrote into it
   from the run's sign-in.
4. **The transparency log** (Rekor) holds the signature: its signed promise checks against the
   log's key, it names this envelope's payload, signature and certificate, and its time falls
   within the certificate's ten minutes, which is what makes a short-lived certificate good after
   it expires.

The trust root is Sigstore's own (`trusted_root.json`, from the `sigstore` library's pinned
copy), so checking needs no call beyond the download itself."""

import base64
import datetime as dt
import hashlib
import json
from dataclasses import dataclass
from importlib import resources

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from ..said import Reason
from . import REPOSITORY, WORKFLOW

SLSA = "https://slsa.dev/provenance/v1"
STATEMENT = "https://in-toto.io/Statement/v1"
IN_TOTO = "application/vnd.in-toto+json"
ISSUER = "https://token.actions.githubusercontent.com"
# Fulcio's extensions (its OID registry): the sign-in's issuer, the workflow that signed, the
# runner it ran on, and the repository and ref it ran for.
OID_ISSUER = x509.ObjectIdentifier("1.3.6.1.4.1.57264.1.8")
OID_SIGNER = x509.ObjectIdentifier("1.3.6.1.4.1.57264.1.9")
OID_RUNNER = x509.ObjectIdentifier("1.3.6.1.4.1.57264.1.11")
OID_REPOSITORY = x509.ObjectIdentifier("1.3.6.1.4.1.57264.1.12")
OID_REF = x509.ObjectIdentifier("1.3.6.1.4.1.57264.1.14")


class AttestError(Reason):
    """Why a bundle isn't installed: a reason of the table's, by its code and values
    (S17.3.11)."""


def _b64(value) -> bytes:
    if not isinstance(value, str):
        raise AttestError("reason.attest-shape")
    try:
        return base64.b64decode(value, validate=True)
    except ValueError:
        raise AttestError("reason.attest-shape") from None


def _time(value: str) -> dt.datetime:
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))


@dataclass(frozen=True)
class Authority:
    certificates: tuple[x509.Certificate, ...]  # the issuing certificate first
    start: dt.datetime
    end: dt.datetime | None


@dataclass(frozen=True)
class Trust:
    """The certificate authorities and transparency logs a signature may come through."""

    authorities: tuple[Authority, ...]
    logs: dict[bytes, ec.EllipticCurvePublicKey]  # by log id

    @classmethod
    def from_json(cls, doc: dict) -> Trust:
        authorities = []
        for ca in doc.get("certificateAuthorities", []):
            certs = tuple(
                x509.load_der_x509_certificate(base64.b64decode(c["rawBytes"]))
                for c in ca["certChain"]["certificates"]
            )
            valid = ca.get("validFor", {})
            end = valid.get("end")
            authorities.append(Authority(certs, _time(valid["start"]), _time(end) if end else None))
        logs = {}
        for log in doc.get("tlogs", []):
            key = serialization.load_der_public_key(base64.b64decode(log["publicKey"]["rawBytes"]))
            # Only the logs whose entries carry a signed promise (Rekor's first version, with
            # ECDSA keys); a log of another kind is never trusted for a bundle.
            if isinstance(key, ec.EllipticCurvePublicKey):
                logs[base64.b64decode(log["logId"]["keyId"])] = key
        return cls(tuple(authorities), logs)


def sigstore() -> Trust:
    """Sigstore's public trust root, as shipped with this release."""
    text = resources.files(__package__).joinpath("trusted_root.json").read_text()
    return Trust.from_json(json.loads(text))


def _utf8(ext_value: bytes) -> str:
    """A Fulcio extension's value: a DER UTF8String."""
    if len(ext_value) < 2 or ext_value[0] != 0x0C:
        raise AttestError("reason.attest-no-workflow")
    n, at = ext_value[1], 2
    if n & 0x80:
        width = n & 0x7F
        n, at = int.from_bytes(ext_value[2 : 2 + width], "big"), 2 + width
    if at + n != len(ext_value):
        raise AttestError("reason.attest-no-workflow")
    return ext_value[at:].decode("utf-8", "replace")


def _extension(cert: x509.Certificate, oid: x509.ObjectIdentifier) -> str | None:
    try:
        ext = cert.extensions.get_extension_for_oid(oid)
    except x509.ExtensionNotFound:
        return None
    return _utf8(ext.value.value)


def identity(version: str) -> dict[x509.ObjectIdentifier, str]:
    """What the certificate must say: MoolaKata's release workflow, run for this release's tag
    on GitHub's own runners (S17.10.2, as `--deny-self-hosted-runners` checks an image's)."""
    ref = f"refs/tags/v{version}"
    return {
        OID_ISSUER: ISSUER,
        OID_SIGNER: f"https://github.com/{REPOSITORY}/{WORKFLOW}@{ref}",
        OID_RUNNER: "github-hosted",
        OID_REPOSITORY: f"https://github.com/{REPOSITORY}",
        OID_REF: ref,
    }


def _pae(kind: str, payload: bytes) -> bytes:
    """DSSE's pre-authentication encoding: what the envelope's signature covers."""
    t = kind.encode()
    return b"DSSEv1 %d %s %d %s" % (len(t), t, len(payload), payload)


def _canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def _authority(trust: Trust, cert: x509.Certificate, at: dt.datetime) -> None:
    for ca in trust.authorities:
        if at < ca.start or (ca.end is not None and at > ca.end):
            continue
        try:
            cert.verify_directly_issued_by(ca.certificates[0])
        except ValueError, TypeError, InvalidSignature:
            continue
        return
    raise AttestError("reason.attest-issuer")


def _log(trust: Trust, entry: dict, cert: x509.Certificate, envelope: dict) -> dt.datetime:
    """The transparency log's entry for this signature: its promise checked, its body naming
    this envelope; returns when the log took it."""
    if isinstance(entry, dict) and "inclusionPromise" not in entry and "inclusionProof" in entry:
        # Rekor v2 gives no signed promise, only an inclusion proof and a timestamp authority's
        # time, which this check doesn't read yet: such an attestation installs nothing.
        raise AttestError("reason.attest-log-kind")
    try:
        log_id = _b64(entry["logId"]["keyId"])
        index, when = int(entry["logIndex"]), int(entry["integratedTime"])
        body = entry["canonicalizedBody"]
        promise = _b64(entry["inclusionPromise"]["signedEntryTimestamp"])
    except KeyError, TypeError, ValueError:
        raise AttestError("reason.attest-unlogged") from None
    key = trust.logs.get(log_id)
    if key is None:
        raise AttestError("reason.attest-log-untrusted")
    signed = _canonical(
        {"body": body, "integratedTime": when, "logID": log_id.hex(), "logIndex": index}
    )
    try:
        key.verify(promise, signed, ec.ECDSA(hashes.SHA256()))
    except InvalidSignature:
        raise AttestError("reason.attest-entry-unchecked") from None
    try:
        rekor = json.loads(_b64(body))
        spec = rekor["spec"]
        payload_hash = spec["payloadHash"]["value"]
        logged = {(s["signature"], s["verifier"]) for s in spec["signatures"]}
    except KeyError, TypeError, ValueError:
        raise AttestError("reason.attest-entry-unsigned") from None
    if rekor.get("kind") != "dsse":
        raise AttestError("reason.attest-entry-unsigned")
    pem = base64.b64encode(cert.public_bytes(serialization.Encoding.PEM)).decode()
    if payload_hash != hashlib.sha256(_b64(envelope["payload"])).hexdigest() or not any(
        (s.get("sig"), pem) in logged for s in envelope["signatures"]
    ):
        raise AttestError("reason.attest-entry-other")
    return dt.datetime.fromtimestamp(when, dt.UTC)


def verify(bundle: dict | None, data_sha256: str, name: str, version: str, trust: Trust) -> dict:
    """Check `bundle`, a Sigstore bundle, as the attestation of the file `name` whose SHA-256
    is `data_sha256`, made by MoolaKata's release workflow for `version`; returns its
    statement. Raises AttestError, its words saying why not."""
    return verify_logged(bundle, data_sha256, name, version, trust)[0]


def verify_logged(
    bundle: dict | None, data_sha256: str, name: str, version: str, trust: Trust
) -> tuple[dict, dt.datetime]:
    """`verify`, and when the transparency log took the attestation, which its signed promise
    proves: the release's date (S11.10.3), never a date anyone else gives."""
    if not isinstance(bundle, dict):
        raise AttestError("reason.attest-missing")
    if not str(bundle.get("mediaType", "")).startswith("application/vnd.dev.sigstore.bundle"):
        raise AttestError("reason.attest-shape")
    try:
        material = bundle["verificationMaterial"]
        raw = (material.get("certificate") or material["x509CertificateChain"]["certificates"][0])[
            "rawBytes"
        ]
        cert = x509.load_der_x509_certificate(_b64(raw))
        entries = material["tlogEntries"]
        envelope = bundle["dsseEnvelope"]
        payload = _b64(envelope["payload"])
        kind = envelope["payloadType"]
        sigs = [_b64(s["sig"]) for s in envelope["signatures"]]
    except KeyError, TypeError, IndexError, ValueError:
        raise AttestError("reason.attest-shape") from None
    if kind != IN_TOTO or not sigs or not entries:
        raise AttestError("reason.attest-shape")

    # 1. The statement: for this file, by its hash.
    try:
        statement = json.loads(payload)
        subjects = statement["subject"]
        ok = statement.get("_type") == STATEMENT and statement.get("predicateType") == SLSA
        named = any(
            s.get("name") == name and (s.get("digest") or {}).get("sha256") == data_sha256
            for s in subjects
        )
    except KeyError, TypeError, ValueError, AttributeError:
        raise AttestError("reason.attest-shape") from None
    if not ok:
        raise AttestError("reason.attest-not-provenance")
    if not named:
        raise AttestError("reason.attest-other-file")

    # 2. The envelope's signature, by the certificate's key.
    key = cert.public_key()
    if not isinstance(key, ec.EllipticCurvePublicKey):
        raise AttestError("reason.attest-key")
    try:
        key.verify(sigs[0], _pae(kind, payload), ec.ECDSA(hashes.SHA256()))
    except InvalidSignature:
        raise AttestError("reason.attest-signature") from None

    # 3 and 4. The log's time, then the certificate as of then: its issuer and its identity.
    at = _log(trust, entries[0], cert, envelope)
    if not cert.not_valid_before_utc <= at <= cert.not_valid_after_utc:
        raise AttestError("reason.attest-time")
    _authority(trust, cert, at)
    for oid, want in identity(version).items():
        if _extension(cert, oid) != want:
            raise AttestError("reason.attest-workflow", repository=REPOSITORY, version=version)
    return statement, at

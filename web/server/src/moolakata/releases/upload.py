"""Upload Release… (requirements S11.7.5, S11.10.2.2, S11.10.2.3): an admin supplies a release
from their browser into the repository of releases (`catalog`), for a server with no Courier,
one that keeps downloads off, or a source on a build no download is: the Releases grid's, for
no link of its own.

1. **It starts** with what the upload is: an attested release's attestation, which is checked
   for its shape at once and kept beside where the bundle will be written; or an unattested
   build's confirmation, with the password again (S13.7.2), which sets the attestation aside.
   The attestation is optional for any version, and needed for none but a published one's
   attested entry.
2. **The bundle** then arrives as the request's body and is written to the upload's own
   folder as it comes, at most 1 GB (S13.7.6), never held in memory. Its manifest names the
   release and its build: it must be built for this server's architecture, a published
   version's when it is attested, and never this server's own release (S11.10.2.4), every
   problem of it said at once; an unattested one never replaces an attested entry of its
   build. Then an attested one's is checked against its attestation exactly as a download is
   (`catalog.checked`), and either is stored as its build's entry.
3. **Activity** records who uploaded which release and build, and whether it is attested
   (S11.8).

A started upload waits for its bundle for an hour."""

import datetime as dt
import json
import secrets
import shutil
import threading
from dataclasses import dataclass, field
from pathlib import Path

from .. import activity, clock
from ..errors import FieldError
from . import attest, bundle, catalog, machine_arch, published_kind, short_build

HOURS = 1  # how long a started upload waits for its bundle


@dataclass
class UploadError(Exception):
    """An upload refused: every problem, each at the file or choice it is about."""

    # Every code an upload is refused with: the routes answer them, so the OpenAPI document
    # lists them (S13.8.3).
    CODES = ("own-release", "release-attested", "release-not-published", "attestation-missing",
             "attestation-invalid", "upload-under-way", "upload-gone", "bundle-too-large",
             "bundle-invalid", "bundle-arch", "attestation-refused", "bundle-unusable")  # fmt: skip

    status: int
    code: str
    errors: list[FieldError] = field(default_factory=list)


def _one(field_name: str | None, code: str, message: str, status: int = 422) -> UploadError:
    return UploadError(status, code, [FieldError(field_name, code, message)])


def staging(data_dir: Path, upload_id: str) -> Path:
    return catalog.root(data_dir) / f".upload-{upload_id}"


# The uploads whose bundle is arriving now: one at a time each.
_ARRIVING: set[str] = set()
_LOCK = threading.Lock()


def _record(where: Path) -> tuple[dict | None, dt.datetime | None]:
    try:
        record = json.loads((where / "upload.json").read_text())
        return record, dt.datetime.fromisoformat(record["endsAt"])
    except OSError, ValueError, KeyError, TypeError:
        return None, None


def _sweep(data_dir: Path) -> None:
    """The uploads started and never finished, past their hour: their folders deleted."""
    now = clock.now()
    for where in catalog.root(data_dir).glob(".upload-*"):
        _, ends = _record(where)
        if (ends is None or ends <= now) and where.name.removeprefix(".upload-") not in _ARRIVING:
            shutil.rmtree(where, ignore_errors=True)


def start(srv, by: str, unattested: bool, attestation: str | None) -> dict:
    """An upload begun (S11.10.2.2, S11.10.2.3): its id and when it ends. The caller has asked
    for the password again for an unattested build."""
    proof = None
    if not unattested:
        if not attestation:
            raise _one("attestation", "attestation-missing", "This field is required.")
        try:
            proof = json.loads(attestation)
        except ValueError:
            proof = None
        if not isinstance(proof, dict) or not str(proof.get("mediaType", "")).startswith(
            "application/vnd.dev.sigstore.bundle"
        ):
            raise _one(
                "attestation",
                "attestation-invalid",
                "Must be the bundle's attestation: the .sigstore.json file beside it on its "
                "release.",
            )
    with _LOCK:
        _sweep(srv.config.data_dir)
    upload_id = secrets.token_urlsafe(18)
    where = staging(srv.config.data_dir, upload_id)
    where.mkdir(parents=True)
    ends = clock.now() + dt.timedelta(hours=HOURS)
    record = {"id": upload_id, "by": by, "unattested": unattested, "endsAt": ends.isoformat()}
    if proof is not None:
        (where / "attestation.json").write_text(json.dumps(proof))
    (where / "upload.json").write_text(json.dumps(record, sort_keys=True))
    return {"id": upload_id, "expiresAt": ends}


def waiting(srv, upload_id: str, by: str) -> dict:
    """The started upload a bundle is for: the same admin's, not yet ended; it is marked as
    arriving, so no other bundle is written over it, until `done`."""
    gone = _one(None, "upload-gone", "This upload has expired: start it again.", 404)
    if not upload_id.replace("-", "").replace("_", "").isalnum():
        raise gone
    where = staging(srv.config.data_dir, upload_id)
    record, ends = _record(where)
    if record is None or record.get("id") != upload_id or record.get("by") != by:
        raise gone
    if ends <= clock.now():
        shutil.rmtree(where, ignore_errors=True)
        raise gone
    with _LOCK:
        if upload_id in _ARRIVING:
            raise _one(
                None,
                "upload-under-way",
                "This upload's bundle is already arriving: wait for it.",
                409,
            )
        _ARRIVING.add(upload_id)
    return record


def bundle_path(srv, upload_id: str) -> Path:
    return staging(srv.config.data_dir, upload_id) / "bundle.tar"


def done(srv, upload_id: str) -> None:
    """The upload over, installed or refused: its folder deleted."""
    shutil.rmtree(staging(srv.config.data_dir, upload_id), ignore_errors=True)
    with _LOCK:
        _ARRIVING.discard(upload_id)


def too_large() -> UploadError:
    return _one("bundle", "bundle-too-large", "At most 1 GB: no release's bundle is larger.", 413)


def _problems(srv, manifest: dict, unattested: bool) -> list[FieldError]:
    """Every problem of a bundle's manifest, each at the file or choice it is about."""
    version, build, arch = manifest.get("version"), manifest["build"], machine_arch()
    problems = []
    if manifest.get("arch") != arch:
        problems.append(
            FieldError(
                "bundle", "bundle-arch", f"Must be built for {arch}, this server's architecture."
            )
        )
    if version == srv.version and build == getattr(srv, "build", None):
        # Its own code draws a source on it, with nothing to install (S11.10.2.4).
        problems.append(
            FieldError("bundle", "own-release", "Not needed: it is this server's own release.")
        )
    if not unattested and not published_kind(str(version)):
        problems.append(
            FieldError(
                "unattested",
                "release-not-published",
                f"{version} is not a published release: upload its build without attestation.",
            )
        )
    return problems


def finish(srv, upload_id: str, record: dict, trust: attest.Trust | None = None) -> str:
    """The bundle written to `bundle_path`, checked and stored as its build's entry
    (S11.10.2.2, S11.10.2.3), and recorded in Activity; returns the entry's id. Raises
    UploadError, every problem of the bundle said at once."""
    unattested = record.get("unattested") is True
    path = bundle_path(srv, upload_id)
    try:
        manifest = bundle.manifest_of(path)
    except bundle.BundleError:
        raise _one(
            "bundle",
            "bundle-invalid",
            "Must be a release bundle: the .bundle.tar file of its release.",
        ) from None
    problems = _problems(srv, manifest, unattested)
    if problems:
        raise UploadError(422, problems[0].code, problems)
    version, arch = manifest["version"], manifest["arch"]
    try:
        published = None
        if not unattested:
            proof = json.loads(
                (staging(srv.config.data_dir, upload_id) / "attestation.json").read_text()
            )
            published = catalog.checked(srv, version, arch, path, proof, trust)
        entry_id = catalog.store(srv, path, version, arch, published=published, by=record["by"])
    except attest.AttestError as e:
        raise _one(
            "attestation", "attestation-refused", f"Does not check against the bundle: {e}."
        ) from None
    except bundle.BundleError as e:
        raise _one("bundle", "bundle-unusable", f"Cannot be installed here: {e}.") from None
    except catalog.Refused as e:
        raise _one("unattested", e.code, e.message) from None
    with srv.db.tx(unscoped="releases.upload: recorded") as s:
        activity.record(
            s,
            "release.uploaded",
            actor=record["by"],
            for_admins=True,
            detail={
                "version": version,
                "build": short_build(manifest["build"]),
                "attested": not unattested,
            },
        )
    return entry_id

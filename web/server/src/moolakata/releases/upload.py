"""Upload Release… (requirements S11.7.4, S11.10.2.2, S11.10.2.3): an admin supplies the release
a linked copy's source runs from their browser, for a server with no Courier or one that keeps
downloads off, into the repository of releases (`catalog`).

1. **It starts** with what the upload is: an attested release's attestation, which is checked
   for its shape at once and kept beside where the bundle will be written; or an unattested
   build's confirmation, with the password again (S13.7.2), which sets the attestation aside.
   The attestation is optional for any version, and needed for none but a published one's
   attested entry. The release is the one the source runs: never this server's own
   (S11.10.2.4). An unattested upload never replaces an attested entry of its version.
2. **The bundle** then arrives as the request's body and is written to the link's own folder
   as it comes, at most 1 GB (S13.7.6), never held in memory. Its manifest must name the
   release the source runs and this server's architecture, and its build digest the source's
   build when the source reports one, every problem of it said at once; then an attested
   one's is checked against its attestation exactly as a download is (`catalog.checked`), and
   either is stored as the release's entry.
3. **Activity** records who uploaded which release for which link, and whether it is
   attested (S11.8).

One upload waits per link at a time, for an hour; a new one replaces it."""

import datetime as dt
import json
import secrets
import shutil
import threading
from dataclasses import dataclass, field
from pathlib import Path

from .. import activity, clock
from ..errors import FieldError
from . import attest, bundle, catalog, published_kind, this_arch

HOURS = 1  # how long a started upload waits for its bundle


@dataclass
class UploadError(Exception):
    """An upload refused: every problem, each at the file or choice it is about."""

    # Every code an upload is refused with: the routes answer them, so the OpenAPI document
    # lists them (S13.8.3).
    CODES = ("link-not-active", "release-unknown", "own-release", "release-attested",
             "release-not-published", "attestation-missing", "attestation-invalid",
             "upload-under-way", "upload-gone", "bundle-too-large", "release-moved", "no-arch",
             "bundle-invalid", "attestation-refused", "bundle-unusable")  # fmt: skip

    status: int
    code: str
    errors: list[FieldError] = field(default_factory=list)


def _one(field_name: str | None, code: str, message: str, status: int = 422) -> UploadError:
    return UploadError(status, code, [FieldError(field_name, code, message)])


def staging(data_dir: Path, link_id: str) -> Path:
    return catalog.root(data_dir) / f".upload-{link_id}"


# The links whose bundle is arriving now: one at a time each.
_ARRIVING: set[str] = set()
_LOCK = threading.Lock()


def _link(s, link_id: str):
    from ..store.entities.links import Link

    link = s.get(Link, link_id)
    if link is None or link.deleted:
        raise _one(None, "not-found", "No such link.", 404)
    if link.state not in ("active", "paused"):
        raise _one(None, "link-not-active", "Only an active or paused link's copy is drawn.", 409)
    if not link.peerVersion:
        raise _one(
            None,
            "release-unknown",
            "The release it runs is not known yet: pull from it first.",
            409,
        )
    return link


def _attested_there(s, version: str) -> UploadError | None:
    """An unattested upload of a version with an attested entry: refused, as it never
    replaces one (S11.10.2)."""
    there = catalog.entry_of(s, version)
    if there is not None and there.attested:
        return _one(
            "unattested", "release-attested", f"Version {version} (attested) is already uploaded."
        )
    return None


def start(srv, link_id: str, by: str, unattested: bool, attestation: str | None) -> dict:
    """An upload begun (S11.10.2.2, S11.10.2.3): its id, the release it is for and when it
    ends. The caller has asked for the password again for an unattested build."""
    from ..links import workers

    with srv.db.read(unscoped="releases.upload: start") as s:
        link = _link(s, link_id)
        version, peer = link.peerVersion, link.peerName or "The linked server"
        own = workers.own_release(srv, version, link.peerBuild)
        held = _attested_there(s, version) if unattested else None
    if own:
        raise _one(None, "own-release", f"Not needed: {peer} runs this server's own release.", 409)
    if held is not None:
        raise held
    if not unattested and not published_kind(version):
        raise _one(
            "unattested",
            "release-not-published",
            f"{version} is not a published release: upload its build without attestation.",
        )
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
    where = staging(srv.config.data_dir, link_id)
    with _LOCK:
        if link_id in _ARRIVING:
            raise _one(
                None,
                "upload-under-way",
                "A bundle is already arriving for this link: wait for it.",
                409,
            )
        shutil.rmtree(where, ignore_errors=True)
        where.mkdir(parents=True)
    upload_id = secrets.token_urlsafe(18)
    ends = clock.now() + dt.timedelta(hours=HOURS)
    record = {
        "id": upload_id,
        "by": by,
        "unattested": unattested,
        "version": version,
        "endsAt": ends.isoformat(),
    }
    if proof is not None:
        (where / "attestation.json").write_text(json.dumps(proof))
    (where / "upload.json").write_text(json.dumps(record, sort_keys=True))
    return {"id": upload_id, "version": version, "expiresAt": ends}


def waiting(srv, link_id: str, upload_id: str, by: str) -> dict:
    """The started upload a bundle is for: the same admin's, not yet ended; it is marked as
    arriving, so no other starts over it, until `done`."""
    where = staging(srv.config.data_dir, link_id)
    try:
        record = json.loads((where / "upload.json").read_text())
        ends = dt.datetime.fromisoformat(record["endsAt"])
    except OSError, ValueError, KeyError, TypeError:
        record, ends = None, None
    gone = _one(None, "upload-gone", "This upload has expired: start it again.", 404)
    if record is None or record.get("id") != upload_id or record.get("by") != by:
        raise gone
    if ends <= clock.now():
        shutil.rmtree(where, ignore_errors=True)
        raise gone
    with _LOCK:
        if link_id in _ARRIVING:
            raise _one(
                None,
                "upload-under-way",
                "A bundle is already arriving for this link: wait for it.",
                409,
            )
        _ARRIVING.add(link_id)
    return record


def bundle_path(srv, link_id: str) -> Path:
    return staging(srv.config.data_dir, link_id) / "bundle.tar"


def done(srv, link_id: str) -> None:
    """The upload over, installed or refused: its folder deleted."""
    shutil.rmtree(staging(srv.config.data_dir, link_id), ignore_errors=True)
    with _LOCK:
        _ARRIVING.discard(link_id)


def too_large() -> UploadError:
    return _one("bundle", "bundle-too-large", "At most 1 GB: no release's bundle is larger.", 413)


def finish(srv, link_id: str, record: dict, trust: attest.Trust | None = None) -> str:
    """The bundle written to `bundle_path`, checked and stored as the release's entry
    (S11.10.2.2, S11.10.2.3), and recorded in Activity; returns the entry's id. Raises
    UploadError, every problem of the bundle said at once."""
    unattested = record.get("unattested") is True
    with srv.db.read(unscoped="releases.upload: finish") as s:
        link = _link(s, link_id)
        version, peer = record["version"], link.peerName or "the linked server"
        build = link.peerBuild
        if link.peerVersion != version:
            raise _one(
                "bundle",
                "release-moved",
                f"Not the release {peer} runs now, {link.peerVersion}: upload that one instead.",
                409,
            )
        held = _attested_there(s, version) if unattested else None
    if held is not None:
        raise held
    path, arch = bundle_path(srv, link_id), this_arch()
    if arch is None:
        raise _one("bundle", "no-arch", "No release is built for this server's architecture.")
    try:
        manifest = bundle.manifest_of(path)
    except bundle.BundleError:
        raise _one(
            "bundle",
            "bundle-invalid",
            "Must be a release bundle: the .bundle.tar file of its release.",
        ) from None
    problems = []
    if manifest.get("version") != version:
        problems.append(
            FieldError("bundle", "bundle-release", f"Must be the release {peer} runs: {version}.")
        )
    if manifest.get("arch") != arch:
        problems.append(
            FieldError(
                "bundle", "bundle-arch", f"Must be built for {arch}, this server's architecture."
            )
        )
    if build is not None and manifest["build"] != build:
        # The copy is drawn only by the build its source runs (S11.10.2).
        problems.append(
            FieldError(
                "bundle",
                "bundle-build",
                f"Must be the build {peer} runs: this is another build of {version}.",
            )
        )
    if problems:
        raise UploadError(422, problems[0].code, problems)
    try:
        published = None
        if not unattested:
            proof = json.loads(
                (staging(srv.config.data_dir, link_id) / "attestation.json").read_text()
            )
            published = catalog.checked(srv, version, arch, path, proof, trust)
        entry_id = catalog.store(
            srv, path, version, arch, published=published, by=record["by"], link_id=link_id
        )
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
            "link.release-uploaded",
            actor=record["by"],
            detail={"version": version, "attested": not unattested},
            **activity.about_link(link_id),
        )
    return entry_id

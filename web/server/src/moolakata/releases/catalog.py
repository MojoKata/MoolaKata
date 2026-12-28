"""The releases this server keeps for linked copies' workers (requirements S11.10): which are
installed, when each was dated, fetching one through MoolaKata Courier, and an admin's upload.

1. **Its date** is when the release's attestation entered Sigstore's transparency log, which
   the attestation itself proves (S11.10.3): never Courier's word, nor GitHub's. A version with
   no published release (a development build, or one never released) has none, and no worker
   runs it but a dev build an admin uploaded for its link (S11.10.2.3, S11.10.4).
2. **Its age**: any published, attested release is installed and run, however old. One dated
   more than 12 months before the day this server checks, whatever release this server runs
   itself, is drawn with a notice asking its source to update (S11.10.5).
3. **Fetching** is Courier's: the server asks it for the release's bundle for this
   architecture and the bundle's attestation, only for a link whose admin allowed downloads
   (S11.10.2.1, S19.7.4), writes them to a folder of its own as they arrive, and checks them
   (`attest.py`) before anything is unpacked (`bundle.py`). Courier is never trusted on whether
   a bundle is genuine: one that does not check is refused, whatever it said.
4. **An upload** of a published release is checked exactly as a download is (S11.10.2.2); a
   dev build's, which has no attestation, is installed for the one link it was uploaded for
   and removed once that link's source runs another release (S11.10.2.3).

Each published release lives in `releases/<version>-<arch>/` under the data directory, with
what it was installed from (`installed.json`); a dev build in `releases/dev/<link>/<version>-
<arch>/`; `releases/published.json` keeps each release's date, and the versions Courier said
GitHub has not published, asked again a day later."""

import datetime as dt
import json
import logging
import shutil
import threading
from dataclasses import dataclass, field
from pathlib import Path

from .. import clock
from . import attest, bundle, bundle_name, published_kind, this_arch

log = logging.getLogger(__name__)

# The most a release's files may hold (S19.3.4, S13.5), as Courier passes them on or an admin
# uploads them.
MAX_BUNDLE = 1024 * 1024 * 1024
MAX_ATTESTATION = 1024 * 1024
CHECK_AGAIN = dt.timedelta(days=1)  # how long "not published" stands before asking again


class FetchError(Exception):
    """Why a release could not be fetched, in words safe to show an admin."""


def floor(today: dt.date) -> dt.date:
    """The oldest day a release may be dated before its copy's window asks its source to
    update: 12 months back from `today` (29 February going back to the 28th)."""
    try:
        return today.replace(year=today.year - 1)
    except ValueError:
        return today.replace(year=today.year - 1, day=28)


def too_old(published: dt.datetime, today: dt.date) -> bool:
    return published.date() < floor(today)


def root(data_dir: Path) -> Path:
    return data_dir / "releases"


def folder(data_dir: Path, version: str, arch: str) -> Path:
    return root(data_dir) / f"{version}-{arch}"


def installed(data_dir: Path, version: str, arch: str | None = None) -> bool:
    arch = arch or this_arch()
    return arch is not None and (folder(data_dir, version, arch) / "installed.json").is_file()


def dev_folder(data_dir: Path, link_id: str, version: str, arch: str) -> Path:
    """A dev build's own folder: one link's alone, as another server's build of the same
    version may differ (S11.10.2.3)."""
    return root(data_dir) / "dev" / link_id / f"{version}-{arch}"


def dev_build(data_dir: Path, link_id: str, version: str | None) -> dict | None:
    """The dev build uploaded for this link's copy of `version`: its record (who uploaded it,
    and when), or None."""
    arch = this_arch()
    if not version or arch is None:
        return None
    try:
        got = json.loads(
            (dev_folder(data_dir, link_id, version, arch) / "installed.json").read_text()
        )
    except OSError, ValueError:
        return None
    return got if isinstance(got, dict) and got.get("devBuild") is True else None


def forget_dev(data_dir: Path, link_id: str, keep: str | None = None) -> list[str]:
    """The link's dev builds removed, but `keep`'s: once its source runs another release, or the
    link's copy goes (S11.10.2.3). Returns the versions removed."""
    base = root(data_dir) / "dev" / link_id
    gone = []
    for d in sorted(base.glob("*")) if base.is_dir() else []:
        version = d.name.rsplit("-", 1)[0]
        if keep is not None and version == keep:
            continue
        shutil.rmtree(d, ignore_errors=True)
        gone.append(version)
    return gone


def _dates_file(data_dir: Path) -> Path:
    return root(data_dir) / "published.json"


def _dates(data_dir: Path) -> dict:
    try:
        return json.loads(_dates_file(data_dir).read_text())
    except OSError, ValueError:
        return {}


def known_date(data_dir: Path, version: str) -> tuple[dt.datetime | None, bool]:
    """The release's date as last known: (its log time or None, whether it was asked)."""
    got = _dates(data_dir).get(version)
    if not isinstance(got, dict):
        return None, False
    at = got.get("publishedAt")
    return (dt.datetime.fromisoformat(at) if at else None), True


def _keep_date(data_dir: Path, version: str, published: dt.datetime | None) -> None:
    dates = _dates(data_dir)
    dates[version] = {
        "publishedAt": published.isoformat() if published else None,
        "checkedAt": clock.now().isoformat(),
    }
    path = _dates_file(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps(dates, sort_keys=True))
    tmp.replace(path)


def _not_published(data_dir: Path, version: str) -> bool:
    """Courier said GitHub has no published release of `version`, within the last day."""
    got = _dates(data_dir).get(version)
    try:
        if got["publishedAt"] is not None:
            return False
        return clock.now() - dt.datetime.fromisoformat(got["checkedAt"]) <= CHECK_AGAIN
    except KeyError, TypeError, ValueError:
        return False


# Courier's refusals of a release, as an admin reads why it could not be fetched (S11.10.4).
WHY = {
    "not-published": "it is not a published release",
    "not-built": "the release has no bundle for this architecture",
    "no-attestation": "its attestation is missing",
    "release-too-large": "the release lists a file larger than one can be",
    "locked": "Courier is locked",
    "certificate-mismatch": "Courier shows another certificate than the one paired",
}


def ask_courier(srv, version: str, arch: str, work: Path) -> tuple[Path, dict | None]:
    """The release's bundle and attestation from Courier (S19.7.4), written to `work` as they
    arrive: the bundle's path and the attestation as it reads, None if it is no JSON at all.
    Raises FetchError for a Courier that is not paired and confirmed, or that could not fetch
    them. Tests stand in for Courier here."""
    from ..courier import client, manage

    with srv.db.read(unscoped="releases.catalog: Courier") as s:
        row = manage.paired(s)
        if row is None or row.confirmedAt is None:
            raise FetchError("Courier is not paired" if row is None else "Courier is not confirmed")
        peer = manage.peer(s, row)
    limits = {"attestation": MAX_ATTESTATION, "bundle": MAX_BUNDLE}
    try:
        client.files(srv, peer, "release", {"version": version, "arch": arch}, work, limits)
    except client.CourierError as e:
        if e.code == "not-published":
            _keep_date(srv.config.data_dir, version, None)
        # Unreached or cut off part-way, in the client's own words, which say which.
        why = WHY.get(e.code) or (e.message.rstrip(".") if e.code == "unreachable" else None)
        raise FetchError(why or f"Courier could not fetch it: {e.message}") from None
    try:
        proof = json.loads((work / "attestation").read_bytes())
    except ValueError:
        proof = None  # refused as missing
    return work / "bundle", proof


def install_attested(
    srv, version: str, arch: str, path: Path, proof, trust: attest.Trust | None = None
) -> Path:
    """A published release's bundle at `path`, checked against its attestation `proof` and
    installed for every link whose source runs it: a download's and an upload's alike
    (S11.10.2.2, S11.10.3). Its date is when the attestation entered the transparency log.
    Raises AttestError or BundleError, each saying why not."""
    name = bundle_name(version, arch)
    _, at = attest.verify_logged(
        proof, bundle.sha256_of(path), name, version, trust or attest.sigstore()
    )
    data_dir = srv.config.data_dir
    dest = bundle.install(path, folder(data_dir, version, arch), version, arch)
    record = json.loads((dest / "installed.json").read_text())
    record["publishedAt"] = at.isoformat()
    (dest / "installed.json").write_text(json.dumps(record, sort_keys=True))
    _keep_date(data_dir, version, at)
    return dest


def install_dev(srv, link_id: str, version: str, arch: str, path: Path, by: str) -> Path:
    """A dev build an admin uploaded knowingly (S11.10.2.3), with no attestation: installed for
    this link's copy alone, with who uploaded it and when. Raises BundleError."""
    dest = bundle.install(
        path, dev_folder(srv.config.data_dir, link_id, version, arch), version, arch
    )
    record = json.loads((dest / "installed.json").read_text())
    record.update(devBuild=True, uploadedBy=by, uploadedAt=clock.now().isoformat())
    (dest / "installed.json").write_text(json.dumps(record, sort_keys=True))
    return dest


def fetch(srv, version: str, trust: attest.Trust | None = None) -> Path:
    """Fetch, check and install the release `version` for this architecture through Courier;
    returns its folder. Raises FetchError, AttestError or BundleError, each saying why not."""
    data_dir, arch = srv.config.data_dir, this_arch()
    if arch is None:
        raise FetchError("no release is built for this server's architecture")
    if installed(data_dir, version, arch):
        return folder(data_dir, version, arch)
    if not published_kind(version) or _not_published(data_dir, version):
        raise FetchError("it is not a published release")
    work = root(data_dir) / f".fetch-{version}-{arch}"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    try:
        path, proof = ask_courier(srv, version, arch, work)
        return install_attested(srv, version, arch, path, proof, trust)
    finally:
        shutil.rmtree(work, ignore_errors=True)


@dataclass
class Fetches:
    """The fetches under way, and why the last one of each release failed, in memory."""

    lock: threading.Lock = field(default_factory=threading.Lock)
    running: set[str] = field(default_factory=set)
    failed: dict[str, str] = field(default_factory=dict)


_FETCHES: dict[Path, Fetches] = {}


def fetches(data_dir: Path) -> Fetches:
    return _FETCHES.setdefault(Path(data_dir), Fetches())


def fetch_soon(srv, version: str, done=None) -> bool:
    """Fetch `version` in the background, unless it is installed or already on its way:
    fetched at once, so its worker is ready before the first change in its schema
    (S11.10.3). Returns whether a fetch started."""
    state = fetches(srv.config.data_dir)
    with state.lock:
        if version in state.running or installed(srv.config.data_dir, version):
            return False
        state.running.add(version)
        state.failed.pop(version, None)

    def run():
        try:
            fetch(srv, version)
        except (FetchError, attest.AttestError, bundle.BundleError) as e:
            state.failed[version] = str(e)
        except Exception as e:  # the network, the disk: said by kind, logged here
            log.warning("fetching release %s failed: %s", version, e)
            state.failed[version] = f"it could not be downloaded ({type(e).__name__})"
        finally:
            with state.lock:
                state.running.discard(version)
            if done is not None:
                done()

    threading.Thread(target=run, name=f"release-{version}", daemon=True).start()
    return True

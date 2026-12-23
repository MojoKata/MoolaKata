"""The releases this server keeps for linked copies' workers (requirements S11.10): which are
installed, when each was published, and fetching one from GitHub.

1. **Published** is GitHub's own date for the release (its `published_at`); a version with no
   published release there (a development build, or one never released) has none, and no
   worker runs it (S11.10.4).
2. **The floor**: a release published more than 12 months before the day this server checks
   isn't run, whatever release this server runs itself, so a source that stays on one release
   is shown until that release turns 12 months old.
3. **Fetching** is the one call this server makes to GitHub, made only for a link whose admin
   allowed downloads (S11.10.2): the release's date, then its bundle for this architecture and
   the bundle's attestation, checked (`attest.py`) before anything is unpacked (`bundle.py`).

Each release lives in `releases/<version>-<arch>/` under the data directory, with what it was
installed from (`installed.json`); `releases/published.json` keeps the dates GitHub gave."""

import datetime as dt
import hashlib
import json
import logging
import shutil
import threading
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from .. import clock
from . import REPOSITORY, attest, attestation_name, bundle, bundle_name, published_kind, this_arch

log = logging.getLogger(__name__)

API = f"https://api.github.com/repos/{REPOSITORY}/releases/tags/v{{version}}"
DOWNLOAD = f"https://github.com/{REPOSITORY}/releases/download/v{{version}}/{{name}}"
# What fetching a release reaches (S13.5): GitHub's API for its date, and its downloads, which
# GitHub answers by sending to the file's own host.
HOSTS = (
    "api.github.com",
    "github.com",
    "release-assets.githubusercontent.com",
    "objects.githubusercontent.com",
)
FLOOR_MONTHS = 12
MAX_BUNDLE = 1024 * 1024 * 1024
MAX_ATTESTATION = 1024 * 1024
REDIRECTS = 3
CHECK_AGAIN = dt.timedelta(days=1)  # how long a date GitHub gave stands before asking again


class FetchError(Exception):
    """Why a release couldn't be fetched, in words safe to show an admin."""


def floor(today: dt.date) -> dt.date:
    """The oldest day a release run here may have been published on: 12 months back from
    `today` (29 February going back to the 28th)."""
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


def _dates_file(data_dir: Path) -> Path:
    return root(data_dir) / "published.json"


def _dates(data_dir: Path) -> dict:
    try:
        return json.loads(_dates_file(data_dir).read_text())
    except OSError, ValueError:
        return {}


def known_date(data_dir: Path, version: str) -> tuple[dt.datetime | None, bool]:
    """GitHub's date for `version` as last asked: (the date or None, whether it was asked)."""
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


def _stale(data_dir: Path, version: str) -> bool:
    got = _dates(data_dir).get(version)
    try:
        return clock.now() - dt.datetime.fromisoformat(got["checkedAt"]) > CHECK_AGAIN
    except KeyError, TypeError, ValueError:
        return True


# The client fetching goes through: the server's own, behind its egress guard (S13.5). Tests
# put one of their own here, so nothing reaches GitHub.
def http(srv):
    from .. import net

    return net.Client(srv.guard, max_bytes=MAX_BUNDLE)


def _get(client, url: str):
    """GET, following GitHub's redirects to its download hosts alone, read as a stream."""
    for _ in range(REDIRECTS + 1):
        if urlsplit(url).hostname not in HOSTS or urlsplit(url).scheme != "https":
            raise FetchError("GitHub sent the download somewhere else")
        r = client.send(client.build_request("GET", url), stream=True)
        if r.status_code in (301, 302, 303, 307, 308) and "location" in r.headers:
            r.close()
            url = r.headers["location"]
            continue
        return r
    raise FetchError("GitHub sent the download round too many times")


def published(srv, version: str) -> dt.datetime | None:
    """GitHub's date for the release `v<version>`, asked again once a day; None for one it
    hasn't published."""
    data_dir = srv.config.data_dir
    if not published_kind(version):
        return None
    if not _stale(data_dir, version):
        return known_date(data_dir, version)[0]
    with http(srv) as client:
        r = _get(client, API.format(version=version))
        try:
            if r.status_code == 404:
                at = None
            elif r.status_code != 200:
                raise FetchError(f"GitHub answered {r.status_code} for the release")
            else:
                doc = json.loads(r.read())
                stamp = doc.get("published_at") if not doc.get("draft") else None
                at = dt.datetime.fromisoformat(stamp.replace("Z", "+00:00")) if stamp else None
        except ValueError, AttributeError:
            raise FetchError("GitHub's answer for the release isn't one it gives") from None
        finally:
            r.close()
    _keep_date(data_dir, version, at)
    return at


def _download(client, url: str, path: Path, limit: int) -> str:
    """The file at `url` written to `path` as it arrives; returns its SHA-256."""
    r = _get(client, url)
    try:
        if r.status_code == 404:
            raise FetchError("the release has no bundle for this architecture")
        if r.status_code != 200:
            raise FetchError(f"GitHub answered {r.status_code} for the download")
        h, n = hashlib.sha256(), 0
        with open(path, "wb") as f:
            for chunk in r.iter_bytes():
                n += len(chunk)
                if n > limit:
                    raise FetchError("the download is larger than a release's can be")
                h.update(chunk)
                f.write(chunk)
        return h.hexdigest()
    finally:
        r.close()


def fetch(srv, version: str, trust: attest.Trust | None = None) -> Path:
    """Fetch, check and install the release `version` for this architecture; returns its
    folder. Raises FetchError, AttestError or BundleError, each saying why not."""
    data_dir, arch = srv.config.data_dir, this_arch()
    if arch is None:
        raise FetchError("no release is built for this server's architecture")
    if installed(data_dir, version, arch):
        return folder(data_dir, version, arch)
    at = published(srv, version)
    if at is None:
        raise FetchError("it isn't a published release")
    if too_old(at, clock.today()):
        raise FetchError("it was published more than 12 months ago")
    work = root(data_dir) / f".fetch-{version}-{arch}"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    try:
        name = bundle_name(version, arch)
        with http(srv) as client:
            digest = _download(
                client, DOWNLOAD.format(version=version, name=name), work / name, MAX_BUNDLE
            )
            try:
                _download(
                    client,
                    DOWNLOAD.format(version=version, name=attestation_name(version, arch)),
                    work / "attestation.json",
                    MAX_ATTESTATION,
                )
                proof = json.loads((work / "attestation.json").read_bytes())
            except FetchError, ValueError:
                proof = None  # refused below as missing
        attest.verify(proof, digest, name, version, trust or attest.sigstore())
        dest = bundle.install(work / name, folder(data_dir, version, arch), version, arch)
        record = json.loads((dest / "installed.json").read_text())
        record["publishedAt"] = at.isoformat()
        (dest / "installed.json").write_text(json.dumps(record, sort_keys=True))
        return dest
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
            state.failed[version] = f"it couldn't be downloaded ({type(e).__name__})"
        finally:
            with state.lock:
                state.running.discard(version)
            if done is not None:
                done()

    threading.Thread(target=run, name=f"release-{version}", daemon=True).start()
    return True

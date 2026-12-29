"""The repository of releases this server keeps for linked copies' workers (requirements
S11.10.2): its entries, which one draws each link's copy, when each was dated, fetching one
through MoolaKata Courier, and an admin's upload.

1. **An entry** is a release's version and its **build id** (the SHA-256 of the release's
   inputs, the same on every architecture, `bundle.py`), built for this server's architecture,
   attested or not: one per version and build, so builds of one version sit side by side.
   Entries come from uploads, the attestation optional for any version, and from downloads
   through Courier, always attested. An attested entry replaces only an unattested one of the
   same build; an unattested upload never replaces an attested one.
2. **Which entry draws a copy** (`matching`): the one whose build id is its source's. A source
   that reports no build (dev mode, a checkout) is drawn only by the uploaded entry of its
   version an admin picked for its link (`choices`, `Link.releasePickId`): nothing else says
   which build it runs.
3. **Its date** is when the release's attestation entered Sigstore's transparency log, which
   the attestation itself proves (S11.10.3): never Courier's word, nor GitHub's. An unattested
   entry has none.
4. **Its age**: any published, attested release is installed and run, however old. One dated
   more than 12 months before the day this server checks, whatever release this server runs
   itself, is drawn with a notice asking its source to update (S11.10.5).
5. **Fetching** is Courier's: the server asks it for the release's bundle for this
   architecture and the bundle's attestation, while *Download the releases linked servers
   need* is on (S11.10.2.1, S19.7.4), writes them to a folder of its own as they arrive, and
   checks them (`attest.py`) before anything is unpacked (`bundle.py`). Courier is never
   trusted on whether a bundle is genuine: one that does not check is refused, whatever it
   said, and one of another build than its source's is not kept.
6. **Kept** until an admin removes it, which is refused while a link uses it (S11.7.5).

Each entry's files live in `releases/<id>/`, with what it was installed from
(`installed.json`); `releases/published.json` keeps each release's date, and the versions
Courier said GitHub has not published, asked again a day later."""

import datetime as dt
import json
import logging
import shutil
import threading
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import false, select

from .. import activity, clock, ids
from ..store.sortings import ordered
from . import attest, bundle, bundle_name, machine_arch, published_kind, this_arch

log = logging.getLogger(__name__)

# The most a release's files may hold (S19.3.4, S13.5), as Courier passes them on or an admin
# uploads them.
MAX_BUNDLE = 1024 * 1024 * 1024
MAX_ATTESTATION = 1024 * 1024
CHECK_AGAIN = dt.timedelta(days=1)  # how long "not published" stands before asking again


class FetchError(Exception):
    """Why a release could not be fetched, in words safe to show an admin."""


class Refused(Exception):
    """An entry this repository will not take or give up, in words safe to show an admin."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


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


def folder(data_dir: Path, entry_id: str) -> Path:
    """An entry's own folder: its installed packages and pages."""
    return root(data_dir) / entry_id


def named(version: str, attested: bool, build: str | None = None) -> str:
    """An entry as a sentence names it: *version 1.6.0 build 1a2b3c4d (attested)*, its build
    by the short id the grid shows (S11.7.5)."""
    from . import short_build

    of = f" build {short_build(build)}" if build else ""
    return f"version {version}{of} ({'attested' if attested else 'not attested'})"


# ---------- the entries ----------


def _entity():
    from ..store.entities.links import Release

    return Release


def entries(s) -> list:
    """Every live entry, newest first."""
    Release = _entity()
    return list(s.scalars(ordered(select(Release).where(Release.deleted == false()), "default")))


def entry_of(s, version: str, build: str | None = None, arch: str | None = None):
    """The live entry of `version` and `build` (any build of it when None) for `arch` (this
    machine's by default), or None."""
    Release = _entity()
    q = select(Release).where(
        Release.deleted == false(),
        Release.release == version,
        Release.arch == (arch or machine_arch()),
    )
    if build is not None:
        q = q.where(Release.build == build)
    return s.scalars(ordered(q, "default")).first()


def _of_build(s, version: str, build: str):
    """The live entry of `version` and `build`, whichever architecture it was built for: the
    one a new entry of that build replaces (S11.10.2)."""
    Release = _entity()
    return s.scalars(
        select(Release).where(
            Release.deleted == false(), Release.release == version, Release.build == build
        )
    ).first()


def matching(s, version: str | None, build: str | None, pick: str | None = None):
    """The entry that draws a copy of `version` whose source runs `build` (S11.10.2): the one of
    that build; for a source that reports none, the entry an admin `pick`ed for its link, while
    the source runs its version. None when nothing here draws it."""
    if not version:
        return None
    if build is not None:
        return entry_of(s, version, build)
    if pick is None:
        return None
    entry = s.get(_entity(), pick)
    if entry is None or entry.deleted or entry.release != version or entry.arch != machine_arch():
        return None
    return entry


def choices(s, version: str, build: str | None) -> list:
    """The uploaded entries a copy of `version` whose source runs `build` may be drawn by, for
    the (missing) dropdown (S11.7.3): that version's, of that build when the source reports
    one, newest first."""
    Release = _entity()
    q = select(Release).where(
        Release.deleted == false(),
        Release.release == version,
        Release.arch == machine_arch(),
        Release.source == "upload",
    )
    if build is not None:
        q = q.where(Release.build == build)
    return list(s.scalars(ordered(q, "default")))


def attested_here(s, version: str, build: str | None = None) -> bool:
    """Whether an attested entry of `version` (and `build`) is here for this architecture."""
    Release = _entity()
    q = select(Release).where(
        Release.deleted == false(),
        Release.release == version,
        Release.arch == machine_arch(),
        Release.attested,
    )
    if build is not None:
        q = q.where(Release.build == build)
    return s.scalars(q).first() is not None


def has_attested(srv, version: str, build: str | None = None) -> bool:
    """Whether an attested entry of `version` (and `build`) is here for this architecture: a
    download of it would bring nothing new."""
    with srv.db.read(unscoped="releases.catalog: attested") as s:
        return attested_here(s, version, build)


def uses(srv, s) -> dict[str, list[str]]:
    """Each entry's links: those whose copy it draws now, by the peer's name (S11.7.5)."""
    return {
        entry_id: [link.peerName or "a linked server" for link in links]
        for entry_id, links in drawn(srv, s).items()
    }


def drawn(srv, s) -> dict[str, list]:
    """Each entry's links whose copy it draws now (S11.10.2). A link on this server's own
    release uses none."""
    from ..links import workers
    from ..store.entities.links import Link

    out: dict[str, list] = {}
    links = s.scalars(
        ordered(
            select(Link).where(Link.deleted == false(), Link.state.in_(("active", "paused"))),
            "default",
        )
    )
    for link in links:
        version = link.peerVersion
        if not version or workers.own_release(srv, version, link.peerBuild):
            continue
        entry = matching(s, version, link.peerBuild, link.releasePickId)
        if entry is not None:
            out.setdefault(entry.id, []).append(link)
    return out


@dataclass
class Drawn:
    """The entries whose copy opened in their worker since the last record (`pending`), and
    every one noted in this run, which is noted once (`seen`), in memory."""

    lock: threading.Lock = field(default_factory=threading.Lock)
    pending: set[str] = field(default_factory=set)
    seen: set[str] = field(default_factory=set)


_DRAWN: dict[Path, Drawn] = {}


def drawn_of(data_dir: Path) -> Drawn:
    return _DRAWN.setdefault(Path(data_dir), Drawn())


def drew(srv, entry_id: str) -> None:
    """An entry that drew a linked copy, its copy opened in the entry's worker, the one place
    every draw passes through (S11.7.5): noted in memory, as the open may be a GET's, which
    only reads (S14.1.4); `record_drawn` writes it."""
    state = drawn_of(srv.config.data_dir)
    with state.lock:
        if entry_id not in state.seen:
            state.seen.add(entry_id)
            state.pending.add(entry_id)


def record_drawn(srv) -> None:
    """Each entry noted as drawing a copy marked so once (`drewAt`), as its unused alert waits
    for that (S11.7.5, S12.11.1): by the copies' task each minute, and by the alerts'
    evaluation before its checks read them. One not written stays noted for the next."""
    from ..store.entities.links import Release

    state = drawn_of(srv.config.data_dir)
    with state.lock:
        taken, state.pending = state.pending, set()
    if not taken:
        return
    try:
        with srv.db.tx(unscoped="releases.catalog: drawn") as s:
            for entry_id in sorted(taken):
                entry = s.get(Release, entry_id)
                if entry is not None and entry.drewAt is None:
                    entry.drewAt = clock.now()
    except BaseException:
        with state.lock:
            state.pending |= taken
        raise


def store(srv, path: Path, version: str, arch: str, *, published: dt.datetime | None, by):
    """The bundle at `path`, already checked (an attested one against its attestation, dated
    `published`), installed as the entry of `version` and its build for `arch`, replacing the
    one of that build: an attested entry replaces any, an unattested one only another
    unattested one (S11.10.2). A link that picked the one replaced keeps its pick. Its workers
    are stopped. Raises Refused, or BundleError for a bundle that cannot be installed."""
    from ..links import workers
    from ..store.entities.links import Link, Release

    attested = published is not None
    build = bundle.build_of(path)
    refused = Refused("release-attested", f"Version {version} (attested) is already uploaded.")
    with srv.db.read(unscoped="releases.catalog: store") as s:
        there = _of_build(s, version, build)
        if there is not None and there.attested and not attested:
            raise refused
    entry_id = ids.new_id("Rels")
    dest = bundle.install(path, folder(srv.config.data_dir, entry_id), version, arch)
    try:
        with srv.db.tx(unscoped="releases.catalog: store") as s:
            there = _of_build(s, version, build)
            if there is not None and there.attested and not attested:
                raise refused
            gone = there.id if there is not None else None
            if there is not None:
                there.deletedAt, there.deletedById = clock.now(), by or ids.SYSTEM
                s.flush()
            s.add(
                Release(
                    id=entry_id,
                    release=version,
                    arch=arch,
                    build=build,
                    attested=attested,
                    publishedAt=published,
                    source="upload" if by is not None else "download",
                    byId=by,
                    # What it replaces drew copies: so does it, by the same build.
                    drewAt=there.drewAt if there is not None else None,
                )
            )
            if gone is not None:
                s.flush()
                picked = ordered(select(Link).where(Link.releasePickId == gone), "default")
                for link in s.scalars(picked):
                    link.releasePickId = entry_id
    except BaseException:
        shutil.rmtree(dest, ignore_errors=True)
        raise
    if gone is not None:
        workers.workers(srv).forget_release(gone)
        shutil.rmtree(folder(srv.config.data_dir, gone), ignore_errors=True)
    return entry_id


def remove(srv, entry_id: str, by: str, version: int | None = None) -> dt.datetime:
    """An entry removed by an admin (S11.7.5): refused while a link uses it; its files go, a
    link's pick of it with them, and Activity records it (S11.8)."""
    from ..links import workers
    from ..store.entities.links import Link, Release

    with srv.db.tx(user=by) as s:
        entry = s.get(Release, entry_id)
        if entry is None or entry.deleted:
            raise Refused("not-found", "No such release.")
        if version is not None and entry.version != version:
            raise Refused("stale", "This release changed since you read it: reload and try again.")
        users = uses(srv, s).get(entry_id)
        if users:
            raise Refused("release-in-use", in_use(users))
        at = entry.deletedAt = clock.now()
        entry.deletedById = by
        picked = ordered(select(Link).where(Link.releasePickId == entry_id), "default")
        for link in s.scalars(picked):
            link.releasePickId = link.releasePickedAt = link.releasePickedById = None
        activity.record(
            s,
            "release.removed",
            actor=by,
            for_admins=True,
            detail={"version": entry.release, "build": entry.build, "attested": entry.attested},
        )
    workers.workers(srv).forget_release(entry_id)
    shutil.rmtree(folder(srv.config.data_dir, entry_id), ignore_errors=True)
    return at


def in_use(names: list[str]) -> str:
    """Why an entry cannot be removed, its links named: *Must be unused: the copy from
    doe-parents is drawn by it.*"""
    if len(names) == 1:
        return f"Must be unused: the copy from {names[0]} is drawn by it."
    listed = ", ".join(names[:-1]) + f" and {names[-1]}"
    return f"Must be unused: the copies from {listed} are drawn by it."


# ---------- dates ----------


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


def known_build(data_dir: Path, version: str) -> str | None:
    """The published release's build id, once a download of it was checked: a source on
    another build of its version is drawn by no download, so none is fetched again for it."""
    from . import build_named

    got = _dates(data_dir).get(version)
    return build_named(got.get("build")) if isinstance(got, dict) else None


def _keep_date(
    data_dir: Path, version: str, published: dt.datetime | None, build: str | None = None
) -> None:
    dates = _dates(data_dir)
    build = build or known_build(data_dir, version)
    dates[version] = {
        "publishedAt": published.isoformat() if published else None,
        "checkedAt": clock.now().isoformat(),
        **({"build": build} if build else {}),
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


# ---------- fetching and checking ----------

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


def checked(
    srv, version: str, arch: str, path: Path, proof, trust: attest.Trust | None = None
) -> dt.datetime:
    """A published release's bundle at `path` checked against its attestation `proof`, a
    download's and an upload's alike (S11.10.2.2, S11.10.3): its date, when the attestation
    entered the transparency log, also kept as the release's known date. Raises AttestError."""
    name = bundle_name(version, arch)
    _, at = attest.verify_logged(
        proof, bundle.sha256_of(path), name, version, trust or attest.sigstore()
    )
    _keep_date(srv.config.data_dir, version, at)
    return at


def fetch(srv, version: str, trust: attest.Trust | None = None, build: str | None = None):
    """Fetch, check and install the release `version` for this architecture through Courier,
    for a source running `build` (the published one, whatever its id, when None); returns its
    entry's id. A published bundle of another build than the source's draws nothing, so it is
    not kept. Raises FetchError, AttestError, BundleError or Refused, each saying why not."""
    data_dir, arch = srv.config.data_dir, this_arch()
    if arch is None:
        raise FetchError(f"no release is built for {machine_arch()}, this server's architecture")
    with srv.db.read(unscoped="releases.catalog: fetch") as s:
        there = entry_of(s, version, build, arch)
        if there is not None and there.attested:
            return there.id
    if not published_kind(version) or _not_published(data_dir, version):
        raise FetchError("it is not a published release")
    other = f"it runs another build of {version} than the published one"
    published_build = known_build(data_dir, version)
    if build is not None and published_build is not None and published_build != build:
        raise FetchError(other)
    work = root(data_dir) / f".fetch-{version}-{arch}"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    try:
        path, proof = ask_courier(srv, version, arch, work)
        at = checked(srv, version, arch, path, proof, trust)
        got = bundle.build_of(path)
        _keep_date(data_dir, version, at, got)
        if build is not None and got != build:
            raise FetchError(other)
        return store(srv, path, version, arch, published=at, by=None)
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


def fetch_soon(srv, version: str, done=None, build: str | None = None) -> bool:
    """Fetch `version` for a source running `build` in the background, unless an attested
    entry of it is here or it is already on its way: fetched at once, so its worker is ready
    before the first change in its schema (S11.10.3). Returns whether a fetch started."""
    state = fetches(srv.config.data_dir)
    with state.lock:
        if version in state.running or has_attested(srv, version, build):
            return False
        state.running.add(version)
        state.failed.pop(version, None)

    def run():
        try:
            fetch(srv, version, build=build)
        except (FetchError, attest.AttestError, bundle.BundleError) as e:
            state.failed[version] = str(e)
        except Refused as e:
            state.failed[version] = e.message.rstrip(".")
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

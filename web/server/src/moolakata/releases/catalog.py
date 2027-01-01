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

from .. import activity, clock, ids, words
from ..said import Reason
from ..said import entry_of as reason_of
from ..store.sortings import ordered
from . import attest, bundle, bundle_name, machine_arch, published_kind, this_arch

log = logging.getLogger(__name__)

# The most a release's files may hold (S19.3.4, S13.5), as Courier passes them on or an admin
# uploads them.
MAX_BUNDLE = 1024 * 1024 * 1024
MAX_ATTESTATION = 1024 * 1024
CHECK_AGAIN = dt.timedelta(days=1)  # how long "not published" stands before asking again


class FetchError(Reason):
    """Why a release could not be fetched: a reason of the table's, by its code and values
    (S17.3.11)."""


class Refused(Exception):
    """An entry this repository will not take or give up, by its code and values, its words
    the table's (S17.3.11)."""

    def __init__(self, code: str, **values) -> None:
        super().__init__(code)
        self.code, self.values = code, values

    @property
    def message(self) -> str:
        from .. import words

        return words.text(self.code, self.values)

    def __str__(self) -> str:
        return self.message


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
    from .. import words
    from . import short_build

    return words.text(
        "entry.release",
        {
            "version": version,
            "built": "yes" if build else "no",
            "build": short_build(build) if build else "",
            "attested": "yes" if attested else "no",
        },
    )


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


def matching(s, version: str, build: str | None, pick: str | None = None):
    """The entry that draws a copy of `version` whose source runs `build` (S11.10.2): the one of
    that build; for a source that reports none, the entry an admin `pick`ed for its link, while
    the source runs its version. None when nothing here draws it."""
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
    """The entries recorded as drawing a copy in this server's run (`seen`), in memory, so
    each is written once a run."""

    lock: threading.Lock = field(default_factory=threading.Lock)
    seen: set[str] = field(default_factory=set)


_DRAWN: dict[Path, Drawn] = {}


def drawn_of(data_dir: Path) -> Drawn:
    return _DRAWN.setdefault(Path(data_dir), Drawn())


def drew(srv, entry_id: str) -> None:
    """An entry that drew a linked copy, in its worker, the one place every draw passes
    through: marked so (`drewAt`) where that becomes true, as its unused alert waits for it
    (S11.7.5, S12.11.1). The draw may be a GET's: the write is one the request causes, once
    per entry per run (S14.1.4). One not written is tried again at the next draw."""
    from ..store.entities.links import Release

    state = drawn_of(srv.config.data_dir)
    with state.lock:
        if entry_id in state.seen:
            return
        state.seen.add(entry_id)
    try:
        with srv.db.tx(unscoped="releases.catalog: drew") as s:
            entry = s.get(Release, entry_id)
            if entry is not None and entry.drewAt is None:
                entry.drewAt = clock.now()
    except BaseException:
        with state.lock:
            state.seen.discard(entry_id)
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
    refused = Refused("release-attested-already", version=version)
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
            raise Refused("release-not-found")
        if version is not None and entry.version != version:
            raise Refused("release-stale")
        users = uses(srv, s).get(entry_id)
        if users:
            raise Refused("release-in-use", **in_use(users))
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


def in_use(names: list[str]) -> dict:
    """Why an entry cannot be removed, its links named, as the refusal's values: *Release not
    removed: the copy from doe-parents is drawn by it*."""
    from .. import words

    return {"n": len(names), "names": [words.entry("entry.name", name=n) for n in names]}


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
    "release-not-published": "reason.fetch-unpublished",
    "release-bundle-not-built": "reason.fetch-unbuilt",
    "release-attestation-missing": "reason.attest-missing",
    "release-too-large": "reason.fetch-too-large",
    "locked": "state.courier-locked",
    "certificate-mismatch": "state.courier-certificate",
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
            raise FetchError(
                "state.courier-unpaired" if row is None else "state.courier-unconfirmed"
            )
        peer = manage.peer(s, row)
    limits = {"attestation": MAX_ATTESTATION, "bundle": MAX_BUNDLE}
    try:
        client.files(srv, peer, "release", {"version": version, "arch": arch}, work, limits)
    except client.CourierError as e:
        if e.code == "release-not-published":
            _keep_date(srv.config.data_dir, version, None)
        if e.code in WHY:
            raise FetchError(WHY[e.code]) from None
        # Unreached or cut off part-way, in the client's own words, which say which.
        if e.code == "unreachable":
            raise FetchError("entry.words", words=str(e.message).rstrip(".")) from None
        raise FetchError("state.fetch-courier-refused", why=[reason_of(e)]) from None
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
        raise FetchError("reason.fetch-no-arch", arch=machine_arch())
    with srv.db.read(unscoped="releases.catalog: fetch") as s:
        there = entry_of(s, version, build, arch)
        if there is not None and there.attested:
            return there.id
    if not published_kind(version) or _not_published(data_dir, version):
        raise FetchError("reason.fetch-unpublished")
    published_build = known_build(data_dir, version)
    if build is not None and published_build is not None and published_build != build:
        raise FetchError("reason.fetch-other-build", version=version)
    work = root(data_dir) / f".fetch-{version}-{arch}"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    try:
        path, proof = ask_courier(srv, version, arch, work)
        at = checked(srv, version, arch, path, proof, trust)
        got = bundle.build_of(path)
        _keep_date(data_dir, version, at, got)
        if build is not None and got != build:
            raise FetchError("reason.fetch-other-build", version=version)
        return store(srv, path, version, arch, published=at, by=None)
    finally:
        shutil.rmtree(work, ignore_errors=True)


@dataclass
class Fetches:
    """The fetches under way, and why the last one of each release failed, in memory."""

    lock: threading.Lock = field(default_factory=threading.Lock)
    running: set[str] = field(default_factory=set)
    # Each a reason as an entry of the table's (S17.3.11).
    failed: dict[str, dict] = field(default_factory=dict)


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
            state.failed[version] = e.entry
        except Refused as e:
            state.failed[version] = words.entry(e.code, **e.values)
        except Exception as e:  # the network, the disk: its kind and words to the log alone
            log.warning("fetching release %s failed: %s: %s", version, type(e).__name__, e)
            state.failed[version] = words.entry("reason.fetch-download-failed")
        finally:
            with state.lock:
                state.running.discard(version)
            if done is not None:
                done()

    threading.Thread(target=run, name=f"release-{version}", daemon=True).start()
    return True

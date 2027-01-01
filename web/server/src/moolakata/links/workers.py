"""Linked copies' workers, as this server runs them (requirements S11.10): which release draws
each link's copy, whether it can run here, the workers themselves, the changes they apply and
the linked window reverse-proxied to them.

1. **Its release** is the source's, as its exchanges name it (`Link.peerVersion`, and its
   build id `Link.peerBuild`). This server's own release needs nothing fetched: its worker
   runs this server's own code. Any other runs from the entry of the repository of releases
   whose build is the source's (`releases.catalog`), or the one an admin chose for a source
   that reports no build: uploaded by an admin, or downloaded while *Download the releases
   linked servers need* is on (S11.10.2), however old, if it was published.
   One published more than 12 months ago is still drawn, with a notice asking its source to
   update (S11.10.5).
2. **Taking data**: a copy takes everything its pulls bring into its inbox, whether or not it
   is unlocked or a worker can run its release yet (S11.9.5, S11.10.4); the inbox is applied
   once both hold (`changes.apply`). Only an inbox at its cap takes no data: its exchanges
   send `registryOnly`, so only what is shared and removed arrives (S11.4, link-protocol.md
   §4.4.6), and the first exchange after its inbox is applied carries on from the last change
   it took. `blocked` is what the exchange asks, and the sync state says what is needed:
   *inbox full:* and each step still missing (S11.9.5.4, S12.10.6).
3. **A worker** serves every link whose copy its entry draws, sandboxed (`worker.py`), even
   this server's own release's; it starts when one of those copies is viewed or has changes to
   apply while unlocked, is handed the copy's database key and private key then, and stops
   once none of its copies is open (S11.10.1). The copy is its alone: this server opens none
   of its tables, changes or files.
4. **The window** (S12.10): this server is a reverse proxy with a guard. Each read goes to the
   worker as it came, path and query unchanged, with the person viewing named in `MK-Viewer`,
   once this server has checked that they are signed in, the copy is unlocked and its shares
   name them; on the way back, only the headers it allows pass, and its own rules for the
   browser are added (`guarded`). So do its page and its files, from the release's own pages
   (`pages_of`), for a source on another release than this server's."""

import contextlib
import datetime as dt
import json
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from .. import clock, exactjson, words
from ..documents.reading import Worker as _Pipe
from ..releases import catalog, machine_arch, published_kind, this_arch
from ..said import Said
from .changes import MAX_BYTES, MAX_CHANGES, waiting
from .copy import folders as copy_folders

# How long a window's read may take in the worker, in seconds.
READ_LIMIT = 60
START_LIMIT = 120
# How long a batch of an apply may take in the worker, in seconds: a tuning value no
# requirement names, well past the time a batch of APPLY_BATCH bytes takes.
APPLY_LIMIT = 600  # pragma: no mutate
# The most of the changes' JSON one batch of an apply carries, well under the worker's frame.
APPLY_BATCH = 16 * 1024 * 1024  # pragma: no mutate
# What Worker.job answers when its process couldn't start: the release can't run here now.
NOT_STARTED = "the worker could not start"
# The size past which a copy's worker folder is alerted to admins (S11.7.3): a copy's database
# and what its release keeps beside it, many times what a household's shared history takes.
WORKER_ALERT_BYTES = 2 * 1024**3

# The states of a copy's release, as Settings and the window say them (S11.7.3, S12.10.6).
READY = "ready"
# Download the releases linked servers need is off (S11.10.2.1).
DOWNLOADS_OFF = "downloads-off"
DOWNLOADING = "downloading"
UNPUBLISHED = "unpublished"
FAILED = "failed"
# Its version is here, or could be fetched, but not the build its source runs: an unattested
# build of a published version (S11.10.2).
OTHER_BUILD = "other-build"
# Its source reports no build (dev mode, a checkout): only an admin's pick draws it (S11.10.2).
NO_BUILD = "no-build"
# No release is built for this server's architecture: only an upload built for it draws it.
NO_ARCH = "no-arch"

# Each state's words as the window says them (S12.10.6), and as the sync line names what is
# missing at the inbox's cap (S11.10.4): codes of the table (S17.3.11).
MISSING = {
    DOWNLOADS_OFF: "notice.release-downloads-off",
    DOWNLOADING: "notice.release-downloading",
    UNPUBLISHED: "notice.release-unpublished",
    FAILED: "notice.release-failed",
    OTHER_BUILD: "notice.release-other-build",
    NO_BUILD: "notice.release-no-build",
    NO_ARCH: "notice.release-no-arch",
}
STEPS = {
    DOWNLOADS_OFF: "notice.step-downloads-off",
    DOWNLOADING: "notice.step-downloading",
    UNPUBLISHED: "notice.step-unpublished",
    FAILED: "notice.step-failed",
    OTHER_BUILD: "notice.step-other-build",
    NO_BUILD: "notice.step-no-build",
    NO_ARCH: "notice.step-no-arch",
}


@dataclass(frozen=True)
class Release:
    """The release a copy is drawn by, and whether it runs here."""

    version: str | None
    state: str
    why: dict | None = None  # for a failed fetch, its reason: an entry of the table's
    # Its date, when its attestation entered the transparency log (S11.10.3), once known.
    published: dt.datetime | None = None
    # Drawn by an unattested build an admin uploaded (S11.10.2.3): who, and when.
    dev: dict | None = None
    # The repository's entry that draws it; None for this server's own release.
    entry: str | None = None
    # The entry that draws it was uploaded, not downloaded: who, and when (S11.7.3).
    uploaded: dict | None = None
    # This server's own release, which its own code draws (S11.10.5).
    own: bool = False

    @property
    def ready(self) -> bool:
        return self.state == READY

    @property
    def mark(self) -> str | None:
        """What follows its version where the copy names it (S11.7.3): *uploaded* when an
        attested upload draws it, *missing* when nothing here draws it and it cannot be
        fetched; none for a download, this server's own release, one on its way, or an
        unattested upload, which its dev pill marks alone (S11.10.2.3)."""
        if self.ready:
            return "uploaded" if self.uploaded is not None and self.dev is None else None
        return None if self.state == DOWNLOADING else "missing"

    def missing(self, peer_name: str | None = None) -> Said | None:
        """What the window says while no worker can run it (S12.10.6), whole: one problem and
        its one action, upload named wherever a download is not (S11.10.2.2); None when it is
        ready. Its words are the table's, by the release's state (S17.3.11)."""
        if self.ready:
            return None
        return Said(MISSING[self.state], {"peer": peer(peer_name), **self._values()})

    def _values(self) -> dict:
        """The values its state's words name: its version, this server's architecture, and why
        a fetch failed, a list of one entry or none."""
        values: dict = {"version": self.version or "", "arch": machine_arch()}
        if self.state == FAILED:
            values |= {"known": "yes" if self.why else "no", "why": [self.why] if self.why else []}
        return values

    def step(self) -> Said | None:
        """What the sync line names as missing at the inbox's cap (S11.10.4), in the window's
        form, its release by its version: *version 1.6.0 is not here: upload it, or turn on
        downloads, in Settings › Linked Servers*."""
        if self.ready:
            return None
        return Said(STEPS[self.state], self._values())

    def notice(self, peer_name: str | None) -> Said | None:
        """A source on a release published more than 12 months ago, counted back from today:
        still drawn, its window and Settings asking it to update (S11.10.5); None otherwise."""
        if self.published is None or not catalog.too_old(self.published, clock.today()):
            return None
        when = words.entry("entry.month", month=self.published.month,
                           year=self.published.year, now="no")  # fmt: skip
        return Said(
            "notice.release-old",
            {"peer": peer(peer_name), "version": self.version or "", "when": [when]},
        )


def peer(name: str | None) -> list:
    """A linked server as its window names it: its name, or *The linked server* while it has
    none, both the table's (a list of one entry, S17.3.11)."""
    return [
        words.entry("entry.name", name=name) if name else words.entry("entry.the-linked-server")
    ]


def own_release(srv, version: str | None, build: str | None) -> bool:
    """Whether a source on `version` and `build` runs this server's own release, which this
    server's own code draws (S11.10.2.4, S11.10.5): the same version, and the same build, both
    reported. A server that reports no build is never taken for another, as nothing says
    which build either runs; but for dev mode's, whose sources on its version are its own seeded
    link's and other checkouts' (S17.7), never a household's."""
    if not version or version != srv.version:
        return False
    own = getattr(srv, "build", None)
    if own is None and build is None:
        return bool(getattr(getattr(srv, "config", None), "dev", False))
    return own is not None and build == own


def downloads_on(s) -> bool:
    """Download the releases linked servers need (S11.10.2.1)."""
    from .. import settings

    return bool(settings.get(s, "linkDownloads"))


def release_of(srv, link, version: str | None = None) -> Release:
    """The release drawing this link's copy (`version`, else the one its source last named),
    and whether a worker can run it (S11.10.4): the repository's entry whose build is the
    source's, or the one an admin chose for a source that reports none, else what is
    missing."""
    version = version or link.peerVersion
    build = getattr(link, "peerBuild", None) if version == link.peerVersion else None
    if not version or own_release(srv, version, build):
        # This server's own: its own code draws it, with nothing to fetch.
        return Release(version, READY, own=bool(version))
    data_dir = srv.config.data_dir
    with srv.db.read(unscoped="links.workers: release") as s:
        there = catalog.matching(s, version, build, getattr(link, "releasePickId", None))
        if there is not None:
            uploaded = {"by": there.byId, "at": there.createdAt} if there.byId else None
            if there.attested:
                return Release(
                    version, READY, published=there.publishedAt, entry=there.id, uploaded=uploaded
                )
            dev = {**(uploaded or {}), "published": published_kind(version)}
            return Release(version, READY, dev=dev, entry=there.id, uploaded=uploaded)
        held = build is not None and catalog.attested_here(s, version)
        allowed = downloads_on(s)
    at, asked = catalog.known_date(data_dir, version)
    if build is None:
        return Release(version, NO_BUILD, published=at)
    if not published_kind(version):
        return Release(version, UNPUBLISHED)
    if this_arch() is None:
        return Release(version, NO_ARCH)
    published_build = catalog.known_build(data_dir, version)
    if held or (published_build is not None and published_build != build):
        # The published build is here, or known, and the source runs another: only an upload
        # of its own build draws it.
        return Release(version, OTHER_BUILD, published=at)
    if asked and at is None:
        return Release(version, UNPUBLISHED)
    if not allowed:
        return Release(version, DOWNLOADS_OFF, published=at)
    state = catalog.fetches(data_dir)
    if version in state.failed:
        return Release(version, FAILED, state.failed[version], published=at)
    # Allowed and not yet here: on its way, fetched at once (S11.10.3).
    return Release(version, DOWNLOADING, published=at)


release = release_of


def at_cap(data_dir: Path, link_id: str) -> bool:
    """A copy's inbox at its cap: 1,000 changes or 500 MB (S11.9.5.4)."""
    have = waiting(data_dir, link_id)
    if len(have) >= MAX_CHANGES:
        return True
    return sum(p.stat().st_size for p in have) >= MAX_BYTES


def blocked(srv, link) -> Said | None:
    """Why this link's copy takes no data now, as its sync state says it, or None when it does:
    its exchanges then send `registryOnly` (link-protocol.md §4.3.2). Only an inbox at its cap
    does (S11.9.5.4), until it is applied, which needs the copy unlocked and a worker for its
    release (S11.10.4): each step still missing is named, the unlock first, and drops once it
    is done (*inbox full: waiting for an unlock, and version 1.6.0 is not here: upload it, or
    turn on downloads, in Settings › Linked Servers*); an unlocked copy whose ready release
    still left it full has a worker that couldn't apply it. A link with no copy yet is never
    blocked: a pull without a copy key keeps the registry alone anyway (§4.4.4)."""
    if not link.copyPublicKey or not at_cap(srv.config.data_dir, link.id):
        return None
    locked = srv.copies.get(link.id, for_person=False) is None
    step = release_of(srv, link).step()
    return Said(
        "notice.inbox-full",
        {
            "locked": "yes" if locked else "no",
            "missing": "yes" if step else "no",
            "step": [words.entry(step.code, **step.values)] if step else [],
        },
    )


def ahead(srv, link) -> bool:
    """Fetch the link's release now if it isn't here and may be fetched, so its worker is
    ready before the first change in its schema is applied (S11.10.3); once it is, what waits
    in the copy's inbox is applied (S11.10.4). Only a source that names its build is fetched
    for, and only while downloads are on (S11.10.2.1): the published bundle draws no other."""
    version = link.peerVersion
    if (
        not version
        or link.peerBuild is None
        or own_release(srv, version, link.peerBuild)
        or link.state not in ("active", "paused")
        or not published_kind(version)
        or this_arch() is None
    ):
        return False
    with srv.db.read(unscoped="links.workers: ahead") as s:
        if not downloads_on(s) or catalog.matching(s, version, link.peerBuild) is not None:
            return False
    link_id = link.id

    def done() -> None:
        from .changes import apply_waiting

        apply_waiting(srv, link_id)

    return catalog.fetch_soon(srv, version, done, link.peerBuild)


def ahead_all(srv) -> None:
    """Each live link's release fetched now where it may be: downloads just turned on
    (S11.10.2.1, S11.10.3)."""
    from sqlalchemy import false, select

    from ..store.entities.links import Link
    from ..store.sortings import ordered

    live = select(Link).where(Link.deleted == false(), Link.state.in_(("active", "paused")))
    with srv.db.read(unscoped="links.workers: ahead all") as s:
        links = list(s.scalars(ordered(live, "default")))
    for link in links:
        ahead(srv, link)


def command(srv, version: str | None, entry: str | None = None) -> list[str] | None:
    """How a worker for `version` is started: this server's own code for its own release; the
    repository entry's own packages alone on its path otherwise; None when it isn't here."""
    if entry is None:
        return [sys.executable, "-I", "-m", "moolakata.links.worker"]
    place = catalog.folder(srv.config.data_dir, entry)
    if not (place / "installed.json").is_file():
        return None
    # -S: not this server's packages, only the release's own; the path is ours, not input's.
    boot = (
        "import sys, runpy; sys.path.insert(0, sys.argv[1]); "
        "runpy.run_module('moolakata.links.worker', run_name='__main__', alter_sys=True)"
    )
    return [sys.executable, "-I", "-S", "-c", boot, str(place / "site")]


def pages_of(srv, version: str | None, entry: str | None = None) -> dict:
    """Where a worker for `version` finds its release's pages, and that release: this server's
    own for its own release, the entry's `ui/` for another (S11.10.1)."""
    from .. import paths

    if entry is None:
        return {"ui": str(paths.UI), "version": srv.version}
    return {"ui": str(catalog.folder(srv.config.data_dir, entry) / "ui"), "version": version}


def worker_key(version: str, entry: str | None = None) -> str:
    """A worker's key among this server's: its entry in the repository of releases, one worker
    for every copy it draws, or this server's own release's."""
    return entry if entry is not None else f"own {version}"


class Worker(_Pipe):
    """One release's worker: its process and the copies it has open."""

    def __init__(
        self, argv: list[str], folders: dict[str, dict[str, Path]], pages: dict | None = None
    ) -> None:
        super().__init__(None)
        self.argv = argv
        self.folders = folders
        self.pages = pages
        self.opened: set[str] = set()
        self.lock = threading.Lock()
        self._n = 0

    def _start(self) -> None:
        self.proc = subprocess.Popen(  # noqa: S603 - our own command, no input in it
            self.argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={},
            close_fds=True,
        )
        self._buf = b""
        # Its own folder and the hand-off folder of each copy it draws (S11.10.1).
        named = {k: {n: str(p) for n, p in v.items()} for k, v in self.folders.items()}
        first = json.dumps({"folders": named, "pages": self.pages}).encode()
        deadline = time.monotonic() + START_LIMIT
        self._send(len(first).to_bytes(4, "big") + first, deadline)
        hello = self._recv(deadline)
        if not isinstance(hello, dict) or hello.get("ready") is not True:
            raise OSError("the worker did not start")
        sandbox = hello.get("sandbox") or {}
        self.state = {k: bool(sandbox.get(k)) for k in ("seccomp", "landlock", "core")}
        self.opened = set()

    def job(self, op: str, limit: float = READ_LIMIT, **params) -> dict:
        """One job; its answer, or `error` with the reason."""
        with self.lock:
            if self.proc is None or self.proc.poll() is not None:
                try:
                    self._start()
                except OSError, ValueError, EOFError, TimeoutError, MemoryError:
                    self.stop()
                    return {"error": NOT_STARTED}
            self._n += 1
            # Exact numbers, as the changes an apply hands it carry them (S13.8.2).
            head = exactjson.dumps(
                {"op": op, "id": self._n, **params}, separators=(",", ":")
            ).encode()
            deadline = time.monotonic() + limit
            try:
                self._send(len(head).to_bytes(4, "big") + head, deadline)
                out = self._recv(deadline)
            except TimeoutError, MemoryError, EOFError, BrokenPipeError, OSError, ValueError:
                # It crashed, passed its memory or ran out of time: stopped, and said to have
                # died on this job, so an apply counts it (S11.9.5.3).
                self.stop()
                return {"error": "the worker stopped", "died": True}
            if not isinstance(out, dict) or out.get("id") != self._n:
                self.stop()
                return {"error": "the worker answered out of turn"}
            return out

    def stop(self) -> None:
        super().stop()
        self.opened = set()


class Workers:
    """The workers this server runs, one for each release its copies are drawn by."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.by_release: dict[str, Worker] = {}

    def get(self, srv, version: str, link_id: str, entry: str | None = None) -> Worker | None:
        """The worker for `version` (the repository's `entry`, None for this server's own
        release), made able to reach this link's copy: started again with its copies' own and
        hand-off folders, and no more of them (S11.10.1), when the link is new to it or its
        folders were made again, as its sandbox's folders are fixed at start."""
        wanted = copy_folders(srv.config.data_dir, link_id)
        key = worker_key(version, entry)
        with self.lock:
            w = self.by_release.get(key)
            if w is not None and w.folders.get(link_id) == wanted:
                return w
            argv = command(srv, version, entry)
            if argv is None:
                return None
            folders = dict(w.folders) if w is not None else {}
            folders[link_id] = wanted
            if w is not None:
                w.stop()
            w = self.by_release[key] = Worker(argv, folders, pages_of(srv, version, entry))
            return w

    def forget_release(self, entry: str) -> None:
        """An entry's worker stopped: the entry replaced or removed (S11.10.2)."""
        with self.lock:
            w = self.by_release.pop(entry, None)
        if w is not None:
            w.stop()

    def forget(self, link_id: str) -> None:
        """A copy whose folders go (a reset, the link's end, a start over): the worker that
        reaches them stopped, to start again without them when next needed."""
        with self.lock:
            gone = [(v, w) for v, w in self.by_release.items() if link_id in w.folders]
            for v, _ in gone:
                del self.by_release[v]
        for _, w in gone:
            w.stop()

    def closed(self, link_id: str) -> None:
        """A copy locked (S11.9.4.2): its worker closes it and overwrites its key, and stops
        once none of its copies is open."""
        with self.lock:
            workers = list(self.by_release.items())
        for version, w in workers:
            if link_id not in w.opened:
                continue
            w.job("close", link=link_id)
            w.opened.discard(link_id)
            if not w.opened:
                w.stop()
                with self.lock:
                    if self.by_release.get(version) is w:
                        del self.by_release[version]

    def stop_all(self) -> None:
        with self.lock:
            workers, self.by_release = list(self.by_release.values()), {}
        for w in workers:
            w.stop()


def workers(srv) -> Workers:
    """This server's workers, kept on it, made with the first, and told of each copy's
    release."""
    got = getattr(srv, "link_workers", None)
    if got is None:
        got = srv.link_workers = Workers()
        released = getattr(srv.copies, "released", None)
        if released is not None:
            released.append(got.closed)
    return got


class WindowError(Exception):
    """Why the linked window can't be drawn, or what its worker refused, in this server's own
    codes: the routes answer them, so the OpenAPI document lists them (S13.8.3). A worker's own
    code is one of these or `window-answer-unread`, never passed on as it came (`own_code`).
    Its words are the table's, by their own code and values (`said`, S17.3.11)."""

    CODES = (
        "cant-show",
        "copy-later",
        "copy-locked",
        "file-type",
        "file-unreadable",
        "not-arrived",
        "resource-not-found",
        "not-shared",
        "page-version-stale",
        "window-answer-unread",
    )

    def __init__(self, status: int, code: str, said: Said) -> None:
        super().__init__(said.plain())
        self.status, self.code, self.said = status, code, said

    @property
    def message(self) -> str:
        return self.said.plain()


def opened(srv, link) -> Worker:
    """The worker of the copy's release, with the copy open in it: started, and handed the
    copy's database key, if it hasn't it open yet, which migrates the copy forward with that
    release's own revisions (S11.9.11). Raises WindowError when it can't be: the release can't
    run here yet (S11.10.4), the copy is locked, or its worker couldn't open it."""
    r = release(srv, link)
    if not r.ready:
        raise WindowError(409, "cant-show", r.missing(getattr(link, "peerName", None)))  # type: ignore[arg-type]
    o = srv.copies.get(link.id, for_person=False)
    if o is None or o.db_key is None:
        raise WindowError(423, "copy-locked", Said("copy-locked"))
    w = workers(srv).get(srv, r.version or srv.version, link.id, r.entry)
    if w is None:
        raise WindowError(
            409,
            "cant-show",
            Release(r.version, DOWNLOADING).missing(getattr(link, "peerName", None)),  # type: ignore[arg-type]
        )
    if link.id not in w.opened:
        from .copy import private_raw

        try:
            key = o.db_key.text()
            private = private_raw(bytes(o.key)).hex()
        except Exception:
            raise WindowError(423, "copy-locked", Said("copy-locked")) from None
        out = w.job("open", link=link.id, key=key, private=private, way=way_of(srv, link))
        if out.get("error") == "later":
            # Written by a later release than its source now runs: its worker's folder starts
            # over, and everything is asked for (S11.9.11), at the link's next exchange, as no
            # read of the window writes (`started_over`).
            LATER.add(link.id)
            raise WindowError(409, "copy-later", Said("window-copy-too-new"))
        if "error" in out:
            # The worker's words, of its own release: one value said as it came.
            error = str(out["error"])
            raise WindowError(
                503, "window-answer-unread", Said("window-copy-unopened", {"error": error})
            )
        w.opened.add(link.id)
    if r.entry is not None:
        # The entry drew a copy: its unused alert may come once it draws none (S11.7.5).
        catalog.drew(srv, r.entry)
    return w


def own_code(code) -> str:
    """A worker's refusal code as this server's own: one this server declares, else
    `window-answer-unread`, so a release never decides this server's codes."""
    return code if isinstance(code, str) and code in WindowError.CODES else "window-answer-unread"


def way_of(srv, link) -> str:
    """The direction the peer's changes and files are sealed for, which their sealing names:
    from the peer to this server (link-protocol.md §4.4)."""
    from .keys import direction, fingerprint, own_public, unb64

    return direction(fingerprint(unb64(link.peerKey)), own_public(srv)[1])


class Later:
    """The copies their workers refused as written by a later release, waiting to start over
    at their link's next exchange."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._links: set[str] = set()

    def add(self, link_id: str) -> None:
        with self._lock:
            self._links.add(link_id)

    def take(self, link_id: str) -> bool:
        with self._lock:
            if link_id not in self._links:
                return False
            self._links.discard(link_id)
            return True


LATER = Later()


def started_over(srv, link_id: str) -> bool:
    """A copy its worker refused as a later release's started over, at its link's exchange
    (S11.9.11); whether it was."""
    if not LATER.take(link_id):
        return False
    start_over(srv, link_id)
    return True


def start_over(srv, link_id: str) -> None:
    """The copy's worker folder deleted whole, and the changes waiting with it, and everything
    asked for at the next exchange (S11.9.8, S11.10.1): a reset copy, a link ended, or a copy
    its worker refuses as written by a later release."""
    from ..store.entities.links import Link
    from .copy import start_over as made_again

    workers(srv).forget(link_id)
    made_again(srv.config.data_dir, link_id)
    with srv.db.tx(unscoped="links.workers: start over") as s:
        row = s.get(Link, link_id)
        if row is not None:
            row.needsFull, row.inboxAsOf = True, None


# The answer headers a worker may set, which this server passes on; any other is dropped.
PASSED = frozenset({"content-type", "cache-control", "content-disposition"})
# The files a window may show in the page: images and PDF. Any other is a download.
INLINE = frozenset({"image/png", "image/jpeg", "image/webp", "image/gif", "application/pdf"})
_FILE_NAME = re.compile(r"filename\*=UTF-8''[A-Za-z0-9%!#$&+.^_`|~-]{1,1000}")


def guarded(headers: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """An answer's headers as this server passes them on (S12.10.3, S13.7.7): only those it
    allows, `nosniff` on all, and on a file (anything but JSON) a sandbox for its page, shown
    in the page only when it is an image or a PDF, any other a download under its own name."""
    out = [(k, v) for k, v in headers if k.lower() in PASSED - {"content-disposition"}]
    out.append(("X-Content-Type-Options", "nosniff"))
    kind = next((v for k, v in headers if k.lower() == "content-type"), "")
    media = kind.split(";")[0].strip().lower()
    if media == "application/json":
        return out
    told = next((v for k, v in headers if k.lower() == "content-disposition"), "")
    name = _FILE_NAME.search(told)
    how = "inline" if media in INLINE else "attachment"
    out.append(("Content-Disposition", how + (f"; {name.group(0)}" if name else "")))
    out.append(("Content-Security-Policy", "sandbox"))
    return out


def forward(
    srv,
    link,
    viewer: str,
    method: str,
    path: str,
    query: str,
    body: bytes = b"",
    accept: str = "application/json",
    page: tuple[tuple[str, str], ...] = (),
    items: list[str] | None = None,
):
    """A read of the linked window, reverse-proxied to the worker of the copy's release:
    returns its status, the headers it set that this server passes, and its body, a piece at a
    time as the worker gives them. The caller has checked the person and the unlock. A request
    for its page names, in `page`, where its files are and its import map's nonce (`mk-base`,
    `mk-nonce`), which this server's policy for the page allows."""
    import base64

    w = opened(srv, link)
    out = w.job(
        "http",
        method=method,
        path=path,
        query=query,
        headers=[
            ["mk-viewer", viewer],
            ["accept", accept],
            *([k, v] for k, v in page),
            # The items this server names the person for, which bound what the copy shows
            # them (S11.9.7).
            *([["mk-items", json.dumps(sorted(items))]] if items is not None else []),
        ],
        body=base64.b64encode(body).decode(),
    )
    if "error" in out:
        error = str(out["error"])
        raise WindowError(503, "window-answer-unread", Said("window-undrawn", {"error": error}))
    with contextlib.suppress(ValueError, TypeError):
        status = int(out.get("status"))
        headers = [
            (str(k), str(v)) for k, v in out.get("headers") or [] if str(k).lower() in PASSED
        ]
        first = base64.b64decode(out.get("body") or "")
        return status, headers, _pieces(w, first, out.get("more"))
    raise WindowError(503, "window-answer-unread", Said("window-answer-unread"))


def _pieces(w: Worker, first: bytes, more):
    """An answer's body as the worker gives it: its first piece, then each after it, asked for
    in turn; one given up part-way (the browser gone) is cancelled in the worker. A worker
    that fails part-way cuts the answer off."""
    import base64

    yield first
    try:
        while more is not None:
            out = w.job("next", stream=more)
            if "error" in out:
                raise OSError(f"the worker stopped part-way: {out['error']}")
            more = out.get("more")
            yield base64.b64decode(out.get("body") or "")
    finally:
        if more is not None:
            w.job("cancel", stream=more)


def body_of(pieces) -> bytes:
    """An answer's whole body, for one this server reads (a list it pages)."""
    return b"".join(pieces)


def downloads_allowed(s) -> bool:
    """Whether downloads are on and a live link may need one: Courier then reaches GitHub for
    its copies' releases (S11.10.2.1, S19.9). This server reaches none of GitHub's hosts itself
    (S13.5)."""
    from sqlalchemy import false, func, select

    from ..store.entities.links import Link

    if not downloads_on(s):
        return False
    live = s.scalar(
        select(func.count())
        .select_from(Link)
        .where(Link.deleted == false(), Link.state.in_(("active", "paused")))
    )
    return bool(live)


# GitHub's hosts, as Courier reaches them for a release (S19.7.4), for Settings › Courier's list.
GITHUB_HOSTS = (
    "api.github.com",
    "github.com",
    "release-assets.githubusercontent.com",
    "objects.githubusercontent.com",
)


def courier_hosts(s, srv) -> list:
    """Settings › Courier's hosts for releases (S19.9): GitHub's, while any link allows
    downloads, each with the release job's last call and outcome as Courier said them."""
    from ..courier import manage
    from ..ui.courier import CourierHost

    if not downloads_allowed(s):
        return []
    row = manage.paired(s)
    last = json.loads(row.jobs or "{}").get("release", {}) if row is not None else {}
    return [
        CourierHost(
            host=h,
            what="Linked servers' releases",
            section="links",
            lastAt=last.get("at"),
            outcome=last.get("outcome"),
        )
        for h in GITHUB_HOSTS
    ]

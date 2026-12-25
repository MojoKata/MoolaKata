"""Linked copies' workers, as this server runs them (requirements S11.10): which release draws
each link's copy, whether it can run here, the workers themselves, the changes they apply and
the linked window reverse-proxied to them.

1. **Its release** is the source's, as its exchanges name it (`Link.peerVersion`). This
   server's own release needs nothing fetched: its worker runs this server's own code. Any
   other runs from its bundle (`releases.catalog`), once the admin has allowed downloads for
   the link (S11.10.2), however old, if it was published. One published more than 12 months
   ago is still drawn, with a notice asking its source to update (S11.10.5).
2. **Taking data**: a copy takes everything its pulls bring into its inbox, whether or not it
   is unlocked or a worker can run its release yet (S11.9.5, S11.10.4); the inbox is applied
   once both hold (`changes.apply`). Only an inbox at its cap takes no data: its exchanges
   send `registryOnly`, so only what is shared and removed arrives (S11.4, link-protocol.md
   §4.4.6), and the first exchange after its inbox is applied carries on from the last change
   it took. `blocked` is what the exchange asks, and the sync state says what is needed:
   *waiting for an unlock*, or *inbox full:* and what's missing (S11.9.5.4, S12.10.6).
3. **A worker** serves every link whose source runs its release, sandboxed (`worker.py`); it
   starts when one of those copies is viewed or has changes to apply while unlocked, is handed
   the copy's database key then, and stops once none of its copies is open (S11.10.1). The
   copy's database is its alone: this server reads none of its tables.
4. **The window** (S12.10): its reads go to the worker as they came, path and query unchanged,
   with the person viewing named in `MK-Viewer`, after this server has checked that the
   copy's shares name them and the copy is unlocked. So do its page and its files, from the
   release's own pages (`pages_of`), for a source on another release than this server's."""

import contextlib
import datetime as dt
import json
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from .. import clock, exactjson
from ..receipts.reading import Worker as _Pipe
from ..releases import catalog, published_kind, this_arch
from .changes import MAX_BYTES, MAX_CHANGES, waiting
from .copy import database

# How long a window's read may take in the worker, in seconds.
READ_LIMIT = 60
START_LIMIT = 120
# How long a batch of an apply may take in the worker, in seconds: a tuning value no
# requirement names, well past the time a batch of APPLY_BATCH bytes takes.
APPLY_LIMIT = 600  # pragma: no mutate
# The most of the changes' JSON one batch of an apply carries, well under the worker's frame.
APPLY_BATCH = 16 * 1024 * 1024  # pragma: no mutate
# What Worker.job answers when its process couldn't start: the release can't run here now.
NOT_STARTED = "the worker couldn't start"

# The states of a copy's release, as Settings and the window say them (S11.7.3, S12.10.6).
READY = "ready"
NO_CONSENT = "no-consent"
DOWNLOADING = "downloading"
UNPUBLISHED = "unpublished"
FAILED = "failed"


@dataclass(frozen=True)
class Release:
    """The release a copy is drawn by, and whether it runs here."""

    version: str | None
    state: str
    why: str | None = None  # for a failed fetch, its reason
    published: dt.datetime | None = None  # GitHub's date for it, when this server knows it

    @property
    def ready(self) -> bool:
        return self.state == READY

    def missing(self) -> str | None:
        """What the window says is missing (S12.10.6), after *… runs MoolaKata 1.6, which this
        server can't show yet: *; None when it is ready."""
        return {
            READY: None,
            NO_CONSENT: "allow downloads in Settings › Linked Servers",
            DOWNLOADING: "downloading it",
            UNPUBLISHED: "it isn't a published release",
            FAILED: f"it couldn't be fetched: {self.why}" if self.why else "it couldn't be fetched",
        }[self.state]

    def notice(self, peer_name: str | None) -> str | None:
        """A source on a release published more than 12 months ago, counted back from today:
        still drawn, its window and Settings asking it to update (S11.10.5); None otherwise."""
        if self.published is None or not catalog.too_old(self.published, clock.today()):
            return None
        when = self.published.strftime("%B %Y")
        return f"{peer_name or 'It'} runs MoolaKata {self.version} from {when}: ask them to update"


def release_of(srv, link, version: str | None = None) -> Release:
    """The release drawing this link's copy (`version`, else the one its source last named),
    and whether a worker can run it (S11.10.4)."""
    version = version or link.peerVersion
    if not version or version == srv.version:
        # This server's own: its own code draws it, with nothing to fetch.
        return Release(version, READY)
    data_dir = srv.config.data_dir
    if not published_kind(version) or this_arch() is None:
        return Release(version, UNPUBLISHED)
    if catalog.installed(data_dir, version):
        # GitHub's date as last asked, else the one it was installed with.
        at = catalog.known_date(data_dir, version)[0] or _when(
            (_installed(data_dir, version) or {}).get("publishedAt")
        )
        return Release(version, READY, published=at)
    at, asked = catalog.known_date(data_dir, version)
    if asked and at is None:
        return Release(version, UNPUBLISHED)
    if link.downloadsAllowedAt is None:
        return Release(version, NO_CONSENT, published=at)
    state = catalog.fetches(data_dir)
    if version in state.failed:
        return Release(version, FAILED, state.failed[version], published=at)
    # Allowed and not yet here: on its way, fetched at once (S11.10.3).
    return Release(version, DOWNLOADING, published=at)


release = release_of


def _when(text):
    try:
        return dt.datetime.fromisoformat(text)
    except TypeError, ValueError:
        return None


def _installed(data_dir: Path, version: str) -> dict | None:
    try:
        return json.loads(
            (catalog.folder(data_dir, version, this_arch()) / "installed.json").read_text()
        )
    except OSError, ValueError, TypeError:
        return None


def at_cap(data_dir: Path, link_id: str) -> bool:
    """A copy's inbox at its cap: 1,000 changes or 500 MB (S11.9.5.4)."""
    have = waiting(data_dir, link_id)
    if len(have) >= MAX_CHANGES:
        return True
    return sum(p.stat().st_size for p in have) >= MAX_BYTES


def blocked(srv, link) -> str | None:
    """Why this link's copy takes no data now, as its sync state says it, or None when it does:
    its exchanges then send `registryOnly` (link-protocol.md §4.3.2). Only an inbox at its cap
    does (S11.9.5.4), until it is applied, which needs the copy unlocked and a worker for its
    release (S11.10.4): what's missing for the release is named first, as an unlock alone
    doesn't apply it; an unlocked copy whose ready release still left it full has a worker
    that couldn't apply it. A link with no copy yet is never blocked: a pull without a copy key
    keeps the registry alone anyway (§4.4.4)."""
    if not link.copyPublicKey or not at_cap(srv.config.data_dir, link.id):
        return None
    r = release_of(srv, link)
    if not r.ready:
        return f"inbox full: {r.missing()}"
    if srv.copies.get(link.id, for_person=False) is None:
        return "waiting for an unlock"
    return "inbox full: its worker couldn't apply it"


def ahead(srv, link) -> bool:
    """Fetch the link's release now if it isn't here and may be fetched, so its worker is
    ready before the first change in its schema is applied (S11.10.3); once it is, what waits
    in the copy's inbox is applied (S11.10.4)."""
    version = link.peerVersion
    if (
        not version
        or version == srv.version
        or link.downloadsAllowedAt is None
        or link.state not in ("active", "paused")
        or not published_kind(version)
        or this_arch() is None
    ):
        return False
    link_id = link.id

    def done() -> None:
        from .changes import apply_waiting

        apply_waiting(srv, link_id)

    return catalog.fetch_soon(srv, version, done)


def command(srv, version: str | None) -> list[str] | None:
    """How a worker for `version` is started: this server's own code for its own release; an
    installed release's own packages alone on its path otherwise; None when it isn't here."""
    if not version or version == srv.version:
        return [sys.executable, "-I", "-m", "moolakata.links.worker"]
    site = catalog.folder(srv.config.data_dir, version, this_arch() or "") / "site"
    if not catalog.installed(srv.config.data_dir, version):
        return None
    # -S: not this server's packages, only the release's own; the path is ours, not input's.
    boot = (
        "import sys, runpy; sys.path.insert(0, sys.argv[1]); "
        "runpy.run_module('moolakata.links.worker', run_name='__main__', alter_sys=True)"
    )
    return [sys.executable, "-I", "-S", "-c", boot, str(site)]


def pages_of(srv, version: str | None) -> dict:
    """Where a worker for `version` finds its release's pages, and that release: this server's
    own for its own release, the bundle's `ui/` for an installed one (S11.10.1)."""
    from .. import paths

    if not version or version == srv.version:
        return {"ui": str(paths.UI), "version": srv.version}
    ui = catalog.folder(srv.config.data_dir, version, this_arch() or "") / "ui"
    return {"ui": str(ui), "version": version}


class Worker(_Pipe):
    """One release's worker: its process and the copies it has open."""

    def __init__(
        self, argv: list[str], folders: dict[str, Path], pages: dict | None = None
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
        first = json.dumps(
            {"folders": {k: str(v) for k, v in self.folders.items()}, "pages": self.pages}
        ).encode()
        deadline = time.monotonic() + START_LIMIT
        self._send(len(first).to_bytes(4, "big") + first, deadline)
        hello = self._recv(deadline)
        if not isinstance(hello, dict) or hello.get("ready") is not True:
            raise OSError("the worker didn't start")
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
                self.stop()
                return {"error": "the worker stopped"}
            if not isinstance(out, dict) or out.get("id") != self._n:
                self.stop()
                return {"error": "the worker answered out of turn"}
            return out

    def stop(self) -> None:
        super().stop()
        self.opened = set()


class Workers:
    """The workers this server runs, one for each release its copies' sources run."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.by_release: dict[str, Worker] = {}

    def get(self, srv, version: str, link_id: str) -> Worker | None:
        """The worker for `version`, made able to reach this link's copy: started again with
        its copies' database folders, and no more of them (S11.10.1), when the link is new to
        it, as its sandbox's folders are fixed at start."""
        with self.lock:
            w = self.by_release.get(version)
            if w is not None and link_id in w.folders:
                return w
            argv = command(srv, version)
            if argv is None:
                return None
            folders = dict(w.folders) if w is not None else {}
            folders[link_id] = database(srv.config.data_dir, link_id)
            if w is not None:
                w.stop()
            w = self.by_release[version] = Worker(argv, folders, pages_of(srv, version))
            return w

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
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def opened(srv, link) -> Worker:
    """The worker of the copy's release, with the copy open in it: started, and handed the
    copy's database key, if it hasn't it open yet, which migrates the copy forward with that
    release's own revisions (S11.9.11). Raises WindowError when it can't be: the release can't
    run here yet (S11.10.4), the copy is locked, or its worker couldn't open it."""
    r = release(srv, link)
    if not r.ready:
        raise WindowError(409, "cant-show", r.missing() or "")
    o = srv.copies.get(link.id, for_person=False)
    if o is None or o.db_key is None:
        raise WindowError(423, "copy-locked", "This household's copy is locked.")
    w = workers(srv).get(srv, r.version or srv.version, link.id)
    if w is None:
        raise WindowError(409, "cant-show", Release(r.version, DOWNLOADING).missing())
    if link.id not in w.opened:
        try:
            key = o.db_key.text()
        except Exception:
            raise WindowError(423, "copy-locked", "This household's copy is locked.") from None
        out = w.job("open", link=link.id, key=key)
        if out.get("error") == "later":
            # Written by a later release than its source now runs: it is pulled again whole.
            raise WindowError(409, "copy-later", "The copy is from a later release: pulled again.")
        if "error" in out:
            raise WindowError(503, "worker", f"Its copy couldn't be opened: {out['error']}")
        w.opened.add(link.id)
    return w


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
):
    """A read of the linked window, reverse-proxied to the worker of the copy's release:
    returns its status, headers and body. The caller has checked the person and the unlock.
    A request for its page names, in `page`, where its files are and its import map's nonce
    (`mk-base`, `mk-nonce`), which this server's policy for the page allows."""
    import base64

    w = opened(srv, link)
    out = w.job(
        "http",
        method=method,
        path=path,
        query=query,
        headers=[["mk-viewer", viewer], ["accept", accept], *([k, v] for k, v in page)],
        body=base64.b64encode(body).decode(),
    )
    if "error" in out:
        raise WindowError(503, "worker", f"Its window couldn't be drawn: {out['error']}")
    with contextlib.suppress(ValueError, TypeError):
        status = int(out.get("status"))
        headers = [
            (str(k), str(v))
            for k, v in out.get("headers") or []
            if str(k).lower() in ("content-type", "cache-control")
        ]
        return status, headers, base64.b64decode(out.get("body") or "")
    raise WindowError(503, "worker", "Its window answered in no shape this server reads.")


def hosts(s) -> list[str]:
    """GitHub's hosts, for fetching releases, while a live link has downloads allowed: the one
    call out this server makes for its copies (S11.10.2, S13.5)."""
    from sqlalchemy import false, func, select

    from ..store.entities.links import Link

    allowed = s.scalar(
        select(func.count())
        .select_from(Link)
        .where(
            Link.downloadsAllowedAt.is_not(None),
            Link.deleted == false(),
            Link.state.in_(("active", "paused")),
        )
    )
    return list(catalog.HOSTS) if allowed else []

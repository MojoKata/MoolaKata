"""Linked copies as people and admins use them (requirements S11.9): making the access key,
unlocking, locking and resetting a copy, with each recorded in Activity (S11.8)."""

import contextlib
import json
import logging

from sqlalchemy import false, select

from .. import activity, clock, ids, settings
from ..checkpoints import checkpoint
from ..store.entities.links import Link, LinkedItem
from ..store.sortings import ordered
from .copy import CopyError, folder

log = logging.getLogger("moolakata.links")


def named(s, link_id: str, user_id: str) -> bool:
    """Whether any item this link brought in names this user (S11.9.3.2)."""
    for row in s.scalars(
        ordered(
            select(LinkedItem.viewers).where(LinkedItem.linkId == link_id),
            "default",
            model=LinkedItem,
        )
    ):
        if user_id in json.loads(row):
            return True
    return False


def _link(s, link_id: str) -> Link:
    link = s.get(Link, link_id)
    if link is None or link.deleted:
        raise CopyError("not-found", "No such link.")
    return link


def make_key(srv, link_id: str, by: str) -> list[str]:
    """Create the access key (S11.9.2.1): the copy made, its words shown once."""
    with srv.db.read(unscoped="links.copies: make key") as s:
        link = _link(s, link_id)
        if link.state not in ("active", "paused"):
            raise CopyError(
                "link-not-active", "Only an active or paused link's copy has an access key."
            )
        if link.copyPublicKey:
            raise CopyError(
                "key-exists", "This copy has its access key. Reset copy makes a new one."
            )
    public, words, name = srv.copies.create(srv.config.data_dir, link_id)
    with srv.db.tx(unscoped="links.copies: make key") as s:
        link = _link(s, link_id)
        link.copyPublicKey, link.copyKeyAt, link.copyKeyById = public, clock.now(), by
        link.copyFolder = name
        # The next pull takes everything: the one the words' saving starts (S11.9.2.1).
        link.needsFull = True
        activity.record(s, "link.copy-key-made", actor=by, **activity.about_link(link_id))
    return words


def unlock(srv, link_id: str, user_id: str, words: str) -> None:
    with srv.db.read(unscoped="links.copies: unlock") as s:
        link = _link(s, link_id)
        if not named(s, link_id, user_id):
            raise CopyError("not-named", "This household has not shared anything with you.")
        if not link.copyPublicKey:
            raise CopyError("no-key", "An admin has not created this copy's access key yet.")
        public = link.copyPublicKey
    from .changes import ChangeError, apply

    # Busy from before the copy opens until what waited is applied (S11.9.5.3).
    with file_store(srv, link_id).busy():
        try:
            srv.copies.unlock(srv.config.data_dir, link_id, public, words, user_id, clock.now())
        except CopyError:
            with srv.db.tx(unscoped="links.copies: unlock") as s:
                activity.record(
                    s, "link.copy-unlock-failed", actor=user_id, **activity.about_link(link_id)
                )
            raise
        with srv.db.tx(unscoped="links.copies: unlock") as s:
            activity.record(s, "link.copy-unlocked", actor=user_id, **activity.about_link(link_id))
        checkpoint("unlock.opened")
        # What arrived while it was locked is applied now; a change that fails is reported
        # on the link and the copy stays as it was.
        with contextlib.suppress(ChangeError):
            apply(srv, link_id)


def lock(srv, link_id: str, user_id: str, admin: bool) -> None:
    with srv.db.read(unscoped="links.copies: lock") as s:
        _link(s, link_id)
        if not admin and not named(s, link_id, user_id):
            raise CopyError("not-named", "This household has not shared anything with you.")
    if srv.copies.release(link_id):
        with srv.db.tx(unscoped="links.copies: lock") as s:
            activity.record(
                s,
                "link.copy-locked",
                actor=user_id,
                **activity.about_link(link_id),
                detail={"why": "Lock now"},
            )


def reset(srv, link_id: str, by: str) -> None:
    """Reset copy (S11.9.8): the folder deleted and the key forgotten; a new access key is made
    next, and everything is pulled again from the source once its words are saved."""
    from sqlalchemy import delete

    from ..store.entities.links import LinkFile
    from .workers import workers

    # Its worker's folder goes with the rest: the worker that reached it stops (S11.10.1).
    workers(srv).forget(link_id)
    srv.copies.reset(srv.config.data_dir, link_id)
    with srv.db.tx(unscoped="links.copies: reset") as s:
        # Its files went with its folder: none is kept, nor asked for again.
        s.execute(delete(LinkFile).where(LinkFile.linkId == link_id))
        link = _link(s, link_id)
        link.copyPublicKey = link.copyKeyAt = link.copyKeyById = None
        link.needsFull = True
        # A refusal the copy made of its source goes with it, and its worker's stops.
        if link.refusedRelease is not None:
            link.refusal = None
        link.refusedRelease, link.refusedStuck, link.refusedTold = None, False, False
        link.applyDying, link.applyDeaths = None, 0
        activity.record(s, "link.copy-reset", actor=by, **activity.about_link(link_id))


def record_restart(s) -> None:
    """A restart locks every linked copy, its keys being held only in memory (S11.9.4): one
    release recorded for each copy with an access key, at the unlock after it (S11.8)."""
    keyed = s.scalars(
        ordered(
            select(Link.id).where(
                Link.deleted == false(),
                Link.state.in_(("active", "paused")),
                Link.copyPublicKey.is_not(None),
            ),
            "default",
            model=Link,
        )
    )
    for link_id in keyed:
        activity.record(
            s,
            "link.copy-locked",
            actor=ids.SYSTEM,
            **activity.about_link(link_id),
            detail={"why": "restart"},
        )


def incoming_store(srv, link_id: str):
    """The store of the files a peer delivers ahead of their change, in this server's own
    folder: a delivery holds it busy until the file is named for the change to come."""
    from .copy import server_folder

    return srv.files.of(server_folder(srv.config.data_dir, link_id, "incoming"))


def file_store(srv, link_id: str):
    """The store of the copy's staged files, in its hand-off (filestore.py): a pull, and an
    unlock's apply, hold it busy, so its sweep never takes a file a change being taken names."""
    from .copy import handoff

    return srv.files.of(handoff(srv.config.data_dir, link_id, "files"))


def orphans(srv, link_id: str) -> int:
    """The copy's staged files no record names (`LinkFile`), the files a peer delivered that no
    change came for, and the temporary files a fetch left behind, by the one sweep rule every
    folder of files has (S11.9.6.6): never while a pull or an apply is under way, never one a
    delivered file waits in, and only once older than the grace. Returns how many went."""
    from sqlalchemy import select

    from ..store.entities.links import LinkFile
    from .copy import server_folder
    from .routes import DELIVERED
    from .sealed import staged_name

    def named() -> set[str]:
        # Each file a record names, by the name its id gives (S11.9.1).
        with srv.db.read(unscoped="links.copies: named") as s:
            ids = s.scalars(
                ordered(
                    select(LinkFile.fileId).where(LinkFile.linkId == link_id),
                    "default",
                    model=LinkFile,
                )
            )
            return {staged_name(fid) for fid in ids}

    data_dir = srv.config.data_dir
    gone = len(file_store(srv, link_id).sweep(named, (".mkr", ".tmp")))
    incoming = incoming_store(srv, link_id)
    gone += len(incoming.sweep(lambda: set(DELIVERED.names(link_id)), (".mkr", ".tmp")))
    fetching = srv.files.of(server_folder(data_dir, link_id, "fetching"))
    return gone + len(fetching.sweep(set, (".tmp",)))


# The folders a link's sealed files pass through, by the one sweep rule of every documents
# folder (filestore.py): `links-in/`, a document the peer delivers, as it streams in, and
# `links-out/`, one of this server's sealed to the peer before it is sent. A file a stopped
# server left half written, or never sent, is swept once half an hour old (S11.9.6.6).
PASSING = {"links-in": (".tmp",), "links-out": (".mkr", ".tmp")}


def passing(srv) -> int:
    """Sweep the folders sealed files pass through; how many went."""
    return sum(
        len(srv.files.of(srv.config.data_dir / name).sweep(set, suffixes))
        for name, suffixes in PASSING.items()
    )


def sweep(srv) -> list[str]:
    with srv.db.read(unscoped="links.copies: sweep") as s:
        minutes = settings.get(s, "linkReleaseMinutes")
    try:
        passing(srv)
    except Exception:  # a sweep never stops the locking that follows
        log.exception("sweeping the links' passing files failed")
    for link_id in _keyed(srv):
        try:
            orphans(srv, link_id)
        except Exception:  # a sweep never stops the locking that follows
            log.exception("sweeping a linked copy's files failed")
    locked = srv.copies.sweep(minutes)
    if locked:
        with srv.db.tx(unscoped="links.copies: sweep") as s:
            for link_id in locked:
                activity.record(
                    s,
                    "link.copy-locked",
                    actor=ids.SYSTEM,
                    **activity.about_link(link_id),
                    detail={"why": "unused"},
                )
    return locked


def _bytes(f) -> int:
    """A file's size; none once it is gone: SQLite removes the copy's write-ahead log at a
    checkpoint, between the folder's listing and the file's reading (#917)."""
    try:
        return f.stat().st_size if f.is_file() else 0
    except FileNotFoundError:
        return 0


def size(srv, link_id: str) -> tuple[int, int, int]:
    """The copy's size on disk, its number of files staged, and the size of its worker's own
    folder, which this server measures but never reads (S11.7.3)."""
    from .copy import handoff, worker_folder

    path = folder(srv.config.data_dir, link_id)
    if not path.exists():
        return 0, 0, 0
    total = sum(_bytes(f) for f in path.rglob("*"))
    staged = handoff(srv.config.data_dir, link_id, "files")
    files = sum(1 for _ in staged.glob("*.mkr")) if staged.exists() else 0
    return total, files, worker_bytes(worker_folder(srv.config.data_dir, link_id))


def worker_bytes(path) -> int:
    """A worker's folder's size: every file in it, however it lays them out."""
    return sum(_bytes(f) for f in path.rglob("*")) if path.exists() else 0


def _keyed(srv) -> list[str]:
    """The links whose copies have an access key, whose folders the sweep goes through."""
    with srv.db.read(unscoped="links.copies: keyed") as s:
        return list(
            s.scalars(
                ordered(
                    select(Link.id).where(Link.deleted == false(), Link.copyPublicKey.is_not(None)),
                    "default",
                    model=Link,
                )
            )
        )

"""What this server takes from a linked server (requirements S11.3, S11.4, S11.9): a signed
change, checked, its registry kept in the main database (each item's kind, owner, when it was
shared and the people here it names, never its name or figures, and each file to fetch by its
id, name, sealed length and sealed SHA-256), and the change itself staged in the copy's inbox
as it came, sealed, for the copy's worker to open. The files a change names are fetched by id,
kept sealed as they came, each checked against the sealed length and hash its registry names,
and moved in whole into the hand-off for the worker; this server never opens one."""

import datetime as dt
import hashlib
import json
import os

from sqlalchemy import delete, select

from .. import activity, clock, exactjson, ids
from ..checkpoints import checkpoint
from ..people import one_line
from ..store.entities.links import Link, LinkedItem, LinkFile
from ..store.entities.users import User
from ..store.sortings import ordered
from . import changes
from .keys import unb64


def _row(s, link_id: str, file_id: str):
    """This server's record of one of the copy's files (`LinkFile`), if it has one."""
    return s.scalars(
        select(LinkFile).where(LinkFile.linkId == link_id, LinkFile.fileId == file_id)
    ).first()


def _texts(v) -> bool:
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def removals_only(change) -> bool:
    """Whether a change is a paused link's (link-protocol.md §4.3.6): its removals and
    narrowings alone (each an item still shared, and the people taken off it), and the files of
    the items removed, with no item, data, file to fetch or sealed part."""
    return (
        isinstance(change, dict)
        and set(change) <= changes.PAUSED
        and _texts(change.get("removed"))
        and _texts(change.get("filesRemoved", []))
        and isinstance(change.get("narrowed", []), list)
        and all(
            isinstance(n, dict)
            and set(n) == {"id", "viewers"}
            and isinstance(n["id"], str)
            and _texts(n["viewers"])
            for n in change.get("narrowed", [])
        )
    )


def take(
    srv,
    link_id: str,
    change: dict,
    delivered: dict[str, str] | None = None,
    registry_only: bool = False,
    continuing: bool = False,
) -> set[str]:
    """Take a change, or a part of one, from the peer (link-protocol.md §4.4.4). A change must
    start from this side's `have` (or replace everything), else the next exchange asks for
    everything; a part asked for with `next` (`continuing`) must be of the change under way,
    else that change is given up and read again from the same `have`. Its `cursor` is kept
    until the last part comes, so a restart carries on from it, and only the last part moves
    the `have` to the change's `upTo`.
    `delivered`: the files the peer sent with it (their ids and the names they were kept
    under); any other it names is fetched. A file that can't be fetched, or comes damaged,
    never holds the change back: it is fetched again at each exchange. Returns the files that
    weren't fetched. `registry_only`: the link is paused on either side, and the change is
    taken only when it holds removals alone (S11.4).
    A change is staged only when the copy can follow it: not while everything is asked for
    and it isn't everything, and not while the copy refuses its source (`changes.refuse`),
    when one that comes after the source was told asks for everything once more."""
    with srv.db.read(unscoped="links.receive: take") as s:
        link = s.get(Link, link_id)
        peer, got, under_way = unb64(link.peerKey), link.gotUpTo, under_way_of(link)
        asked, stuck, told = link.needsFull, link.refusedStuck, link.refusedTold
    changes.verify(peer, change)
    changes.required(change)
    if registry_only:
        _take_removals(srv, link_id, change)
        return set()
    up_to, since = change["upTo"], change.get("from")
    full = bool(change.get("full"))
    if continuing and not (
        under_way is not None and (under_way.get("upTo"), under_way.get("from")) == (up_to, since)
    ):
        with srv.db.tx(unscoped="links.receive: take") as s:
            _given_up(s.get(Link, link_id))
        return set()
    if not continuing and not full and not (got and since == got):
        with srv.db.tx(unscoped="links.receive: take") as s:
            row = s.get(Link, link_id)
            row.needsFull = True
            _given_up(row)
        return set()
    # Of a change sent whole: its first part says so, and its cursor carries it.
    everything = full or bool(continuing and under_way and under_way.get("full"))
    stage = not stuck and not (asked and not full)
    failed: dict[str, str] = {}
    if stage:
        failed = _files_of(srv, link_id, change, delivered or {})
    _files_removed(srv, link_id, change.get("filesRemoved") or [])
    with srv.db.tx(unscoped="links.receive: take") as s:
        link = s.get(Link, link_id)
        now = clock.now()
        if stuck and told:
            # A change after the source took the copy's refusal: everything asked for once
            # more, and refused again the same way if that fails too (S11.9.5.3).
            link.needsFull, link.refusedStuck = True, False
        local = set(s.scalars(select(User.id).where(User.linkId.is_(None))))
        if full:
            s.execute(delete(LinkedItem).where(LinkedItem.linkId == link_id))
        for rid in change.get("removed") or []:
            s.execute(
                delete(LinkedItem).where(LinkedItem.linkId == link_id, LinkedItem.remoteId == rid)
            )
        for it in change.get("items") or []:
            s.execute(
                delete(LinkedItem).where(
                    LinkedItem.linkId == link_id, LinkedItem.remoteId == it["id"]
                )
            )
            try:
                shared = dt.datetime.fromisoformat(it.get("sharedAt") or "")
            except ValueError:
                shared = now
            s.add(
                LinkedItem(
                    id=ids.new_id("LItem"),
                    linkId=link_id,
                    remoteId=it["id"],
                    kind=it["kind"][:20],
                    ownerName=owner_name(it),
                    sharedAt=shared,
                    viewers=json.dumps([v for v in it.get("viewers") or [] if v in local]),
                    includeReceipts=bool(it.get("includeReceipts")),
                    createdAt=now,
                )
            )
        link.pulledAt = now
        cursor = change.get("cursor")
        if cursor:
            # More to come: kept for `next`, so a restart carries on from it (§4.4.3).
            link.pullCursor = exactjson.dumps(cursor, separators=(",", ":"))
            progress_of(link, change.get("progress"))
        else:
            link.gotUpTo, link.pullCursor = up_to, None
            progress_of(link, None)
        if full:
            link.needsFull = False
        activity.record(
            s,
            "link.pulled",
            actor=ids.SYSTEM,
            subject_kind="link",
            subject_id=link_id,
            for_admins=True,
            detail={
                "count": len(change.get("items") or []) + len(change.get("removed") or []),
                "shares": shares_of(s, link_id, change, here=True),
            },
        )
    if stage and everything and not change.get("cursor"):
        # The last part of everything: a file it didn't name is no longer the copy's.
        _files_unlisted(srv, link_id, up_to)
    if stage:
        changes.enqueue(srv, link_id, change)
    return set(failed)


def under_way_of(link: Link) -> dict | None:
    """The cursor of the change under way from the peer, if one is."""
    if not link.pullCursor:
        return None
    try:
        got = exactjson.loads(link.pullCursor)
    except ValueError:
        return None
    return got if isinstance(got, dict) else None


def _given_up(link: Link) -> None:
    """The change under way is given up: the next exchange reads it again from the same
    `have`, and its progress goes."""
    link.pullCursor = None
    progress_of(link, None)


def _count(v) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def _day(v) -> dt.date | None:
    try:
        return dt.date.fromisoformat(v) if isinstance(v, str) else None
    except ValueError:
        return None


def progress_of(link: Link, progress) -> None:
    """How far a change arriving in parts has come (S11.7.1), from its last part's `progress`:
    by date, from its oldest record to the newest so far; by records, of the exact count of its
    whole; by file bytes, only while it sends files. None: no change under way. Values the peer
    sent that aren't counts or dates are left out."""
    p = progress if isinstance(progress, dict) else {}
    link.syncFrom = _day(p.get("from"))
    link.syncThrough = _day(p.get("through"))
    link.syncRecords = _count(p.get("records"))
    link.syncRecordsTotal = _count(p.get("recordsTotal"))
    files = _count(p.get("fileBytesTotal"))
    link.syncFileBytesTotal = files or None
    link.syncFileBytes = _count(p.get("fileBytes")) if files else None


def _take_removals(srv, link_id: str, change: dict) -> None:
    """A paused link's change (S11.4): its items removed here, and the people taken off those
    still shared no longer named by them, and so, through the inbox, in the copy; the files of
    the items removed deleted; the sequence unmoved, so the first full exchange after the pause
    carries on from where the last one stopped. Anything more in it is refused. One sent again
    (the source repeats it until the resume) finds nothing left to change and does nothing."""
    if not removals_only(change):
        raise changes.ChangeError(
            f"Change {changes.seq_of(change)} holds more than removals and narrowings: a paused "
            "link takes only those."
        )
    narrowed = {n["id"]: set(n["viewers"]) for n in change.get("narrowed", [])}
    _files_removed(srv, link_id, change.get("filesRemoved") or [])
    with srv.db.tx(unscoped="links.receive: take removals") as s:
        rows = list(
            s.scalars(
                ordered(
                    select(LinkedItem).where(
                        LinkedItem.linkId == link_id, LinkedItem.remoteId.in_(change["removed"])
                    ),
                    "default",
                )
            )
        )
        for row in rows:
            s.delete(row)
        for row in s.scalars(
            ordered(
                select(LinkedItem).where(
                    LinkedItem.linkId == link_id, LinkedItem.remoteId.in_(list(narrowed))
                ),
                "default",
            )
        ):
            had = json.loads(row.viewers or "[]")
            left = [v for v in had if v not in narrowed[row.remoteId]]
            if left != had:
                row.viewers = json.dumps(left)
                rows.append(row)
        if rows:
            activity.record(
                s,
                "link.pulled",
                actor=ids.SYSTEM,
                subject_kind="link",
                subject_id=link_id,
                for_admins=True,
                detail={"count": len(rows), "shares": []},
            )
    if rows:
        changes.enqueue(srv, link_id, change)


def owner_name(item: dict) -> str:
    """An item's owner's name as a peer sent it, kept to §4.2's bound, on one line."""
    return one_line(str(item.get("ownerName") or ""))[:120]


# How many shares one Activity line lists: a bound no requirement or screen names (S11.8),
# so tuning.
SHARES_LISTED = 20  # pragma: no mutate


def shares_of(s, link_id: str, change: dict, here: bool) -> list[str]:
    """Which shares a change carried, for Activity (S11.8): whose item, of what kind, and for
    whom, never its name (*Jane Doe's account for Bart*). `here`: its viewers are this
    server's users (a change taken); else the peer's (a change sent)."""
    key = User.id if here else User.remoteId
    rows = s.execute(
        ordered(
            select(key, User.displayName).where(
                User.linkId.is_(None) if here else User.linkId == link_id
            ),
            "default",
            model=User,
        )
    )
    names = dict(rows.all())
    out = []
    for it in (change.get("items") or [])[:SHARES_LISTED]:
        whom = ", ".join(sorted(names.get(v, "someone") for v in it.get("viewers") or []))
        kind = str(it.get("kind") or "item").replace("-", " ")
        owner = owner_name(it) or "someone"
        out.append(f"{owner}'s {kind}" + (f" for {whom}" if whom else ""))
    return out


def forget(srv, link_id: str) -> None:
    """A link ended: its copy, its worker's folder with it, and what the main database knew of
    it go (S11.4, S11.6), and a dev build uploaded for it, its worker stopped (S11.10.2.3)."""
    from sqlalchemy import delete as sql_delete

    from ..releases import catalog
    from ..store.entities.links import LinkSent
    from . import workers

    workers.workers(srv).forget(link_id)
    workers.workers(srv).forget_dev(link_id)
    catalog.forget_dev(srv.config.data_dir, link_id)
    srv.copies.reset(srv.config.data_dir, link_id)
    with srv.db.tx(unscoped="links.receive: forget") as s:
        s.execute(sql_delete(LinkedItem).where(LinkedItem.linkId == link_id))
        s.execute(sql_delete(LinkSent).where(LinkSent.linkId == link_id))
        s.execute(sql_delete(LinkFile).where(LinkFile.linkId == link_id))
        link = s.get(Link, link_id)
        if link is not None:
            link.copyPublicKey = link.copyKeyAt = link.copyKeyById = None


# ---------- the copy's files (S11.9.5.2, S11.9.6) ----------


def blobs(srv, link_id: str) -> dict[str, str]:
    """The files staged for the copy's worker, by id: each arrived one's name under the
    hand-off's `files/`, made from its id (S11.9.1). One arrived is one no longer missed."""
    from .sealed import staged_name

    with srv.db.read(unscoped="links.receive: blobs") as s:
        ids = s.scalars(
            ordered(
                select(LinkFile.fileId).where(
                    LinkFile.linkId == link_id, LinkFile.missedAt.is_(None)
                ),
                "default",
                model=LinkFile,
            )
        ).all()
    return {fid: staged_name(fid) for fid in ids}


def _files_dir(srv, link_id: str):
    from .copy import private

    return private(srv.config.data_dir, link_id, "handoff", "files")


def _drop(srv, link_id: str, file_id: str) -> None:
    """A file's staged blob deleted, if it is there, unless an operation is writing it this
    moment."""
    from .copies import file_store
    from .sealed import staged_name

    file_store(srv, link_id).remove(staged_name(file_id))


def _files_of(srv, link_id: str, change: dict, delivered: dict[str, str]) -> dict[str, str]:
    """The files a change names to fetch (`fetch`), each recorded here by its id, name and
    sealed length and hash, and the change that last named it (`listedUpTo`). One staged
    already, as the registry names it now, stays; any other is taken from those the peer
    delivered, else fetched, and checked as it arrives. Returns why each that didn't arrive
    didn't."""
    entries = {f["id"]: f for f in change.get("fetch") or []}
    if not entries:
        return {}
    from .sealed import staged_name

    wanted: dict[str, dict] = {}
    old: list[str] = []
    files_dir = _files_dir(srv, link_id)
    with srv.db.tx(unscoped="links.receive: files of") as s:
        now = clock.now()
        for fid, f in entries.items():
            row = _row(s, link_id, fid)
            if row is None:
                row = LinkFile(linkId=link_id, fileId=fid, missedAt=now)
                s.add(row)
            same = row.sealedSha256 == f["sealedSha256"] and row.sealedLength == f["sealedLength"]
            row.name = changes.file_name(f)
            row.listedUpTo = change["upTo"]
            arrived = row.missedAt is None
            if same and arrived and (files_dir / staged_name(fid)).is_file():
                continue  # staged already, as the registry names it now
            if arrived:
                old.append(fid)
            row.sealedLength, row.sealedSha256 = f["sealedLength"], f["sealedSha256"]
            row.missedAt = row.missedAt or now
            wanted[fid] = f
    for fid in old:
        _drop(srv, link_id, fid)
    stored, failed = [], {}
    for fid, f in wanted.items():
        try:
            if fid in delivered:
                _from_delivered(srv, link_id, f, delivered[fid])
            else:
                fetch_one(srv, link_id, f)
            stored.append(fid)
        except changes.ChangeError as e:
            failed[fid] = str(e)
    _recorded(srv, link_id, stored, failed)
    return failed


def _recorded(srv, link_id: str, stored: list[str], failed: dict[str, str]) -> None:
    """What the fetches came to: each file staged, under the name its id gives, arrived, and
    each that wasn't with why, tried again at the next exchange. One that came damaged is the
    peer's data refused here: the link says so, by the file's name (S11.7)."""
    damaged = None
    with srv.db.tx(unscoped="links.receive: recorded") as s:
        for fid in stored:
            row = _row(s, link_id, fid)
            if row is None:
                _drop(srv, link_id, fid)
                continue
            row.missedAt, row.error, row.tries = None, None, 0
        for fid, why in failed.items():
            row = _row(s, link_id, fid)
            if row is None:
                continue
            row.tries, row.error = row.tries + 1, why
            row.missedAt = row.missedAt or clock.now()
            if why.endswith(DAMAGED):
                damaged = why
        if damaged is not None:
            link = s.get(Link, link_id)
            if link.refusedRelease is None:
                link.refusal = damaged


DAMAGED = "came damaged, not as its registry names it: it is fetched again."


def _checked(f: dict, path) -> None:
    """A blob checked against the sealed length and SHA-256 its registry names; a damaged one
    raises, named by the file's name."""
    h = hashlib.sha256()
    n = 0
    with open(path, "rb") as fh:
        while chunk := fh.read(1024 * 1024):
            h.update(chunk)
            n += len(chunk)
    if n != f["sealedLength"] or h.hexdigest() != f["sealedSha256"]:
        # The words end as DAMAGED, which `_recorded` knows a damaged file by.
        raise changes.ChangeError(
            f"File {changes.file_name(f)} came damaged, not as its registry names it: it is "
            "fetched again."
        )


def _moved_in(srv, link_id: str, file_id: str, path) -> None:
    """A checked blob moved whole into the hand-off, under the name its file's id gives
    (S11.9.1), for the worker; one there before of the same file is replaced at once."""
    from . import sealed

    os.replace(path, _files_dir(srv, link_id) / sealed.staged_name(file_id))


def _from_delivered(srv, link_id: str, f: dict, kept: str) -> None:
    """A file the peer delivered ahead of its change, checked against the registry, then moved
    in; a damaged one is deleted, and fetched instead."""
    from .copy import server_folder

    path = server_folder(srv.config.data_dir, link_id, "incoming", kept)
    try:
        _checked(f, path)
    except OSError, changes.ChangeError:
        path.unlink(missing_ok=True)
        fetch_one(srv, link_id, f)
        return
    _moved_in(srv, link_id, f["id"], path)


def fetch_one(srv, link_id: str, f: dict) -> None:
    """One file the registry names, fetched by id from the source, sealed to this side's copy
    key: written as it arrives into this server's own folder, its answer's signature checked,
    then its sealed length and hash, and moved in whole (S11.9.5.2). Raises ChangeError with
    why it didn't arrive."""
    from . import client, manage, sealed
    from .copy import private
    from .keys import unb64 as _unb64

    with srv.db.read(unscoped="links.receive: fetch") as s:
        link = s.get(Link, link_id)
        address, peer, pins = link.address, _unb64(link.peerKey), manage.pins(link)
    d = private(srv.config.data_dir, link_id, "server", "fetching")
    tmp = d / sealed.random_name(".tmp")
    digest: list[str] = []
    try:
        sealed.write(tmp, client.iter_file(srv, address, peer, f["id"], digest, pins))
        if not digest:
            raise changes.ChangeError(f"File {changes.file_name(f)} came with no signature.")
        _checked(f, tmp)
        _moved_in(srv, link_id, f["id"], tmp)
    except client.LinkError as e:
        tmp.unlink(missing_ok=True)
        raise changes.ChangeError(e.message or e.code) from None
    except changes.ChangeError:
        tmp.unlink(missing_ok=True)
        raise
    except OSError as e:
        tmp.unlink(missing_ok=True)
        raise changes.ChangeError(
            f"File {changes.file_name(f)} could not be kept ({type(e).__name__})."
        ) from None
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    finally:
        tmp.with_name(tmp.name + ".tmp").unlink(missing_ok=True)
    checkpoint("file.fetched")


def _files_removed(srv, link_id: str, file_ids: list[str]) -> None:
    """Files the registry removes: their records and blobs deleted (S11.5.1)."""
    if not file_ids:
        return
    gone = []
    with srv.db.tx(unscoped="links.receive: files removed") as s:
        for fid in file_ids:
            row = _row(s, link_id, fid)
            if row is not None:
                gone.append(fid)
                s.delete(row)
    for fid in gone:
        _drop(srv, link_id, fid)


def _files_unlisted(srv, link_id: str, up_to: int) -> None:
    """After the last part of everything: the files it didn't name deleted, as the copy no
    longer holds them."""
    gone = []
    with srv.db.tx(unscoped="links.receive: files unlisted") as s:
        for row in s.scalars(
            ordered(select(LinkFile).where(LinkFile.linkId == link_id), "default")
        ).all():
            if row.listedUpTo != up_to:
                gone.append(row.fileId)
                s.delete(row)
    for fid in gone:
        _drop(srv, link_id, fid)


MISSING_PER_EXCHANGE = 20  # the files not yet arrived asked for again at one exchange


def fetch_missing(srv, link_id: str, tried: set[str] = frozenset()) -> int:
    """The files not yet arrived, asked for again (S11.4), the longest waiting first, but those
    `tried` already in this exchange; then each fetched one placed in the copy if it is open.
    A file whose blob is gone, whatever took it, is one not arrived. Returns how many
    arrived."""
    _lost(srv, link_id)
    with srv.db.read(unscoped="links.receive: fetch missing") as s:
        rows = list(
            s.scalars(
                ordered(
                    select(LinkFile).where(
                        LinkFile.linkId == link_id,
                        LinkFile.missedAt.is_not(None),
                        LinkFile.fileId.not_in(tried),
                    ),
                    "default",
                ).limit(MISSING_PER_EXCHANGE)
            )
        )
        has_key = bool(s.get(Link, link_id).copyPublicKey)
    if not rows or not has_key:
        place_arrived(srv, link_id)
        return 0
    stored, failed = [], {}
    for r in rows:
        f = {
            "id": r.fileId,
            "name": r.name,
            "sealedLength": r.sealedLength,
            "sealedSha256": r.sealedSha256,
        }
        try:
            fetch_one(srv, link_id, f)
            stored.append(r.fileId)
        except changes.ChangeError as e:
            failed[r.fileId] = str(e)
    _recorded(srv, link_id, stored, failed)
    place_arrived(srv, link_id)
    return len(stored)


def _lost(srv, link_id: str) -> None:
    """The files whose staged blob is no longer there, whatever took it: not arrived again,
    to be fetched (S11.4)."""
    from .sealed import staged_name

    d = copy_files_dir(srv, link_id)
    with srv.db.tx(unscoped="links.receive: lost") as s:
        for row in s.scalars(
            ordered(
                select(LinkFile).where(LinkFile.linkId == link_id, LinkFile.missedAt.is_(None)),
                "default",
            )
        ).all():
            if not (d / staged_name(row.fileId)).is_file():
                row.missedAt = clock.now()


def copy_files_dir(srv, link_id: str):
    from .copy import handoff

    return handoff(srv.config.data_dir, link_id, "files")


def place_arrived(srv, link_id: str) -> None:
    """The files as staged now handed to the copy's worker, once the copy is unlocked and its
    worker can run (S11.9.5.2, S11.10.4): it types and checks each newly staged one. One that
    doesn't open as its change signed it is deleted, and fetched again at the next exchange.
    One apply or placing of a copy at a time."""
    from . import workers

    if srv.copies.get(link_id, for_person=False) is None:
        return
    with srv.db.read(unscoped="links.receive: place arrived") as s:
        if s.scalars(select(LinkFile.id).where(LinkFile.linkId == link_id)).first() is None:
            return  # no file of the copy's: nothing to start a worker for
    with srv.copies.applying(link_id):
        with srv.db.read(unscoped="links.receive: place arrived") as s:
            link = s.get(Link, link_id)
        try:
            w = workers.opened(srv, link)
        except workers.WindowError:
            return  # no worker can run its release yet: placed once one can
        out = w.job("place", link=link_id, files=blobs(srv, link_id))
        bad = out.get("bad") if isinstance(out.get("bad"), dict) else {}
    if not bad:
        return
    gone = []
    with srv.db.tx(unscoped="links.receive: place arrived") as s:
        for fid, why in bad.items():
            row = _row(s, link_id, str(fid))
            if row is None:
                continue
            gone.append(row.fileId)
            row.tries = row.tries + 1
            row.error = changes.shown(str(why), "The file does not open as its change signed it.")
            row.missedAt = row.missedAt or clock.now()
    for fid in gone:
        _drop(srv, link_id, fid)


def keep_delivered(srv, link_id: str, chunks) -> str:
    """A file the peer delivered with its change, sealed by it: kept as it came in this
    server's own folder, under a random name, until the change that names it arrives and its
    registry checks it."""
    from . import sealed
    from .copy import private

    d = private(srv.config.data_dir, link_id, "server", "incoming")
    name = sealed.random_name(".mkr")
    sealed.write(d / name, chunks)
    return name

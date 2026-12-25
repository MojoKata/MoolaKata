"""What this server takes from a linked server (requirements S11.3, S11.4, S11.9): a signed
change, checked, its registry kept in the main database (each item's kind, owner, when it was
shared and the people here it names, never its name or figures), and its sealed part, which
only the copy's key opens, kept in the copy's inbox as it came, with the receipts it sends,
sealed by their source."""

import datetime as dt
import json

from sqlalchemy import delete, select

from .. import activity, clock, exactjson, ids
from ..checkpoints import checkpoint
from ..people import one_line
from ..store.entities.links import Link, LinkedItem, LinkFile
from ..store.entities.users import User
from ..store.sortings import ordered
from . import changes
from .keys import unb64


def _missing(s, link_id: str, file_id: str):
    """This server's record of one of the copy's receipts (`LinkFile`), if it has one: placed
    in the copy, or not yet arrived."""
    return s.scalars(
        select(LinkFile).where(LinkFile.linkId == link_id, LinkFile.fileId == file_id)
    ).first()


def _texts(v) -> bool:
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def removals_only(change) -> bool:
    """Whether a change is a paused link's (link-protocol.md §4.3.6): its removals and
    narrowings alone (each an item still shared, and the people taken off it), with no item,
    data, file or sealed part."""
    return (
        isinstance(change, dict)
        and set(change) <= changes.PAUSED
        and _texts(change.get("removed"))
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
    `delivered`: the receipts the peer sent with it (their ids and the names they were kept
    under); any other it names is fetched. A receipt that can't be fetched never holds the
    change back: it is kept as not arrived, and asked for again at each exchange. Returns the
    receipts that weren't fetched. `registry_only`: the link is paused on either side, and the
    change is taken only when it holds removals alone (S11.4)."""
    with srv.db.read(unscoped="links.receive: take") as s:
        link = s.get(Link, link_id)
        peer, got, under_way = unb64(link.peerKey), link.gotUpTo, under_way_of(link)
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
    names = dict(delivered or {})
    missing = [f for f in change.get("fetch") or [] if f not in names]
    fetched, failed = fetch_files(srv, link_id, missing)
    names |= fetched
    with srv.db.tx(unscoped="links.receive: take") as s:
        link = s.get(Link, link_id)
        now = clock.now()
        for fid in names:
            # Arrived with this change: named in the inbox until it is applied. A receipt in
            # the copy already keeps its record until then.
            row = _missing(s, link_id, fid)
            if row is not None and row.contentType is None:
                s.delete(row)
        for fid, why in failed.items():
            row = _missing(s, link_id, fid) or LinkFile(linkId=link_id, fileId=fid, missedAt=now)
            if row.contentType is not None:
                continue  # in the copy already: it stays as it is (S11.9.5.2)
            row.fileName, row.tries, row.error = None, row.tries + 1, why
            row.missedAt = row.missedAt or now
            s.add(row)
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
    changes.enqueue(srv, link_id, change, {"fileNames": names})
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
    still shared no longer named by them, and so, through the inbox, in the copy; the sequence
    unmoved, so the first full exchange after the pause carries on from where the last one
    stopped. Anything more in it is refused. One sent again (the source repeats it until the
    resume) finds nothing left to change and does nothing."""
    if not removals_only(change):
        raise changes.ChangeError(
            f"change {changes.seq_of(change)} comes over a paused link but holds more than "
            "removals and narrowings"
        )
    narrowed = {n["id"]: set(n["viewers"]) for n in change.get("narrowed", [])}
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
        changes.enqueue(srv, link_id, change, {"registryOnly": True})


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
    """A link ended: its copy and what the main database knew of it go (S11.4, S11.6)."""
    from sqlalchemy import delete as sql_delete

    from ..store.entities.links import LinkSent

    srv.copies.reset(srv.config.data_dir, link_id)
    with srv.db.tx(unscoped="links.receive: forget") as s:
        s.execute(sql_delete(LinkedItem).where(LinkedItem.linkId == link_id))
        s.execute(sql_delete(LinkSent).where(LinkSent.linkId == link_id))
        s.execute(sql_delete(LinkFile).where(LinkFile.linkId == link_id))
        link = s.get(Link, link_id)
        if link is not None:
            link.copyPublicKey = link.copyKeyAt = link.copyKeyById = None


def fetch_files(srv, link_id: str, file_ids: list[str]) -> tuple[dict[str, str], dict[str, str]]:
    """The receipts a change names, fetched from the source sealed to this side's copy key and
    kept as they came, under random names (S11.9.5.2, S11.9.6), each checked against the
    source's signature over the sealed bytes; what they hold is checked against the change's
    hash when they are shown. Nothing is fetched for a copy without its access key: it asks
    for everything once it has one. Returns each fetched file's name, and why each of the rest
    wasn't fetched: one that fails stops none of the others (S11.4)."""

    from . import client, manage, sealed
    from .client import NOT_SHOWN, shown
    from .copy import private

    with srv.db.read(unscoped="links.receive: fetch files") as s:
        link = s.get(Link, link_id)
        has_key = bool(link.copyPublicKey)
        address, peer, pins = link.address, unb64(link.peerKey), manage.pins(link)
    if not file_ids or not has_key:
        return {}, {}
    d = private(srv.config.data_dir, link_id, "receipts")
    names: dict[str, str] = {}
    failed: dict[str, str] = {}
    for fid in file_ids:
        name = sealed.random_name(".mkr")
        digest: list[str] = []
        try:
            sealed.write(d / name, client.iter_file(srv, address, peer, fid, digest, pins))
            if not digest:
                # The id is the peer's, so only as `shown` keeps it (S13.7.9).
                raise changes.ChangeError(f"receipt {shown(str(fid), NOT_SHOWN)} came unsigned")
        except (client.LinkError, changes.ChangeError, OSError) as e:
            (d / name).unlink(missing_ok=True)
            (d / (name + ".tmp")).unlink(missing_ok=True)
            failed[fid] = getattr(e, "message", None) or str(e) or type(e).__name__
            continue
        except BaseException:
            (d / name).unlink(missing_ok=True)
            (d / (name + ".tmp")).unlink(missing_ok=True)
            raise
        names[fid] = name
        checkpoint("receipt.fetched")
    return names, failed


MISSING_PER_EXCHANGE = 20  # the receipts not yet arrived asked for again at one exchange


def fetch_missing(srv, link_id: str, tried: set[str] = frozenset()) -> int:
    """The receipts not yet arrived, asked for again (S11.4), the longest waiting first, but
    those `tried` already in this exchange; then each fetched one placed in the copy if it is
    open. Returns how many arrived."""
    with srv.db.read(unscoped="links.receive: fetch missing") as s:
        rows = list(
            s.scalars(
                ordered(
                    select(LinkFile).where(
                        LinkFile.linkId == link_id,
                        LinkFile.fileName.is_(None),
                        LinkFile.fileId.not_in(tried),
                    ),
                    "default",
                ).limit(MISSING_PER_EXCHANGE)
            )
        )
    if not rows:
        place_arrived(srv, link_id)
        return 0
    fetched, failed = fetch_files(srv, link_id, [r.fileId for r in rows])
    with srv.db.tx(unscoped="links.receive: fetch missing") as s:
        for fid, name in fetched.items():
            _missing(s, link_id, fid).fileName = name
        for fid, why in failed.items():
            row = _missing(s, link_id, fid)
            row.tries, row.error = row.tries + 1, why
    place_arrived(srv, link_id)
    return len(fetched)


def place_arrived(srv, link_id: str) -> None:
    """Receipts fetched after their change: placed in the copy, where their rows wait for them
    as not arrived, once it is unlocked and its worker can run (S11.9.5.2, S11.10.4); one whose
    change waits in the inbox is placed once that is applied. One apply or placing of a copy
    at a time."""
    with srv.copies.applying(link_id):
        _place(srv, link_id)


def _place(srv, link_id: str) -> None:
    """`place_arrived`, under the copy's apply lock: each receipt typed here from its bytes as
    this server opens it (S11.9.6.5), the copy's worker told its name and type, then its record
    here (`LinkFile`) made the one it is served from. One whose file is gone is asked for again
    (S11.4)."""
    from . import workers
    from .changes import _type_of
    from .copy import folder, private_key
    from .keys import direction, fingerprint, public_of

    o = srv.copies.get(link_id, for_person=False)
    if o is None:
        return
    with srv.db.read(unscoped="links.receive: place arrived") as s:
        rows = list(
            s.scalars(
                ordered(
                    select(LinkFile).where(
                        LinkFile.linkId == link_id,
                        LinkFile.fileName.is_not(None),
                        LinkFile.contentType.is_(None),
                        LinkFile.itemId.is_not(None),
                    ),
                    "default",
                )
            )
        )
        link = s.get(Link, link_id)
        peer = unb64(link.peerKey)
        way = direction(fingerprint(peer), fingerprint(public_of(s, srv.keys.secrets)))
    if not rows:
        return
    d = folder(srv.config.data_dir, link_id) / "receipts"
    here = [r for r in rows if (d / r.fileName).is_file()]
    lost = [r.fileId for r in rows if not (d / r.fileName).is_file()]
    if lost:
        with srv.db.tx(unscoped="links.receive: place arrived") as s:
            for row in filter(None, (_missing(s, link_id, fid) for fid in lost)):
                row.fileName = None
    if not here:
        return
    try:
        w = workers.opened(srv, link)
    except workers.WindowError:
        return  # no worker can run its release yet: placed once one can
    priv = private_key(bytes(o.key))
    files = {
        r.fileId: {
            "fileName": r.fileName,
            "contentType": _type_of(priv, way, r.fileId, d / r.fileName),
        }
        for r in here
    }
    if "error" in w.job("place", link=link_id, files=files):
        return  # placed at the next try
    with srv.db.tx(unscoped="links.receive: place arrived") as s:
        for fid, f in files.items():
            row = _missing(s, link_id, fid)
            if row is None or row.fileName != f["fileName"]:
                continue  # taken again meanwhile by a change that sends it: that one places it
            row.contentType = f["contentType"]
            row.missedAt, row.error, row.tries = None, None, 0


def keep_delivered(srv, link_id: str, chunks) -> str:
    """A receipt the peer delivered with its change, sealed by it: kept as it came under a
    random name until the change that names it arrives."""

    from . import sealed
    from .copy import private

    d = private(srv.config.data_dir, link_id, "receipts")
    name = sealed.random_name(".mkr")
    sealed.write(d / name, chunks)
    return name

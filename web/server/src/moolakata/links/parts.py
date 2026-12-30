"""A change read a part at a time (requirements S11.4, link-protocol.md §4.4): from the peer's
`have` up to this server's data version (`upTo`), oldest to newest across every shared item
together, each part about 4 MB, read when it is asked for from the `cursor` the last one
carried, in a read transaction of its own, so this server holds nothing between parts and a
restart on either side carries on from the cursor.

A part holds, in turn, the change's records (found by their `changeSeq`, `records.py`), the
documents' files it sends, and the documents this server works out, each document stamped with
the data version and day it was worked out at and sent only when its hash differs from the one
the peer has. Nothing counts as sent until the peer says it has it: what a change sends waits
in `LinkSent` as pending until a later `have` reaches its `upTo` (§4.4.5)."""

import functools
import hashlib
import heapq
from dataclasses import dataclass, field

from sqlalchemy import select

from .. import clock, exactjson
from ..errors import Problem
from ..releases import own_build
from ..store import data_version
from ..store.entities.links import Link, LinkSent
from ..store.sortings import ordered
from . import changes, files, keys, records, serve

ITEM = "#item"  # what was sent of an item to one of the peer's people: its registry entry
FILE = "file:"  # a document's file, by its id
DOCUMENTS = "#documents"  # an item's files were sent, and with which of its share's ticks
SENT = "sent"  # an item's entry the peer has
PHASES = ("rows", "files", "docs")
# The kinds whose rows hang on the other items shared and their people (records.py).
DEPENDENT = frozenset({"person", "gift-plan", "budget", "tax-book"})


class CursorError(Exception):
    """A cursor that isn't one this server's parts carry."""


def _size(x) -> int:
    return len(exactjson.dumps(x, separators=(",", ":")))


def _hash(x) -> str:
    return hashlib.sha256(
        exactjson.dumps(x, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


@dataclass
class Plan:
    """Where a change has reached: what it is (`upTo`, `from`, whether it replaces everything,
    its items and those sent whole), how much of it the parts so far hold and what the whole
    holds, and where the next part starts. Carried as the part's `cursor`."""

    upTo: int
    since: int | None
    full: bool
    items: list[str]
    whole: list[str]
    recordsTotal: int = 0
    fileBytesTotal: int = 0
    oldest: str | None = None
    records: int = 0
    fileBytes: int = 0
    through: str | None = None
    phase: str = "rows"
    at: list | None = None
    piece: int = 0
    pieceHash: str | None = None
    docsStarted: bool = False
    filesWhole: list[str] = field(default_factory=list)

    def cursor(self) -> dict:
        return {
            "upTo": self.upTo,
            "from": self.since,
            "full": self.full,
            "items": self.items,
            "whole": self.whole,
            "recordsTotal": self.recordsTotal,
            "fileBytesTotal": self.fileBytesTotal,
            "oldest": self.oldest,
            "records": self.records,
            "fileBytes": self.fileBytes,
            "through": self.through,
            "phase": self.phase,
            "at": self.at,
            "piece": self.piece,
            "pieceHash": self.pieceHash,
            "docsStarted": self.docsStarted,
            "filesWhole": self.filesWhole,
        }

    def progress(self) -> dict:
        return {
            "from": self.oldest,
            "through": self.through,
            "records": self.records,
            "recordsTotal": self.recordsTotal,
            "fileBytes": self.fileBytes,
            "fileBytesTotal": self.fileBytesTotal,
        }


def _whole(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def _texts(v) -> bool:
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def plan_of(cursor) -> Plan:
    """A cursor the peer sent back, checked whole before any of it is used: one that isn't in
    the shape this server's parts give is refused (link-protocol.md §4.4.3)."""
    c = cursor if isinstance(cursor, dict) else {}
    at = c.get("at")
    ok = (
        _whole(c.get("upTo"))
        and (c.get("from") is None or _whole(c.get("from")))
        and isinstance(c.get("full"), bool)
        and _texts(c.get("items"))
        and _texts(c.get("whole"))
        and all(_whole(c.get(k)) for k in ("recordsTotal", "fileBytesTotal", "records"))
        and _whole(c.get("fileBytes"))
        and all(c.get(k) is None or isinstance(c.get(k), str) for k in ("oldest", "through"))
        and c.get("phase") in PHASES
        and (at is None or (_texts(at) and len(at) == 3))
        and _whole(c.get("piece"))
        and (c.get("pieceHash") is None or isinstance(c.get("pieceHash"), str))
        and isinstance(c.get("docsStarted"), bool)
        and _texts(c.get("filesWhole", []))
    )
    if not ok:
        raise CursorError("the cursor is not one this server's parts carry")
    return Plan(
        upTo=c["upTo"],
        since=c["from"],
        full=c["full"],
        items=c["items"],
        whole=c["whole"],
        recordsTotal=c["recordsTotal"],
        fileBytesTotal=c["fileBytesTotal"],
        oldest=c["oldest"],
        records=c["records"],
        fileBytes=c["fileBytes"],
        through=c["through"],
        phase=c["phase"],
        at=list(at) if at is not None else None,
        piece=c["piece"],
        pieceHash=c["pieceHash"],
        docsStarted=c["docsStarted"],
        filesWhole=list(c.get("filesWhole", [])),
    )


# ---------- what the peer has (§4.4.5) ----------


@dataclass
class Start:
    """Where an exchange's change for the peer starts: everything (`full`) or its `have`, and
    the change under way it carries on, when the peer sent that change's cursor back."""

    full: bool
    since: int | None
    going: dict | None


def settle(srv, link_id: str, have, want_full: bool, cursor=None) -> Start:
    """The peer's `have`, at the start of an exchange (§4.4.5): the change it names, sent whole,
    counts as sent now; what else waits is dropped, to be worked out again, but for the change
    under way the peer's `cursor` names, which carries on. A `have` that isn't an `upTo` this
    server sent, or the peer asking, gets everything."""
    have = have if isinstance(have, int) and not isinstance(have, bool) else 0
    try:
        going = plan_of(cursor) if cursor is not None else None
    except CursorError:
        going = None
    with srv.db.tx(unscoped="links.parts: settle") as s:
        link = s.get(Link, link_id)
        rows = list(
            s.scalars(ordered(select(LinkSent).where(LinkSent.linkId == link_id), "default"))
        )
        if have and link.pendingUpTo == have:
            for r in rows:
                if r.pendingUpTo == have:
                    r.hash, r.stamp, r.day = r.pendingHash, r.pendingStamp, r.pendingDay
            link.sentUpTo = have
        full = bool(want_full) or not have or have != link.sentUpTo
        if going is not None and (going.full != full or (not full and going.since != have)):
            going = None  # a change from another `have`: given up
        keep = going.upTo if going is not None else None
        if keep is None or link.pendingUpTo != keep:
            link.pendingUpTo = None
        for r in rows:
            if r.pendingUpTo is not None and r.pendingUpTo != keep:
                r.pendingHash = r.pendingStamp = r.pendingDay = r.pendingUpTo = None
            if r.hash in ("", serve.REMOVED) and r.pendingUpTo is None:
                s.delete(r)
    return Start(full, None if full else have, cursor if going is not None else None)


def change_for(
    srv, link_id: str, have, want_full: bool, cursor=None, registry_only: bool = False
) -> dict | None:
    """An exchange's change for the peer: its first part, or, when the peer sent back the cursor
    of the change under way, the part it names. `registry_only`: the peer's copy can't take
    data (link-protocol.md §4.4.6), so the registry alone, its `have` where it was. None:
    nothing to send."""
    start = settle(srv, link_id, have, want_full, cursor)
    # Everything, sent even with nothing in it when the peer asked or holds something this
    # server can't name: it replaces what the peer has.
    clears = start.full and (bool(want_full) or bool(have))
    if registry_only:
        return first_part(srv, link_id, start.full, start.since, registry_only=True)
    if start.going is not None:
        part = next_part(srv, link_id, start.since, start.going)
        if part is not None:
            return part
    return first_part(srv, link_id, start.full, start.since, clears=clears)


def _pend(s, link_id: str, key: tuple[str, str, str], h: str, up_to: int, stamp=None, day=None):
    row = s.scalars(
        select(LinkSent).where(
            LinkSent.linkId == link_id,
            LinkSent.itemId == key[0],
            LinkSent.path == key[1],
            LinkSent.viewer == key[2],
        )
    ).first()
    if row is None:
        row = LinkSent(linkId=link_id, itemId=key[0], path=key[1], viewer=key[2], hash="")
        s.add(row)
    row.pendingHash, row.pendingStamp, row.pendingDay, row.pendingUpTo = h, stamp, day, up_to


# ---------- reading a part ----------


@dataclass
class _Part:
    head: dict
    budget: int
    rows: list = field(default_factory=list)
    files: list = field(default_factory=list)
    docs: list = field(default_factory=list)
    docsRemoved: list = field(default_factory=list)
    filesRemoved: list = field(default_factory=list)
    fetch: list = field(default_factory=list)
    totals: list = field(default_factory=list)
    totalsRemoved: list = field(default_factory=list)
    used: int = 0

    def fits(self, n: int) -> bool:
        return self.used + n <= self.budget

    def room(self) -> bool:
        """Whether more goes in: a part holding nothing yet takes at least one entry, however
        large, so every part moves the change on."""
        return self.used < self.budget or self.empty()

    def empty(self) -> bool:
        return not (self.rows or self.files or self.docs or self.totals)


def first_part(
    srv,
    link_id: str,
    full: bool,
    since: int | None,
    registry_only: bool = False,
    clears: bool = True,
) -> dict | None:
    """The first part of the change from `since` (none: everything) to now, or None when there
    is nothing to send. `registry_only`: every item shared and what was removed, no data, and
    nothing counted as sent, so the peer's first change with data catches up from its `have`
    (link-protocol.md §4.4.6)."""
    items, _ = serve.shared_items(srv, link_id)
    with srv.db.read(unscoped="links.parts: first part") as s:
        up_to = data_version.read(s)
        sent = _sent(s, link_id)
        had = {}
        for (item, path, viewer), r in sent.items():
            if path == ITEM and r.hash == SENT:
                had.setdefault(item, set()).add(viewer)
        # What each item's files were sent with: its ticks, by kind (S11.5.1).
        ticked = {
            i: _ticks_of(r.hash)
            for (i, path, _), r in sent.items()
            if path == DOCUMENTS and r.hash.startswith(SENT)
        }
        # An item goes whole, the copy clearing its rows first, when it is new to the peer, names
        # other people than it did, or its share's Include receipts or Include documents changed:
        # what it sends then differs (a relationship, a gift's documents), and the copy holds
        # only what is shared (link-protocol.md §4.4.1, S11.9.1).
        whole = sorted(
            i
            for i in items
            if full or items[i].viewers != had.get(i, set()) or items[i].ticked != ticked.get(i, "")
        )
        removed = [] if full else sorted(set(had) - set(items))
        if whole or removed:
            # What a person, gift plan, budget or tax book sends hangs on the other items and
            # their people (a relationship between two shared, an account named only when
            # shared): they go whole whenever those change.
            whole = sorted(set(whole) | {i for i in items if items[i].kind in DEPENDENT})
        plan = Plan(upTo=up_to, since=since, full=full, items=sorted(items), whole=whole)
        listed = set(whole)
        oldest = []
        for src in records.sources({it.kind for it in items.values()}):
            w, c = _of_kind(items, src.kind, plan)
            n, old = records.count(s, src, w, c, since, up_to, items)
            plan.recordsTotal += n
            if old:
                oldest.append(old)
            if n:
                listed |= records.per_item(s, src, w, c, since, up_to, items)
        plan.oldest = min(oldest) if oldest else None
        # An item's files go whole when the peer may lack some of them: the item is new to it, or
        # its share has just started to tick a kind; one whose share stopped takes back every
        # file it sent of that kind (S11.5.1). The copy keeps its files when its rows are
        # cleared.
        plan.filesWhole = sorted(
            i
            for i in items
            if items[i].sends_files
            and (full or i not in had or not set(items[i].ticked) <= set(ticked.get(i, "")))
        )
        fw, fc = _files_of(plan)
        plan.fileBytesTotal = files.total(s, items, fw, fc, since, up_to)
        listed |= files.items_with(s, items, fw, fc, since, up_to)
        files_removed = [] if full else files.gone(s, items, _files_sent(sent), since)
    copy_key = _copy_key(srv, link_id)
    head = _head(srv, plan, full)
    head["items"] = [_item(items[i], up_to) for i in sorted(listed) if i in items]
    head["removed"] = removed
    # The items sent whole, whose rows the copy clears before it applies them (§4.4.1).
    head["whole"] = [] if full else whole
    if registry_only:
        head["items"] = [_item(items[i], up_to) for i in sorted(items)]
        return _signed(srv, link_id, _Part(head=head, budget=0), None)
    if copy_key is None:
        # The peer's copy has no access key yet: the registry alone, which it keeps; making
        # the key asks for everything (link-protocol.md §4.4.4).
        if not (head["items"] or removed or clears):
            return None
        part = _Part(head=head, budget=0)
        _record(srv, link_id, plan, part, items, removed, last=True, docs={})
        return _signed(srv, link_id, part, None)
    part = _Part(head=head, budget=serve.PART_BYTES - _size(head))
    part.filesRemoved = files_removed
    return _fill(srv, link_id, plan, part, items, copy_key, first=True, clears=clears)


def next_part(srv, link_id: str, have: int, cursor) -> dict | None:
    """The part a cursor names, of the change it carries, when the peer's `have` is the one
    that change starts from; None when it isn't, and the peer's next exchange starts again."""
    plan = plan_of(cursor)
    if not plan.full and plan.since != have:
        return None
    items, _ = serve.shared_items(srv, link_id)
    # Only the change's own items, and only while they are still shared: one taken back since
    # leaves with the next change's `removed`.
    items = {i: it for i, it in items.items() if i in set(plan.items)}
    copy_key = _copy_key(srv, link_id)
    if copy_key is None:
        return None
    head = _head(srv, plan, False)
    head["items"], head["removed"] = [], []
    part = _Part(head=head, budget=serve.PART_BYTES - _size(head))
    return _fill(srv, link_id, plan, part, items, copy_key, first=False)


def _head(srv, plan: Plan, full: bool) -> dict:
    """What every part carries in the open: where the change starts and reaches, and the
    release and schema revision that draw it (link-protocol.md §4.4, §5.5)."""
    return {
        "from": plan.since,
        "upTo": plan.upTo,
        "release": {"version": srv.version, **own_build(srv), "revision": _revision()},
        "asOf": clock.now().isoformat(),
        "full": full,
    }


@functools.cache
def _revision() -> str:
    """This release's schema revision, read once: it changes only with the release."""
    from ..store import migrate

    return migrate.head()


def _ticks_of(sent: str) -> str:
    """The ticks a sent mark records (`sent:RD`); a bare mark, from before, sent receipts."""
    return sent.partition(":")[2] if ":" in sent else "R"


def _item(it: serve.Item, up_to: int) -> dict:
    return {
        "id": it.id,
        "kind": it.kind,
        "name": it.name,
        "ownerName": it.ownerName,
        "sharedAt": it.sharedAt,
        "viewers": sorted(it.viewers),
        "includeReceipts": it.includeReceipts,
        "includeDocuments": it.includeDocuments,
        "version": up_to,
    }


def _of_kind(items, kind: str, plan: Plan) -> tuple[list[str], list[str]]:
    mine = [i for i in plan.items if i in items and items[i].kind == kind]
    whole = set(plan.whole)
    return [i for i in mine if i in whole], [i for i in mine if i not in whole]


def _sent(s, link_id: str) -> dict:
    return {
        (r.itemId, r.path, r.viewer): r
        for r in s.scalars(ordered(select(LinkSent).where(LinkSent.linkId == link_id), "default"))
    }


def _copy_key(srv, link_id: str) -> bytes | None:
    with srv.db.read(unscoped="links.parts: copy key") as s:
        link = s.get(Link, link_id)
        return keys.unb64(link.peerCopyKey) if link.peerCopyKey else None


def _files_of(plan: Plan) -> tuple[list[str], list[str]]:
    """The change's items whose files go whole, and those whose files go from `from`."""
    whole = set(plan.filesWhole)
    return sorted(i for i in plan.items if i in whole), [i for i in plan.items if i not in whole]


def _files_sent(sent) -> dict[str, set[str]]:
    """The files the peer has, by item."""
    out: dict[str, set[str]] = {}
    for (item, path, _), r in sent.items():
        if path.startswith(FILE) and r.hash != serve.REMOVED:
            out.setdefault(item, set()).add(path[len(FILE) :])
    return out


def _fill(
    srv, link_id: str, plan: Plan, part: _Part, items, copy_key, first: bool, clears=False
) -> dict | None:
    """Fill the part from where the plan has reached: records, then files, then documents,
    each oldest first, until it is full or the change is done."""
    done = False
    if plan.phase == "rows" and _rows(srv, plan, part, items):
        plan.phase, plan.at = "files", None
    # A phase that finds the part full starts in the next one.
    files_in = plan.phase == "files" and part.room()
    if files_in and _files_part(srv, link_id, plan, part, items, copy_key):
        plan.phase, plan.at = "docs", None
    docs: dict = {}
    if plan.phase == "docs" and part.room():
        done = _docs_part(srv, link_id, plan, part, items, docs)
    if (
        first
        and not clears
        and done
        and part.empty()
        and not (
            part.head["items"]
            or part.head["removed"]
            or part.filesRemoved
            or part.docsRemoved
            or part.totalsRemoved
        )
    ):
        _record(srv, link_id, plan, part, items, [], last=False, docs=docs)
        return None  # nothing changed: nothing to send
    _record(srv, link_id, plan, part, items, part.head["removed"] if first else [], done, docs)
    if not done or not first:
        part.head["progress"] = plan.progress()
    if not done:
        part.head["cursor"] = plan.cursor()
    return _signed(srv, link_id, part, copy_key)


def _rows(srv, plan: Plan, part: _Part, items) -> bool:
    """The change's records after the plan's place, by date then key, whole records up to a
    date: a day whose records don't fit what is left goes whole into the next part, unless
    the part holds nothing else, when it is cut between records (S11.4). True when they are
    all in."""
    after = tuple(plan.at) if plan.at else None
    with srv.db.read(unscoped="links.parts: records") as s:
        streams = []
        for src in records.sources({it.kind for it in items.values()}):
            w, c = _of_kind(items, src.kind, plan)
            if w or c:
                streams.append(records.read(s, src, w, c, plan.since, plan.upTo, after, items))
        taken: list[records.Record] = []
        sizes: list[int] = []
        day = 0  # where the last day's records begin in `taken`
        for r in heapq.merge(*streams, key=lambda r: r.at):
            n = _size(r.entry())
            if taken and not part.fits(sum(sizes) + n):
                if r.date == taken[-1].date and day > 0:
                    del taken[day:], sizes[day:]  # the day goes whole into the next part
                break
            if not taken or r.date != taken[-1].date:
                day = len(taken)
            taken.append(r)
            sizes.append(n)
        else:
            _take_rows(plan, part, taken, sizes)
            return True
    _take_rows(plan, part, taken, sizes)
    return False


def _take_rows(plan: Plan, part: _Part, taken, sizes) -> None:
    part.rows = [r.entry() for r in taken]
    part.used += sum(sizes)
    plan.records += len(taken)
    if taken:
        plan.at = list(taken[-1].at)
        dated = [r.date for r in taken if r.date]
        if dated:
            plan.through = max(plan.through or "", max(dated))


# The most of the files' own bytes one part names, so a part's sealing (to name each file's
# sealed hash, `serve.sealed_digest`) stays short: a tuning value no requirement names.
PART_FILE_BYTES = 64 * 1024 * 1024  # pragma: no mutate


def _files_part(srv, link_id: str, plan: Plan, part: _Part, items, copy_key) -> bool:
    """The files due after the plan's place, oldest first, each with its thumbnail and what was
    read from it, read a chunk at a time from the plan's place; their bytes cross apart, each
    named in the registry by its id, name, sealed length and sealed SHA-256 (`fetch`), sealed
    to the peer's copy key the same way whenever it is asked for (`sealed.seal_file`)."""
    after = tuple(plan.at) if plan.at else None
    fw, fc = _files_of(plan)
    taken = 0
    sealed_for = serve.sealing(srv, link_id) if copy_key is not None else (None, "", b"")
    with srv.db.read(unscoped="links.parts: files") as s:
        for entry in files.due(s, items, fw, fc, plan.since, plan.upTo, after):
            stored = entry.pop(files.STORED)
            n = _size(entry)
            if (part.rows or part.files) and not part.fits(n):
                return False
            if part.files and taken + int(entry.get("length") or 0) > PART_FILE_BYTES:
                return False
            fetch = serve.fetch_entry(srv, sealed_for, entry, stored)
            part.files.append(entry)
            if fetch is not None:
                part.fetch.append(fetch)
            part.used += n + _size(fetch)
            taken += int(entry.get("length") or 0)
            plan.fileBytes += int(entry.get("length") or 0)
            plan.at = [entry["meta"].get("date") or "", entry["id"], entry["itemId"]]
    return True


def _docs_part(srv, link_id: str, plan: Plan, part: _Part, items, docs: dict) -> bool:
    """The documents this server works out for the change's items, each for the person it
    names, in order of item, path and person: worked out again only when the data version has
    moved past the stamp the peer's copy has, or the day has turned, and sent only when its
    hash differs (link-protocol.md §4.4.2). One larger than a part goes in pieces (`append`).
    `docs` gets each one looked at: its key, hash and stamp, and whether it was sent."""
    with srv.db.read(unscoped="links.parts: docs") as s:
        stamp = data_version.read(s)
        sent = _sent(s, link_id)
    today = clock.today()
    keyed = serve.doc_keys(srv, link_id, items)
    if not plan.docsStarted:
        plan.docsStarted = True
        known = set(keyed)
        for k, r in sent.items():
            if (
                k[1] not in (ITEM, DOCUMENTS)
                and not k[1].startswith(FILE)
                and k[0] in items
                and k not in known
                and r.hash != serve.REMOVED
            ):
                _removed(part, k)
        for k in sent:
            if (
                k[1] not in (ITEM, DOCUMENTS)
                and not k[1].startswith(FILE)
                and k[0] in items
                and k not in known
            ):
                docs[k] = (serve.REMOVED, None, None, True)
    after = tuple(plan.at) if plan.at else None
    for k in sorted(keyed):
        if after is not None and k < after:
            continue
        if after is not None and k == after and not plan.pieceHash:
            continue
        had = sent.get(k)
        if not plan.full and had and had.stamp == stamp and had.day == today and had.hash:
            continue  # nothing written since, the same day: as the peer has it
        try:
            body = keyed[k]()
        except Problem:
            if had and had.hash and had.hash != serve.REMOVED:
                _removed(part, k)
                docs[k] = (serve.REMOVED, None, None, True)
            continue
        h = _hash(body)
        if not plan.full and had and had.hash == h:
            docs[k] = (h, stamp, today, False)  # the same as the peer has: its stamp moves on
            continue
        stamped = {"version": stamp, "day": today.isoformat()}
        if k[1].startswith(serve.TOTALS):
            # A budget's monthly totals, a key at a time, each small: never in pieces.
            entry = {"itemId": k[0], "viewer": k[2], "key": k[1][len(serve.TOTALS) :]}
            entry |= {"figures": body, "stamp": stamped}
            n = _size(entry)
            if not part.fits(n) and not part.empty():
                return False
            part.totals.append(entry)
            part.used += n
            docs[k] = (h, stamp, today, True)
            plan.at, plan.piece, plan.pieceHash = list(k), 0, None
            continue
        entry = {"itemId": k[0], "path": k[1], "viewer": k[2], "body": body, "stamp": stamped}
        n = _size(entry)
        if part.fits(n):
            part.docs.append(entry)
            part.used += n
            docs[k] = (h, stamp, today, True)
            plan.at, plan.piece, plan.pieceHash = list(k), 0, None
            continue
        if not part.empty():
            return False  # it starts the next part
        # Larger than a part on its own: in pieces of whole records, a piece a part.
        pieces = serve.pieces(entry, part.budget)
        # Its pieces go on from the last sent, worked out again as it is now: one that changed
        # since is sent whole by the next change, its hash differing from the one sent.
        piece = pieces[min(plan.piece, len(pieces) - 1)] if pieces else entry
        part.docs.append(piece)
        part.used = part.budget
        if plan.piece + 1 < len(pieces):
            plan.at, plan.piece, plan.pieceHash = list(k), plan.piece + 1, h
            return False
        docs[k] = (h, stamp, today, True)
        plan.at, plan.piece, plan.pieceHash = list(k), 0, None
        return False
    return True


def _removed(part: _Part, k: tuple[str, str, str]) -> None:
    """A document or a budget's totals the peer has that it no longer should."""
    if k[1].startswith(serve.TOTALS):
        key = k[1][len(serve.TOTALS) :]
        part.totalsRemoved.append({"itemId": k[0], "viewer": k[2], "key": key})
    else:
        part.docsRemoved.append({"itemId": k[0], "path": k[1], "viewer": k[2]})


def _record(srv, link_id: str, plan: Plan, part: _Part, items, removed, last: bool, docs: dict):
    """What this part sends, waiting until the peer says it has the change (§4.4.5): its items
    for the people they name, what it removes, its files and its documents; a document the
    peer has already moves its stamp on at once. The change's last part makes its `upTo` one
    the peer may name."""
    with srv.db.tx(unscoped="links.parts: record") as s:
        for e in part.head.get("items") or []:
            for v in e["viewers"]:
                _pend(s, link_id, (e["id"], ITEM, v), SENT, plan.upTo)
            # Whether its files were sent, and with which ticks: an item whose share stops
            # ticking a kind takes those back, and one that starts sends them whole (S11.5.1).
            it = items.get(e["id"])
            if it is not None and it.sends_files:
                _pend(s, link_id, (e["id"], DOCUMENTS, ""), SENT + ":" + it.ticked, plan.upTo)
            else:
                _take_back(
                    s,
                    plan.upTo,
                    LinkSent.linkId == link_id,
                    LinkSent.itemId == e["id"],
                    LinkSent.path == DOCUMENTS,
                )
            # Those it no longer names had it: once the peer has this change, they don't.
            _take_back(
                s,
                plan.upTo,
                LinkSent.linkId == link_id,
                LinkSent.itemId == e["id"],
                LinkSent.path == ITEM,
                LinkSent.viewer.not_in(e["viewers"]),
            )
        for item in removed:
            _take_back(s, plan.upTo, LinkSent.linkId == link_id, LinkSent.itemId == item)
        for f in part.files:
            _pend(s, link_id, (f["itemId"], FILE + f["id"], ""), _hash_of(f), plan.upTo)
        for fid in part.filesRemoved:
            _take_back(s, plan.upTo, LinkSent.linkId == link_id, LinkSent.path == FILE + fid)
        for k, (h, stamp, day, sent) in docs.items():
            if sent:
                _pend(s, link_id, k, h, plan.upTo, stamp, day)
                continue
            row = s.scalars(
                select(LinkSent).where(
                    LinkSent.linkId == link_id,
                    LinkSent.itemId == k[0],
                    LinkSent.path == k[1],
                    LinkSent.viewer == k[2],
                )
            ).first()
            if row is not None:
                row.stamp, row.day = stamp, day
                row.pendingHash = row.pendingStamp = row.pendingDay = row.pendingUpTo = None
        if last:
            s.get(Link, link_id).pendingUpTo = plan.upTo


def _take_back(s, up_to: int, *where) -> None:
    """What the peer has of these, taken back once it has the change reaching `up_to`."""
    for r in s.scalars(ordered(select(LinkSent).where(*where), "default")):
        r.pendingHash, r.pendingUpTo = serve.REMOVED, up_to


def _hash_of(f: dict) -> str:
    light = {k: v for k, v in f.items() if k not in ("thumbnail", "hash")}
    return _hash({**light, "thumbnail": None})


def _signed(srv, link_id: str, part: _Part, copy_key) -> dict:
    change = {
        **part.head,
        "rows": part.rows,
        "totals": part.totals,
        "totalsRemoved": part.totalsRemoved,
        "docs": part.docs,
        "docsRemoved": part.docsRemoved,
        "files": part.files,
        "filesRemoved": part.filesRemoved,
        "fetch": part.fetch,
    }
    # This server's link key is made the first time it is needed.
    with srv.db.tx(unscoped="links.parts: signed") as s:
        link = s.get(Link, link_id)
        own = keys.private_key(s, srv.keys.secrets)
        way = keys.direction(
            keys.fingerprint(keys.raw_public(own.public_key())),
            keys.fingerprint(keys.unb64(link.peerKey)),
        )
    return changes.sign(own, changes.seal_part(change, copy_key, way))

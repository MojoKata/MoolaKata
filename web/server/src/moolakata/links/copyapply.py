"""Changes written into a linked copy, by its release's worker (requirements S11.9.5.3,
S11.10.1): the server in front has checked each change's signature and registry as it arrived
and staged it in the hand-off inbox as it came, sealed; the worker opens it with the copy's
private key, checks its shape and that it follows the last one applied, and writes it into the
copy in its own release's schema, recorded applied in the same transaction. The files it names
are opened from the blobs the server staged, each checked against the hash signed inside the
change. The copy's database is the worker's alone: the server reads none of its tables.

Its jobs (`worker.py`): `applied`, how far the copy has come; `apply`, one staged change;
`place`, the files staged after their change, and any whose blob the server has dropped."""

import hashlib
import json
import re

from sqlalchemy import delete, func, select

from .. import clock, exactjson
from ..people import one_line
from ..store.sortings import ordered
from . import copydb, sealed
from .changes import PAUSED, ChangeError, open_part, required, seq_of, unstaged
from .client import NOT_SHOWN, shown

# A linked item's own name is kept as long as a local account's or plan's may be, so it
# shows as theirs do (link protocol §4.4).
ITEM_NAME_MOST = 80


def applied(conn) -> dict:
    """How far the copy has come: the `upTo` of the last change applied whole (`done`), and the
    last part applied (`last`: its row's number, `upTo`, `from` and whether more parts follow),
    or none."""
    last = conn.execute(
        ordered(select(copydb.Applied), "newest first", model=copydb.Applied).limit(1)
    ).first()
    done = conn.execute(
        select(func.max(copydb.Applied.c.upTo)).where(copydb.Applied.c.more == 0)
    ).scalar()
    return {
        "done": done or 0,
        "last": None
        if last is None
        else {"n": last.n, "upTo": last.upTo, "since": last.since, "more": bool(last.more)},
    }


class Order:
    """Changes in the order their source made them (S11.9.5.3), as the copy records them: a
    change starts from the `upTo` the last one applied whole reached, or replaces everything
    from one at least as new; a part of a change under way follows the part before it; a
    paused link's removals are at least as new as the last change applied whole."""

    def __init__(self, done: int, last):
        self.done = done  # the `upTo` of the last change applied whole
        self.last = last  # the last part applied: its upTo, from, and whether more follow

    @classmethod
    def of(cls, conn) -> Order:
        got = applied(conn)
        last = got["last"]
        return cls(
            got["done"],
            None if last is None else Applied(last["upTo"], last["since"], last["more"]),
        )

    def follow(self, change: dict, removals: bool) -> None:
        up_to = change.get("upTo")
        since = change.get("from")
        last = self.last
        ok = isinstance(up_to, int) and not isinstance(up_to, bool)
        if ok and (removals or change.get("full")):
            ok = up_to >= self.done
        elif ok:
            # The next part of the change under way, or a change from the last applied whole
            # (one given up part-way is read again from there).
            going = last is not None and last.more and (up_to, since) == (last.upTo, last.since)
            ok = going or (since == self.done and up_to > self.done)
        if not ok:
            # Both are the peer's, so only as `shown` keeps them (S13.7.9).
            raise ChangeError(
                f"Change {seq_of(change)} does not follow the last one applied "
                f"({shown(str(self.done), NOT_SHOWN)}): if the other server was restored from "
                "a backup, reset the copy."
            )
        if removals:
            return
        more = bool(change.get("cursor"))
        self.last = Applied(up_to, since, more)
        if not more:
            self.done = up_to


class Applied:
    def __init__(self, up_to: int, since, more: bool):
        self.upTo, self.since, self.more = up_to, since, more


def shape(c: dict) -> None:
    """A change's shape, checked once it is opened and before any of it is written: a signed
    change that isn't one is refused here, never part-way through the copy's transaction
    (S11.9.5.3)."""

    def texts(v) -> bool:
        return isinstance(v, list) and all(isinstance(x, str) for x in v)

    def rows(v, *keys: str) -> bool:
        return isinstance(v, list) and all(
            isinstance(x, dict) and all(isinstance(x.get(k), str) for k in keys) for x in v
        )

    def whole(v) -> bool:
        return v is None or (isinstance(v, int) and not isinstance(v, bool))

    ok = (
        whole(c.get("upTo"))
        and whole(c.get("from"))
        and texts(c.get("removed") or [])
        and texts(c.get("whole") or [])
        and rows(c.get("narrowed") or [], "id")
        and all(texts(n.get("viewers")) for n in c.get("narrowed") or [])
        and rows(c.get("items") or [], "id", "kind")
        and all(whole(it.get("version")) for it in c.get("items") or [])
        and rows(c.get("docsRemoved") or [], "itemId", "path", "viewer")
        and rows(c.get("docs") or [], "itemId", "path", "viewer")
        and all("body" in d for d in c.get("docs") or [])
        and all(
            isinstance(d["body"], dict) and isinstance(d["body"].get("items"), list)
            for d in c.get("docs") or []
            if d.get("append")
        )
        and rows(c.get("rows") or [], "table", "itemId", "key")
        and all(
            isinstance(r.get("row"), dict) and whole(r["row"].get("changeSeq"))
            for r in c.get("rows") or []
        )
        and rows(c.get("totals", []), "itemId", "viewer", "key")
        and all(isinstance(x.get("figures"), dict | list) for x in c.get("totals") or [])
        and rows(c.get("totalsRemoved", []), "itemId", "viewer", "key")
        and texts(c.get("filesRemoved") or [])
        and rows(c.get("files") or [], "id", "itemId", "sha256")
        and all(whole(f.get("length")) for f in c.get("files") or [])
        # Whom a person's document is about: the sender's users, by id (link-protocol.md §4.4).
        and all(
            texts(f["meta"]["about"])
            for f in c.get("files") or []
            if isinstance(f.get("meta"), dict) and "about" in f["meta"]
        )
    )
    if not ok:
        raise ChangeError(f"Change {seq_of(c)} is not in the shape of a change.")
    required(c)


# ---------- a staged change, applied ----------


def signature_of(change: dict) -> str:
    """What the copy records a change applied by: its signature's hash, so one staged again (a
    server stopped before it deleted it) is known and taken as applied, never twice."""
    return hashlib.sha256(str(change.get("signature") or "").encode()).hexdigest()


def apply_staged(
    conn, private, way: str, link_id: str, path, files: dict, folder, at: str | None = None
) -> str | None:
    """One staged change (`changes.keep`), written into the copy in the transaction `conn` holds:
    opened with the copy's private key, its order and shape checked, its files typed from the
    blobs staged for them (`files`: by id, the blob's name in `folder`). Returns None once
    applied, or *already* for one the copy has applied before. Raises ChangeError naming the
    change, and the item or file by name, for one it can't apply."""
    with open(path, "rb") as f:
        data = b"".join(sealed.open_sealed(private, sealed.ENTRY, link_id, path.name[:-4], f))
    registry, raw = unstaged(data)
    sig = signature_of(registry)
    if conn.execute(select(copydb.Applied.c.n).where(copydb.Applied.c.sig == sig)).first():
        return "already"
    removals = raw is None
    if removals and set(registry) - PAUSED:
        raise ChangeError(
            f"Change {seq_of(registry)} holds more than removals and narrowings: a paused link "
            "takes only those."
        )
    Order.of(conn).follow(registry, removals)
    try:
        change = registry if removals else open_part(private, registry, way, raw)
    except sealed.SealError:
        raise ChangeError(
            f"Change {seq_of(registry)} does not open with this copy's key: it was sealed to "
            "another copy, or changed on its way."
        ) from None
    except ValueError:
        raise ChangeError(
            f"Change {seq_of(registry)} does not hold a change once opened."
        ) from None
    shape(change)
    # Each file's name, from the registry the source signed, kept with what was read from it.
    names = {f["id"]: f["name"] for f in registry.get("fetch") or [] if isinstance(f, dict)}
    for f in change.get("files") or []:
        if f["id"] in names and isinstance(f.get("meta") or {}, dict):
            f["meta"] = {**(f.get("meta") or {}), "fileName": names[f["id"]]}
    placed = {}
    for f in change.get("files") or []:
        blob = files.get(f["id"])
        if blob is None:
            continue  # not arrived: placed once it is (`place`)
        kind = opened_type(private, way, f["id"], folder / blob, f["sha256"])
        if kind is not None:
            placed[f["id"]] = {"fileName": blob, "contentType": kind}
    written(conn, {"change": change, "files": placed, "registryOnly": removals}, sig, at)
    return None


def opened_type(private, way: str, file_id: str, path, sha256: str) -> str | None:
    """A staged file's type, from its first bytes once opened, when the whole of it opens and
    matches the hash its change signed (S11.9.6.5); None for one that doesn't, which is not
    arrived. One that isn't a type a document may be is `application/octet-stream`, never
    shown."""
    from ..documents import sniff

    h = hashlib.sha256()
    first = None
    try:
        with open(path, "rb") as f:
            for chunk in sealed.open_sealed(private, sealed.FILE, way, file_id, f):
                if first is None:
                    first = chunk
                h.update(chunk)
    except OSError, sealed.SealError:
        return None
    if h.hexdigest() != sha256:
        return None
    return sniff((first or b"")[:16]) or "application/octet-stream"


def write(
    conn, batch: list[dict], at: str | None = None, sig: str | None = None, where=None
) -> int:
    """Opened changes, each with its files (`files`: by id, the blob's name and the type found
    from it) and whether it is a paused link's removals alone (`registryOnly`), written in order,
    each recorded applied at `at` (else now) under `sig`; returns how many. `where` gets the item
    each is writing, for a failure's reason."""
    at = at if isinstance(at, str) else clock.now().isoformat()
    for one in batch:
        change = one["change"]
        files = one.get("files") or {}
        _apply_one(conn, change, files, where if where is not None else {})
        where.pop("item", None) if where is not None else None
        if one.get("registryOnly"):
            continue  # a paused link's removals: the next change follows the one before
        conn.execute(
            copydb.Applied.insert(),
            {
                "upTo": int(change["upTo"]),
                "since": change.get("from"),
                "more": 1 if change.get("cursor") else 0,
                "appliedAt": at,
                "revision": revision_of(change),
                "sig": sig,
            },
        )
    return len(batch)


def written(conn, one: dict, sig: str | None, at: str | None = None) -> None:
    """One opened change written, a failure named by the change and the item it was writing,
    by name (S11.9.5.3)."""
    where: dict = {}
    try:
        write(conn, [one], at, sig=sig, where=where)
    except Exception as e:
        change = one["change"]
        names = {it.get("id"): it.get("name") for it in change.get("items") or []}
        item = where.get("item")
        name = one_line(str(names.get(item) or ""))[:ITEM_NAME_MOST]
        at = f" at {name}" if name else ""
        raise ChangeError(
            f"Change {seq_of(change)} cannot be written into the copy{at} ({type(e).__name__})."
        ) from None


def place(conn, private, way: str, files: dict, folder) -> dict:
    """The copy's files as the server has staged them now (`files`: by id, the blob's name):
    each not yet arrived whose blob is staged, typed from it and checked against its hash; and
    each whose blob the server dropped (refetched, or removed) not arrived again. Returns how
    many arrived, and the blobs that didn't open as their change signed them, by id, with why,
    for the server to fetch again."""
    n = 0
    bad = {}
    for r in conn.execute(ordered(select(copydb.File), "default", model=copydb.File)).all():
        blob = files.get(r.id)
        if blob is None:
            if r.fileName:
                conn.execute(
                    copydb.File.update().where(copydb.File.c.id == r.id).values(fileName="")
                )
            continue
        if blob == r.fileName:
            continue
        kind = opened_type(private, way, r.id, folder / blob, r.sha256)
        if kind is None:
            bad[r.id] = f"File {file_label(r)} is not the file its change signed."
            continue
        conn.execute(
            copydb.File.update()
            .where(copydb.File.c.id == r.id)
            .values(fileName=blob, contentType=kind)
        )
        n += 1
    return {"placed": n, "bad": bad}


def file_label(r) -> str:
    """A file's name as the copy holds it, for a reason: its own, else its id."""
    meta = json.loads(r.meta or "{}") if isinstance(r.meta, str) else {}
    name = meta.get("fileName") if isinstance(meta, dict) else None
    return one_line(str(name))[:120] if name else str(r.id)


def revision_of(change: dict) -> str | None:
    """The source's schema revision a change was read at (`release`, link-protocol.md §4.4),
    when it names one as text."""
    release = change.get("release")
    rev = release.get("revision") if isinstance(release, dict) else None
    return rev if isinstance(rev, str) else None


def _apply_totals(conn, c: dict) -> None:
    """A budget's monthly totals, kept by item, person and key, as its source worked them out
    for that person (S11.3.1.2)."""
    T = copydb.Totals
    for d in c.get("totalsRemoved") or []:
        conn.execute(
            delete(T).where(
                T.c.itemId == d["itemId"], T.c.viewer == d["viewer"], T.c.key == d["key"]
            )
        )
    for d in c.get("totals") or []:
        conn.execute(
            T.insert().prefix_with("OR REPLACE"),
            {
                "itemId": d["itemId"],
                "viewer": d["viewer"],
                "key": d["key"],
                "figures": exactjson.dumps(d["figures"], separators=(",", ":")),
            },
        )


def _apply_one(conn, c: dict, files: dict[str, dict], where: dict | None = None) -> None:
    """Apply one change. `files`: the files placed with it, by id; one it names that isn't
    among them hasn't arrived. `where` gets the item it is writing."""
    where = where if where is not None else {}
    if c.get("full"):
        for t in (copydb.Doc, copydb.File, copydb.Item, copydb.Row, copydb.Totals):
            conn.execute(delete(t))
    for item_id in c.get("whole") or []:
        # Sent whole: its rows are the ones that follow, so none it no longer sends is kept,
        # and the copy holds only what is shared (link-protocol.md §4.4.1, S11.9.1).
        conn.execute(delete(copydb.Row).where(copydb.Row.c.itemId == item_id))
    for item_id in c.get("removed") or []:
        conn.execute(delete(copydb.Row).where(copydb.Row.c.itemId == item_id))
        conn.execute(delete(copydb.Doc).where(copydb.Doc.c.itemId == item_id))
        conn.execute(delete(copydb.Totals).where(copydb.Totals.c.itemId == item_id))
        conn.execute(delete(copydb.File).where(copydb.File.c.itemId == item_id))
        conn.execute(delete(copydb.Item).where(copydb.Item.c.id == item_id))
    for n in c.get("narrowed") or []:
        # People taken off an item still shared (S11.4): hidden from them, their documents
        # gone; nothing else about it changes until the next full change.
        had = conn.execute(select(copydb.Item.c.viewers).where(copydb.Item.c.id == n["id"]))
        for (viewers,) in had.all():
            left = [v for v in json.loads(viewers) if v not in n["viewers"]]
            conn.execute(
                copydb.Item.update()
                .where(copydb.Item.c.id == n["id"])
                .values(viewers=json.dumps(left))
            )
        conn.execute(
            delete(copydb.Doc).where(
                copydb.Doc.c.itemId == n["id"], copydb.Doc.c.viewer.in_(n["viewers"])
            )
        )
        conn.execute(
            delete(copydb.Totals).where(
                copydb.Totals.c.itemId == n["id"], copydb.Totals.c.viewer.in_(n["viewers"])
            )
        )
    for it in c.get("items") or []:
        where["item"] = it["id"]
        conn.execute(delete(copydb.Item).where(copydb.Item.c.id == it["id"]))
        conn.execute(
            copydb.Item.insert(),
            {
                "id": it["id"],
                "kind": it["kind"],
                "name": one_line(str(it.get("name") or ""))[:ITEM_NAME_MOST],  # §4.4
                "ownerName": one_line(it["ownerName"])[:120],  # §4.2
                "viewers": json.dumps(it.get("viewers") or []),
                "version": it["version"],
                "asOf": c["asOf"],
            },
        )
    for r in c.get("rows") or []:
        where["item"] = r["itemId"]
        _apply_row(conn, r)
    for d in c.get("docsRemoved") or []:
        conn.execute(
            delete(copydb.Doc).where(
                copydb.Doc.c.itemId == d["itemId"],
                copydb.Doc.c.path == d["path"],
                copydb.Doc.c.viewer == d["viewer"],
            )
        )
    for d in c.get("docs") or []:
        body = d["body"]
        if d.get("append"):
            # A later piece of a long list (S11.4): its records go ahead of the older ones.
            had = conn.execute(
                select(copydb.Doc.c.body).where(
                    copydb.Doc.c.itemId == d["itemId"],
                    copydb.Doc.c.path == d["path"],
                    copydb.Doc.c.viewer == d["viewer"],
                )
            ).scalar()
            before = exactjson.loads(had) if had else {}
            body = {**before, **body, "items": body["items"] + (before.get("items") or [])}
        conn.execute(
            copydb.Doc.insert().prefix_with("OR REPLACE"),
            {
                "itemId": d["itemId"],
                "path": d["path"],
                "viewer": d["viewer"],
                "body": exactjson.dumps(body, separators=(",", ":")),
            },
        )
    _apply_totals(conn, c)
    for fid in c.get("filesRemoved") or []:
        conn.execute(delete(copydb.File).where(copydb.File.c.id == fid))
    for f in c.get("files") or []:
        placed = files.get(f["id"])
        row = {
            "id": f["id"],
            "itemId": f["itemId"],
            "length": int(f.get("length") or 0),
            "sha256": f["sha256"],
            "thumbnail": _thumbnail(f.get("thumbnail")),
            "meta": json.dumps(f.get("meta") or {}),
        }
        if placed is None:
            # Not arrived (S11.4): its row waits for the file, which is asked for again at each
            # exchange; one already here stays as it is.
            had = conn.execute(select(copydb.File.c.id).where(copydb.File.c.id == f["id"]))
            if had.first() is None:
                conn.execute(
                    copydb.File.insert(),
                    {**row, "fileName": "", "contentType": "application/octet-stream"},
                )
            else:
                conn.execute(copydb.File.update().where(copydb.File.c.id == f["id"]).values(**row))
            continue
        conn.execute(
            copydb.File.insert().prefix_with("OR REPLACE"),
            # Its type found from its bytes as it was opened, never the change's.
            {**row, "fileName": placed["fileName"], "contentType": placed["contentType"]},
        )


def _apply_row(conn, r: dict) -> None:
    """A record as its source wrote it, kept only when its `changeSeq` is above the one the
    copy holds for it, so nothing steps back (link-protocol.md §4.4.4)."""
    seq = r["row"]["changeSeq"]
    where = (
        (copydb.Row.c.itemId == r["itemId"])
        & (copydb.Row.c.tbl == r["table"])
        & (copydb.Row.c.key == r["key"])
    )
    held = conn.execute(select(copydb.Row.c.changeSeq).where(where)).scalar()
    if held is not None and held >= seq:
        return
    conn.execute(
        copydb.Row.insert().prefix_with("OR REPLACE"),
        {
            "itemId": r["itemId"],
            "tbl": r["table"],
            "key": r["key"],
            "changeSeq": seq,
            "body": exactjson.dumps(r["row"], separators=(",", ":")),
        },
    )


THUMBNAIL = re.compile(r"data:image/(jpeg|png|webp);base64,[A-Za-z0-9+/]+=*")
# The longest thumbnail kept, as text: a bound no requirement names (S11.9.6.5 and the protocol
# say only "thumbnail"), well past any this server makes, so tuning.
THUMBNAIL_MOST = 1_000_000  # pragma: no mutate


def _thumbnail(value) -> str | None:
    """A thumbnail from the source, kept only as an image's data URL (S11.9.6.5)."""
    if not isinstance(value, str):
        return None
    # How long one may be is tuning, as THUMBNAIL_MOST's own mark says.
    fits = len(value) < THUMBNAIL_MOST  # pragma: no mutate
    return value if fits and THUMBNAIL.fullmatch(value) else None

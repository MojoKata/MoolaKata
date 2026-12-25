"""Changes written into a linked copy, by its release's worker (requirements S11.9.5.3,
S11.10.1): the server in front has checked each change's signature, opened its sealed part with
the copy's private key, put the changes in order and typed and placed their receipts; the
worker writes them into the copy in its own release's schema and records them applied, in one
transaction. The copy's database is the worker's alone: the server reads none of its tables.

Its jobs (`worker.py`): `applied`, how far the copy has come, for the server's order check;
`apply`, a batch of opened changes, the last batch committing them all; `place`, receipts that
arrived after their change."""

import json
import re

from sqlalchemy import delete, func, select

from .. import clock, exactjson
from ..people import one_line
from ..store.sortings import ordered
from . import copydb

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


def newest(conn) -> int | None:
    """The number of the last change applied, which an apply names as the one it follows."""
    return conn.execute(select(func.max(copydb.Applied.c.n))).scalar()


def write(conn, batch: list[dict], at: str | None = None) -> int:
    """A batch of opened changes, each with its receipts (`files`: by id, the name and type the
    server placed it under) and whether it is a paused link's removals alone (`registryOnly`),
    written in order, each recorded applied at `at` (the server's time for the apply, else
    now); returns how many."""
    at = at if isinstance(at, str) else clock.now().isoformat()
    for one in batch:
        change = one["change"]
        files = one.get("files") or {}
        _apply_one(conn, change, files)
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
            },
        )
    return len(batch)


def place(conn, files: dict[str, dict]) -> int:
    """Receipts that arrived after their change (S11.4): each its row's file name and type, as
    the server placed it. Returns how many rows took one."""
    n = 0
    for fid, f in files.items():
        n += conn.execute(
            copydb.File.update()
            .where(copydb.File.c.id == fid)
            .values(fileName=f["fileName"], contentType=f["contentType"])
        ).rowcount
    return n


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


def _apply_one(conn, c: dict, files: dict[str, dict]) -> None:
    """Apply one change. `files`: the receipts placed with it, by id; one it names that isn't
    among them hasn't arrived."""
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
            continue
        conn.execute(
            copydb.File.insert().prefix_with("OR REPLACE"),
            # Its type found by the server from its bytes as it arrived, never the change's.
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

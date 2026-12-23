"""Changes to a linked copy (requirements S11.4, S11.9.5, link-protocol.md §4.4): each signed by
its source's link key, its contents sealed by the source to the copy's key, kept in the copy's
inbox as they came whether or not the copy is unlocked, and applied in order, in one
transaction, once it is, with every signature checked again first.

A change is JSON with two parts. The **registry**, which the receiving server keeps in its main
database: the `have` it starts from (`from`) and the source's data version it reaches (`upTo`),
the source's release (`release`), its time (`asOf`), whether it replaces the whole copy
(`full`), the items it adds or changes without their names (`items`), those removed
(`removed`), those sent whole (`whole`), how far a large change has come (`progress`) and
where its next part starts (`cursor`), and the ids of the receipts it sends (`fetch`). And
`sealed`, the rest, which only the copy opens: each item's name, its records, totals,
documents and files, and what they remove. `signature` is Ed25519 over the registry and the
SHA-256 of `sealed`, as canonical JSON (keys sorted, no spaces)."""

import contextlib
import datetime as dt
import hashlib
import json
import re
import shutil

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from sqlalchemy import delete, func, select

from .. import clock, exactjson
from ..checkpoints import checkpoint
from ..people import one_line
from ..store.entities.links import Link
from ..store.sortings import ordered
from . import copydb, sealed
from .client import NOT_SHOWN, shown
from .copy import folder, private, private_key
from .keys import b64, unb64

MAX_CHANGES = 1000
MAX_BYTES = 500 * 1024 * 1024


class ChangeError(Exception):
    pass


def seq_of(change: dict) -> str:
    """How far a change reaches (`upTo`) as this server's reasons quote it: the peer chose it,
    so only as `shown` keeps it (S13.7.9)."""
    return shown(str(change.get("upTo")), NOT_SHOWN)


REGISTRY = (
    "from",
    "upTo",
    "release",
    "asOf",
    "full",
    "items",
    "removed",
    "progress",
    "cursor",
    "fetch",
    "whole",
)
# A paused link's change (link-protocol.md §4.3.6): the items no longer shared, and those
# still shared whose people some were taken off (`narrowed`), nothing more.
PAUSED = frozenset({"upTo", "asOf", "removed", "narrowed", "signature"})
CONTENTS = (
    "names",
    "rows",
    "totals",
    "totalsRemoved",
    "docs",
    "docsRemoved",
    "files",
    "filesRemoved",
)


def _named(v) -> bool:
    return isinstance(v, str) and bool(one_line(v))


def _whole(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def required(change: dict) -> None:
    """What every change carries (link-protocol.md §4.4): when it was read, and each item's
    kind, owner's name and version. A change without any of them is refused whole, before any
    of it is kept, never filled in (R3.11, S11.9.5.3)."""
    try:
        dt.datetime.fromisoformat(change.get("asOf"))
    except TypeError, ValueError:
        raise ChangeError(f"change {seq_of(change)} comes without when it was read") from None
    # How far it reaches, and the `have` it starts from, or none for everything (§4.4).
    since = change.get("from")
    if not _whole(change.get("upTo")) or not (since is None or _whole(since)):
        raise ChangeError(f"change {seq_of(change)} doesn't say how far it reaches")
    items = change.get("items") or []
    if not all(isinstance(it, dict) and isinstance(it.get("kind"), str) for it in items):
        raise ChangeError(f"change {seq_of(change)} has an item without its kind")
    if not all(_named(it.get("ownerName")) and _whole(it.get("version")) for it in items):
        raise ChangeError(f"change {seq_of(change)} has an item without its version or owner")


def _canonical(change: dict) -> bytes:
    body = {k: v for k, v in change.items() if k not in ("signature", "sealed")}
    if change.get("sealed"):
        body["sealed"] = hashlib.sha256(unb64(change["sealed"])).hexdigest()
    return exactjson.dumps(body, sort_keys=True, separators=(",", ":")).encode()


def seal_part(part: dict, copy_key: bytes | None, direction: str) -> dict:
    """A change as it travels: its registry in the open, and the rest sealed to the receiving
    copy's key, or left out when that copy has no key yet."""
    out = {k: part[k] for k in REGISTRY if k in part}
    out["items"] = [{k: v for k, v in it.items() if k != "name"} for it in part.get("items") or []]
    out["fetch"] = [f["id"] for f in part.get("files") or []] if copy_key else []
    if copy_key:
        inner = {k: part.get(k) or [] for k in CONTENTS if k != "names"}
        inner["names"] = {it["id"]: it.get("name") or "" for it in part.get("items") or []}
        raw = exactjson.dumps(inner, separators=(",", ":")).encode()
        out["sealed"] = b64(
            b"".join(sealed.seal(copy_key, sealed.CHANGE, direction, str(part["upTo"]), [raw]))
        )
    return out


def open_part(private, change: dict, direction: str, raw_sealed: bytes) -> dict:
    """A change's sealed contents, opened with the copy's key, merged with its registry: names
    back on their items."""
    import io

    inner = exactjson.loads(
        b"".join(
            sealed.open_sealed(
                private, sealed.CHANGE, direction, str(change.get("upTo")), io.BytesIO(raw_sealed)
            )
        )
    )
    names = inner.get("names") or {}
    out = {**change, **{k: inner.get(k) or [] for k in CONTENTS if k != "names"}}
    out["items"] = [{**it, "name": names.get(it["id"], "")} for it in change.get("items") or []]
    return out


def sign(key: Ed25519PrivateKey, change: dict) -> dict:
    return {**change, "signature": b64(key.sign(_canonical(change)))}


def verify(public: bytes, change: dict) -> None:
    try:
        Ed25519PublicKey.from_public_bytes(public).verify(
            unb64(change.get("signature", "")), _canonical(change)
        )
    except InvalidSignature, ValueError:
        raise ChangeError(f"change {seq_of(change)} fails its signature check") from None


def inbox(data_dir, link_id: str):
    return folder(data_dir, link_id) / "inbox"


# A linked item's own name is kept as long as a local account's or plan's may be, so it
# shows as theirs do (link protocol §4.4).
ITEM_NAME_MOST = 80

ENTRY = ".mke"  # beside each waiting change: its registry and local names, sealed


def waiting(data_dir, link_id: str) -> list:
    return sorted(inbox(data_dir, link_id).glob("*.mks"))  # none for a folder not there


def keep(d, link_id: str, name: str, change: dict, local: dict | None, public: bytes) -> None:
    """One change in the inbox `d`, as it came: its sealed part, and beside it its registry
    and what this side added, sealed to the copy's key as the change is, so who shares what,
    with whom and since when is never in the clear on the disk (S11.9.1, S11.9.10)."""
    registry = {k: v for k, v in change.items() if k != "sealed"}
    entry = exactjson.dumps({"change": registry, "local": local or {}}, separators=(",", ":"))
    sealed.write(
        d / f"{name}{ENTRY}", sealed.seal(public, sealed.ENTRY, link_id, name, [entry.encode()])
    )
    # A paused link's change has no sealed part (link-protocol.md §4.3.6): an empty one.
    sealed.write(d / f"{name}.mks", [unb64(change["sealed"])] if change.get("sealed") else [])


def enqueue(srv, link_id: str, change: dict, local: dict | None = None) -> bool:
    """Keep a signed change's sealed part in the inbox as it came, beside its registry and
    what this side added (the random names its receipts were written under, or that it is a
    paused link's removals alone); apply it at once if the copy is unlocked. Returns False
    when the inbox overflowed and was discarded: the next pull asks for everything."""
    with srv.db.read(unscoped="links.changes: enqueue") as s:
        link = s.get(Link, link_id)
        public = unb64(link.copyPublicKey) if link and link.copyPublicKey else None
    if public is None or not (change.get("sealed") or (local or {}).get("registryOnly")):
        return True  # no copy yet: nothing is kept until its access key is made
    d = private(srv.config.data_dir, link_id, "inbox")
    have = waiting(srv.config.data_dir, link_id)
    seq = int(have[-1].stem) + 1 if have else 1
    name = f"{seq:010d}"
    keep(d, link_id, name, change, local, public)
    have = waiting(srv.config.data_dir, link_id)
    if len(have) > MAX_CHANGES or sum(p.stat().st_size for p in have) > MAX_BYTES:
        for p in have:
            p.unlink(missing_ok=True)
            p.with_suffix(ENTRY).unlink(missing_ok=True)
        with srv.db.tx(unscoped="links.changes: enqueue") as s:
            row = s.get(Link, link_id)
            row.needsFull, row.inboxAsOf = True, None
        return False
    with srv.db.tx(unscoped="links.changes: enqueue") as s:
        row = s.get(Link, link_id)
        row.inboxAsOf = _as_of(change) or row.inboxAsOf
    if srv.copies.get(link_id, for_person=False) is not None:
        apply(srv, link_id)
    return True


def _as_of(change: dict) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(change["asOf"])
    except KeyError, ValueError, TypeError:
        return None


def apply(srv, link_id: str) -> int:
    """Apply the inbox to the unlocked copy: every change opened and its signature checked,
    then all of them in one transaction; applied files are deleted. A change that fails stops
    the apply and is reported on the link. One apply of a copy at a time: an unlock's and a
    pull's may start together, and the second waits, then finds the first's changes applied
    and gone, so none is applied twice (S11.9.5.3)."""
    with srv.copies.applying(link_id):
        return _apply(srv, link_id)


def _apply(srv, link_id: str) -> int:
    o = srv.copies.get(link_id, for_person=False)
    if o is None:
        return 0
    files = waiting(srv.config.data_dir, link_id)
    if not files:
        return 0
    from .keys import direction, fingerprint, public_of

    with srv.db.read(unscoped="links.changes: apply") as s:
        peer = unb64(s.get(Link, link_id).peerKey)
        way = direction(fingerprint(peer), fingerprint(public_of(s, srv.keys.secrets)))
    priv = private_key(bytes(o.key))
    with o.engine.connect() as conn:
        last = conn.execute(
            ordered(select(copydb.Applied), "newest first", model=copydb.Applied).limit(1)
        ).first()
        done = conn.execute(
            select(func.max(copydb.Applied.c.upTo)).where(copydb.Applied.c.more == 0)
        ).scalar()
    order = _Order(done or 0, last)
    revision = last.revision if last is not None else None
    changes = []
    try:
        for p in files:
            with open(p.with_suffix(ENTRY), "rb") as f:
                entry = exactjson.loads(
                    b"".join(sealed.open_sealed(priv, sealed.ENTRY, link_id, p.stem, f))
                )
            raw = p.read_bytes()
            change, local = entry["change"], entry.get("local") or {}
            # A paused link's removals and narrowings alone (link-protocol.md §4.3.6): no
            # sealed part, and the sequence of the last change sent, which it doesn't move.
            removals = bool(local.get("registryOnly"))
            if removals and (raw or set(change) - PAUSED):
                raise ChangeError(
                    f"change {seq_of(change)} holds more than removals and narrowings"
                )
            verify(peer, {**change, "sealed": b64(raw)})
            # A change from a later revision than the copy's is applied once that release's
            # worker has migrated the copy (S11.9.11, link-protocol.md §5.5).
            revision = _migrated(srv, link_id, change, revision)
            # Each must follow the last applied, so an older change put back is refused: `from`
            # and `upTo` are the source's, signed and sealed with the change (S11.9.5.3).
            order.follow(change, removals)
            opened = change if removals else open_part(priv, change, way, raw)
            _shape(opened)
            changes.append((opened, local))
            checkpoint("apply.opened")
    except (
        sealed.SealError,
        ChangeError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        OSError,
    ) as e:
        # Nothing of the inbox is applied: it is set aside, the failure recorded on the link,
        # and the next pull asks for everything (S11.9.5.3). Another error's words may quote
        # what the peer sent, so only as `shown` keeps them (S13.7.9).
        why = str(e) if isinstance(e, ChangeError) else shown(str(e), type(e).__name__)
        aside = folder(srv.config.data_dir, link_id) / "set-aside"
        shutil.rmtree(aside, ignore_errors=True)
        private(srv.config.data_dir, link_id, "set-aside")
        for f in files:
            for part in (f, f.with_suffix(ENTRY)):
                with contextlib.suppress(OSError):
                    part.rename(aside / part.name)
        with srv.db.tx(unscoped="links.changes: apply") as s:
            row = s.get(Link, link_id)
            row.lastError = f"A pulled change can't be applied, so everything is asked for: {why}"
            row.needsFull, row.inboxAsOf = True, None
        raise ChangeError(why) from None
    receipts_dir = folder(srv.config.data_dir, link_id) / "receipts"
    lost: list[str] = []
    with o.engine.begin() as conn:
        for change, local in changes:
            names = local.get("fileNames") or {}
            # A receipt whose file is gone (whatever took it) is one not yet arrived, asked
            # for again (S11.4), never a row naming a file that isn't there.
            lost += [fid for fid, n in names.items() if not (receipts_dir / n).is_file()]
            names = {fid: n for fid, n in names.items() if (receipts_dir / n).is_file()}
            types = {fid: _type_of(priv, way, fid, receipts_dir / n) for fid, n in names.items()}
            for name in _apply_one(conn, change, names, types):
                (receipts_dir / name).unlink(missing_ok=True)
            if local.get("registryOnly"):
                continue  # a paused link's removals: the next change follows the one before
            conn.execute(
                copydb.Applied.insert(),
                {
                    "upTo": int(change["upTo"]),
                    "since": change.get("from"),
                    "more": 1 if change.get("cursor") else 0,
                    "appliedAt": clock.now().isoformat(),
                    "revision": _revision_of(change),
                },
            )
    for p in files:
        p.unlink(missing_ok=True)
        p.with_suffix(ENTRY).unlink(missing_ok=True)
    with srv.db.tx(unscoped="links.changes: apply") as s:
        s.get(Link, link_id).inboxAsOf = None
        from ..store.entities.links import LinkFile
        from .receive import _missing

        for fid in lost:
            if _missing(s, link_id, fid) is None:
                s.add(LinkFile(linkId=link_id, fileId=fid, missedAt=clock.now()))
    from .receive import place_arrived

    place_arrived(srv, link_id)
    return len(changes)


def _revision_of(change: dict) -> str | None:
    """The source's schema revision a change was read at (`release`, link-protocol.md §4.4),
    when it names one as text."""
    release = change.get("release")
    rev = release.get("revision") if isinstance(release, dict) else None
    return rev if isinstance(rev, str) else None


def _migrated(srv, link_id: str, change: dict, revision: str | None) -> str | None:
    """Before a change from a later revision than the copy's (`revision`, that of the last change
    applied), the worker for its release migrates the copy (S11.9.11); returns the revision the
    copy is at for the next change. Revisions are numbered, so later is larger."""
    rev = _revision_of(change)
    if rev is None:
        return revision
    if revision is not None and _rank(rev) > _rank(revision):
        from . import workers

        with srv.db.read(unscoped="links.changes: migrate") as s:
            link = s.get(Link, link_id)
        workers.migrate(srv, link, change["release"])
    return rev


def _rank(revision: str) -> tuple[int, str]:
    """A revision's place: its number, or, for one that isn't a number, after every number."""
    return (int(revision), "") if revision.isdigit() else (10**9, revision)


class _Order:
    """Changes in the order their source made them (S11.9.5.3): a change starts from the `upTo`
    the last one applied whole reached, or replaces everything from one at least as new; a
    part of a change under way follows the part before it; a paused link's removals are at
    least as new as the last change applied whole."""

    def __init__(self, done: int, last):
        self.done = done  # the `upTo` of the last change applied whole
        self.last = last  # the last part applied: its upTo, from, and whether more follow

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
                f"change {seq_of(change)} doesn't follow the last one applied "
                f"({shown(str(self.done), NOT_SHOWN)}); if the other server was restored from a "
                "backup, reset the copy"
            )
        if removals:
            return
        more = bool(change.get("cursor"))
        self.last = _Applied(up_to, since, more)
        if not more:
            self.done = up_to


class _Applied:
    def __init__(self, up_to: int, since, more: bool):
        self.upTo, self.since, self.more = up_to, since, more


def _shape(c: dict) -> None:
    """A change's shape, checked before any of it is applied: a signed change that isn't one
    is refused here, never part-way through the copy's transaction (S11.9.5.3)."""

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
    )
    if not ok:
        raise ChangeError(f"change {seq_of(c)} isn't in the shape of a change")
    required(c)


def _type_of(private, way: str, file_id: str, path) -> str:
    """A linked receipt's type, from its first bytes once the copy opens them, never from what
    the change calls it (S11.9.6.5); one that isn't a receipt's type is unknown, and never
    shown."""
    from ..receipts import sniff

    try:
        with open(path, "rb") as f:
            # Its first chunk: an empty file's is empty, as `seal` always writes a last one.
            first = next(sealed.open_sealed(private, sealed.RECEIPT, way, file_id, f))
    except OSError, sealed.SealError:
        return "application/octet-stream"
    return sniff(first[:16]) or "application/octet-stream"


def received_type(srv, o, link_id: str, file_id: str, path) -> str:
    """`_type_of` for a receipt that arrived after its change, the copy `o` open."""
    from .keys import direction, fingerprint, public_of

    with srv.db.read(unscoped="links.changes: received type") as s:
        peer = unb64(s.get(Link, link_id).peerKey)
        way = direction(fingerprint(peer), fingerprint(public_of(s, srv.keys.secrets)))
    return _type_of(private_key(bytes(o.key)), way, file_id, path)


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


def _apply_one(conn, c: dict, names: dict[str, str], types: dict[str, str]) -> list[str]:
    """Apply one change; returns the sealed files it leaves unnamed, to delete."""
    gone: list[str] = []
    if c.get("full"):
        gone += list(
            conn.execute(
                ordered(select(copydb.File.c.fileName), "default", model=copydb.File)
            ).scalars()
        )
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
        gone += list(
            conn.execute(select(copydb.File.c.fileName).where(copydb.File.c.id == fid)).scalars()
        )
        conn.execute(delete(copydb.File).where(copydb.File.c.id == fid))
    for f in c.get("files") or []:
        if f["id"] not in names:
            # Not arrived (S11.4): its row waits for the file, which is asked for again at each
            # exchange; one already here stays as it is.
            had = conn.execute(select(copydb.File.c.id).where(copydb.File.c.id == f["id"]))
            if had.first() is None:
                conn.execute(
                    copydb.File.insert(),
                    {
                        "id": f["id"],
                        "itemId": f["itemId"],
                        "fileName": "",
                        "contentType": "application/octet-stream",
                        "length": int(f.get("length") or 0),
                        "sha256": f["sha256"],
                        "thumbnail": _thumbnail(f.get("thumbnail")),
                        "meta": json.dumps(f.get("meta") or {}),
                    },
                )
            continue
        gone += list(
            conn.execute(
                select(copydb.File.c.fileName).where(copydb.File.c.id == f["id"])
            ).scalars()
        )
        conn.execute(
            copydb.File.insert().prefix_with("OR REPLACE"),
            {
                "id": f["id"],
                "itemId": f["itemId"],
                "fileName": names[f["id"]],
                # Found from its bytes as it arrived, never the type the change names.
                "contentType": types.get(f["id"], "application/octet-stream"),
                "length": int(f.get("length") or 0),
                "sha256": f["sha256"],
                "thumbnail": _thumbnail(f.get("thumbnail")),
                "meta": json.dumps(f.get("meta") or {}),
            },
        )
    # A row whose file never arrived ("") has none to delete.
    return [g for g in gone if g and g not in names.values()]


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

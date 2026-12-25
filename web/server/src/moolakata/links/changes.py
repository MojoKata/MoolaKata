"""Changes to a linked copy (requirements S11.4, S11.9.5, link-protocol.md §4.4): each signed by
its source's link key, its contents sealed by the source to the copy's key, kept in the copy's
inbox as they came whether or not the copy is unlocked, and applied in order, in one
transaction, once it is and a worker can run its release (S11.10.4): this server checks every
signature again, opens each sealed part with the copy's key, checks the order and types the
receipts; the copy's worker writes them into the copy (`copyapply.py`).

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
import shutil

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from sqlalchemy import select

from .. import clock, exactjson
from ..checkpoints import checkpoint
from ..people import one_line
from ..store.entities.links import Link
from ..store.sortings import ordered
from . import sealed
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
    paused link's removals alone); apply it at once if the copy is unlocked and a worker can
    run its release. Returns True."""
    with srv.db.read(unscoped="links.changes: enqueue") as s:
        link = s.get(Link, link_id)
        public = unb64(link.copyPublicKey) if link and link.copyPublicKey else None
    if public is None or not (change.get("sealed") or (local or {}).get("registryOnly")):
        return True  # no copy yet: nothing is kept until its access key is made
    d = private(srv.config.data_dir, link_id, "inbox")
    have = waiting(srv.config.data_dir, link_id)
    seq = int(have[-1].stem) + 1 if have else 1
    name = f"{seq:010d}"
    # At the inbox's cap nothing is discarded: the exchanges ask for the registry alone until
    # the inbox is applied (S11.9.5.4, `workers.blocked`), so a change on its way is kept too.
    keep(d, link_id, name, change, local, public)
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
    """Apply the inbox once the copy is unlocked and a worker can run its release (S11.9.5.3,
    S11.10.4): every change's signature checked, its sealed part opened with the copy's key, its
    order checked against how far the copy has come and its receipts typed, here; then all of
    them handed to the worker in order, which writes them into the copy in its release's schema
    in one transaction. Applied files are deleted. A change that fails sets the inbox aside and
    is reported on the link; until both hold, the inbox waits. One apply of a copy at a time: an
    unlock's and a pull's may start together, and the second waits, then finds the first's
    changes applied and gone, so none is applied twice. Its receipts are named only in the inbox
    until it is applied, so the copy's sweep waits for it (filestore.py)."""
    from .copies import receipt_files

    with receipt_files(srv, link_id).busy(), srv.copies.applying(link_id):
        return _apply(srv, link_id)


def apply_waiting(srv, link_id: str) -> int:
    """What waits in the inbox applied, now that a worker may run for it (S11.10.4); a change
    that fails is reported on the link, as an unlock's is."""
    if not waiting(srv.config.data_dir, link_id):
        return 0
    try:
        return apply(srv, link_id)
    except ChangeError:
        return 0


def _apply(srv, link_id: str) -> int:
    from . import workers
    from .copies import receipt_files
    from .keys import direction, fingerprint, public_of

    o = srv.copies.get(link_id, for_person=False)
    if o is None:
        return 0
    files = waiting(srv.config.data_dir, link_id)
    if not files:
        return 0
    with srv.db.read(unscoped="links.changes: apply") as s:
        link = s.get(Link, link_id)
        peer = unb64(link.peerKey)
        way = direction(fingerprint(peer), fingerprint(public_of(s, srv.keys.secrets)))
    try:
        w = workers.opened(srv, link)
    except workers.WindowError:
        return 0  # no worker can run its release yet, or open the copy: the inbox waits
    order = _order_of(w.job("applied", link=link_id))
    if order is None:
        return 0  # its worker answered in no shape this server reads: the inbox waits
    after = order.last.n if order.last is not None else None
    priv = private_key(bytes(o.key))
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
        # Another error's words may quote what the peer sent, so only as `shown` keeps them
        # (S13.7.9).
        why = str(e) if isinstance(e, ChangeError) else shown(str(e), type(e).__name__)
        _set_aside(srv, link_id, files, why)
        raise ChangeError(why) from None
    receipts_dir = folder(srv.config.data_dir, link_id) / "receipts"
    batch = []
    for change, local in changes:
        # A receipt whose file is gone (whatever took it) is one not yet arrived, asked for
        # again (S11.4), never a row naming a file that isn't there. One here is typed from
        # its bytes, never from what the change calls it (S11.9.6.5).
        names = {
            fid: n
            for fid, n in (local.get("fileNames") or {}).items()
            if (receipts_dir / n).is_file()
        }
        placed = {
            fid: {"fileName": n, "contentType": _type_of(priv, way, fid, receipts_dir / n)}
            for fid, n in names.items()
        }
        batch.append(
            {"change": change, "files": placed, "registryOnly": bool(local.get("registryOnly"))}
        )
    failed = _written(w, link_id, after, batch)
    if failed == workers.NOT_STARTED:
        return 0  # its worker couldn't start: the inbox waits for the next try
    if failed is not None:
        why = f"its copy's worker couldn't apply it: {failed}"
        _set_aside(srv, link_id, files, why)
        raise ChangeError(why)
    gone = _recorded(srv, link_id, batch)
    for p in files:
        p.unlink(missing_ok=True)
        p.with_suffix(ENTRY).unlink(missing_ok=True)
    store = receipt_files(srv, link_id)
    for name in gone:
        store.remove(name)
    with srv.db.tx(unscoped="links.changes: apply") as s:
        s.get(Link, link_id).inboxAsOf = None
    from .receive import _place

    _place(srv, link_id)
    return len(changes)


def _set_aside(srv, link_id: str, files: list, why: str) -> None:
    """Nothing of the inbox is applied: it is set aside, the failure recorded on the link, and
    the next pull asks for everything (S11.9.5.3)."""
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


def _order_of(out) -> _Order | None:
    """How far the copy has come, as its worker answered it (`copyapply.applied`), for the
    order check; None for an answer in no shape this server reads."""

    def whole(v) -> bool:
        return isinstance(v, int) and not isinstance(v, bool)

    if not isinstance(out, dict) or "error" in out or not whole(out.get("done")):
        return None
    last = out.get("last")
    if last is None:
        return _Order(out["done"], None)
    if not (
        isinstance(last, dict)
        and whole(last.get("n"))
        and whole(last.get("upTo"))
        and (last.get("since") is None or whole(last.get("since")))
        and isinstance(last.get("more"), bool)
    ):
        return None
    return _Order(out["done"], _Applied(last["upTo"], last["since"], last["more"], last["n"]))


def _batches(batch: list[dict]) -> list[list[dict]]:
    """The changes in batches of about APPLY_BATCH bytes of JSON each, in order, so none
    passes the worker's frame; a change larger than that goes alone."""
    from .workers import APPLY_BATCH

    out: list[list[dict]] = [[]]
    size = 0
    for one in batch:
        n = len(exactjson.dumps(one, separators=(",", ":")))
        if out[-1] and size + n > APPLY_BATCH:
            out.append([])
            size = 0
        out[-1].append(one)
        size += n
    return out


def _written(w, link_id: str, after: int | None, batch: list[dict]) -> str | None:
    """The changes handed to the worker, a batch a job, in one transaction its last batch
    commits, which starts only if the copy is still where it was read (`after`); None once they
    are, else why not. A batch that fails rolls back those before it, as a worker that stops
    does."""
    from .workers import APPLY_LIMIT

    parts = _batches(batch)
    at = clock.now().isoformat()
    for i, part in enumerate(parts):
        out = w.job(
            "apply",
            limit=APPLY_LIMIT,
            link=link_id,
            after=after,
            changes=part,
            last=i == len(parts) - 1,
            appliedAt=at,
        )
        if "error" in out:
            return str(out["error"])
    return None


def _recorded(srv, link_id: str, batch: list[dict]) -> list[str]:
    """What the applied changes did to the copy's receipts, kept in `LinkFile`, from which this
    server serves them without reading the copy (S11.9.6.4): each receipt's item, file name,
    type, length and hash, in the order the worker applied them. Returns the receipts' files no
    row names any more, to delete."""
    from ..store.entities.links import LinkFile

    gone: list[str] = []
    now = clock.now()
    with srv.db.tx(unscoped="links.changes: apply") as s:
        rows = {
            r.fileId: r
            for r in s.scalars(
                ordered(select(LinkFile).where(LinkFile.linkId == link_id), "default")
            )
        }

        def drop(fid: str) -> None:
            r = rows.pop(fid)
            if r.fileName:
                gone.append(r.fileName)
            s.delete(r)
            s.flush()  # gone before a change sends it again under the same id

        for one in batch:
            c, placed = one["change"], one["files"]
            if c.get("full"):
                # Everything replaced: a receipt it sends again starts over, its file in the
                # copy gone but one fetched after the change it came with kept to place, with
                # what its fetches came to; any other goes.
                again = {f["id"] for f in c.get("files") or []}
                for fid in list(rows):
                    r = rows[fid]
                    if fid not in again:
                        drop(fid)
                    elif r.contentType is not None:
                        gone.append(r.fileName)
                        r.fileName = r.contentType = None
            removed = set(c.get("removed") or [])
            for fid in [fid for fid, r in rows.items() if r.itemId in removed]:
                drop(fid)
            for fid in c.get("filesRemoved") or []:
                if fid in rows:
                    drop(fid)
            for f in c.get("files") or []:
                r, p = rows.get(f["id"]), placed.get(f["id"])
                if p is None and r is not None and r.contentType is not None:
                    continue  # in the copy already: it stays as it is
                if r is None:
                    r = rows[f["id"]] = LinkFile(linkId=link_id, fileId=f["id"])
                    s.add(r)
                if p is not None:
                    if r.fileName and r.fileName != p["fileName"]:
                        gone.append(r.fileName)
                    r.fileName, r.contentType = p["fileName"], p["contentType"]
                    r.missedAt, r.error, r.tries = None, None, 0
                else:
                    # Not arrived: asked for again at each exchange (S11.4), unless its file
                    # came after its change already, to be placed once the change is applied.
                    r.missedAt = r.missedAt or now
                r.itemId, r.length, r.sha256 = f["itemId"], int(f.get("length") or 0), f["sha256"]
        named = {r.fileName for r in rows.values() if r.fileName}
    return [g for g in gone if g not in named]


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
    def __init__(self, up_to: int, since, more: bool, n: int | None = None):
        self.upTo, self.since, self.more, self.n = up_to, since, more, n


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

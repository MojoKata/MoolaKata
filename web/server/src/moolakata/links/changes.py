"""Changes to a linked copy (requirements S11.4, S11.9.5, link-protocol.md §4.4): each signed by
its source's link key, its contents sealed by the source to the copy's key, staged in the copy's
hand-off inbox as they came whether or not the copy is unlocked, and handed to the copy's worker
in order once it is and a worker can run its release (S11.10.4). This server checks each
change's signature and its registry as it arrives, and never opens its sealed part: the worker
opens it, checks its shape and its order, and writes it into the copy (`copyapply.py`).

A change is JSON with two parts. The **registry**, which the receiving server keeps in its main
database: the `have` it starts from (`from`) and the source's data version it reaches (`upTo`),
the source's release (`release`), its time (`asOf`), whether it replaces the whole copy
(`full`), the items it adds or changes without their names (`items`), those removed
(`removed`), those sent whole (`whole`), how far a large change has come (`progress`) and
where its next part starts (`cursor`), the files it sends, each by its id, name, sealed length
and sealed SHA-256 (`fetch`), and those it removes (`filesRemoved`). And `sealed`, the rest,
which only the copy opens: each item's name, its records, totals, documents and files' rows,
and what they remove. `signature` is Ed25519 over the registry and the SHA-256 of `sealed`, as
canonical JSON (keys sorted, no spaces)."""

import contextlib
import datetime as dt
import hashlib
import shutil

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from .. import clock, exactjson, said
from ..checkpoints import checkpoint
from ..people import one_line
from ..store.entities.links import Link
from . import sealed
from .client import NOT_SHOWN, shown
from .copy import handoff, private, server_folder
from .keys import b64, unb64

MAX_CHANGES = 1000
MAX_BYTES = 500 * 1024 * 1024
# How many times a worker may stop mid-apply on one change before the change is set aside, as
# one it can't apply (S11.9.5.3).
DEATHS = 3


class ChangeError(Exception):
    """A change or a file refused, by its code and values, its words the table's (S17.3.11);
    or a copy's worker's, which runs its own release, said as they came (`said`)."""

    def __init__(self, code: str, said: str | None = None, **values) -> None:
        super().__init__(code)
        self.code, self.said, self.values = code, said, values

    def __str__(self) -> str:
        from .. import words

        return self.said if self.said is not None else words.text(self.code, self.values)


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
    "filesRemoved",
    "whole",
)
# A paused link's change (link-protocol.md §4.3.6): the items no longer shared, those still
# shared whose people some were taken off (`narrowed`), and the files of the items removed,
# nothing more.
PAUSED = frozenset({"upTo", "asOf", "removed", "narrowed", "filesRemoved", "signature"})
CONTENTS = (
    "names",
    "rows",
    "totals",
    "totalsRemoved",
    "docs",
    "docsRemoved",
    "files",
)
# A file's name as a registry names it: one line, cut there, as an owner's name is (§4.2).
FILE_NAME_MOST = 120


def _named(v) -> bool:
    return isinstance(v, str) and bool(one_line(v))


def _whole(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _hex64(v) -> bool:
    return isinstance(v, str) and len(v) == 64 and all(c in "0123456789abcdef" for c in v)


def _fetch_ok(f) -> bool:
    """A file a registry names to fetch: its id, its name, and the sealed length and SHA-256 of
    the blob that crosses (link-protocol.md §4.4)."""
    from .sealed import FILE_ID

    return (
        isinstance(f, dict)
        and isinstance(f.get("id"), str)
        # Its id names its staged blob on disk (S11.9.1): one that is not safe as a name is
        # refused with the registry.
        and bool(FILE_ID.fullmatch(f["id"]))
        and isinstance(f.get("name"), str)
        and _whole(f.get("sealedLength"))
        and f["sealedLength"] >= 0
        and _hex64(f.get("sealedSha256"))
    )


def required(change: dict) -> None:
    """What every change's registry carries (link-protocol.md §4.4): when it was read, how far
    it reaches, each item's kind, owner's name and version, and each file to fetch as a
    registry names one. A change without any of them is refused whole, before any of it is
    kept, never filled in (R3.11, S11.9.5.3)."""
    seq = seq_of(change)
    try:
        dt.datetime.fromisoformat(change.get("asOf"))
    except TypeError, ValueError:
        raise ChangeError("change-read-time-missing", seq=seq) from None
    # How far it reaches, and the `have` it starts from, or none for everything (§4.4).
    since = change.get("from")
    if not _whole(change.get("upTo")) or not (since is None or _whole(since)):
        raise ChangeError("change-reach-missing", seq=seq)
    items = change.get("items") or []
    if not all(isinstance(it, dict) and isinstance(it.get("kind"), str) for it in items):
        raise ChangeError("change-item-kind-missing", seq=seq)
    if not all(_named(it.get("ownerName")) and _whole(it.get("version")) for it in items):
        raise ChangeError("change-item-owner-missing", seq=seq)
    fetch = change.get("fetch") or []
    if not isinstance(fetch, list) or not all(_fetch_ok(f) for f in fetch):
        raise ChangeError("change-fetch-invalid", seq=seq)
    gone = change.get("filesRemoved") or []
    if not isinstance(gone, list) or not all(isinstance(x, str) for x in gone):
        raise ChangeError("change-removed-id-missing", seq=seq)


def file_name(f: dict) -> str:
    """A file's name as a registry gives it, on one line and cut to its bound, for the link's
    reasons; the peer chose it, so its tags stripped as `shown` keeps a text (S13.7.9), and *a
    file* when it gives none that it keeps."""
    return shown(one_line(str(f.get("name") or ""))[:FILE_NAME_MOST], "a file")


def _canonical(change: dict) -> bytes:
    body = {k: v for k, v in change.items() if k not in ("signature", "sealed")}
    if change.get("sealed"):
        body["sealed"] = hashlib.sha256(unb64(change["sealed"])).hexdigest()
    return exactjson.dumps(body, sort_keys=True, separators=(",", ":")).encode()


def seal_part(part: dict, copy_key: bytes | None, direction: str) -> dict:
    """A change as it travels: its registry in the open, and the rest sealed to the receiving
    copy's key, or left out when that copy has no key yet. The files to fetch are the part's
    own `fetch`, each with its sealed length and hash (`parts.py`)."""
    out = {k: part[k] for k in REGISTRY if k in part}
    out["items"] = [{k: v for k, v in it.items() if k != "name"} for it in part.get("items") or []]
    out["fetch"] = list(part.get("fetch") or []) if copy_key else []
    out["filesRemoved"] = list(part.get("filesRemoved") or [])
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
    back on their items. Only the copy's worker opens one (S11.10.1)."""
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
        raise ChangeError("change-unsigned", seq=seq_of(change)) from None


# ---------- the hand-off inbox (S11.9.5) ----------


def inbox(data_dir, link_id: str):
    return handoff(data_dir, link_id, "inbox")


STAGED = ".mkc"  # one change waiting, as it came, sealed to the copy's key


def waiting(data_dir, link_id: str) -> list:
    return sorted(inbox(data_dir, link_id).glob(f"*{STAGED}"))  # none for a folder not there


def staged(change: dict) -> bytes:
    """A change as it waits in the inbox, before it is sealed to the copy's key: its registry
    and signature, then its sealed part's bytes as they came, untouched (link-protocol.md
    §4.4.4). A paused link's change has no sealed part."""
    registry = {k: v for k, v in change.items() if k != "sealed"}
    head = exactjson.dumps(
        {"change": registry, "sealed": bool(change.get("sealed"))}, separators=(",", ":")
    ).encode()
    raw = unb64(change["sealed"]) if change.get("sealed") else b""
    return len(head).to_bytes(4, "big") + head + raw


def unstaged(data: bytes) -> tuple[dict, bytes | None]:
    """A waiting change as `staged` wrote it: its registry with its signature, and its sealed
    part's bytes, or None for a paused link's."""
    n = int.from_bytes(data[:4], "big")
    head = exactjson.loads(data[4 : 4 + n])
    return head["change"], (data[4 + n :] if head.get("sealed") else None)


def keep(d, link_id: str, name: str, change: dict, public: bytes) -> None:
    """One change in the inbox `d`, as it came, sealed to the copy's key whole, so who shares
    what, with whom and since when is never in the clear on the disk (S11.9.1, S11.9.10)."""
    sealed.write(
        d / f"{name}{STAGED}", sealed.seal(public, sealed.ENTRY, link_id, name, [staged(change)])
    )


def enqueue(srv, link_id: str, change: dict) -> bool:
    """Stage a signed change in the inbox as it came, whether or not the copy is unlocked; hand
    it to the copy's worker at once if the copy is unlocked and a worker can run its release.
    Returns True."""
    with srv.db.read(unscoped="links.changes: enqueue") as s:
        link = s.get(Link, link_id)
        public = unb64(link.copyPublicKey) if link and link.copyPublicKey else None
    removals = not change.get("sealed") and set(change) <= PAUSED
    if public is None or not (change.get("sealed") or removals):
        return True  # no copy yet, or a registry alone: nothing is staged
    d = private(srv.config.data_dir, link_id, "handoff", "inbox")
    have = waiting(srv.config.data_dir, link_id)
    seq = int(have[-1].name.split(".")[0]) + 1 if have else 1
    # At the inbox's cap nothing is discarded: the exchanges ask for the registry alone until
    # the inbox is applied (S11.9.5.4, `workers.blocked`), so a change on its way is kept too.
    keep(d, link_id, f"{seq:010d}", change, public)
    with srv.db.tx(unscoped="links.changes: enqueue") as s:
        row = s.get(Link, link_id)
        row.inboxAsOf = _as_of(change) or row.inboxAsOf
    if srv.copies.get(link_id, for_person=False) is not None:
        # One it refuses is recorded on the link and told to its source at the exchange's end
        # (`refuse`): the exchange goes on.
        with contextlib.suppress(ChangeError):
            apply(srv, link_id)
    return True


def _as_of(change: dict) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(change["asOf"])
    except KeyError, ValueError, TypeError:
        return None


def apply(srv, link_id: str) -> int:
    """Hand the inbox to the copy's worker, a change a job, in order, once the copy is unlocked
    and a worker can run its release (S11.9.5.3, S11.10.4): it opens each, checks its shape and
    that it follows the last one applied, and writes it in one transaction. Each one applied is
    deleted; one refused is set aside (`refuse`); a worker that stops mid-apply leaves it
    waiting, tried again at the next exchange, until it has stopped DEATHS times on it. One
    apply of a copy at a time: an unlock's and a pull's may start together, and the second
    waits, then finds the first's changes applied and gone. Returns how many were applied."""
    from .copies import file_store

    with file_store(srv, link_id).busy(), srv.copies.applying(link_id):
        n = _apply(srv, link_id)
    from .receive import place_arrived

    place_arrived(srv, link_id)
    return n


def apply_waiting(srv, link_id: str) -> int:
    """What waits in the inbox applied, now that a worker may run for it (S11.10.4); a change
    refused is reported on the link, as an unlock's is."""
    if not waiting(srv.config.data_dir, link_id):
        return 0
    try:
        return apply(srv, link_id)
    except ChangeError:
        return 0


def _apply(srv, link_id: str) -> int:
    from . import workers
    from .receive import blobs

    if srv.copies.get(link_id, for_person=False) is None:
        return 0
    names = waiting(srv.config.data_dir, link_id)
    if not names:
        return 0
    with srv.db.read(unscoped="links.changes: apply") as s:
        link = s.get(Link, link_id)
    try:
        w = workers.opened(srv, link)
    except workers.WindowError:
        return 0  # no worker can run its release yet, or open the copy: the inbox waits
    files = blobs(srv, link_id)
    done = 0
    for p in names:
        checkpoint("apply.opened")
        # Recorded applied at this server's time for it (S11.8).
        out = w.job(
            "apply",
            limit=workers.APPLY_LIMIT,
            link=link_id,
            change=p.name,
            files=files,
            appliedAt=clock.now().isoformat(),
        )
        if out.get("applied") == p.name:
            checkpoint("apply.applied")
            p.unlink(missing_ok=True)
            done += 1
            _applied(srv, link_id)
            continue
        if out.get("refused") == p.name:
            why = worker_reason(out.get("why"))
            refuse(srv, link_id, why)
            raise ChangeError("change-worker-refused", said=why.plain())
        if out.get("died") and _died(srv, link_id, p.name) >= DEATHS:
            e = ChangeError("change-worker-stopped", deaths=DEATHS)
            refuse(srv, link_id, said.of(e))
            raise e
        # Stopped, or not started, or an answer in no shape this server reads: the inbox
        # waits for the next try.
        return done
    with srv.db.tx(unscoped="links.changes: apply") as s:
        s.get(Link, link_id).inboxAsOf = None
    return done


def worker_reason(why) -> said.Said:
    """The worker's reason for refusing a change, as the link keeps it: its release's words,
    so its tags stripped and on one line, cut to the bound a peer's text has (S13.7.9)."""
    from .client import _TAG, SHOWN_MAX

    text = shown(one_line(_TAG.sub("", why if isinstance(why, str) else ""))[:SHOWN_MAX], "")
    return said.given(text) if text else said.Said("change-worker-unexplained")


def _applied(srv, link_id: str) -> None:
    """A change applied: the worker's stops on it forgotten, and a refusal the copy made of an
    earlier one over (S11.9.5.3)."""
    with srv.db.tx(unscoped="links.changes: applied") as s:
        row = s.get(Link, link_id)
        row.applyDying, row.applyDeaths = None, 0
        if row.refusedRelease is not None:
            said.keep(row, "refusal", None)
            row.refusedRelease, row.refusedStuck, row.refusedTold = None, False, False


def _died(srv, link_id: str, name: str) -> int:
    """The worker stopped mid-apply on this change (a crash, its memory past the cap, its time
    up): counted, and how many times it has on this one returned."""
    with srv.db.tx(unscoped="links.changes: died") as s:
        row = s.get(Link, link_id)
        row.applyDeaths = row.applyDeaths + 1 if row.applyDying == name else 1
        row.applyDying = name
        return row.applyDeaths


def refuse(srv, link_id: str, why: said.Said) -> None:
    """A change the copy's worker can't apply (S11.9.5.3): it and those after it, which can't
    follow it, are set aside in this server's own folder, out of the worker's reach; the link
    shows *refusing* with the worker's reason, its source is told at its next exchange
    (`change-refused`, link-protocol.md §4.3.5), and everything is asked for once. A refusal
    while that is under way (the full change failing too) asks nothing more: the link stays
    refusing, the copy as last applied, until its source runs another release, sends a new
    change after it was told, or an admin presses Pull now (`manage.again`)."""
    from .manage import cut

    aside = server_folder(srv.config.data_dir, link_id, "aside")
    shutil.rmtree(aside, ignore_errors=True)
    private(srv.config.data_dir, link_id, "server", "aside")
    for f in waiting(srv.config.data_dir, link_id):
        f.replace(aside / f.name)
    with srv.db.tx(unscoped="links.changes: refuse") as s:
        row = s.get(Link, link_id)
        said.keep(row, "refusal", cut(why))
        row.inboxAsOf, row.applyDying, row.applyDeaths = None, None, 0
        row.refusedTold = False
        if row.refusedRelease is None:
            row.refusedRelease = row.peerVersion or ""
            row.needsFull, row.refusedStuck = True, False
        else:
            row.needsFull, row.refusedStuck = False, True

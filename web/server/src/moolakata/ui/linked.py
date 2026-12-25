"""Linked households for the people they share with (requirements S12.10, S11.9.3): which
households share something with you, and unlocking and locking a household's copy."""

import datetime as dt
import json
import re

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import false, select

from .. import activity, exactjson, palette, settings
from ..errors import Problem, refuse
from ..links import copies
from ..links.changes import waiting
from ..links.copy import CopyError
from ..store.entities.links import Link, LinkedItem
from ..store.entities.users import User
from ..store.rows import by_key
from ..store.sortings import ordered
from . import save
from .conventions import ExactRoute, IdOf, Model
from .deps import Caller, caller, caller_of_files, server

router = APIRouter(prefix="/ui/api", route_class=ExactRoute, tags=["linked"])


class Household(Model):
    linkId: str
    color: str  # the palette's key you chose for its window (S12.8.1)
    # Your choice, a record of the save (LinkColor): none while it takes the next free one.
    colorId: str | None = None
    colorVersion: int = 0
    serverName: str | None
    name: str | None
    avatar: dict | None
    items: int  # shared with you
    syncedAt: dt.datetime | None
    locked: bool


class CopyState(Model):
    household: Household
    hasKey: bool  # an admin has created the access key
    waiting: int  # changes waiting to be applied (S11.9.5)
    pulledAt: dt.datetime | None
    unlockedBy: str | None
    unlockedAt: dt.datetime | None
    locksInSeconds: int | None
    # The source's release, what's missing while no worker can run it (S12.10.6), and the
    # notice for one more than 12 months old, which is still shown (S11.10.5).
    release: str | None = None
    releaseMissing: str | None = None
    releaseNotice: str | None = None
    # The inbox at its cap, as the sync state says it: *waiting for an unlock*, or *inbox full:*
    # and what's missing (S11.9.5.5, S12.10.6); None while it takes data.
    inboxFull: str | None = None


class Unlock(Model):
    words: str


def _mine(s, user_id: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for row in s.scalars(ordered(select(LinkedItem), "default")):
        if user_id in json.loads(row.viewers):
            out[row.linkId] = out.get(row.linkId, 0) + 1
    return out


def _chosen(s, user_id: str) -> dict:
    """The colors this user chose, by link: each its record."""
    from ..store.entities.links import LinkColor

    rows = s.scalars(
        ordered(
            select(LinkColor).where(LinkColor.userId == user_id, LinkColor.deleted == false()),
            "default",
        )
    )
    return {r.linkId: r for r in rows}


# The order a new household's window takes the palette's colors (S12.10.3.2): from teal, c6,
# on to c12 and round from c1 to c5.
TINTS = palette.KEYS[5:] + palette.KEYS[:5]


def _colors(s, user_id: str, link_ids: list[str]) -> dict[str, str]:
    """Each household's color for this user: chosen, or the next one not yet used, in the
    order households take them (S12.10.3.2)."""
    from ..store.entities.links import LinkColor

    chosen = {
        r.linkId: r.color
        for r in s.scalars(
            ordered(
                select(LinkColor).where(LinkColor.userId == user_id, LinkColor.deleted == false()),
                "default",
            )
        )
    }
    out, used = {}, set(chosen.values())
    for lid in sorted(link_ids):
        if lid in chosen:
            out[lid] = chosen[lid]
        else:
            out[lid] = next((c for c in TINTS if c not in used), TINTS[len(out) % len(TINTS)])
            used.add(out[lid])
    return out


def _household(srv, link: Link, n: int, color: str, chosen=None) -> Household:
    return Household(
        linkId=link.id,
        color=color,
        colorId=chosen.id if chosen is not None else None,
        colorVersion=chosen.version if chosen is not None else 0,
        serverName=link.peerName,
        name=link.householdName,
        avatar=json.loads(link.householdAvatar) if link.householdAvatar else None,
        items=n,
        syncedAt=link.lastOkAt,
        locked=srv.copies.get(link.id, for_person=False) is None,
    )


@router.get("/linked", response_model=list[Household])
def households(request: Request, c: Caller = Depends(caller)):
    """The households that share something with you (S12.10.1); none share nothing."""
    srv = server(request)
    with srv.db.read(user=c.id) as s:
        mine = _mine(s, c.id)
        rows = s.scalars(
            ordered(
                select(Link).where(
                    Link.id.in_(list(mine)),
                    Link.deleted == false(),
                    Link.state.in_(("active", "paused")),
                ),
                "default",
            )
        )
        rows = list(rows)
        colors = _colors(s, c.id, list(mine))
        chosen = _chosen(s, c.id)
        return [
            _household(srv, link, mine[link.id], colors[link.id], chosen.get(link.id))
            for link in rows
        ]


def _state(srv, s, c: Caller, link_id: str) -> CopyState:
    mine = _mine(s, c.id)
    link = s.get(Link, link_id)
    if (
        link is None
        or link.deleted
        or link.id not in mine
        or link.state not in ("active", "paused")
    ):
        raise Problem(404, "not-found", "This household has not shared anything with you.")
    from ..links import workers

    o = srv.copies.get(link_id, for_person=False)
    who = s.get(User, o.by) if o else None
    left = srv.copies.locks_in(link_id, settings.get(s, "linkReleaseMinutes"))
    r = workers.release(srv, link)
    return CopyState(
        release=r.version,
        releaseMissing=r.missing(),
        releaseNotice=r.notice(link.peerName),
        inboxFull=workers.blocked(srv, link),
        household=_household(
            srv,
            link,
            mine[link.id],
            _colors(s, c.id, list(mine))[link.id],
            _chosen(s, c.id).get(link.id),
        ),
        hasKey=bool(link.copyPublicKey),
        waiting=len(waiting(srv.config.data_dir, link_id)),
        pulledAt=link.pulledAt,
        unlockedBy=who.displayName if who else None,
        unlockedAt=o.at if o else None,
        locksInSeconds=int(left) if left is not None else None,
    )


@router.get("/linked/{link_id}", response_model=CopyState)
def copy_state(link_id: str, request: Request, c: Caller = Depends(caller)):
    srv = server(request)
    with srv.db.read(user=c.id) as s:
        return _state(srv, s, c, link_id)


@router.post("/linked/{link_id}/unlock", response_model=CopyState)
def unlock(link_id: str, body: Unlock, request: Request, c: Caller = Depends(caller)):
    """The 12 words (S11.9.3.1): checked here, held in memory; nothing reaches the browser."""
    srv = server(request)
    with srv.db.read(user=c.id) as s:
        _state(srv, s, c, link_id)
    try:
        copies.unlock(srv, link_id, c.id, body.words)
    except CopyError as e:
        headers = {"Retry-After": str(int(e.wait) + 1)} if e.wait else None
        status = 429 if e.wait else 422
        raise Problem(status, e.code, e.message, headers=headers) from None
    with srv.db.read(user=c.id) as s:
        return _state(srv, s, c, link_id)


@router.post("/linked/{link_id}/lock", response_model=CopyState)
def lock(link_id: str, request: Request, c: Caller = Depends(caller)):
    """Lock now (S11.9.4.3): anyone the copy shares with."""
    srv = server(request)
    with srv.db.read(user=c.id) as s:
        _state(srv, s, c, link_id)
    copies.lock(srv, link_id, c.id, c.admin)
    with srv.db.read(user=c.id) as s:
        return _state(srv, s, c, link_id)


class ColorRecord(Model):
    """The color of a linked household's window, for its chooser (S12.10.3.2)."""

    linkId: IdOf("Link")  # type: ignore[valid-type]
    color: str


def _color_check(ctx, body: ColorRecord) -> None:
    palette.check("color", body.color)
    _state(server(ctx.request), ctx.s, ctx.caller, body.linkId)


def _color_create(ctx, record_id: str, body: ColorRecord) -> None:
    from ..store.entities.links import LinkColor

    _color_check(ctx, body)
    have = by_key(ctx.s, LinkColor, userId=ctx.caller.id, linkId=body.linkId)
    if have is not None and not have.deleted:
        raise refuse("linkId", "color-chosen", "Already set: a color is chosen. Change it.", 409)
    ctx.s.add(LinkColor(id=record_id, userId=ctx.caller.id, linkId=body.linkId, color=body.color))


def _color_editable(ctx, record_id: str):
    from ..store.entities.links import LinkColor

    row = ctx.s.get(LinkColor, record_id)
    if row is None or row.deleted or row.userId != ctx.caller.id:
        raise Problem(404, "not-found", "Not found")
    return row


def _color_update(ctx, row, body: ColorRecord) -> None:
    if body.linkId != row.linkId:
        raise refuse("linkId", "color-fixed", "Cannot move this color to another household.")
    _color_check(ctx, body)
    row.color = body.color


def _color_read(ctx, record_id: str) -> CopyState:
    from ..store.entities.links import LinkColor

    row = ctx.s.get(LinkColor, record_id)
    return _state(server(ctx.request), ctx.s, ctx.caller, row.linkId)


def _color_register() -> None:
    from ..store.entities.links import LinkColor

    # Run only at import (below), so a mutation can't change it in force; what it registers
    # is tested (test_linked_households.py: a color choice made, changed, found stale and
    # taken back through the save).
    # pragma: no mutate start
    save.register(
        save.Kind(
            prefix="LkCol",
            entity=LinkColor,
            fields=ColorRecord,
            create=_color_create,
            editable=_color_editable,
            current=lambda ctx, row: {"linkId": row.linkId, "color": row.color},
            update=_color_update,
            delete=lambda ctx, row: row.mark_deleted(ctx.caller.id),
            read=_color_read,
        )
    )
    # pragma: no mutate end


_color_register()


class LinkedRow(Model):
    id: str
    kind: str
    name: str
    ownerName: str
    asOf: str
    row: dict | None  # its row in its list, as its source shows it


# Who viewed linked data (S11.8): at most once an hour for each person and link.
VIEWED_EVERY = 3600
_viewed: dict[tuple[str, str], float] = {}


def _open(srv, s, c: Caller, link_id: str):
    """The unlocked copy, for a read made for this person (it counts as a use)."""
    _state(srv, s, c, link_id)
    o = srv.copies.get(link_id)
    if o is None:
        raise Problem(423, "copy-locked", "This household's copy is locked: enter its access key.")
    _note_viewed(srv, c.id, link_id)
    return o


def _note_viewed(srv, user_id: str, link_id: str) -> None:
    import time

    now = time.monotonic()
    if now - _viewed.get((user_id, link_id), -VIEWED_EVERY) < VIEWED_EVERY:
        return
    _viewed[(user_id, link_id)] = now
    with srv.db.tx(user=user_id) as w:
        activity.record(
            w,
            "link.viewed",
            actor=user_id,
            subject_kind="link",
            subject_id=link_id,
            for_admins=True,
        )


@router.get("/linked/{link_id}/items", response_model=list[LinkedRow])
def items(link_id: str, request: Request, c: Caller = Depends(caller)):
    """What this household shares with you, each with its row (S12.10.3.4), drawn by its
    source's release in the copy's worker (S11.10.1)."""
    return _listed(_window(request, c, link_id))


@router.get("/linked/{link_id}/doc")
def doc(link_id: str, path: str, request: Request, c: Caller = Depends(caller)):
    """One document of an item shared with you, as its source answered it for you."""
    return _window(request, c, link_id)


def _window(request: Request, c: Caller, link_id: str) -> Response:
    """A read of the linked window, reverse-proxied to the worker of its source's release
    once the person and the unlock are checked here (S11.10.1, S12.10.3): its path and query
    as they came, the person named to it. Its page and files come the same way
    (`release_page`)."""
    from ..links import workers

    srv = server(request)
    with srv.db.read(user=c.id) as s:
        _open(srv, s, c, link_id)
        link = s.get(Link, link_id)
    try:
        status, headers, body = workers.forward(
            srv, link, c.id, request.method, request.url.path, request.url.query
        )
    except workers.WindowError as e:
        raise Problem(e.status, e.code, e.message) from None
    return Response(body, status_code=status, headers=dict(headers))


# A Host this server names in a page's policy: a name or an address, and a port.
HOST = re.compile(r"(?:[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*|\[[0-9A-Fa-f:.]+\])(?::\d{1,5})?")


def _drawn(request: Request, link_id: str, c: Caller):
    """The link and its release when the window's page and files come from that release's
    worker (S11.10.1): a source on another release than this server's, which can run here,
    its copy unlocked. None when this server's own page draws it: its own release, the request
    for the access key (S12.10.4), what's missing (S12.10.6), and anything refused."""
    from ..links import workers

    srv = server(request)
    with srv.db.read(user=c.id) as s:
        _open(srv, s, c, link_id)
        link = s.get(Link, link_id)
    r = workers.release(srv, link)
    if not r.ready or r.version in (None, srv.version):
        return None
    return link, r.version


def release_page(request: Request, link_id: str) -> Response | None:
    """The linked window's page from its source's release, under this server's policy for it
    (`static.release_csp`); None for this server's own page, which draws the rest: signing in,
    a household not shared with you, locked, can't show yet, or a page its worker couldn't
    give."""
    import secrets

    from ..links import workers
    from ..static import release_csp

    host = request.headers.get("host", "")
    if request.url.scheme not in ("http", "https") or not HOST.fullmatch(host):
        return None
    try:
        c = caller(request)
        drawn = _drawn(request, link_id, c)
    except Problem:
        return None
    if drawn is None:
        return None
    link, version = drawn
    base = f"/ui/linked/{link_id}/v/{version}"
    # 18 random bytes, as this server's own page's nonce (S17.3.3).
    nonce = secrets.token_urlsafe(18)  # pragma: no mutate
    try:
        status, _, body = workers.forward(
            server(request),
            link,
            c.id,
            "GET",
            request.url.path,
            request.url.query,
            accept="text/html",
            page=(("mk-base", base), ("mk-nonce", nonce)),
        )
    except workers.WindowError:
        return None
    if status != 200:
        return None
    origin = f"{request.url.scheme}://{host}"
    return Response(
        body,
        media_type="text/html; charset=utf-8",
        headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": release_csp(origin, base, link_id, nonce),
        },
    )


def release_file(request: Request, link_id: str, version: str, rel: str) -> Response:
    """One of the window's files from its source's release, as its worker serves it, kept a
    year under its release's own path; a page of another release (its source updated since)
    is told to reload, as this server's own is after an upgrade (S17.3.5)."""
    from ..links import workers

    c = caller_of_files(request)
    drawn = _drawn(request, link_id, c)
    if drawn is None or drawn[1] != version:
        raise Problem(
            404,
            "old-version",
            "This page is not from the household's current release: reload it.",
            headers={"Cache-Control": "no-store"},
        )
    try:
        status, headers, body = workers.forward(
            server(request), drawn[0], c.id, "GET", request.url.path, "", accept="*/*"
        )
    except workers.WindowError as e:
        raise Problem(e.status, e.code, e.message) from None
    return Response(body, status_code=status, headers=dict(headers))


def _listed(answer: Response) -> list:
    """A list the worker answered, whole, for the route to page (S13.8.5) and to check row by
    row against its model, as this server checks what any worker answers."""
    try:
        got = exactjson.loads(answer.body)
    except ValueError:
        got = None
    if answer.status_code != 200 or not isinstance(got, list):
        detail = got.get("detail") if isinstance(got, dict) else None
        code = got.get("code") if isinstance(got, dict) else None
        raise Problem(
            answer.status_code if answer.status_code != 200 else 503,
            str(code or "worker"),
            str(detail or "Its window answered in no shape this server reads."),
        )
    return exactjson.marked(got)


class LinkedFile(Model):
    id: str
    itemId: str
    contentType: str
    length: int
    thumbnail: str | None
    meta: dict  # date, amount, payee, the text read, the transaction
    # False while its file hasn't arrived: asked for again at each exchange (S11.4).
    arrived: bool = True


def _shared_with(s, link_id: str, item_id: str, user_id: str) -> bool:
    """Whether the item a link brought in is shared with this user, as the main database
    knows it (`LinkedItem`), never as the copy says (S11.9.7)."""
    for viewers in s.scalars(
        ordered(
            select(LinkedItem.viewers).where(
                LinkedItem.linkId == link_id, LinkedItem.remoteId == item_id
            ),
            "default",
            model=LinkedItem,
        )
    ):
        if user_id in json.loads(viewers):
            return True
    return False


@router.get("/linked/{link_id}/files", response_model=list[LinkedFile])
def files(link_id: str, request: Request, c: Caller = Depends(caller)):
    """The receipts that crossed with items shared with you (S11.5.1), as the copy's worker
    lists them."""
    return _listed(_window(request, c, link_id))


def _shown_name(request: Request, c: Caller, link_id: str) -> str:
    """The name a linked receipt is shown under, the source's own, which only the copy holds:
    its worker answers it as it does the list (`window.py`), and a receipt it has no name for is
    a *receipt*."""
    answer = _window(request, c, link_id)
    try:
        got = exactjson.loads(answer.body) if answer.status_code == 200 else None
    except ValueError:
        got = None
    meta = got.get("meta") if isinstance(got, dict) else None
    name = meta.get("fileName") if isinstance(meta, dict) else None
    return name if isinstance(name, str) and name.strip() else "receipt"


@router.get("/linked/{link_id}/files/{file_id}")
def file(link_id: str, file_id: str, request: Request, c: Caller = Depends(caller)):
    """A receipt, streamed through decryption into the answer: its plain bytes never touch the
    disk, and its hash, signed at the source, is checked as it goes (S11.9.6.4, S11.9.6.5).
    Who it is shared with, its file, its type and its hash are this server's own records
    (`LinkedItem`, `LinkFile`): the copy's database is its worker's, which this server reads
    nothing of (S11.10.1)."""
    import hashlib

    from fastapi.responses import StreamingResponse

    from ..links import sealed
    from ..links.copy import folder, private_key
    from ..store.entities.links import LinkFile

    srv = server(request)
    with srv.db.read(user=c.id) as s:
        o = _open(srv, s, c, link_id)
    # The link's records are an admin's (schema.md §7): read by this server for the person
    # once the copy is theirs to open, and served only if its item names them.
    with srv.db.read(unscoped="linked: a receipt's record, for a person its item names") as s:
        row = s.scalars(
            select(LinkFile).where(LinkFile.linkId == link_id, LinkFile.fileId == file_id)
        ).first()
        if row is None or row.itemId is None or not _shared_with(s, link_id, row.itemId, c.id):
            raise Problem(404, "not-shared", "That receipt isn't shared with you.")
        if not row.fileName or not row.contentType:
            raise Problem(
                404,
                "not-arrived",
                "This receipt hasn't arrived yet: it is asked for again at the next exchange.",
            )
    from .. import receipts
    from ..links.keys import direction, fingerprint, public_of, unb64
    from .receipts import _disposition

    shown_as = _shown_name(request, c, link_id)
    with srv.db.read(user=c.id) as s:
        peer = unb64(s.get(Link, link_id).peerKey)
        # Sealed by its source to this copy's key (S11.9.6), named for that direction.
        way = direction(fingerprint(peer), fingerprint(public_of(s, srv.keys.secrets)))
    path = folder(srv.config.data_dir, link_id) / "receipts" / row.fileName
    priv = private_key(bytes(o.key))
    h = hashlib.sha256()
    f = open(path, "rb")  # noqa: SIM115 - closed when the stream ends
    chunks = sealed.open_sealed(priv, sealed.RECEIPT, way, file_id, f)
    try:
        first = next(chunks, b"")
    except sealed.SealError:
        f.close()
        raise Problem(500, "receipt-unreadable", "The receipt's file can't be opened.") from None
    # Its type found from its bytes, when it arrived and again now, as a local receipt's is
    # (S9.4, S11.9.6.5): anything else is never served, whatever the source called it.
    kind = receipts.sniff(first[:16])
    if kind is None or kind != row.contentType:
        f.close()
        raise Problem(415, "receipt-type", "That file is not a receipt that can be shown.")
    h.update(first)
    headers = {
        "Content-Disposition": _disposition(shown_as),
        "Content-Security-Policy": "sandbox",
        "Cache-Control": "private, no-store",
    }

    def checked():
        # Each piece goes once the next is read, so the last goes only after the hash checks:
        # a file that isn't the one its source sent ends the answer with an error (S11.9.6.5).
        held = first
        try:
            for chunk in chunks:
                h.update(chunk)
                yield held
                held = chunk
        finally:
            f.close()
        if h.hexdigest() != row.sha256:
            raise sealed.SealError("the receipt is not the one its source sent")
        yield held

    if kind == "image/heic":
        data = b"".join(checked())
        from .. import parsing

        try:
            # Decoded in the reader's worker, among no files but this link's that this
            # person was shown (S9.8.4.2).
            jpeg = parsing.as_jpeg(data, user=f"{link_id}/{c.id}")
        except parsing.ReadError:
            raise Problem(415, "receipt-type", "That photo can't be shown.") from None
        return Response(jpeg, media_type="image/jpeg", headers=headers)

    return StreamingResponse(checked(), media_type=kind, headers=headers)

"""Linked households for the people they share with (requirements S12.10, S11.9.3): which
households share something with you, and unlocking and locking a household's copy."""

import datetime as dt
import json
import re

from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field
from sqlalchemy import false, select

from .. import activity, exactjson, palette, settings, words
from ..errors import Problem, reasoned, refuse
from ..links import copies
from ..links.changes import waiting
from ..links.copy import CopyError
from ..said import text_of
from ..store.entities.links import Link, LinkedItem
from ..store.entities.users import User
from ..store.rows import by_key
from ..store.sortings import ordered
from . import save
from .conventions import ExactRoute, IdOf, Model
from .deps import Caller, caller, caller_of_files, server
from .links import DevBuildOut, dev_build_out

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
    # How long it stays unlocked with nobody viewing it (S11.9.4.5, S16.9), while it is.
    locksAfterSeconds: int | None = None
    # The source's release, what's missing while no worker can run it (S12.10.6), and the
    # notice for one more than 12 months old, which is still shown (S11.10.5).
    release: str | None = None
    # What follows the version where the window names it (S11.7.3): *uploaded* when an upload
    # draws it, *missing* when nothing here does and it cannot be fetched.
    releaseMark: str | None = None
    releaseMissing: str | None = None
    releaseNotice: str | None = None
    # The inbox at its cap, as the sync state says it: *inbox full:* and each step still
    # missing, an unlock and what its release needs (S11.9.5.5, S12.10.6); None while it
    # takes data.
    inboxFull: str | None = None
    # A dev build an admin uploaded here draws the copy: who, and when (S11.10.1.1,
    # S11.10.2.3), for the strip's pill. A field the release's own pages read, kept from
    # release to release.
    devBuild: DevBuildOut | None = None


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
        raise Problem(404, "household-unshared")
    from ..links import workers

    o = srv.copies.get(link_id, for_person=False)
    who = s.get(User, o.by) if o else None
    after = settings.get(s, "linkReleaseMinutes")
    left = srv.copies.locks_in(link_id, after)
    r = workers.release(srv, link)
    return CopyState(
        release=r.version,
        releaseMark=r.mark,
        releaseMissing=text_of(r.missing(link.peerName)),
        releaseNotice=text_of(r.notice(link.peerName)),
        devBuild=dev_build_out(s, r.dev),
        inboxFull=text_of(workers.blocked(srv, link)),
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
        locksAfterSeconds=after * 60 if left is not None else None,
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
        status = 429 if e.wait else 404 if e.code == "link-not-found" else 422
        raise Problem(status, e.code, e.values, headers=headers) from None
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
        raise refuse("linkId", "color-chosen-already", 409)
    ctx.s.add(LinkColor(id=record_id, userId=ctx.caller.id, linkId=body.linkId, color=body.color))


def _color_editable(ctx, record_id: str):
    from ..store.entities.links import LinkColor

    row = ctx.s.get(LinkColor, record_id)
    if row is None or row.deleted or row.userId != ctx.caller.id:
        raise Problem(404, "resource-not-found")
    return row


def _color_update(ctx, row, body: ColorRecord) -> None:
    if body.linkId != row.linkId:
        raise refuse("linkId", "color-fixed")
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
        raise Problem(423, "copy-locked")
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


def _window(request: Request, c: Caller, link_id: str, stream: bool = False) -> Response:
    """A read of the linked window, reverse-proxied to the worker of its source's release
    once the guard here has checked that the person is signed in, the copy is unlocked and its
    shares name them (S11.10.1, S12.10.3): its path and query as they came, the person named
    to it; on the way back, only the headers this server allows, with its own rules for files
    (`workers.guarded`). `stream`: its body passed on a piece at a time as the worker gives it
    (a file), else read whole. Its page and its release's files come the same way
    (`release_page`)."""
    from fastapi.responses import StreamingResponse

    from ..links import workers

    srv = server(request)
    with srv.db.read(user=c.id) as s:
        _open(srv, s, c, link_id)
        link = s.get(Link, link_id)
        named = _named_for(s, link_id, c.id)
    try:
        status, headers, pieces = workers.forward(
            srv, link, c.id, request.method, request.url.path, request.url.query, items=named
        )
    except workers.WindowError as e:
        raise _refused_window(e) from None
    if status >= 400:
        raise _refused(status, workers.body_of(pieces))
    passed = dict(workers.guarded(headers))
    if stream:
        return StreamingResponse(pieces, status_code=status, headers=passed)
    return Response(workers.body_of(pieces), status_code=status, headers=passed)


def _refused_window(e) -> Problem:
    """The window's refusal by its own code, which the routes answer (S13.8.3), its words the
    table's, by their own code and values (S17.3.11)."""
    return reasoned(e.status, e.code, e.said.code, e.said.values)


def _named_for(s, link_id: str, user_id: str) -> list[str]:
    """The items a link brought in that name this user, as the main database knows them
    (`LinkedItem`), never as the copy says (S11.9.7): the copy's worker shows them no other."""
    return [
        rid
        for rid, viewers in s.execute(
            ordered(
                select(LinkedItem.remoteId, LinkedItem.viewers).where(LinkedItem.linkId == link_id),
                "default",
                model=LinkedItem,
            )
        )
        if user_id in json.loads(viewers)
    ]


def _refused(status: int, body: bytes) -> Problem:
    """A worker's refusal as this server's own problem: its code one this server declares,
    else `window-answer-unread` (`workers.own_code`), and its words as `shown` keeps a text it
    didn't write (S13.7.9)."""
    from ..links import workers
    from ..links.client import shown

    try:
        got = exactjson.loads(body)
    except ValueError:
        got = None
    got = got if isinstance(got, dict) else {}
    detail = shown(got.get("detail"), words.text("window-answer-unread"))
    return Problem(
        status if 400 <= status < 600 else 503, workers.own_code(got.get("code")), said=detail
    )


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
    if not r.ready or r.entry is None:
        return None  # this server's own release: its own page draws it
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
        status, _, pieces = workers.forward(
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
        workers.body_of(pieces),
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
        raise Problem(404, "page-release-stale", headers={"Cache-Control": "no-store"})
    try:
        status, headers, pieces = workers.forward(
            server(request), drawn[0], c.id, "GET", request.url.path, "", accept="*/*"
        )
    except workers.WindowError as e:
        raise _refused_window(e) from None
    passed = {k: v for k, v in headers if k.lower() in ("content-type", "cache-control")}
    passed["X-Content-Type-Options"] = "nosniff"
    return Response(workers.body_of(pieces), status_code=status, headers=passed)


def _listed(answer: Response) -> list:
    """A list the worker answered, whole, for the route to page (S13.8.5) and to check row by
    row against its model, as this server checks what any worker answers."""
    try:
        got = exactjson.loads(answer.body)
    except ValueError:
        got = None
    if answer.status_code != 200 or not isinstance(got, list):
        raise Problem(503, "window-answer-unread")
    return exactjson.marked(got)


class AboutPerson(Model):
    """One whom a person's document is about (S11.5.1.2): a user of its server by name, and
    the person they are here."""

    name: str
    personId: str | None


class LinkedFile(Model):
    id: str
    itemId: str
    contentType: str
    length: int
    thumbnail: str | None
    meta: dict  # date, amount, payee, the text read, the transaction
    # False while its file hasn't arrived: asked for again at each exchange (S11.4).
    arrived: bool = True
    # Whom a person's document is about (S11.5.1.2), in the order its server names them: each
    # of its server's users this server knows; none of those it does not.
    about: list[AboutPerson] = Field(default_factory=list)


def _said(f) -> list:
    """The users a file's `meta` says it is about, by their ids on its server: none in any
    other shape (link-protocol.md §4.4)."""
    meta = f.get("meta") if isinstance(f, dict) else None
    said = meta.get("about") if isinstance(meta, dict) else None
    return [x for x in said if isinstance(x, str)] if isinstance(said, list) else []


def _about(s, link_id: str, listed: list) -> list:
    """Each file named by whom it is about, as this server knows the link's users: by the ids
    the copy's `meta` gives, never by a name it says (S11.3)."""
    said = {x for f in listed for x in _said(f)}
    known = {
        u.remoteId: u
        for u in s.scalars(
            select(User).where(
                User.linkId == link_id, User.remoteId.in_(sorted(said)), User.deleted == false()
            )
        )
    }
    out = []
    for f in listed:
        who = [known[x] for x in dict.fromkeys(_said(f)) if x in known]
        out.append(
            {**f, "about": [{"name": u.displayName, "personId": u.personId} for u in who]}
            if who
            else f
        )
    return out


@router.get("/linked/{link_id}/files", response_model=list[LinkedFile])
def files(link_id: str, request: Request, c: Caller = Depends(caller)):
    """The documents that crossed with items shared with you (S11.5.1), as the copy's worker
    lists them, each named by whom it is about where it is a person's (S11.5.1.2)."""
    listed = _listed(_window(request, c, link_id))
    with server(request).db.read(user=c.id) as s:
        return _about(s, link_id, listed)


class LinkedPersonFiles(Model):
    """A linked server's documents about a person here, one link's (S11.5.1.2): its files,
    none when it shares no document with the reader, or none while its copy is locked."""

    linkId: str
    serverName: str
    # Its documents wait on its copy's access key: never while it shares none with the reader.
    locked: bool
    files: list[LinkedFile]


@router.get("/persons/{person_id}/linked-documents", response_model=list[LinkedPersonFiles])
def person_files(person_id: str, request: Request, c: Caller = Depends(caller)):
    """The documents a linked server shares with the caller that are about this person, a user
    of that server (S10.10.1, S11.5.1.2): for the person's read-only **Documents** card, one
    entry a live link the person is a user of, whatever it shares with the caller."""
    from .. import people
    from ..links import workers

    srv = server(request)
    out = []
    with srv.db.read(user=c.id) as s:
        people.get(s, c.id, person_id)
        remotes = s.scalars(
            ordered(
                select(User).where(
                    User.personId == person_id,
                    User.linkId.is_not(None),
                    User.deleted == false(),
                ),
                "default",
            )
        ).all()
        links = []
        for u in remotes:
            link = s.get(Link, u.linkId)
            if link.deleted or link.state not in ("active", "paused"):
                continue
            # Only a link that shares a document of its own with the caller has one about
            # anyone: the rest have none, its copy locked or not. Whether any does: a set, no
            # order.
            shared = set(
                s.scalars(
                    select(LinkedItem.viewers).where(
                        LinkedItem.linkId == link.id, LinkedItem.kind == "document"
                    )
                )
            )
            shares = any(c.id in json.loads(v) for v in shared)
            locked = shares and srv.copies.get(link.id) is None
            asked = shares and not locked
            links.append((link, locked, _named_for(s, link.id, c.id) if asked else None))
    for link, locked, named in links:
        listed: list = []
        if named is not None:
            try:
                status, _, pieces = workers.forward(
                    srv, link, c.id, "GET", f"/ui/api/linked/{link.id}/files", "", items=named
                )
            except workers.WindowError as e:
                raise _refused_window(e) from None
            if status >= 400:
                raise _refused(status, workers.body_of(pieces))
            listed = _listed(Response(workers.body_of(pieces), status_code=status))
            with srv.db.read(user=c.id) as s:
                named_by = _about(s, link.id, listed)
            listed = [
                f for f in named_by if any(a["personId"] == person_id for a in f.get("about") or [])
            ]
        out.append(
            LinkedPersonFiles(
                linkId=link.id,
                serverName=link.peerName or "a linked server",
                locked=locked,
                files=listed,
            )
        )
    return out


@router.get("/linked/{link_id}/files/{file_id}")
def file(link_id: str, file_id: str, request: Request, c: Caller = Depends(caller)):
    """One of the copy's files (a document, a document), served by the copy's worker through
    this server's guard (S11.10.1, S12.10.3): the worker opens it, checks its type and its hash
    and streams it; this server opens nothing of it, and adds its own rules for a file on the
    way out (`workers.guarded`): a sandbox, `nosniff`, and only an image or a PDF shown in the
    page, any other a download."""
    return _window(request, c, link_id, stream=True)

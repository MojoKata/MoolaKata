"""Settings › Linked Servers (requirements S11.1, S11.7): invite a server or join one with its
code, approve a request, pause, resume or end a link, and see each link's users."""

import contextlib
import datetime as dt
import json

from fastapi import APIRouter, Depends, Request
from pydantic import Field
from sqlalchemy import false, select

from .. import activity, clock, said, settings
from ..errors import Problem, passed_on, refuse
from ..links import keys, manage
from ..links.client import LinkError
from ..people import owners
from ..said import text_of
from ..store.entities.links import Link
from ..store.entities.users import User
from ..store.sortings import ordered
from .conventions import Deleted, ExactRoute, Gone, Model, SaidText, if_match
from .deps import Caller, admin, server
from .imports import JobOut, accepted
from .prices import apply_egress

router = APIRouter(prefix="/ui/api", route_class=ExactRoute, tags=["links"])


class RemoteUser(Model):
    id: str
    username: str
    displayName: str
    email: str | None


class DevBuildOut(Model):
    """The unattested build an admin uploaded that draws a linked copy (S11.10.2.3), shown
    with its **dev** pill: who uploaded it, when, and whether its version is a published
    version number (an unattested build of it) or a `-dev` build's."""

    by: str
    at: dt.datetime
    published: bool = False


def dev_build_out(s, dev: dict | None) -> DevBuildOut | None:
    if dev is None or dev.get("by") is None:
        return None
    return DevBuildOut(by=owners.name(s, dev["by"]), at=dev["at"], published=dev["published"])


class ReleaseChoice(Model):
    """An uploaded entry a copy may be drawn by (S11.7.3): the (missing) dropdown's item."""

    id: str
    release: str
    build: str
    attested: bool
    by: str
    at: dt.datetime


class ReleaseLine(Model):
    """The source's release where its copy is named (S11.7.3): in its rows in Settings › Linked
    Servers, and while its link waits to be approved. `mark` follows the version: *uploaded*
    when an upload draws it (who, when), *missing* when nothing here draws it and it cannot be
    fetched, with the uploaded entries it may be drawn by (`choices`, the same version, and the
    same build when the source reports one) and, on an architecture no release is built for,
    why (`noArch`); none for a download or this server's own release. A source that reports no
    build is drawn by the one an admin chose (`picked`: who, when)."""

    version: str
    build: str | None = None  # the source's, short
    mark: str | None = None
    uploadedBy: str | None = None
    uploadedAt: dt.datetime | None = None
    pickedBy: str | None = None
    pickedAt: dt.datetime | None = None
    choices: list[ReleaseChoice] = Field(default_factory=list)
    noArch: str | None = None


def release_line(s, srv, link: Link) -> ReleaseLine | None:
    from ..links import workers
    from ..releases import catalog, machine_arch, short_build, this_arch

    if not link.peerVersion or link.state in ("invited", "ended"):
        return None
    r = workers.release(srv, link)
    picked = link.releasePickId is not None and r.entry == link.releasePickId
    choices = []
    if r.mark == "missing" or (link.peerBuild is None and not r.own):
        choices = [
            ReleaseChoice(
                id=e.id,
                release=e.release,
                build=short_build(e.build),
                attested=e.attested,
                by=owners.name(s, e.byId),
                at=e.createdAt,
            )
            for e in catalog.choices(s, link.peerVersion, link.peerBuild)
        ]
    no_arch = (
        f"No release is built for {machine_arch()}, this server's architecture: upload a build "
        "made for it."
        if this_arch() is None
        else None
    )
    up = r.uploaded or {}
    return ReleaseLine(
        version=link.peerVersion,
        build=short_build(link.peerBuild),
        mark=r.mark,
        uploadedBy=owners.name(s, up["by"]) if up.get("by") else None,
        uploadedAt=up.get("at"),
        pickedBy=owners.name(s, link.releasePickedById) if picked else None,
        pickedAt=link.releasePickedAt if picked else None,
        choices=choices,
        noArch=no_arch if r.mark == "missing" else None,
    )


class CopyOut(Model):
    """The link's copy (S11.7): its access key, size, and whether it is unlocked."""

    keyMadeAt: dt.datetime | None
    keyMadeBy: str | None
    sizeBytes: int
    documents: int  # the files staged for the copy: documents and documents
    # Its worker's own folder, which this server measures but never reads (S11.7.3), and
    # whether it is past the size admins are alerted at.
    workerBytes: int = 0
    workerLarge: bool = False
    items: int
    waiting: int  # changes waiting to be applied (S11.9.5)
    unlocked: bool
    unlockedBy: str | None
    unlockedAt: dt.datetime | None
    locksInSeconds: int | None
    # The source's release, which draws the copy (S11.7.3, S11.10): whether it runs here
    # (ready, downloads-off, downloading, unpublished, other-build, no-build, no-arch, failed),
    # what's missing if not, and, for a release more than 12 months old, the notice asking its
    # source to update (S11.10.5).
    release: str | None = None
    releaseState: str = "ready"
    releaseMissing: str | None = None
    releaseNotice: str | None = None
    # An unattested build an admin uploaded that draws the copy (S11.10.2.3), shown with its
    # dev pill: who, when.
    devBuild: DevBuildOut | None = None
    # The inbox at its cap: no data until it is applied, and what that needs, as the sync
    # state says it (*inbox full:* and each step still missing, S11.9.5.4, S12.10.6); None
    # while it takes data.
    inboxFull: str | None = None


class Incoming(Model):
    """A share crossing the link, either way, as an admin here sees it (S11.3, S11.7): its
    kind, owner, date and who it names, never its name or figures."""

    kind: str
    ownerName: str
    sharedAt: dt.datetime
    names: list[str]
    includeReceipts: bool
    includeDocuments: bool


class LinkOut(Model):
    id: str
    state: str  # invited, requested, pending, active, paused, ended
    role: str  # inviter or joiner
    peerName: str | None
    householdName: str | None
    householdAvatar: dict | None
    address: str | None
    fingerprint: str | None  # four groups of four, to compare
    peerVersion: str | None
    # Its release as its copy is drawn here, said beside its version (S11.7.3).
    release: ReleaseLine | None = None
    peerProtocol: int | None = None  # the link protocol it last spoke (link-protocol.md §5.4)
    codeExpiresAt: dt.datetime | None
    lastOkAt: dt.datetime | None
    # Words a row keeps, made from their code and values while the table makes them, else as
    # they were made when kept (S17.3.11).
    lastError: SaidText | None
    failingSince: dt.datetime | None  # no answer since then: unreachable (S11.7)
    # What the peer sent that was refused, and why: it answered, so refusing (S11.7).
    refusal: SaidText | None = None
    # What this server sent that the peer refused, and its reason: refused by it (S11.7).
    peerRefusal: str | None = None
    createdAt: dt.datetime
    endedAt: dt.datetime | None
    pausedUntil: dt.datetime | None  # a pause resumes on its own then (S11.7.2)
    # A large change arriving in parts (S11.7.1): by date, from its oldest record to the newest
    # so far; by records, those taken of its exact whole; by file bytes, while files are due.
    syncFrom: dt.date | None = None
    syncThrough: dt.date | None
    syncRecords: int | None
    syncRecordsTotal: int | None
    syncFileBytes: int | None = None
    syncFileBytesTotal: int | None = None
    users: list[RemoteUser]
    # The peer's own TLS certificate (S11.1.3), pinned by its key: four groups of four; None
    # for a public certificate. One it presented unannounced waits to be accepted, shown whole
    # for the admins to compare.
    certificate: str | None = None
    certificateOffered: str | None = None
    # The peer answered that it has no link with this one (S11.6).
    brokenAt: dt.datetime | None = None
    linkedCopy: CopyOut | None = None
    incoming: list[Incoming] = Field(default_factory=list)
    outgoing: list[Incoming] = Field(default_factory=list)  # what this server sends (S11.7)


class LinksView(Model):
    fingerprint: str  # this server's
    address: str | None  # this server's link address, as peers reach it
    # This server's own TLS certificate's key, whole, for its admin to read out to a peer's
    # (link-protocol.md §4.5); None when the certificate is a public one.
    certificate: str | None = None
    links: list[LinkOut]


class Invitation(Model):
    code: str  # shown once
    link: LinkOut


class JoinIn(Model):
    code: str


def _copy(s, srv, link: Link) -> CopyOut | None:
    if link.state not in ("active", "paused"):
        return None
    from sqlalchemy import func

    from ..links import copies, workers
    from ..links.changes import waiting
    from ..store.entities.links import LinkedItem

    size, documents, worker = copies.size(srv, link.id)
    o = srv.copies.get(link.id, for_person=False)
    r = workers.release(srv, link)
    by = owners.name(s, link.copyKeyById) if link.copyKeyById else None
    who = s.get(User, o.by) if o else None
    left = srv.copies.locks_in(link.id, settings.get(s, "linkReleaseMinutes"))
    return CopyOut(
        keyMadeAt=link.copyKeyAt,
        keyMadeBy=by,
        sizeBytes=size,
        workerBytes=worker,
        workerLarge=worker >= workers.WORKER_ALERT_BYTES,
        documents=documents,
        items=s.scalar(
            select(func.count()).select_from(LinkedItem).where(LinkedItem.linkId == link.id)
        ),
        waiting=len(waiting(srv.config.data_dir, link.id)),
        unlocked=o is not None,
        unlockedBy=who.displayName if who else None,
        unlockedAt=o.at if o else None,
        locksInSeconds=int(left) if left is not None else None,
        release=r.version,
        releaseState=r.state,
        releaseMissing=text_of(r.missing(link.peerName)),
        releaseNotice=text_of(r.notice(link.peerName)),
        devBuild=dev_build_out(s, r.dev),
        inboxFull=text_of(workers.blocked(srv, link)),
    )


def _incoming(s, link: Link) -> list[Incoming]:
    from ..store.entities.links import LinkedItem

    out = []
    for it in s.scalars(ordered(select(LinkedItem).where(LinkedItem.linkId == link.id), "default")):
        ids_ = json.loads(it.viewers)
        names = [
            u.displayName
            for u in s.scalars(ordered(select(User).where(User.id.in_(ids_)), "default"))
        ]
        out.append(
            Incoming(
                kind=it.kind,
                ownerName=it.ownerName,
                sharedAt=it.sharedAt,
                names=sorted(names),
                includeReceipts=it.includeReceipts,
                includeDocuments=it.includeDocuments,
            )
        )
    return out


def _outgoing(srv, link: Link) -> list[Incoming]:
    """The shares this server sends over the link, by the rule that sends them: one entry per
    item, with the people there it names, the oldest share first. Read as the server reads them
    to send them, not as the admin may read each item: only its kind, owner and people are
    shown (S11.7)."""
    from ..links import serve

    items, people = serve.shared_items(srv, link.id)
    names = {u.remoteId: u.displayName for u in people.values()}
    return [
        Incoming(
            kind=it.kind,
            ownerName=it.ownerName,
            sharedAt=dt.datetime.fromisoformat(it.sharedAt),
            names=sorted(names[v] for v in it.viewers),
            includeReceipts=it.includeReceipts,
            includeDocuments=it.includeDocuments,
        )
        for it in items.values()
    ]


def _out(s, link: Link, srv) -> LinkOut:
    users = s.scalars(
        ordered(select(User).where(User.linkId == link.id, User.deleted == false()), "default")
    )
    return LinkOut(
        id=link.id,
        state=link.state,
        role=link.role,
        peerName=link.peerName,
        householdName=link.householdName,
        householdAvatar=json.loads(link.householdAvatar) if link.householdAvatar else None,
        address=link.address,
        fingerprint=keys.short(keys.fingerprint(keys.unb64(link.peerKey)))
        if link.peerKey
        else None,
        peerVersion=link.peerVersion,
        release=release_line(s, srv, link),
        peerProtocol=link.peerProtocol,
        codeExpiresAt=link.codeExpiresAt if link.state == "invited" else None,
        lastOkAt=link.lastOkAt,
        lastError=said.read(link, "lastError"),
        failingSince=link.failingSince,
        refusal=said.read(link, "refusal"),
        peerRefusal=link.peerRefusal,
        createdAt=link.createdAt,
        endedAt=link.endedAt,
        pausedUntil=link.pausedUntil,
        syncFrom=link.syncFrom,
        syncThrough=link.syncThrough,
        syncRecords=link.syncRecords,
        syncRecordsTotal=link.syncRecordsTotal,
        syncFileBytes=link.syncFileBytes,
        syncFileBytesTotal=link.syncFileBytesTotal,
        users=[
            RemoteUser(id=u.id, username=u.username, displayName=u.displayName, email=u.email)
            for u in users
        ],
        certificate=keys.short(link.peerCert) if link.peerCert else None,
        certificateOffered=link.peerCertOffered,
        brokenAt=link.brokenAt,
        linkedCopy=_copy(s, srv, link),
        incoming=_incoming(s, link),
        outgoing=_outgoing(srv, link),
    )


def _problem(e: LinkError) -> Problem:
    if e.code == "resource-not-found":  # this server's own link, not there: its own refusal
        return refuse(None, "link-not-found", 404)
    status = 502 if e.code == "unreachable" else 422
    return passed_on("code" if e.code.startswith("code") else None, e, status)


@router.get("/settings/links", response_model=LinksView)
def list_links(request: Request, c: Caller = Depends(admin)):
    from .. import certs

    srv = server(request)
    own_cert = certs.own_key(srv)
    # A GET only reads (S14.1.4): the link key, made the first time it is needed, is made
    # in its own short write before the read.
    fp = keys.own_public(srv)[1]
    with srv.db.read(user=c.id) as s:
        rows = s.scalars(ordered(select(Link).where(Link.deleted == false()), "newest first")).all()
        return LinksView(
            fingerprint=keys.short(fp),
            address=manage.own_address(s),
            certificate=own_cert,
            links=[_out(s, r, srv) for r in rows],
        )


@router.post("/settings/links/invitations", response_model=Invitation, status_code=201)
def invite(request: Request, c: Caller = Depends(admin)):
    srv = server(request)
    try:
        link, code = manage.invite(srv, c.id)
    except LinkError as e:
        raise _problem(e) from None
    with srv.db.read(user=c.id) as s:
        return Invitation(code=code, link=_out(s, s.get(Link, link.id), srv))


@router.post("/settings/links/join", response_model=LinkOut, status_code=201)
def join(body: JoinIn, request: Request, c: Caller = Depends(admin)):
    srv = server(request)
    try:
        c_ = manage.decode_code(body.code)
    except LinkError as e:
        raise _problem(e) from None
    # The inviting server's address may be reached for the join, but it came from the other
    # server, so it is never exempt from the guard's refusal of loopback, link-local and
    # metadata addresses (S13.5), except between two dev servers on one machine.
    hosts, named = srv.guard.snapshot()
    from urllib.parse import urlsplit

    host = (urlsplit(c_["a"]).hostname or "").lower()
    if srv.config.dev:
        named["link"] = named.get("link", set()) | {host}
    srv.guard.allow(hosts | {host}, named)
    try:
        link = manage.join(srv, body.code, c.id)
    except LinkError as e:
        raise _problem(e) from None
    finally:
        apply_egress(srv)
    with srv.db.read(user=c.id) as s:
        return _out(s, s.get(Link, link.id), srv)


LOCAL = ("resource-not-found", "state-invalid", "link-not-requested")


def _act(request: Request, c: Caller, link_id: str, fn) -> LinkOut:
    """A change here, then a call to the peer: what the peer answers is recorded on the link,
    and only this side's own refusals fail the request."""
    srv = server(request)
    try:
        fn(srv)
    except LinkError as e:
        if e.code in LOCAL:
            raise _problem(e) from None
    apply_egress(srv)
    with srv.db.read(user=c.id) as s:
        link = s.get(Link, link_id)
        if link is None or link.deleted:
            raise Problem(404, "link-not-found")
        return _out(s, link, srv)


@router.post("/settings/links/{link_id}/approve", response_model=LinkOut)
def approve(link_id: str, request: Request, c: Caller = Depends(admin)):
    return _act(request, c, link_id, lambda srv: manage.approve(srv, link_id, c.id))


class PauseIn(Model):
    # A duration (S12.13): 1d, 2w 3d, 4h. Asked for: a missing one is refused, never 1d.
    for_: str | None = Field(None, alias="for")


@router.post("/settings/links/{link_id}/pause", response_model=LinkOut)
def pause(link_id: str, request: Request, body: PauseIn | None = None, c: Caller = Depends(admin)):
    """Pause for a duration, after which it resumes on its own (S11.7.2)."""
    from .. import duration

    text = ((body.for_ if body else None) or "").strip()
    if not text:
        raise refuse("for", "duration-missing")
    try:
        span = duration.parse(text)
    except duration.DurationError as e:
        raise refuse("for", e.code, 422, **e.values) from None
    until = clock.now() + span
    return _act(
        request, c, link_id, lambda srv: manage.set_state(srv, link_id, c.id, "paused", until)
    )


@router.post("/settings/links/{link_id}/resume", response_model=LinkOut)
def resume(link_id: str, request: Request, c: Caller = Depends(admin)):
    return _act(request, c, link_id, lambda srv: manage.set_state(srv, link_id, c.id, "active"))


@router.post("/settings/links/{link_id}/end", response_model=LinkOut)
def end(link_id: str, request: Request, c: Caller = Depends(admin)):
    """End a link, or reject a request, or withdraw an invitation."""
    return _act(request, c, link_id, lambda srv: manage.set_state(srv, link_id, c.id, "ended"))


@router.post("/settings/links/{link_id}/pull", response_model=LinkOut)
def pull_now(link_id: str, request: Request, c: Caller = Depends(admin)):
    """An exchange now rather than at the next hour (S11.7), recorded with who asked (S11.8)."""
    with server(request).db.tx(user=c.id) as s:
        if s.get(Link, link_id) is not None:
            activity.record(s, "link.pull-asked", actor=c.id, **activity.about_link(link_id))

    def pull(srv):
        # A copy that refused its source, and refused again what it asked for after, asks
        # for everything once more (S11.9.5.3).
        manage.again(srv, link_id)
        manage.exchange(srv, link_id)

    return _act(request, c, link_id, pull)


class Words(Model):
    words: list[str]  # shown once


def _copy_problem(e) -> Problem:
    status = {"link-not-found": 404, "copy-key-exists": 409}.get(e.code, 422)
    return Problem(status, e.code, e.values)


class ReleasePickIn(Model):
    releaseId: str  # the uploaded entry chosen, one of the copy's choices


@router.post("/settings/links/{link_id}/release-pick", response_model=LinkOut)
def pick_release(link_id: str, body: ReleasePickIn, request: Request, c: Caller = Depends(admin)):
    """An uploaded entry chosen from the (missing) dropdown (S11.7.3, S11.10.2): it draws the
    copy of a source that reports no build while the source runs its version; who chose it,
    and when, recorded with it and in Activity (S11.8). What waits in the copy's inbox is
    applied once it draws it (S11.10.4)."""
    from ..links.changes import apply_waiting
    from ..releases import catalog

    srv = server(request)
    with srv.db.tx(user=c.id) as s:
        link = s.get(Link, link_id)
        if link is None or link.deleted or link.state in ("invited", "ended"):
            raise Problem(404, "link-not-found")
        if not link.peerVersion:
            raise refuse("releaseId", "release-unknown")
        offered = {e.id: e for e in catalog.choices(s, link.peerVersion, link.peerBuild)}
        chosen = offered.get(body.releaseId)
        if chosen is None:
            raise refuse("releaseId", "release-not-offered", peerVersion=link.peerVersion)
        link.releasePickId, link.releasePickedAt = chosen.id, clock.now()
        link.releasePickedById = c.id
        activity.record(
            s,
            "link.release-picked",
            actor=c.id,
            detail={"version": chosen.release, "attested": chosen.attested},
            **activity.about_link(link_id),
        )
    apply_waiting(srv, link_id)
    with srv.db.read(user=c.id) as s:
        return _out(s, s.get(Link, link_id), srv)


class ReleaseUploadIn(Model):
    """Upload Release… begun (S11.7.5): a build with no attestation, of any version, or a
    published release's attestation, the text of its `.sigstore.json` file."""

    unattested: bool = False
    attestation: str | None = None


class ReleaseUploadOut(Model):
    id: str  # names the upload its bundle is sent to
    expiresAt: dt.datetime


def _upload_problem(e) -> Problem:
    return Problem(e.status, e.code, e.errors[0].values, list(e.errors), said=e.errors[0].said)


class ReleaseOut(Model):
    """An entry of the repository of releases (S11.7.5, S11.10.2): its version, the
    architecture it was built for (this server's) and its build id, whether it is attested
    (its date then, when its attestation entered the transparency log), who uploaded it and
    when, or that it was downloaded, and the links whose copy it draws, by the peer's name.
    Removable only while none uses it. `release` is its
    version (1.6.0), `version` the row's, which Remove is made against (S13.8.6)."""

    id: str
    version: int
    release: str
    arch: str
    build: str
    attested: bool
    publishedAt: dt.datetime | None
    source: str  # upload or download
    by: str | None  # who uploaded it
    at: dt.datetime  # when it was uploaded or downloaded
    links: list[str]


def _release_out(s, e, used: dict[str, list[str]]) -> ReleaseOut:
    return ReleaseOut(
        id=e.id,
        version=e.version,
        release=e.release,
        arch=e.arch,
        build=e.build,
        attested=e.attested,
        publishedAt=e.publishedAt,
        source=e.source,
        by=owners.name(s, e.byId) if e.byId else None,
        at=e.createdAt,
        links=used.get(e.id, []),
    )


@router.get("/settings/releases", response_model=list[ReleaseOut])
def list_releases(request: Request, c: Caller = Depends(admin)):
    """The Releases grid (S11.7.5): every entry, newest first, with the links using it."""
    from ..releases import catalog

    srv = server(request)
    with srv.db.read(user=c.id) as s:
        used = catalog.uses(srv, s)
        return [_release_out(s, e, used) for e in catalog.entries(s)]


@router.post("/settings/releases/uploads", response_model=ReleaseUploadOut, status_code=201)
def start_release_upload(body: ReleaseUploadIn, request: Request, c: Caller = Depends(admin)):
    """Upload Release… (S11.7.5, S11.10.2.2): a published release's attestation checked for its
    shape and kept until its bundle arrives; for an unattested build, after its confirmation,
    the password again (S11.10.2.3, S13.7.2)."""
    from ..releases import upload
    from .deps import recent_auth

    if body.unattested:
        recent_auth(c)
    try:
        return upload.start(server(request), c.id, body.unattested, body.attestation)
    except upload.UploadError as e:
        raise _upload_problem(e) from None


@router.post(
    "/settings/releases/uploads/{upload_id}/bundle",
    response_model=ReleaseOut,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/octet-stream": {"schema": {"type": "string"}}},
        }
    },
)
async def upload_release_bundle(upload_id: str, request: Request, c: Caller = Depends(admin)):
    """The bundle of an upload begun, as the request's body, written to the upload's own folder
    as it arrives, at most 1 GB (S13.7.6), then checked and installed: exactly as a download
    is for an attested release, and stored as its build's entry either way (S11.10.2.2,
    S11.10.2.3)."""
    from starlette.concurrency import run_in_threadpool

    from ..releases import upload

    srv = server(request)
    try:
        record = upload.waiting(srv, upload_id, c.id)
    except upload.UploadError as e:
        raise _upload_problem(e) from None
    try:
        path, n = upload.bundle_path(srv, upload_id), 0
        with open(path, "wb") as f:
            async for chunk in request.stream():
                n += len(chunk)
                if n > upload.catalog.MAX_BUNDLE:
                    raise _upload_problem(upload.too_large())
                await run_in_threadpool(f.write, chunk)
        try:
            entry_id = await run_in_threadpool(upload.finish, srv, upload_id, record)
        except upload.UploadError as e:
            raise _upload_problem(e) from None
    finally:
        upload.done(srv, upload_id)
    return await run_in_threadpool(_after_upload, srv, entry_id, c.id)


def _after_upload(srv, entry_id: str, user_id: str) -> ReleaseOut:
    """The release installed: what waits in the inbox of each copy it now draws applied
    (S11.10.4), and its entry as the grid shows it."""
    from ..links.changes import apply_waiting
    from ..releases import catalog
    from ..store.entities.links import Release

    with srv.db.read(user=user_id) as s:
        drawn = [link.id for link in catalog.drawn(srv, s).get(entry_id, [])]
    for link_id in drawn:
        apply_waiting(srv, link_id)
    with srv.db.read(user=user_id) as s:
        return _release_out(s, s.get(Release, entry_id), catalog.uses(srv, s))


@router.delete("/settings/releases/{release_id}", response_model=Deleted)
def remove_release(
    release_id: str, request: Request, c: Caller = Depends(admin), version: int = Depends(if_match)
):
    """Remove (S11.7.5): the entry and its files, recorded in Activity; refused while a link
    uses it, which its tooltip says beforehand. It belongs to nothing."""
    from ..releases import catalog

    try:
        at = catalog.remove(server(request), release_id, c.id, version)
    except catalog.Refused as e:
        status = {"release-not-found": 404, "release-stale": 412}.get(e.code, 409)
        raise Problem(status, e.code, e.values) from None
    return Deleted(deleted=Gone(id=release_id, deletedAt=at, version=version))


@router.post("/settings/links/{link_id}/copy-key", response_model=Words)
def make_copy_key(link_id: str, request: Request, c: Caller = Depends(admin)):
    """Create the access key (S11.9.2.1): 12 words, shown once; the password again if given
    over 10 minutes ago (S13.7.2)."""
    from ..links import copies
    from ..links.copy import CopyError
    from .deps import recent_auth

    recent_auth(c)
    try:
        return Words(words=copies.make_key(server(request), link_id, c.id))
    except CopyError as e:
        raise _copy_problem(e) from None


@router.post("/settings/links/{link_id}/copy-key/saved", response_model=JobOut, status_code=202)
def copy_key_saved(link_id: str, request: Request, c: Caller = Depends(admin)):
    """The access key's words saved, as its dialog confirms (S11.9.2.1): the pull of everything
    into the copy begins now, as a job (S13.8.7), after Create Access Key and Reset Copy
    alike (S11.9.8), not at the next exchange."""
    srv = server(request)
    with srv.db.read(user=c.id) as s:
        link = s.get(Link, link_id)
        if link is None or link.deleted:
            raise Problem(404, "link-not-found")
        if not link.copyPublicKey:
            raise Problem(409, "copy-access-key-unset")

    def work(job) -> dict:
        # A failure is recorded on the link, and the next hourly exchange tries again.
        with contextlib.suppress(LinkError):
            manage.exchange(srv, link_id)
        apply_egress(srv)
        return {"linkId": link_id}

    return accepted(srv.jobs.start("copy-pull", c.id, work))


@router.post("/settings/links/{link_id}/accept-certificate", response_model=LinkOut)
def accept_certificate(link_id: str, request: Request, c: Caller = Depends(admin)):
    """The certificate the peer presented unannounced, accepted once its fingerprint has been
    compared with the peer's admin (link-protocol.md §4.5): the password again (S13.7.2)."""
    from .deps import recent_auth

    recent_auth(c)
    try:
        manage.accept_certificate(server(request), link_id, c.id)
    except LinkError as e:
        raise _problem(e) from None
    with server(request).db.read(user=c.id) as s:
        return _out(s, s.get(Link, link_id), server(request))


@router.post("/settings/links/{link_id}/lock", response_model=LinkOut)
def lock_copy(link_id: str, request: Request, c: Caller = Depends(admin)):
    from ..links import copies
    from ..links.copy import CopyError

    try:
        copies.lock(server(request), link_id, c.id, True)
    except CopyError as e:
        raise _copy_problem(e) from None
    return _act(request, c, link_id, lambda srv: None)


@router.post("/settings/links/{link_id}/reset-copy", response_model=JobOut, status_code=202)
def reset_copy(link_id: str, request: Request, c: Caller = Depends(admin)):
    """The copy deleted and its key forgotten, as a job (S11.9.8, S13.8.7); the password again
    if given over 10 minutes ago (S13.7.2). It is taken again in full once its new words are
    saved (`copy-key/saved`): a copy with no key has nothing to pull into."""
    from ..links import copies
    from .deps import recent_auth

    recent_auth(c)
    srv = server(request)
    with srv.db.read(user=c.id) as s:
        link = s.get(Link, link_id)
        if link is None or link.deleted:
            raise Problem(404, "link-not-found")

    def work(job) -> dict:
        copies.reset(srv, link_id, c.id)
        return {"linkId": link_id}

    return accepted(srv.jobs.start("reset-copy", c.id, work))

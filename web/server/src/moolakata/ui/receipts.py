"""Receipts (requirements S9.1–S9.7): upload, the list and inbox, a receipt's fields and links,
its file and thumbnail, and the transactions it may belong to."""

import datetime as dt
import json
import logging
import urllib.parse
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import Field
from sqlalchemy import false, select

from .. import access, activity, exactjson, ids, parsing, receipts, settings, tags, user_zones
from ..access import Perms
from ..errors import Problem, new_error_id, refuse
from ..keys.files import FileError
from ..receipts import lines as receipt_lines
from ..receipts import reading, retention
from ..store import access_views, scoping
from ..store.entities.accounts import Account, Split, Transaction
from ..store.entities.assets import Item
from ..store.entities.education import QualifiedExpense
from ..store.entities.receipts import Receipt, ReceiptLine, ReceiptLink
from ..store.entities.users import User
from ..store.sortings import ordered
from . import listfilter, save
from .conventions import (
    Access,
    ExactRoute,
    IdOf,
    Model,
    Money,
    OutOfDate,
    Page,
    Paging,
    listed_out_of_date,
)
from .deps import Caller, caller, server

router = APIRouter(prefix="/ui/api", route_class=ExactRoute, tags=["receipts"])
log = logging.getLogger("moolakata.receipts")


class LinkOut(Model):
    """A transaction it supports, the account it is kept on (a statement), or what else it is
    kept with: an item, a qualified expense, a gift, a donation, a tax document. `id` and
    `version` are the link's own (`ReceiptLink`); a tax document's file has none."""

    id: str | None
    version: int | None
    kind: str  # transaction, account, item, expense, gift, donation, tax-document
    itemId: str
    transactionId: str | None
    accountId: str | None
    accountName: str | None
    date: dt.date | None
    amount: Money | None
    payee: str | None
    label: str  # how it is named in the receipt's dialog
    statement: bool = False  # on an account: one of its statements, else another document
    # The link's own, from ReceiptLinkAccess: detaching it is deleting it. None for a link
    # not yet saved, or one named to a reader who doesn't read it.
    access: Access | None = None


class ReceiptRow(Model):
    id: str
    fileName: str
    mediaType: str
    size: int
    uploadedAt: dt.datetime
    ownerId: str
    ownerName: str
    access: Access
    date: dt.date | None
    amount: Money | None
    tax: Money | None
    payee: str | None
    notes: str | None
    # Whether its lines and tax add up to its amount (S9.8.9.3): none without lines.
    linesAddUp: bool | None
    tags: list[str]  # those the reader sees, by name (S9.6.1)
    tagIds: list[str]
    links: list[LinkOut]
    # What else it is kept with that this reader can't read: counted, never named (S9.3).
    alsoKeptWith: int
    hasThumbnail: bool
    readStatus: str
    readError: str | None
    filled: list[str]
    keep: bool  # kept for ever, whatever its retention (S14.10.1.3)
    filePrunedAt: dt.datetime | None  # its file removed by file pruning (S14.10.5)
    version: int
    # Read only: moves with what only the reader writes, its reading, which never makes a draft
    # saved against `version` stale (S9.8.4, S13.8.6).
    versionBackEnd: int


class Suggested(Model):
    """A field read from the receipt, with how sure the reader was (0–100)."""

    value: str
    confidence: int


class Suggestion(Model):
    transactionId: str
    accountName: str
    date: dt.date
    amount: Money
    payee: str | None


class ReceiptDetail(ReceiptRow):
    matches: list[Suggestion]
    text: str | None
    suggested: dict[str, Suggested]
    # The scan's reading of a total its text layer gives otherwise, and whether a person has
    # confirmed the amount: none with nothing to check, false while no transaction is offered
    # for it (S9.8.2.1.1). The text layer's reading is `suggested`'s total.
    scanTotal: Money | None
    totalChecked: bool | None
    readMethod: str | None
    readEngine: str | None
    readAt: dt.datetime | None
    kept: str  # Kept until Mar 2031, Kept while the lot is open, Kept for ever (S14.10.3)
    keptState: str  # forever, open, until, expired, pruned
    keptUntil: dt.date | None
    keptSoon: bool  # within 90 days
    # Keep's tooltip, as the file would be kept without Keep (S14.10.3): Kept until Oct 2029:
    # Groceries keeps receipts 3 years. None once the file is pruned.
    keptWhy: str | None
    # The warning by Keep while it applies, without Keep: Expires Dec 2026, Expired, prunable.
    keptWarn: str | None


def _own(s, ln, user_id: str) -> dict:
    """A link's id and version, and what this user may do with it (S9.3)."""
    held = access.perms(s, ReceiptLink, ln.id, user_id)
    return {"id": ln.id, "version": ln.version, "access": Access.of(held) if held else None}


def _links(s, r: Receipt, user_id: str) -> list[LinkOut]:
    from ..store.entities.education import Gift
    from ..store.entities.giving import Donation, Organization
    from ..store.entities.taxes import TaxBook

    # A user's session reads no link to a deleted record, nor a tax document of a deleted
    # book (ReceiptLinkAccess, TaxDocumentAccess).
    out = []
    for ln in receipts.links(s, r.id):
        if ln.kind in ("item", "expense"):
            it = s.get(Item if ln.kind == "item" else QualifiedExpense, ln.itemId)
            a = s.get(Account, it.accountId) if it is not None and not it.deleted else None
            if a is not None and not a.deleted:
                name = it.name if ln.kind == "item" else (it.description or "Expense")
                out.append(
                    LinkOut(
                        **_own(s, ln, user_id),
                        kind=ln.kind,
                        itemId=ln.itemId,
                        transactionId=None,
                        accountId=a.id,
                        accountName=a.name,
                        date=None,
                        amount=None,
                        payee=name,
                        label=f"{name} in {a.name}",
                    )
                )
            continue
        if ln.kind == "account":
            a = s.get(Account, ln.itemId)
            if a is not None and not a.deleted:
                out.append(
                    LinkOut(
                        **_own(s, ln, user_id),
                        kind="account",
                        itemId=a.id,
                        transactionId=None,
                        accountId=a.id,
                        accountName=a.name,
                        date=None,
                        amount=None,
                        payee="Statement" if ln.statement else "Document",
                        label=(
                            f"The statement of {a.name}"
                            if ln.statement
                            else f"A document of {a.name}"
                        ),
                        statement=ln.statement,
                    )
                )
            continue
        if ln.kind in ("gift", "donation"):
            thing = s.get(Gift if ln.kind == "gift" else Donation, ln.itemId)
            if ln.kind == "gift":
                label = f"The gift {thing.description}"
                when, amount = None, thing.cost
            else:
                org = s.get(Organization, thing.organizationId) if thing.organizationId else None
                label = f"The donation to {org.name if org else thing.description or 'a cause'}"
                when, amount = thing.date, thing.amount
            out.append(
                LinkOut(
                    **_own(s, ln, user_id),
                    kind=ln.kind,
                    itemId=ln.itemId,
                    transactionId=None,
                    accountId=None,
                    accountName=None,
                    date=when,
                    amount=amount,
                    payee=None,
                    label=label,
                )
            )
            continue
        t = s.get(Transaction, ln.itemId)
        a = s.get(Account, t.accountId)
        out.append(
            LinkOut(
                **_own(s, ln, user_id),
                kind="transaction",
                itemId=t.id,
                transactionId=t.id,
                accountId=a.id,
                accountName=a.name,
                date=t.date,
                amount=t.amount,
                payee=t.payee,
                label=t.payee or "Transaction",
            )
        )
    for doc in receipts.on_tax_documents(s, r.id):
        book = s.get(TaxBook, doc.bookId)
        out.append(
            LinkOut(
                id=None,
                version=None,
                kind="tax-document",
                itemId=doc.id,
                transactionId=None,
                accountId=None,
                accountName=None,
                date=None,
                amount=None,
                payee=doc.issuer,
                label=f"{doc.form} in the {book.year} tax book",
            )
        )
    return out


def row(s, r: Receipt, held: Perms, user_id: str) -> ReceiptRow:
    # Its owner's name whether or not the reader still reads that user: a receipt read through
    # a share keeps naming an owner since made inactive (R3.14).
    owner = s.scalar(
        scoping.unscoped(select(User.displayName).where(User.id == r.ownerId), "a receipt's owner")
    )
    tagged = tags.of(s, "receipt", user_id, [r.id]).get(r.id, [])
    links = _links(s, r, user_id)
    return ReceiptRow(
        id=r.id,
        fileName=r.fileName,
        mediaType=r.mediaType,
        size=r.size,
        uploadedAt=r.createdAt,
        ownerId=r.ownerId,
        ownerName=owner,
        access=Access.of(held),
        date=r.date,
        amount=r.amount,
        tax=r.tax,
        payee=r.payee,
        notes=r.notes,
        linesAddUp=receipt_lines.adds_up(
            (ln.amount for ln in receipt_lines.of(s, r.id)), r.tax, r.amount
        ),
        tags=[t.name for t in tagged],
        tagIds=[t.id for t in tagged],
        links=links,
        alsoKeptWith=max(
            0, receipts.kept_with(s, r.id) - sum(x.kind != "tax-document" for x in links)
        ),
        hasThumbnail=r.thumbnail is not None,
        readStatus=r.readStatus,
        readError=r.readError,
        filled=json.loads(r.filled),
        keep=r.keep,
        filePrunedAt=r.filePrunedAt,
        version=r.version,
        versionBackEnd=r.versionBackEnd,
    )


def detail(s, user_id: str, r: Receipt, held: Perms) -> ReceiptDetail:
    base = row(s, r, held, user_id)
    # The file's own date, over every link; its reason named only from a link this reader
    # reads (S9.7).
    with scoping.as_server(s, "how long a receipt's file is kept") as srv:
        ctx, own = retention.Context(srv), srv.get(Receipt, r.id)
        rt = retention.retention(ctx, own)
        free = retention.retention(ctx, own, ignore_keep=True)
    named = free.link is None or access.perms(s, ReceiptLink, free.link, user_id) is not None
    return ReceiptDetail(
        **base.model_dump(),
        matches=[
            Suggestion(
                transactionId=m.transaction.id,
                accountName=m.account.name,
                date=m.transaction.date,
                amount=m.transaction.amount,
                payee=m.transaction.payee,
            )
            for m in receipts.matches(s, user_id, r)
        ],
        text=r.text,
        suggested={
            k: Suggested(value=v["value"], confidence=v["confidence"])
            for k, v in json.loads(r.suggested).items()
        },
        scanTotal=r.scanTotal,
        totalChecked=r.totalChecked,
        readMethod=r.readMethod,
        readEngine=r.readEngine,
        readAt=r.readAt,
        kept=rt.label if rt.state != "pruned" else f"File pruned {r.filePrunedAt:%b %-d, %Y}",
        keptState=rt.state,
        keptUntil=rt.until,
        keptSoon=rt.soon,
        keptWhy=kept_why(free, named),
        keptWarn=(
            "Expired, prunable"
            if free.state == "expired"
            else f"Expires {free.until:%b %Y}"
            if free.state == "until" and free.soon
            else None
        ),
    )


def _years(n: int) -> str:
    return f"{n} year{'s' if n != 1 else ''}"


def kept_why(rt: retention.Retention, named: bool) -> str | None:
    """Keep's tooltip (S14.10.3): how long the file is kept without Keep, and what sets it;
    only that it is kept, when what sets it isn't shared with the reader (S9.7)."""
    if rt.state == "pruned":
        return None
    if rt.years and not named:
        return "Kept for something not shared with you"
    if rt.state == "open" and rt.document and rt.years:
        return f"{rt.label}, then Statements' {_years(rt.years)}"
    if rt.state not in ("until", "expired"):
        return rt.label
    head = f"Kept until {rt.until:%b %Y}" if rt.state == "until" else f"Expired {rt.until:%b %Y}"
    if rt.document:
        return (
            f"{head}: Statements keeps a loan's documents {_years(rt.years)} after it is paid off"
        )
    what = "statements" if rt.category == "Statements" else "receipts"
    return f"{head}: {rt.category} keeps {what} {_years(rt.years)}"


def _listed(
    s, c: Caller, show: str, q: str | None, account: str | None, text: str | None
) -> list[ReceiptRow]:
    """The receipts a list shows, newest first: *inbox*, the caller's attached to nothing yet;
    the search looking in what was read from each receipt (S9.8.5) as well as its fields; with
    `account`, those kept with that account, its transactions or what it holds, as the caller
    sees them (its page's Receipts tab, S12.2.2); and the grid's column filters (S13.8.5.3)."""
    rows = [row(s, r, p, c.id) for r, p in receipts.visible(s, c.id)]
    in_text = reading.search(s, q) if q else set()
    if account is not None:
        rows = [r for r in rows if any(x.accountId == account for x in r.links)]
    if show == "inbox":
        rows = [r for r in rows if not r.links and not r.alsoKeptWith and r.access.mine]
    if q:
        words = q.lower().split()
        rows = [
            r
            for r in rows
            if r.id in in_text
            or all(
                w
                in " ".join(
                    filter(
                        None,
                        [r.fileName, r.payee, r.notes, str(r.amount or ""), " ".join(r.tags)],
                    )
                ).lower()
                for w in words
            )
        ]
    test = listfilter.predicate(
        text, _fields(user_zones.zone_of(s, c.id)), user_zones.today_of(s, c.id)
    )
    if test is not None:
        rows = [r for r in rows if test(r)]
    return sorted(rows, key=lambda r: (r.uploadedAt, r.id), reverse=True)


def _fields(zone) -> dict[str, listfilter.Field]:
    """The columns Receipts' grid filters by (S12.2.11): what each receipt says (its date,
    payee, amount and tags), what it is attached to (by kind; none, the inbox's), and when it
    was uploaded, the day in the reader's time zone."""
    return {
        "date": listfilter.Field("date", get=lambda r: r.date),
        "payee": listfilter.Field("text", get=lambda r: r.payee),
        "amount": listfilter.Field("amount", get=lambda r: r.amount),
        "attached": listfilter.Field(
            "choice", get=lambda r: sorted({x.kind for x in r.links}) or None
        ),
        "tags": listfilter.Field("tags", get=lambda r: list(r.tagIds) or None),
        "uploaded": listfilter.Field("date", get=lambda r: r.uploadedAt, zone=zone),
    }


@router.get("/receipts", response_model=Page[ReceiptRow])
def list_receipts(
    request: Request,
    c: Caller = Depends(caller),
    paging: Paging = Depends(),
    show: str = "all",
    q: str | None = None,
    account: str | None = None,
    filter: str | None = listfilter.FILTER,
):
    """Newest first, a block at a time (S13.8.5): the gallery's and the grid's one result."""
    with server(request).db.read(user=c.id) as s:
        rows = _listed(s, c, show, q, account, filter)
    items, total = paging.listed(rows, Receipt)
    return paging.wrap(items, total)


@router.get("/receipts/newer", response_model=OutOfDate)
def newer_receipts(
    request: Request,
    c: Caller = Depends(caller),
    cursorToken: str = Query(..., max_length=64),
    show: str = "all",
    q: str | None = None,
    account: str | None = None,
    filter: str | None = listfilter.FILTER,
):
    """Whether receipts the list would show arrived after its result was first read."""
    with server(request).db.read(user=c.id) as s:
        rows = _listed(s, c, show, q, account, filter)
    return listed_out_of_date(rows, Receipt, cursorToken)


@router.post("/receipts", response_model=ReceiptRow, status_code=201, responses={200: {}})
async def upload(request: Request, file: UploadFile = File(...), c: Caller = Depends(caller)):
    """One file per request; a batch is many requests. The same file again gives back the
    receipt it made (200)."""
    srv = server(request)
    srv.upload_rate.check(c.id, "uploads")
    with srv.db.read(user=c.id) as s:
        limit = settings.get(s, "receiptMaxMb") * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise Problem(
            413,
            "too-large",
            f"This file is too large: a receipt can be at most {limit // (1024 * 1024)} MB.",
        )
    if not data:
        raise refuse("file", "file-empty", "Empty file: choose one with something in it.")
    with (
        receipts.prepared(srv, c.id, file.filename or "receipt", data) as ready,
        srv.db.tx(user=c.id) as s,
    ):
        stored = receipts.record(s, srv, c.id, ready)
        if not stored.existing:
            activity.record(s, "receipt.uploaded", actor=c.id, owner=c.id)
        out = row(s, stored.receipt, receipts.perms_for(s, c.id, stored.receipt), c.id)
    if out.readStatus == "waiting" and srv.reader is not None:
        srv.reader.queue(out.id)
    return JSONResponse(
        out.model_dump(mode="json"),
        status_code=200 if stored.existing else 201,
        headers={"Location": f"/ui/api/receipts/{out.id}"},
    )


@router.get("/receipts/{receipt_id}", response_model=ReceiptDetail)
def get_receipt(receipt_id: str, request: Request, c: Caller = Depends(caller)):
    with server(request).db.read(user=c.id) as s:
        r, held = receipts.get(s, c.id, receipt_id)
        return detail(s, c.id, r, held)


@router.post("/receipts/{receipt_id}/read", response_model=ReceiptDetail)
def read_again(receipt_id: str, request: Request, c: Caller = Depends(caller)):
    """Read it again (S9.8.6): only empty or suggested fields are replaced."""
    srv = server(request)
    with srv.db.tx(user=c.id) as s:
        r, held = receipts.get(s, c.id, receipt_id, "write")
        if r.filePrunedAt is not None:  # nothing left to read (S14.10.5)
            raise Problem(
                409,
                "file-pruned",
                f"Cannot read this receipt: its file was pruned on {r.filePrunedAt:%b %-d, %Y}.",
            )
        if not settings.get(s, "readReceipts"):
            raise Problem(
                409,
                "reading-off",
                "Cannot read this receipt: reading receipts is off in Settings › Receipts.",
            )
        reading.read_again(r)
        s.flush()
        out = detail(s, c.id, r, held)
    if srv.reader is not None:
        srv.reader.queue(receipt_id)
    return out


class ReceiptRecord(Model):
    """A receipt as a draft saves it (S9.8): what was read from it, or typed, and whether it is
    kept for ever. It is made by uploading its file; what it is attached to are pairs of their
    own (S13.8.6)."""

    date: dt.date | None = None
    amount: Money | None = None
    tax: Money | None = None
    payee: str | None = None
    notes: str | None = None
    tagIds: list[IdOf("Tag")] = Field(  # type: ignore[valid-type]  # those the saver sees
        default_factory=list, json_schema_extra={"uniqueItems": True}
    )
    keep: bool = False
    # Its amount confirmed where its text and its scan disagree (S9.8.2.1.1): false to true
    # only, the amount then the person's, as one typed is.
    totalChecked: bool | None = None


RECEIPT_FIELDS = ("date", "amount", "tax", "payee", "notes")


def _receipt_create(ctx, record_id: str, body: ReceiptRecord) -> None:
    raise refuse(None, "receipt-uploaded", "Cannot make a receipt here: upload its file.")


def _receipt_current(ctx, r: Receipt) -> dict:
    return {
        **{f: getattr(r, f) for f in RECEIPT_FIELDS},
        "tagIds": tags.ids_of(ctx.s, "receipt", ctx.caller.id, r.id),
        "keep": bool(r.keep),
        "totalChecked": r.totalChecked,
    }


def _receipt_update(ctx, r: Receipt, body: ReceiptRecord) -> None:
    """Its date, amount, payee, notes and tags: by its owner, or by anyone who can write to
    an account it is attached in. One who only reads it may take their own private tags off it,
    and nothing else (S9.6.1)."""
    _, held = receipts.get(ctx.s, ctx.caller.id, r.id)
    if not held.writable:
        current = _receipt_current(ctx, r)
        changed = {f for f, v in current.items() if getattr(body, f) != v}
        if changed == {"tagIds"} and tags.own_taken_off(
            ctx.s, ctx.caller.id, current["tagIds"], body.tagIds
        ):
            tags.set_on(ctx.s, "receipt", r.id, ctx.caller.id, body.tagIds, ctx.caller.id)
            return
        receipts.get(ctx.s, ctx.caller.id, r.id, "write")
    if body.payee is not None and len(body.payee) > 200:
        raise refuse("payee", "payee-too-long", "At most 200 characters.")
    if body.notes is not None and len(body.notes) > 2000:
        raise refuse("notes", "notes-too-long", "At most 2,000 characters.")
    if body.totalChecked != r.totalChecked and not (
        r.totalChecked is False and body.totalChecked is True
    ):
        raise refuse(
            "totalChecked",
            "total-check-fixed",
            "Only a total waiting to be checked is confirmed.",
        )
    filled = set(json.loads(r.filled))
    for f in RECEIPT_FIELDS:
        value = getattr(body, f)
        if isinstance(value, str):
            value = value.strip() or None
        if f in ("amount", "tax") and value is not None:
            value = abs(Decimal(value))
        if value != getattr(r, f):
            # A value a person gives is theirs: reading again won't replace it.
            filled.discard(f)
            setattr(r, f, value)
    if r.totalChecked is False and (body.totalChecked or "amount" not in filled):
        # Picked or typed, the amount is the person's (S9.8.2.1.1); cleared, nothing is.
        if r.amount is None and body.totalChecked:
            raise refuse(
                "amount",
                "total-check-blank",
                "This field is required to confirm the receipt's total.",
            )
        if r.amount is not None:
            filled.discard("amount")
            r.totalChecked = True
    r.filled = exactjson.dumps(sorted(filled))
    tags.usable(ctx.s, ctx.caller.id, body.tagIds)
    tags.set_on(ctx.s, "receipt", r.id, ctx.caller.id, body.tagIds, ctx.caller.id)
    r.keep = body.keep


def _hearers(ctx, receipt_id: str) -> set[str]:
    """Everyone who reads the receipt as it stands in this save, as its access view says
    (S9.6), gathered over the save's ops: a link taken away first leaves its readers among
    those who hear the receipt is deleted (S12.6)."""
    view = access_views.access_table(Receipt.__mapper__.local_table)
    # A set: who hears it, in no order.
    readers = set(
        ctx.s.scalars(
            scoping.unscoped(
                select(view.c.userId).where(view.c.targetId == receipt_id),
                "the live stream: who reads a receipt",
            )
        )
    )
    heard = ctx.notes.setdefault(f"receipt-readers:{receipt_id}", set())
    heard.update(readers)
    return heard


def _receipt_delete(ctx, r: Receipt) -> None:
    s, c = ctx.s, ctx.caller
    receipts.get(s, c.id, r.id, "deletable")
    # Its id, to everyone who read it, so a gallery showing it drops its card at once, before
    # it asks for a picture that is gone (S12.6).
    heard = _hearers(ctx, r.id)
    receipts.delete(s, c.id, r)
    activity.record(s, "receipt.deleted", actor=c.id, owner=c.id)
    srv, gone = server(ctx.request), {"id": r.id, "deleted": True}
    ctx.after(
        f"receipt-deleted:{r.id}",
        lambda: srv.events.publish("receipt", gone, users=sorted(heard)),
    )


def _receipt_read(ctx, record_id: str) -> ReceiptDetail:
    r, held = receipts.get(ctx.s, ctx.caller.id, record_id)
    return detail(ctx.s, ctx.caller.id, r, held)


save.register(
    save.Kind(
        prefix="Rcpt",
        entity=Receipt,
        fields=ReceiptRecord,
        create=_receipt_create,
        editable=lambda ctx, record_id: receipts.get(ctx.s, ctx.caller.id, record_id)[0],
        current=_receipt_current,
        update=_receipt_update,
        delete=_receipt_delete,
        read=_receipt_read,
    )
)


class ReceiptLinkRecord(Model):
    """What a receipt is attached to, as a draft makes or takes it away (S9.3): a record of
    its own, never changed. `itemId` names a record of the kind's table."""

    receiptId: IdOf("Rcpt")  # type: ignore[valid-type]
    kind: Literal["transaction", "account", "item", "expense", "gift", "donation"]
    itemId: str


class ReceiptLinkOut(ReceiptLinkRecord):
    id: str
    version: int


def _link_create(ctx, record_id: str, body: ReceiptLinkRecord) -> None:
    s, c = ctx.s, ctx.caller
    if not ids.is_id(body.itemId, receipts.TARGETS[body.kind]):
        raise refuse("itemId", "id-invalid", f"Not an id of {receipts.TARGETS[body.kind]}.")
    r = receipts.to_attach(s, c.id, body.receiptId)
    ln = receipts.link(s, c.id, r, body.kind, body.itemId, record_id)
    if body.kind == "transaction":
        a = receipts._account_of(s, ln)
        activity.record(
            s,
            "receipt.attached",
            actor=c.id,
            subject_kind="account",
            subject_id=a.id,
            owner=a.ownerId,
        )
    srv = server(ctx.request)
    ctx.after(f"receipt:{r.id}", lambda: srv.events.publish("receipt", {"id": r.id}, users=[c.id]))


def _link(ctx, record_id: str) -> ReceiptLink:
    """A live link, of a receipt the caller can see."""
    ln = ctx.s.get(ReceiptLink, record_id)
    if ln is None or ln.deleted:
        raise Problem(404, "not-found", "Not found")
    receipts.get(ctx.s, ctx.caller.id, ln.receiptId)
    return ln


def _link_update(ctx, ln: ReceiptLink, body: ReceiptLinkRecord) -> None:
    raise refuse(None, "link-unchanged", "Cannot change a link: make one, or take it away.")


def _link_read(ctx, record_id: str) -> ReceiptLinkOut:
    ln = ctx.s.get(ReceiptLink, record_id)
    return ReceiptLinkOut(
        id=ln.id, version=ln.version, receiptId=ln.receiptId, kind=ln.kind, itemId=ln.itemId
    )


def _link_delete(ctx, ln: ReceiptLink) -> None:
    """Detached from a gift, the gift's lines of it go too (S7.8.9.3). Who read the receipt
    through it is kept, should the same save delete the receipt."""
    _hearers(ctx, ln.receiptId)
    receipts.unlink(ctx.s, ctx.caller.id, ln)
    if ln.kind == "gift":
        from .gifts import _free_detached

        _free_detached(ctx, ln.itemId)


save.register(
    save.Kind(
        prefix="RcLnk",
        entity=ReceiptLink,
        fields=ReceiptLinkRecord,
        create=_link_create,
        editable=_link,
        current=lambda ctx, ln: {"receiptId": ln.receiptId, "kind": ln.kind, "itemId": ln.itemId},
        update=_link_update,
        delete=_link_delete,
        read=_link_read,
    )
)


class ReceiptLineRecord(Model):
    """One line of a receipt (S9.8.9.1), as a draft saves it: typed or corrected in the
    receipt's dialog, or the part of a split it goes into, set by Split by Lines…
    (S9.8.9.4)."""

    receiptId: IdOf("Rcpt")  # type: ignore[valid-type]
    position: int = Field(ge=0)
    description: str
    quantity: Decimal = Decimal(1)
    unitPrice: Money | None = None
    amount: Money
    splitId: IdOf("Split") | None = None  # type: ignore[valid-type]


class ReceiptLineOut(ReceiptLineRecord):
    id: str
    version: int
    access: Access
    # Still as read from the receipt, until a person changes it (S9.8.9.2).
    fromReading: bool
    # What uses it, as Remove's tooltip says it; none while nothing does. A use the reader
    # can't see is said without naming it.
    usedBy: str | None
    # How many of it gifts' costs use (S7.8.9.1): what is left is offered to another gift.
    given: Decimal
    # The category its description last went to at this merchant (S9.8.9.4.1).
    usualCategoryId: str | None


LINE_FIELDS = ("description", "quantity", "unitPrice", "amount")


def _used_by(s, user_id: str, use: receipt_lines.Use) -> str | None:
    """Remove's tooltip (S9.8.9.2): the split or gift that uses the line, named only to one who
    reads it."""
    part = _part_of(s, user_id, use)
    return part[0].upper() + part[1:] if part else None


def _part_of(s, user_id: str, use: receipt_lines.Use) -> str | None:
    """What uses the line, as words that follow "it is": "part of the split of Whole Foods,
    Mar 3"; None when nothing does."""
    from ..store.entities.education import Gift

    if use.split is not None:
        t = s.get(Transaction, use.split.transactionId)  # the reader's session: None if unseen
        if t is None:
            return "part of a split not shared with you"
        return f"part of the split of {t.payee or 'a transaction'}, {t.date:%b} {t.date.day}"
    for g, _ in use.gifts:
        if access.perms(s, Gift, g.id, user_id) is not None:
            return f"part of the gift {g.description}"
    return "part of a gift not shared with you" if use.gifts else None


def line_rows(s, user_id: str, r: Receipt, held: Perms) -> list[ReceiptLineOut]:
    have = receipt_lines.of(s, r.id)
    with scoping.as_server(s, "what uses a receipt's lines") as srv:
        used = receipt_lines.uses(srv, [srv.get(ReceiptLine, ln.id) for ln in have])
        usual = {
            d: receipt_lines.usual_category(srv, srv.get(Receipt, r.id), d)
            for d in {ln.description for ln in have}
        }
    return [
        ReceiptLineOut(
            id=ln.id,
            version=ln.version,
            access=Access.of(held),
            receiptId=r.id,
            position=ln.position,
            description=ln.description,
            quantity=ln.quantity,
            unitPrice=ln.unitPrice,
            amount=ln.amount,
            # The part it went into, named only to one who reads it (S9.6): a receipt seen
            # through a gift doesn't show its transaction's parts.
            splitId=ln.splitId
            if used[ln.id].split is not None
            and access.perms(s, Split, ln.splitId, user_id) is not None
            else None,
            fromReading=ln.fromReading,
            usedBy=_used_by(s, user_id, used[ln.id]),
            given=used[ln.id].given,
            usualCategoryId=usual[ln.description],
        )
        for ln in have
    ]


@router.get("/receipts/{receipt_id}/lines", response_model=list[ReceiptLineOut])
def receipt_lines_of(receipt_id: str, request: Request, c: Caller = Depends(caller)):
    """Its lines, in their places on it (S9.8.9), each a record of its own."""
    with server(request).db.read(user=c.id) as s:
        r, held = receipts.get(s, c.id, receipt_id)
        return line_rows(s, c.id, r, held)


def _line_checked(ctx, body: ReceiptLineRecord) -> Receipt:
    """A line made or changed: a description and a quantity above none, on a receipt the
    caller writes; a part it goes into is one of a transaction the receipt is kept with, by
    the time the save is done (S9.8.9.4)."""
    if not body.description.strip():
        raise refuse("description", "description-missing", "This field is required.")
    if len(body.description) > 200:
        raise refuse("description", "description-too-long", "At most 200 characters.")
    if body.quantity <= 0:
        raise refuse("quantity", "quantity-invalid", "Must be more than zero.")
    if body.unitPrice is not None and body.unitPrice < 0:
        raise refuse("unitPrice", "amount-invalid", "Must be zero or more.")
    r, _ = receipts.get(ctx.s, ctx.caller.id, body.receiptId, "write")
    if body.splitId is not None:
        split_id, record_id = body.splitId, ctx.record_id
        ctx.verify(f"line-split:{record_id}", lambda: _split_kept_with(ctx, r, split_id))
    return r


def _split_kept_with(ctx, r: Receipt, split_id: str) -> None:
    sp = ctx.s.get(Split, split_id)
    attached = {ln.itemId for ln in receipts.links(ctx.s, r.id) if ln.kind == "transaction"}
    if sp is None or sp.deleted or sp.transactionId not in attached:
        raise refuse(
            "splitId",
            "split-not-kept-with",
            "Must be a part of a transaction this receipt is kept with.",
        )


def _line_create(ctx, record_id: str, body: ReceiptLineRecord) -> None:
    _line_checked(ctx, body)
    ctx.s.add(
        ReceiptLine(
            id=record_id,
            receiptId=body.receiptId,
            position=body.position,
            description=body.description.strip(),
            quantity=body.quantity,
            unitPrice=body.unitPrice,
            amount=body.amount,
            splitId=body.splitId,
        )
    )


def _line(ctx, record_id: str) -> ReceiptLine:
    """A live line, of a receipt the caller writes."""
    ln = ctx.s.get(ReceiptLine, record_id)
    if ln is None or ln.deleted:
        raise Problem(404, "not-found", "Not found")
    receipts.get(ctx.s, ctx.caller.id, ln.receiptId, "write")
    return ln


def _line_current(ctx, ln: ReceiptLine) -> dict:
    return {
        "receiptId": ln.receiptId,
        "position": ln.position,
        **{f: getattr(ln, f) for f in LINE_FIELDS},
        "splitId": ln.splitId,
    }


def _line_update(ctx, ln: ReceiptLine, body: ReceiptLineRecord) -> None:
    """Corrected, it is the person's: a re-reading keeps it (S9.8.6)."""
    if body.receiptId != ln.receiptId:
        raise refuse("receiptId", "line-fixed", "Cannot move a line to another receipt.")
    _line_checked(ctx, body)
    body.description = body.description.strip()
    changed = [f for f in LINE_FIELDS if getattr(body, f) != getattr(ln, f)]
    for f in changed:
        setattr(ln, f, getattr(body, f))
    if changed or body.position != ln.position:
        ln.fromReading = False
    ln.position = body.position
    if body.splitId != ln.splitId:
        ln.splitId = body.splitId


def _line_delete(ctx, ln: ReceiptLine) -> None:
    """Never while something uses it (S9.8.9.2)."""
    with scoping.as_server(ctx.s, "what uses a receipt's line") as srv:
        use = receipt_lines.uses(srv, [srv.get(ReceiptLine, ln.id)])[ln.id]
    # One statement: what can't be done, to what, then what uses it, as Remove's tooltip names
    # it (R3.11, S9.8.9.2). Something uses it exactly when it is part of something.
    part = _part_of(ctx.s, ctx.caller.id, use)
    if part is not None:
        raise refuse(None, "line-used", f"Cannot remove this line: it is {part}.")
    ln.mark_deleted(ctx.caller.id)


def _line_read(ctx, record_id: str) -> ReceiptLineOut:
    ln = ctx.s.get(ReceiptLine, record_id)
    r, held = receipts.get(ctx.s, ctx.caller.id, ln.receiptId)
    return next(x for x in line_rows(ctx.s, ctx.caller.id, r, held) if x.id == record_id)


save.register(
    save.Kind(
        prefix="RcLin",
        entity=ReceiptLine,
        fields=ReceiptLineRecord,
        create=_line_create,
        editable=_line,
        current=_line_current,
        update=_line_update,
        delete=_line_delete,
        read=_line_read,
    )
)


def _disposition(name: str) -> str:
    return "inline; filename*=UTF-8''" + urllib.parse.quote(name)


@router.get("/receipts/{receipt_id}/file", response_class=StreamingResponse)
def receipt_file(receipt_id: str, request: Request, c: Caller = Depends(caller)):
    """Streamed through decryption, never written out as plaintext. Served inline in a
    sandbox, with its checked type, so a PDF can't run script in the app (S9.4)."""
    srv = server(request)
    with srv.db.read(user=c.id) as s:
        r, _ = receipts.get(s, c.id, receipt_id)
    if r.filePrunedAt is not None:
        raise Problem(
            410,
            "file-pruned",
            f"Cannot read this receipt: its file was pruned on {r.filePrunedAt:%b %-d, %Y}.",
        )
    headers = {
        "Content-Disposition": _disposition(r.fileName),
        "Content-Security-Policy": "sandbox",
        "Cache-Control": "private, no-store",
    }
    try:
        if r.mediaType == "image/heic":
            # Decoded in the reader's worker, never here (S9.1, S9.8.4.2).
            data = parsing.as_jpeg(receipts.whole(srv, r), user=r.ownerId)
            return Response(data, media_type="image/jpeg", headers=headers)
        stream = receipts.read_file(srv, r)
        first = next(stream)
    except parsing.ReadError as e:
        raise Problem(415, "receipt-unshowable", f"The photo cannot be shown: {e}") from None
    except (FileError, OSError) as e:
        # The reason, which may name a path on the host, goes to the log only (S13.7.8).
        error_id = new_error_id()
        log.warning("receipt %s unreadable (%s): %s", r.id, error_id, e)
        raise Problem(
            500, "receipt-unreadable", "The receipt's file cannot be read.", error_id=error_id
        ) from None

    def body():
        yield first
        yield from stream

    return StreamingResponse(
        body(), media_type=r.mediaType, headers={**headers, "Content-Length": str(r.size)}
    )


@router.get("/receipts/{receipt_id}/thumbnail", response_class=Response)
def receipt_thumbnail(receipt_id: str, request: Request, c: Caller = Depends(caller)):
    with server(request).db.read(user=c.id) as s:
        r, _ = receipts.get(s, c.id, receipt_id)
        thumb = r.thumbnail
    if thumb is None:
        raise Problem(404, "no-thumbnail", "This receipt has no thumbnail.")
    return Response(
        thumb,
        media_type="image/webp",
        headers={"Cache-Control": "private, max-age=86400", "Content-Security-Policy": "sandbox"},
    )


@router.get("/accounts/{account_id}/documents", response_model=list[ReceiptRow])
def account_documents(account_id: str, request: Request, c: Caller = Depends(caller)):
    """The documents kept on an account other than its statements (a loan's closing
    disclosure, S9.3), oldest kept first: seen by those who see the account (R1.6)."""
    with server(request).db.read(user=c.id) as s:
        access.account(s, c.id, account_id)
        found = s.scalars(
            ordered(
                select(ReceiptLink).where(
                    ReceiptLink.kind == "account",
                    ReceiptLink.itemId == account_id,
                    ReceiptLink.statement == false(),
                    ReceiptLink.deleted == false(),
                ),
                "default",
            )
        )
        out = []
        for ln in found:
            r = s.get(Receipt, ln.receiptId)
            if r is None or r.deleted:
                continue
            out.append(row(s, r, receipts.perms_for(s, c.id, r) or access.READ, c.id))
        return out


@router.get("/transactions/{transaction_id}/receipts", response_model=list[ReceiptRow])
def transaction_receipts(transaction_id: str, request: Request, c: Caller = Depends(caller)):
    from .. import access

    with server(request).db.read(user=c.id) as s:
        t = s.get(Transaction, transaction_id)
        if t is None or t.deleted:
            raise Problem(404, "not-found", "Not found")
        access.account(s, c.id, t.accountId)
        ids = receipts.receipts_of(s, [t.id]).get(t.id, [])
        out = []
        for rid in ids:
            r = s.get(Receipt, rid)
            out.append(row(s, r, receipts.perms_for(s, c.id, r) or access.READ, c.id))
        return out

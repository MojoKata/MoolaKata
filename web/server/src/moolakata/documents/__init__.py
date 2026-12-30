"""Documents (requirements S9.1–S9.7): files people upload, kept encrypted on disk and written
once, with what is known about them in the database.

- The type is found from the content, never the name: PDF, JPEG, PNG, WebP or HEIC.
- Identical files are stored once, found by their SHA-256: a second upload of the same file
  by the same person gives back the document they have; someone else's gets its own document
  over the same stored file.
- Thumbnails are made on upload, kept in the (encrypted) database: Pillow for images with
  their EXIF orientation applied, pypdfium2 for a PDF's first page. Images over 40 million
  pixels are refused before they are decoded.
- Who can see a document follows what it is attached to and its own shares (S9.6): its owner
  always, whoever can see any one of the things it is kept with, as each kind's own sharing
  says, and whoever it is shared with. An unattached document with no shares is its owner's
  alone: the inbox, or filed (S9.10).
- Each has a kind (S9.9); only a receipt is read for its fields and lines (S9.8).
- A document is deleted only by its owner, and only while nothing links to it. Its file stays
  while any live document names it: a deleted one doesn't keep it from file pruning (S9.7,
  S14.10.5).
"""

import datetime as dt
import functools
import hashlib
import io
import logging
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from sqlalchemy import and_, exists, false, func, or_, select
from sqlalchemy.orm import Session

from .. import access, clock, ids, settings
from ..checkpoints import checkpoint
from ..errors import Problem, refuse
from ..keys import files
from ..store import scoping
from ..store.entities.accounts import Account, Transaction
from ..store.entities.assets import Item
from ..store.entities.documents import Document, DocumentLink
from ..store.entities.education import Person, QualifiedExpense
from ..store.rows import by_key
from ..store.sortings import ordered
from .ocr import MAX_PIXELS

log = logging.getLogger("moolakata.documents")

THUMB = 360
MATCH_DAYS = 5
TIP = Decimal("1.25")
TYPES = {
    "application/pdf": "PDF",
    "image/jpeg": "JPEG",
    "image/png": "PNG",
    "image/webp": "WebP",
    "image/heic": "HEIC",
}


def sniff(head: bytes) -> str | None:
    """The type from the file's first bytes, or None for anything else."""
    if head.startswith(b"%PDF-"):
        return "application/pdf"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    brands = (b"heic", b"heix", b"heim", b"heis", b"mif1", b"msf1")
    if head[4:8] == b"ftyp" and head[8:12] in brands:
        return "image/heic"
    return None


def file_path(documents_dir: Path, file_id: str) -> Path:
    return documents_dir / f"{file_id}.mkr"


def _open_image(data: bytes):
    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        import pi_heif

        pi_heif.register_heif_opener()
    except ImportError:  # pragma: no cover - always installed
        pass
    img = Image.open(io.BytesIO(data))
    w, h = img.size
    if w * h > MAX_PIXELS:
        raise refuse(
            "file", "image-too-large", "Too large: the image must be at most 40 million pixels."
        )
    return ImageOps.exif_transpose(img)


def thumbnail(data: bytes, media_type: str) -> bytes | None:
    """A small WebP of the image, or of a PDF's first page; None when it can't be drawn."""
    from PIL import Image

    try:
        if media_type == "application/pdf":
            import pypdfium2 as pdfium

            pdf = pdfium.PdfDocument(data)
            try:
                page = pdf[0]
                w, h = page.get_size()
                # Within the pixel cap, whatever size the page claims (S9.8.4.3).
                scale = min(max(THUMB / max(w, h), 0.1), (MAX_PIXELS / max(w * h, 1)) ** 0.5)
                img = page.render(scale=scale).to_pil()
            finally:
                pdf.close()
        else:
            img = _open_image(data)
        img = img.convert("RGB")
        # The filter it is shrunk with and the WebP's quality: tuning values no requirement
        # names, each bound in a statement of its own so the calls' other changes still run.
        # pragma: no mutate start
        shrink = functools.partial(img.thumbnail, resample=Image.Resampling.LANCZOS)
        save = functools.partial(img.save, quality=80)
        # pragma: no mutate end
        shrink((THUMB, THUMB))
        out = io.BytesIO()
        save(out, "WEBP")
        return out.getvalue()
    except Problem:
        raise
    except Exception as e:  # a broken file still uploads; it just has no picture
        log.info("no thumbnail for a %s: %s", media_type, type(e).__name__)
        return None


def _parsing():
    from .. import parsing

    return parsing


def as_jpeg(data: bytes) -> bytes:
    """An iPhone photo (HEIC) as JPEG for the browser, turned the way it was taken."""
    img = _open_image(data).convert("RGB")
    out = io.BytesIO()
    # The JPEG's quality: a tuning value no requirement names, bound on its own.
    save = functools.partial(img.save, quality=88)  # pragma: no mutate
    save(out, "JPEG")
    return out.getvalue()


@dataclass
class Stored:
    document: Document
    existing: bool


@dataclass
class Prepared:
    """A file made ready to be a document, outside any transaction (S9.5): checked, hashed,
    written encrypted and its thumbnail drawn, or found to be one its owner has already."""

    name: str
    media: str
    size: int
    digest: str
    fileId: str | None = None
    thumbnail: bytes | None = None
    existing: str | None = None  # the owner's document of the same file


def _media(name: str, data: bytes) -> str:
    media = sniff(data[:16])
    if media is None:
        raise refuse(
            "file",
            "type-not-allowed",
            f"{name}: only PDF, JPEG, PNG, WebP and HEIC files can be documents.",
            415,
        )
    return media


@contextmanager
def prepared(server, owner_id: str, name: str, data: bytes) -> Iterator[Prepared]:
    """Everything slow about keeping a file, before the transaction that records it:
    the database's write lock is never held while the reader's worker draws a thumbnail or the
    file is written. The file is kept from the orphan sweep until the block ends; `record`
    holds it on until its row is committed, and a row that never commits leaves the file to
    the sweep (S14.6)."""
    media = _media(name, data)
    digest = hashlib.sha256(data).hexdigest()
    store = server.files.of(server.config.documents_dir)
    with store.writing() as hold:
        # Whether the file is kept already, the owner's or anyone's: the server's to know, to
        # keep one copy.
        with server.db.read(unscoped="documents: whether a file is kept already") as s:
            mine = s.scalars(
                select(Document.id).where(
                    Document.sha256 == digest,
                    Document.ownerId == owner_id,
                    Document.deleted == false(),
                    Document.filePrunedAt.is_(None),
                )
            ).first()
            # A row whose file is kept, deleted or not (S9.2); a pruned one's file is gone, so
            # taking it would write the bytes again beside another's copy.
            any_file = s.scalars(
                select(Document.fileId).where(
                    Document.sha256 == digest, Document.filePrunedAt.is_(None)
                )
            ).first()
        if mine is not None:
            yield Prepared(name, media, len(data), digest, existing=mine)
            return
        path = None
        if any_file is not None:
            file_id = any_file
            path = file_path(server.config.documents_dir, file_id)
            # Reused: held from a prune of the document it was another's (S14.10.5), held
            # before it is looked for, until this row is committed.
            hold(path.name)
            checkpoint("document.reused")
        if path is None or not path.exists():
            file_id = secrets.token_hex(16)
            path = file_path(server.config.documents_dir, file_id)
            hold(path.name)
            files.write(
                path,
                (data[i : i + files.CHUNK] for i in range(0, len(data), files.CHUNK)),
                server.keys.documents.public_key(),
                file_id,
            )
        checkpoint("document.written")
        # Drawn in the reader's worker, never here (S9.5, S9.8.4.2); None when it can't be.
        thumb = _parsing().thumbnail(data, media, user=owner_id)
        yield Prepared(name, media, len(data), digest, file_id, thumb)


def record(
    s: Session,
    server,
    owner_id: str,
    p: Prepared,
    *,
    kind: str = "receipt",
    filed: bool = False,
    guess: bool = False,
) -> Stored:
    """The document's row, in the caller's transaction: quick, its file already written. A
    receipt is queued to be read; any other kind too, its kind guessed from its text when
    `guess` (an upload with Receipt(s)? off naming no kind, S9.9.1); a file its owner has
    already is given back as it is."""
    mine = s.scalars(
        select(Document).where(
            Document.sha256 == p.digest,
            Document.ownerId == owner_id,
            Document.deleted == false(),
            Document.filePrunedAt.is_(None),
        )
    ).first()
    if mine is not None:
        return Stored(mine, True)
    store = server.files.of(server.config.documents_dir)
    # Kept from the orphan sweep until this row is committed (S9.7).
    store.hold_until_done(s, file_path(server.config.documents_dir, p.fileId).name)
    r = Document(
        id=ids.new_id("Docmt"),
        ownerId=owner_id,
        fileName=Path(p.name).name[:200] or "document",
        mediaType=p.media,
        size=p.size,
        sha256=p.digest,
        fileId=p.fileId,
        thumbnail=p.thumbnail,
        kind=kind,
        guessKind=guess and kind == "other",
        filed=filed,
        readStatus="waiting" if settings.get(s, "readReceipts") else "off",
    )
    s.add(r)
    s.flush()
    return Stored(r, False)


def read_file(server, r: Document) -> Iterator[bytes]:
    """The file's plaintext, streamed through decryption; its hash is checked as it goes."""
    path = file_path(server.config.documents_dir, r.fileId)
    h = hashlib.sha256()
    for chunk in files.open_stream(path, server.keys.documents, r.fileId):
        h.update(chunk)
        yield chunk
    if h.hexdigest() != r.sha256:
        raise files.FileError("the document's file is not the one uploaded")


def whole(server, r: Document) -> bytes:
    return b"".join(read_file(server, r))


# ---------- links and who can see what ----------


def links(s: Session, document_id: str) -> list[DocumentLink]:
    return list(
        s.scalars(
            ordered(
                select(DocumentLink).where(
                    DocumentLink.documentId == document_id, DocumentLink.deleted == false()
                ),
                "default",
            )
        )
    )


def on_tax_documents(s: Session, document_id: str) -> list:
    from ..store.entities.taxes import TaxDocument

    return list(
        s.scalars(
            ordered(
                select(TaxDocument).where(
                    TaxDocument.documentId == document_id, TaxDocument.deleted == false()
                ),
                "default",
            )
        )
    )


def _kept(column, documents):
    """A select of `column` (of the DocumentLink table) over the live links of `documents` (the
    table's column → condition) to live records, whoever reads them (S9.3)."""
    from ..store import views
    from ..store.entities.education import Gift
    from ..store.entities.giving import Donation
    from ..store.tables import metadata

    rl = metadata.tables["DocumentLink"]
    live = views.view_table(rl)
    found = []
    for kind, entity in (
        ("transaction", Transaction),
        ("account", Account),
        ("person", Person),
        ("item", Item),
        ("expense", QualifiedExpense),
        ("gift", Gift),
        ("donation", Donation),
    ):
        t = views.view_table(entity.__mapper__.local_table)
        found.append(
            and_(
                rl.c.kind == kind,
                exists().where(t.c.id == rl.c.itemId, t.c.effectiveDeleted == false()),
            )
        )
    return (
        select(column(rl))
        .select_from(rl)
        .join(live, live.c.id == rl.c.id)
        .where(documents(rl.c.documentId), live.c.effectiveDeleted == false(), or_(*found))
    )


def kept_with(s: Session, document_id: str) -> int:
    """How many things a document is kept with, whoever reads them: its live links to live
    records, counted as the server and never named (S9.3)."""
    q = _kept(lambda _: func.count(), lambda c: c == document_id)
    return s.scalar(scoping.unscoped(q, "how many things a document is kept with"))


def in_inbox(s: Session, user_id: str) -> int:
    """How many documents are in the user's inbox (S9.3): their own, not filed (S9.10), kept
    with nothing, whoever reads what it would be kept with, and on no tax document they read;
    read in the user's
    session. The Documents list's Inbox, the Dashboard's line and the navigation's badge
    (S12.1.1.1) count the same."""
    from ..store.entities.taxes import TaxDocument

    mine = set(
        s.scalars(
            select(Document.id).where(
                Document.ownerId == user_id, Document.deleted == false(), Document.filed == false()
            )
        )
    )
    if not mine:
        return 0
    q = _kept(lambda rl: rl.c.documentId, lambda c: c.in_(mine))
    kept = set(s.scalars(scoping.unscoped(q, "which of a user's documents are kept with anything")))
    filed = set(
        s.scalars(
            select(TaxDocument.documentId).where(
                TaxDocument.documentId.in_(mine), TaxDocument.deleted == false()
            )
        )
    )
    return len(mine - kept - filed)


def perms_for(s: Session, user_id: str, r: Document) -> access.Perms | None:
    """What the user holds of a document (DocumentAccess), or None when they don't read it."""
    return access.perms(s, Document, r.id, user_id)


def get(
    s: Session, user_id: str, document_id: str, need: str = "read"
) -> tuple[Document, access.Perms]:
    """`need`: *read*, *write*, or a permission's name (deleting it: *deletable*)."""
    p = access.perms(s, Document, document_id, user_id)
    r = s.get(Document, document_id) if p is not None else None
    if r is None:
        raise Problem(404, "not-found", "Not found")
    want = {"read": None, "write": "writable"}.get(need, need)
    if want is not None and not getattr(p, want):
        raise Problem(403, "owner-only", "Only the document's owner can do this.")
    return r, p


def to_attach(s: Session, user_id: str, document_id: str, field: str = "documentId") -> Document:
    """A document this user may attach to something: its owner's, or one they write to through
    what it is attached to. A read share shows a document and attaches it nowhere (S9.6)."""
    r, p = get(s, user_id, document_id)
    if not p.writable:
        raise refuse(
            field,
            "document-read-only",
            "That document is shared with you to read: it cannot be attached to anything else.",
            403,
        )
    return r


def visible(s: Session, user_id: str) -> list[tuple[Document, access.Perms]]:
    """The documents the user reads (DocumentAccess): their own, and those kept with what they
    read, in no order (the Documents list sorts them)."""
    return access.listing(s, Document, user_id, sorting="default")


# What a link of each kind names, by the prefix of its id (schema.md §3).
TARGETS = {
    "transaction": "Txn",
    "account": "Acct",
    "person": "Persn",
    "item": "Item",
    "expense": "QExpn",
    "gift": "Gift",
    "donation": "Dnatn",
}


def _account_of(s: Session, ln: DocumentLink) -> Account | None:
    """The live account a link's transaction is in."""
    x = s.get(Transaction, ln.itemId)
    a = s.get(Account, x.accountId) if x is not None and not x.deleted else None
    return a if a is not None and not a.deleted else None


def target(s: Session, user_id: str, kind: str, item_id: str) -> access.Perms | None:
    """The user's permissions on what a link of this kind names, while it is there (S9.6),
    from its own access view."""
    from ..store.entities.education import Gift
    from ..store.entities.giving import Donation

    entity = {
        "transaction": Transaction,
        "account": Account,
        "person": Person,
        "item": Item,
        "expense": QualifiedExpense,
        "gift": Gift,
        "donation": Donation,
    }[kind]
    return access.perms(s, entity, item_id, user_id)


def link(s: Session, user_id: str, r: Document, kind: str, item_id: str, link_id: str):
    """A draft's link (S13.8.11): onto what the user can change, once (S9.3). The save's
    creation rule has refused a target missing or read only (`may_create`)."""
    ln = DocumentLink(
        id=link_id,
        documentId=r.id,
        kind=kind,
        itemId=item_id,
        createdAt=clock.now(),
        linkedById=user_id,
    )
    have = by_key(s, DocumentLink, documentId=r.id, kind=kind, itemId=item_id)
    if have is not None and not have.deleted:
        raise refuse("itemId", "already-attached", "The document is attached to that already.", 409)
    s.add(ln)
    s.flush()
    return ln


def unlink(s: Session, user_id: str, ln: DocumentLink) -> None:
    """A link taken away by whoever can change what it names: one the user loads names
    something they read (DocumentLinkAccess)."""
    if not target(s, user_id, ln.kind, ln.itemId).writable:
        raise Problem(403, "read-only", "Only who can change it can take its document away.")
    ln.mark_deleted(user_id, clock.now())


def attach_account(s: Session, user_id: str, r: Document, account_id: str) -> None:
    """A statement kept as a document on its account (S1.3.3), recorded of kind statement (S9.9)."""
    access.account(s, user_id, account_id, "write")
    if by_key(s, DocumentLink, documentId=r.id, kind="account", itemId=account_id) is None:
        s.add(
            DocumentLink(
                documentId=r.id,
                kind="account",
                itemId=account_id,
                createdAt=clock.now(),
                linkedById=user_id,
                statement=True,
            )
        )
        s.flush()


def attach_item(s: Session, user_id: str, r: Document, item, kind: str = "item") -> None:
    """A photo or document of a physical-asset item (S1.10.1), or a qualified expense's
    document (S1.8.3): kept with it, in the item's account."""
    access.account(s, user_id, item.accountId, "write")
    # Called for a document not kept with it (its draft's set less every live link): a user's
    # session reads no deleted link, so one put back is a new link.
    s.add(
        DocumentLink(
            documentId=r.id,
            kind=kind,
            itemId=item.id,
            createdAt=clock.now(),
            linkedById=user_id,
        )
    )
    s.flush()


def detach_item(s: Session, user_id: str, r: Document, item, kind: str = "item") -> None:
    access.account(s, user_id, item.accountId, "write")
    row = by_key(s, DocumentLink, documentId=r.id, kind=kind, itemId=item.id)
    row.mark_deleted(user_id, clock.now())


def of_item(s: Session, item_id: str, kind: str = "item") -> list[Document]:
    return list(
        s.scalars(
            ordered(
                select(Document)
                .join(DocumentLink, DocumentLink.documentId == Document.id)
                .where(
                    DocumentLink.kind == kind,
                    DocumentLink.itemId == item_id,
                    DocumentLink.deleted == false(),
                    Document.deleted == false(),
                ),
                "oldest first",
            )
        )
    )


def detach_kept(s: Session, user_id: str, r: Document, kind: str, item_id: str) -> None:
    """A document's link to a gift or a donation, by someone who can change that (S9.6): the
    save has checked they may."""
    row = by_key(s, DocumentLink, documentId=r.id, kind=kind, itemId=item_id)
    row.mark_deleted(user_id, clock.now())


def keep_set(s: Session, user_id: str, kind: str, item_id: str, was, now) -> None:
    """The documents kept with a gift or a donation, as its draft's set (S9.6): those added are
    attached, those taken away detached."""
    for document_id in sorted(set(now) - set(was)):
        r = to_attach(s, user_id, document_id, "documentIds")
        # Not kept with it (`was` is every live link); a user's session reads no deleted
        # link, so one put back is a new link.
        s.add(
            DocumentLink(
                documentId=r.id,
                kind=kind,
                itemId=item_id,
                createdAt=clock.now(),
                linkedById=user_id,
            )
        )
    for document_id in sorted(set(was) - set(now)):
        r, _ = get(s, user_id, document_id)
        detach_kept(s, user_id, r, kind, item_id)


def delete(s: Session, user_id: str, r: Document) -> None:
    if links(s, r.id) or on_tax_documents(s, r.id):
        raise refuse(
            None,
            "document-linked",
            "Detach it from everything first: a document is deleted only when nothing links to it.",
            409,
        )
    r.mark_deleted(user_id)


def documents_of(s: Session, transaction_ids: list[str]) -> dict[str, list[str]]:
    """Per transaction, the ids of the documents attached to it."""
    out: dict[str, list[str]] = {}
    for chunk in range(0, len(transaction_ids), 500):
        for ln in s.scalars(
            ordered(
                select(DocumentLink)
                .join(Document, Document.id == DocumentLink.documentId)
                .where(
                    DocumentLink.kind == "transaction",
                    DocumentLink.itemId.in_(transaction_ids[chunk : chunk + 500]),
                    DocumentLink.deleted == false(),
                    Document.deleted == false(),
                ),
                "default",
            )
        ):
            out.setdefault(ln.itemId, []).append(ln.documentId)
    return out


# ---------- suggestions (S9.3, S9.8.2.6) ----------


@dataclass
class Match:
    transaction: Transaction
    account: Account
    score: float


def matches(s: Session, user_id: str, r: Document, limit: int = 3) -> list[Match]:
    """Transactions in accounts the user can write to with the document's amount, within 5 days
    of its date; one up to 25% larger matches too, for a tip added after it was printed.
    Ranked by days apart, then by how alike the payees are. None while its text and its scan
    disagree on the total, until someone confirms it (S9.8.2.1.1)."""
    if r.amount is None or r.totalChecked is False:
        return []
    amount = abs(r.amount)
    day = r.date or r.createdAt.date()
    writable = [a for a, p in access.accounts(s, user_id) if p.writable]
    by_id = {a.id: a for a in writable}
    if not by_id:
        return []
    rows = s.scalars(
        ordered(
            select(Transaction).where(
                Transaction.accountId.in_(list(by_id)),
                Transaction.deleted == false(),
                Transaction.date >= day - dt.timedelta(days=MATCH_DAYS),
                Transaction.date <= day + dt.timedelta(days=MATCH_DAYS),
            ),
            "oldest first",
        )
    ).all()
    linked = {ln.itemId for ln in links(s, r.id)}
    out = []
    for t in rows:
        paid = abs(t.amount)
        if t.id in linked or not (amount <= paid <= amount * TIP):
            continue
        days = abs((t.date - day).days)
        score = days + (0 if paid == amount else 2) - _alike(r.payee, t.payee)
        out.append(Match(t, by_id[t.accountId], score))
    return sorted(out, key=lambda m: m.score)[:limit]


def _alike(a: str | None, b: str | None) -> float:
    """0 to 1: how many of the shorter name's words the other has."""
    if not a or not b:
        return 0.0
    # Case-folded, as a merchant's words are matched to a payee's (S9.8.2.5.3).
    wa = {w for w in a.casefold().split() if len(w) > 2}
    wb = {w for w in b.casefold().split() if len(w) > 2}
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / min(len(wa), len(wb))

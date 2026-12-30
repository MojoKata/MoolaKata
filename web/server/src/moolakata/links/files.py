"""The documents' files a change sends (requirements S11.5.1, link-protocol.md §4.4): an account's
documents, a tax book's document files and a gift's documents, each only while its share includes
documents, found by `changeSeq` as records are (schema.md §8.6) and read a chunk at a time in
order of date then id, so a part holds no more of them than it sends.

A file crosses with what was read from it (`meta`): a document's date, amount, payee, text, its
public tags (never a private one, S9.6.1) and the transaction it is attached to; a tax book
document's date, form and issuer (as its payee) and text. Never its type: the receiver finds
that from its bytes (S11.9.6.5)."""

import base64
from collections.abc import Iterator

from sqlalchemy import Text, and_, cast, false, func, literal, or_, select, true, tuple_, union_all

from ..store.data_version import STAMP
from ..store.sortings import ordered
from ..store.tables import metadata
from .records import CHUNK, STREAM

KINDS = ("account", "tax-book", "gift-plan")


def T(name: str):
    return metadata.tables[name]


def _reach(kind: str, live: bool = True):
    """The documents an item of `kind` holds, with the item, the `changeSeq` of the row that
    reaches it, and, for an account, the transaction it is attached to; `live` alone, or every
    row that ever reached one, deleted ones too."""
    link, txn = T("DocumentLink"), T("Transaction")

    def alive(*ts):
        return and_(*(t.c.deleted == false() for t in ts)) if live else true()

    if kind == "account":
        by_txn = (
            select(
                link.c.documentId.label("rid"),
                txn.c.accountId.label("item"),
                link.c[STAMP].label("seq"),
                link.c.itemId.label("txn"),
                link.c.createdAt.label("createdAt"),
                link.c.id.label("id"),
            )
            .select_from(link.join(txn, txn.c.id == link.c.itemId))
            .where(link.c.kind == "transaction", alive(link, txn))
        )
        own = select(
            link.c.documentId,
            link.c.itemId,
            link.c[STAMP],
            literal(None, Text),
            link.c.createdAt,
            link.c.id,
        ).where(link.c.kind == "account", alive(link))
        return union_all(by_txn, own)
    if kind == "tax-book":
        d = T("TaxDocument")
        return select(
            d.c.documentId.label("rid"),
            d.c.bookId.label("item"),
            d.c[STAMP].label("seq"),
            literal(None, Text).label("txn"),
            d.c.createdAt.label("createdAt"),
            d.c.id.label("id"),
        ).where(d.c.documentId.is_not(None), alive(d))
    gift = T("Gift")
    return (
        select(
            link.c.documentId.label("rid"),
            gift.c.planId.label("item"),
            link.c[STAMP].label("seq"),
            literal(None, Text).label("txn"),
            link.c.createdAt.label("createdAt"),
            link.c.id.label("id"),
        )
        .select_from(link.join(gift, gift.c.id == link.c.itemId))
        .where(link.c.kind == "gift", alive(link, gift))
    )


def _ticked(items, ids: list[str]) -> dict[str, list[str]]:
    """The items among `ids` whose shares include receipts, by kind."""
    out: dict[str, list[str]] = {}
    for i in ids:
        it = items.get(i)
        if it is not None and it.kind in KINDS and it.includeReceipts:
            out.setdefault(it.kind, []).append(i)
    return out


def _tags_since(since: int):
    """A document whose public tags changed since `since`: its `meta` changed with them."""
    rt, tag, r = T("DocumentTags"), T("Tag"), T("Document")
    return (
        select(rt.c.documentId)
        .select_from(rt.join(tag, tag.c.id == rt.c.tagId))
        .where(rt.c.documentId == r.c.id, or_(rt.c[STAMP] > since, tag.c[STAMP] > since))
        .exists()
    )


def due_query(items, whole: list[str], changed: list[str], since: int | None, up_to: int):
    """The files the change sends: every live one of an item sent whole, and of the rest those
    written, newly attached or retagged after `from`; one row each document and item, with
    its date (`_d`), the transaction its first link names and the document's own columns."""
    since = since or 0
    r = T("Document")
    whole_by, changed_by = _ticked(items, whole), _ticked(items, changed)
    parts = []
    for kind in KINDS:
        w, c = whole_by.get(kind, []), changed_by.get(kind, [])
        if not (w or c):
            continue
        reach = _reach(kind).subquery()
        # One row a document and item, newly attached when every link to it is newer than
        # `from`, as a reached record is (records.py).
        per = (
            select(reach.c.rid, reach.c.item, func.min(reach.c.seq).label("seq"))
            .where(reach.c.item.in_(w + c), reach.c.seq <= up_to)
            .group_by(reach.c.rid, reach.c.item)
            .subquery()
        )
        # The link made first names its transaction (docs/schema.md §9).
        txn = (
            ordered(
                select(reach.c.txn).where(reach.c.rid == per.c.rid, reach.c.item == per.c.item),
                "default",
                model=T("DocumentLink"),
                on=reach,
            )
            .limit(1)
            .scalar_subquery()
            if kind == "account"
            else literal(None, Text)
        )
        fresh = (r.c[STAMP] > since) | (per.c.seq > since) | _tags_since(since)
        terms = []
        if w:
            terms.append(per.c.item.in_(w))
        if c:
            terms.append(per.c.item.in_(c) & fresh)
        parts.append(
            select(
                func.coalesce(cast(r.c.date, Text), "").label("_d"),
                r.c.id.label("_k"),
                per.c.item.label("_i"),
                literal(kind).label("_kind"),
                txn.label("_txn"),
            )
            .select_from(r.join(per, per.c.rid == r.c.id))
            .where(
                r.c.deleted == false(),
                r.c.filePrunedAt.is_(None),
                r.c[STAMP] <= up_to,
                or_(*terms),
            )
        )
    if not parts:
        return None
    return union_all(*parts).subquery()


def total(s, items, whole, changed, since, up_to) -> int:
    """The bytes of every file the change sends, counted exactly at its first part."""
    q = due_query(items, whole, changed, since, up_to)
    if q is None:
        return 0
    r = T("Document")
    got = s.execute(
        select(func.coalesce(func.sum(r.c.size), 0)).select_from(q.join(r, r.c.id == q.c._k))
    )
    return int(got.scalar() or 0)


def items_with(s, items, whole, changed, since, up_to) -> set[str]:
    q = due_query(items, whole, changed, since, up_to)
    return set() if q is None else set(s.scalars(select(q.c._i).distinct()))


def due(
    s, items, whole, changed, since, up_to, after: tuple | None, thumbnails: bool = True
) -> Iterator[dict]:
    """The files the change sends after `after` (date, id, item), oldest first, each as it
    crosses, read a chunk at a time."""
    q = due_query(items, whole, changed, since, up_to)
    if q is None:
        return
    r = T("Document")
    at = tuple_(q.c._d, q.c._k, q.c._i)
    while True:
        page = select(q, r).select_from(q.join(r, r.c.id == q.c._k))
        if after is not None:
            page = page.where(at > tuple_(*after))
        rows = s.execute(ordered(page, "default", model=STREAM, on=q).limit(CHUNK)).all()
        tags = public_tags(s, [row._mapping["_k"] for row in rows])
        for row in rows:
            yield entry(row._mapping, tags.get(row._mapping["_k"], []), s, thumbnails)
        if len(rows) < CHUNK:
            return
        last = rows[-1]._mapping
        after = (last["_d"], last["_k"], last["_i"])


def public_tags(s, document_ids: list[str]) -> dict[str, list[str]]:
    """Each document's public tags by name (S9.6.1): never a private one."""
    tag, rt = T("Tag"), T("DocumentTags")
    if not document_ids:
        return {}
    out: dict[str, list[str]] = {}
    rows = s.execute(
        select(rt.c.documentId, tag.c.name)
        .select_from(rt.join(tag, tag.c.id == rt.c.tagId))
        .where(
            rt.c.documentId.in_(document_ids),
            rt.c.deleted == false(),
            tag.c.deleted == false(),
            tag.c.public == true(),
        )
    )
    for rid, name in rows:
        out.setdefault(rid, []).append(name)
    return {k: sorted(v, key=str.casefold) for k, v in out.items()}


def _thumbnail(raw) -> str | None:
    """A document's thumbnail as it crosses: the WebP it is kept as (S9.5), as a data URL
    (S11.9.6.5)."""
    return "data:image/webp;base64," + base64.b64encode(raw).decode() if raw else None


def entry(m, tags: list[str], s, thumbnails: bool = True) -> dict:
    """One file as it crosses: its id, item, length and hash, its thumbnail, and what was read
    from it (`meta`), by its item's kind."""
    kind = m["_kind"]
    date = m["date"].isoformat() if m["date"] else None
    if kind == "tax-book":
        d = T("TaxDocument")
        named = s.execute(
            ordered(
                select(d.c.form, d.c.issuer).where(
                    d.c.documentId == m["id"], d.c.bookId == m["_i"], d.c.deleted == false()
                ),
                "default",
                model=d,
            ).limit(1)
        ).first()
        payee = " · ".join(x for x in (named or ()) if x)
        meta = {"date": date, "payee": payee, "text": m["text"]}
    else:
        meta = {
            "date": date,
            "amount": str(m["amount"]) if m["amount"] is not None else None,
            "payee": m["payee"],
            "text": m["text"],
            "tags": tags,
            "transactionId": m["_txn"],
        }
    return {
        "id": m["id"],
        "itemId": m["_i"],
        "length": m["size"],
        "sha256": m["sha256"],
        "thumbnail": _thumbnail(m["thumbnail"]) if thumbnails else None,
        "meta": meta,
        # For the sender alone, never sent: where its bytes are kept here, and its name, which
        # the registry names it by (`parts.py`).
        STORED: {"fileId": m["fileId"], "fileName": m["fileName"]},
    }


STORED = "_stored"


def gone(s, items, sent: dict[str, set[str]], since: int | None) -> list[str]:
    """The files sent for the items that they no longer send (S11.5.1, S14.10.6): a document
    unlinked, deleted or pruned since `from`, one whose share stopped including receipts, and
    every file of an item no longer shared, so the receiving server, which knows a file only by
    its id, deletes it too. `sent`: by item, the files the peer has of it."""
    since = since or 0
    out: set[str] = set()
    r = T("Document")
    for item, ids in sent.items():
        it = items.get(item)
        if not ids:
            continue
        if it is None or not it.includeReceipts or it.kind not in KINDS:
            out |= ids
            continue
        ever = _reach(it.kind, live=False).subquery()
        touched = set(
            s.scalars(
                select(ever.c.rid).where(
                    ever.c.item == item, ever.c.rid.in_(ids), ever.c.seq > since
                )
            )
        ) | set(s.scalars(select(r.c.id).where(r.c.id.in_(ids), r.c[STAMP] > since)))
        if not touched:
            continue
        live = _reach(it.kind).subquery()
        held = set(
            s.execute(
                select(live.c.rid)
                .select_from(live.join(r, r.c.id == live.c.rid))
                .where(
                    live.c.item == item,
                    live.c.rid.in_(touched),
                    r.c.deleted == false(),
                    r.c.filePrunedAt.is_(None),
                )
            ).scalars()
        )
        out |= touched - held
    return sorted(out)


def allowed(s, items, document_id: str) -> bool:
    """Whether a share to the link includes this document: a live one, not pruned, of an item
    whose share includes receipts."""
    r = T("Document")
    for kind, ids in _ticked(items, list(items)).items():
        live = _reach(kind).subquery()
        hit = s.execute(
            select(live.c.rid)
            .select_from(live.join(r, r.c.id == live.c.rid))
            .where(
                live.c.rid == document_id,
                live.c.item.in_(ids),
                r.c.deleted == false(),
                r.c.filePrunedAt.is_(None),
            )
            .limit(1)
        ).first()
        if hit is not None:
            return True
    return False

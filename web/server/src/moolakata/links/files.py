"""The documents' files a change sends (requirements S11.5.1, link-protocol.md §4.4): an account's
documents (its own, its transactions', its items' and its 529 expenses'), a tax book's document
files, a gift plan's gifts' and a giving plan's donations', each only while its share ticks the
document's kind (Include receipts for a receipt, Include documents for any other kind), and a
filed document shared, with no tick (S9.10); found by `changeSeq` as records are (schema.md
§8.6) and read a chunk at a time in order of date then id, so a part holds no more of them than
it sends.

A file crosses with its kind and what was read from it (`meta`): a document's date, amount,
payee, text, its public tags (never a private one, S9.6.1) and what it is attached to (the
transaction, gift or donation), and for a document shared as an item of its own whom it is
about when it is kept on a person who is a user here (`about`, S11.5.1.2); a tax book document's
date, form and issuer (as its payee) and text. Never its type: the receiver finds that from its
bytes (S11.9.6.5)."""

import base64
from collections.abc import Iterator

from sqlalchemy import (
    Text,
    and_,
    cast,
    false,
    func,
    literal,
    or_,
    select,
    true,
    tuple_,
    union_all,
)

from ..store.data_version import STAMP
from ..store.sortings import ordered
from ..store.tables import metadata
from .records import CHUNK, STREAM

KINDS = ("account", "tax-book", "gift-plan", "giving-plan", "document")
# What a file's `meta` names its item's record by: the transaction, gift or donation it is on.
ON = {"account": "transactionId", "gift-plan": "giftId", "giving-plan": "donationId"}


def T(name: str):
    return metadata.tables[name]


def _reach(kind: str, live: bool = True):
    """The documents an item of `kind` holds, with the item, the `changeSeq` of the row that
    reaches it, and the record of the item it is attached to (`txn`: a transaction, a gift, a
    donation); `live` alone, or every row that ever reached one, deleted ones too."""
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
        # A physical-asset item's photos and papers, a 529 expense's receipt: the account's too.
        held = [
            select(
                link.c.documentId,
                t.c.accountId,
                link.c[STAMP],
                literal(None, Text),
                link.c.createdAt,
                link.c.id,
            )
            .select_from(link.join(t, t.c.id == link.c.itemId))
            .where(link.c.kind == k, alive(link, t))
            for k, t in (("item", T("Item")), ("expense", T("QualifiedExpense")))
        ]
        return union_all(by_txn, own, *held)
    if kind == "document":
        r = T("Document")
        return select(
            r.c.id.label("rid"),
            r.c.id.label("item"),
            r.c[STAMP].label("seq"),
            literal(None, Text).label("txn"),
            r.c.createdAt.label("createdAt"),
            r.c.id.label("id"),
        ).where(alive(r))
    if kind == "giving-plan":
        d, plan = T("Donation"), T("GivingPlan")
        year = func.strftime("%Y", d.c.date)
        return (
            select(
                link.c.documentId.label("rid"),
                plan.c.id.label("item"),
                link.c[STAMP].label("seq"),
                link.c.itemId.label("txn"),
                link.c.createdAt.label("createdAt"),
                link.c.id.label("id"),
            )
            .select_from(
                link.join(d, d.c.id == link.c.itemId).join(
                    plan, (plan.c.ownerId == d.c.ownerId) & (cast(plan.c.year, Text) == year)
                )
            )
            .where(link.c.kind == "donation", alive(link, d, plan))
        )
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
            link.c.itemId.label("txn"),
            link.c.createdAt.label("createdAt"),
            link.c.id.label("id"),
        )
        .select_from(link.join(gift, gift.c.id == link.c.itemId))
        .where(link.c.kind == "gift", alive(link, gift))
    )


def _ticked(items, ids: list[str]) -> dict[str, list[str]]:
    """The items among `ids` whose shares send any of their documents, by kind."""
    out: dict[str, list[str]] = {}
    for i in ids:
        it = items.get(i)
        if it is not None and it.kind in KINDS and it.sends_files:
            out.setdefault(it.kind, []).append(i)
    return out


def _of_ticked_kind(items, ids: list[str], item, r):
    """A document goes with an item only when the item's share ticks its kind (S11.5.1)."""
    receipts = [i for i in ids if items[i].ticks[0]]
    others = [i for i in ids if items[i].ticks[1]]
    return or_(
        and_(r.c.kind == "receipt", item.in_(receipts)),
        and_(r.c.kind != "receipt", item.in_(others)),
    )


def _tags_since(since: int):
    """A document whose public tags changed since `since`: its `meta` changed with them."""
    rt, tag, r = T("DocumentTags"), T("Tag"), T("Document")
    return (
        select(rt.c.documentId)
        .select_from(rt.join(tag, tag.c.id == rt.c.tagId))
        .where(rt.c.documentId == r.c.id, or_(rt.c[STAMP] > since, tag.c[STAMP] > since))
        .exists()
    )


def _kept_on_a_person_since(since: int):
    """A document kept on a person, or taken off one, since `since`: whom its `meta` says it is
    about changed with it (S11.5.1.2)."""
    link, r = T("DocumentLink"), T("Document")
    return (
        select(link.c.id)
        .where(link.c.documentId == r.c.id, link.c.kind == "person", link.c[STAMP] > since)
        .exists()
    )


def about(s, document_id: str) -> str | None:
    """Whom a person's document is about, as a link names them (S11.5.1.2): the user here who
    is the person it is kept on (the first kept, by the links' order), none when no local user
    is that person."""
    link, user = T("DocumentLink"), T("User")
    return s.execute(
        ordered(
            select(user.c.id)
            .select_from(link.join(user, user.c.personId == link.c.itemId))
            .where(
                link.c.documentId == document_id,
                link.c.kind == "person",
                link.c.deleted == false(),
                user.c.linkId.is_(None),
                user.c.deleted == false(),
            ),
            "default",
            model=link,
        ).limit(1)
    ).scalar()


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
        # The link made first names its transaction, gift or donation (docs/schema.md §9).
        txn = (
            ordered(
                select(reach.c.txn).where(reach.c.rid == per.c.rid, reach.c.item == per.c.item),
                "default",
                model=T("DocumentLink"),
                on=reach,
            )
            .limit(1)
            .scalar_subquery()
            if kind in ON
            else literal(None, Text)
        )
        fresh = (r.c[STAMP] > since) | (per.c.seq > since) | _tags_since(since)
        if kind == "document":
            fresh = fresh | _kept_on_a_person_since(since)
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
                _of_ticked_kind(items, w + c, per.c.item, r),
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
    """One file as it crosses: its id, item, length and hash, its thumbnail, and its kind and
    what was read from it (`meta`), by its item's kind."""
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
        meta = {"kind": m["kind"], "date": date, "payee": payee, "text": m["text"]}
    else:
        meta = {
            "kind": m["kind"],
            "date": date,
            "amount": str(m["amount"]) if m["amount"] is not None else None,
            "payee": m["payee"],
            "text": m["text"],
            "tags": tags,
        }
        if kind in ON:
            meta[ON[kind]] = m["_txn"]
        if kind == "document":
            # Shared as an item of its own, a person's document names whom it is about.
            who = about(s, m["id"])
            if who is not None:
                meta["about"] = who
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
    unlinked, deleted or pruned since `from`, one whose kind its share no longer ticks, and every
    file of an item no longer shared, so the receiving server, which knows a file only by its id,
    deletes it too. `sent`: by item, the files the peer has of it."""
    since = since or 0
    out: set[str] = set()
    r = T("Document")
    for item, ids in sent.items():
        it = items.get(item)
        if not ids:
            continue
        if it is None or not it.sends_files or it.kind not in KINDS:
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
        if not all(it.ticks):
            # One tick of two: every file it sent is checked, as a tick taken off sends no
            # change of its own.
            touched = set(ids)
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
                    _of_ticked_kind(items, [item], live.c.item, r),
                )
            ).scalars()
        )
        out |= touched - held
    return sorted(out)


def allowed(s, items, document_id: str) -> bool:
    """Whether a share to the link includes this document: a live one, not pruned, of an item
    whose share ticks its kind, or a filed document shared itself (S11.5.1)."""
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
                _of_ticked_kind(items, ids, live.c.item, r),
            )
            .limit(1)
        ).first()
        if hit is not None:
            return True
    return False
